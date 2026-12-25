# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

import os
import tempfile

import FreeCAD as App
from bimtests.TestArchBaseGui import TestArchBaseGui


class TestArchImportersGui(TestArchBaseGui):

    def testImportSHP(self):
        """Import a shapefile polyline with a record-based elevation."""
        try:
            import shapefile
        except ImportError:
            self.skipTest("pyshp is not installed")
        from importers import importSHP

        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "polyline.shp")
            with shapefile.Writer(filename, shapeType=shapefile.POLYLINE) as writer:
                writer.field("height", "N")
                writer.line([[(1, 2), (11, 2), (11, 22)]])
                writer.record(7)

            self.assertIn("height", importSHP.getFields(filename))
            importSHP.insert(filename, self.document.Name, record="height")

        self.assertEqual(len(self.document.Objects), 1)
        obj = self.document.Objects[0]
        self.assertEqual(obj.Label, "polyline")
        self.assertTrue(obj.Shape.isValid())
        self.assertEqual(len(obj.Shape.Wires), 1)
        self.assertEqual(len(obj.Shape.Edges), 2)
        self.assertAlmostEqual(obj.Shape.Length, 30)
        points = sorted((v.Point.x, v.Point.y, v.Point.z) for v in obj.Shape.Vertexes)
        self.assertEqual(len(points), 3)
        for actual, expected in zip(points, [(1, 2, 7), (11, 2, 7), (11, 22, 7)]):
            for coordinate, expected_coordinate in zip(actual, expected):
                self.assertAlmostEqual(coordinate, expected_coordinate)

    def testImportSH3D(self):
        """Import a SweetHome 3D file"""
        import BIM.importers.importSH3DHelper

        importer = BIM.importers.importSH3DHelper.SH3DImporter(None)
        importer.import_sh3d_from_string(SH3D_HOME)

        assert App.ActiveDocument.Site
        assert App.ActiveDocument.BuildingPart.Label == "Building"
        assert App.ActiveDocument.BuildingPart001.Label == "Level"
        assert App.ActiveDocument.Wall

    def test_obj_export_skips_hidden_app_part(self):
        """The contents of a hidden App::Part are not exported to OBJ, like other hidden
        objects, although hiding the Part leaves the Visibility of its children unchanged."""
        import os
        import shutil
        import tempfile
        from importers import importOBJ

        visible = self.document.addObject("Part::Box", "VisibleBox")
        hidden_child = self.document.addObject("Part::Box", "PartBox")
        part = self.document.addObject("App::Part", "Part")
        part.addObject(hidden_child)
        group = self.document.addObject("App::DocumentObjectGroup", "Group")
        group.addObjects([visible, part])
        self.document.recompute()
        part.Visibility = False
        self.assertTrue(hidden_child.Visibility)

        tmpdir = tempfile.mkdtemp()
        try:
            filename = os.path.join(tmpdir, "hidden_part.obj")
            importOBJ.export([group], filename)
            with open(filename, encoding="utf8") as f:
                names = [l for l in f.read().splitlines() if l.startswith("o ")]
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        self.assertEqual(names, ["o " + visible.Label])

    def test_ifc_import_colors(self):
        """The importers set the color and the transparency of the objects of an IFC file."""
        try:
            import ifcopenshell
        except ImportError:
            self.skipTest("IfcOpenShell is not installed")
        import Arch
        from importers import exportIFC, importIFC, importIFCHelper

        sources = []
        for name, color, transparency in (
            ("Opaque", (1.0, 0.0, 0.0), 0),
            ("Glass", (0.0, 0.0, 1.0), 40),
            ("SameColor", (0.0, 0.0, 1.0), 0),
            # 0.29 * 100 is less than 29
            ("Tinted", (0.0, 1.0, 0.0), 29),
        ):
            box = self.document.addObject("Part::Box", name)
            box.Placement.Base.x = 20 * len(sources)
            box.ViewObject.ShapeColor = color
            box.ViewObject.Transparency = transparency
            sources.append(box)
        for name, color, transparency in (
            ("Brick", (0.6, 0.2, 0.0), 0),
            ("Ice", (0.6, 0.8, 1.0), 60),
        ):
            wall = Arch.makeWall(length=1000, width=200, height=1000, name=name + "Wall")
            wall.Placement.Base.y = 1000 * len(sources)
            wall.Material = Arch.makeMaterial(name, color=color, transparency=transparency)
            sources.append(wall)
        self.document.recompute()

        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "colors.ifc")
            exportIFC.export(sources, filename)
            for cores in (0, 1):
                preferences = importIFCHelper.getPreferences()
                preferences["MULTICORE"] = cores
                target = App.newDocument("IfcImportColors")
                try:
                    importIFC.insert(filename, target.Name, preferences=preferences)
                    for source in sources:
                        with self.subTest(cores=cores, source=source.Label):
                            self.assertSameColor(target, source)
                finally:
                    App.closeDocument(target.Name)

    def test_ifc_import_shared_material(self):
        """Objects keep their own transparency if the other objects of their material have
        another one."""
        try:
            import ifcopenshell
        except ImportError:
            self.skipTest("IfcOpenShell is not installed")
        import Arch
        from importers import exportIFC, importIFC, importIFCHelper

        concrete = Arch.makeMaterial("Concrete", color=(0.6, 0.6, 0.6))
        names = ("First", "Second", "Third")
        walls = [Arch.makeWall(length=1000, width=200, height=1000, name=n) for n in names]
        for index, wall in enumerate(walls):
            wall.Placement.Base.y = 1000 * index
            wall.Material = concrete
        self.document.recompute()

        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "shared_material.ifc")
            exportIFC.export(walls, filename)
            for transparencies in ((0, 60, 0), (60, 0, 0), (0, 0, 60), (60, 60, 60)):
                # Other programs write a style for each object.
                ifcfile = ifcopenshell.open(filename)
                for name, transparency in zip(names, transparencies):
                    product = [p for p in ifcfile.by_type("IfcProduct") if p.Name == name][0]
                    item = product.Representation.Representations[0].Items[0]
                    color = ifcfile.createIfcColourRgb(None, 0.6, 0.6, 0.6)
                    rendering = ifcfile.createIfcSurfaceStyleRendering(
                        color, transparency / 100.0, None, None, None, None, None, None, "FLAT"
                    )
                    style = ifcfile.createIfcSurfaceStyle(name, "BOTH", [rendering])
                    item.StyledByItem[0].Styles = [style]
                changed = os.path.join(directory, "changed.ifc")
                ifcfile.write(changed)
                for cores in (0, 1):
                    preferences = importIFCHelper.getPreferences()
                    preferences["MULTICORE"] = cores
                    target = App.newDocument("IfcSharedMaterial")
                    try:
                        importIFC.insert(changed, target.Name, preferences=preferences)
                        copies = [target.getObjectsByLabel(name)[0] for name in names]
                        with self.subTest(cores=cores, transparencies=transparencies):
                            self.assertEqual(
                                tuple(copy.ViewObject.Transparency for copy in copies),
                                transparencies,
                            )
                    finally:
                        App.closeDocument(target.Name)

    def assertSameColor(self, target, source):
        """Compares the colors of an object with those of its copy in the target document."""
        copies = target.getObjectsByLabel(source.Label)
        self.assertEqual(len(copies), 1)
        view = copies[0].ViewObject
        expected = source.ViewObject
        self.assertEqual(view.Transparency, expected.Transparency)
        self.assertAlmostEqual(view.DiffuseColor[0][3], expected.DiffuseColor[0][3], places=2)
        for value, expected_value in zip(view.ShapeColor[:3], expected.ShapeColor[:3]):
            self.assertAlmostEqual(value, expected_value, places=2)
        material = getattr(source, "Material", None)
        if material:
            self.assertEqual(copies[0].Material.Transparency, material.Transparency)

    def test_ifc_color_dict(self):
        """The colors stored by an import without a window can be missing for an object."""
        from importers import importIFCHelper

        boxes = [self.document.addObject("Part::Box", "Box") for _ in range(2)]
        self.document.recompute()
        colors = {boxes[0].Name: None, boxes[1].Name: (1.0, 0.0, 0.0, 40)}
        importIFCHelper.applyColorDict(self.document, colors)
        self.assertEqual([box.ViewObject.Transparency for box in boxes], [0, 40])

    def test_ifc_export_face_colors(self):
        """The alpha value of a face color is an opacity, IFC files contain a transparency."""
        try:
            import ifcopenshell
        except ImportError:
            self.skipTest("IfcOpenShell is not installed")
        import Part
        from importers import exportIFC

        obj = self.document.addObject("Part::Feature", "TwoColors")
        obj.Shape = Part.makeCompound(
            [Part.makeBox(10, 10, 10), Part.makeBox(10, 10, 10, App.Vector(20, 0, 0))]
        )
        self.document.recompute()
        obj.ViewObject.DiffuseColor = [(1.0, 0.0, 0.0, 1.0)] * 6 + [(0.0, 0.0, 1.0, 0.8)] * 6
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "face_colors.ifc")
            exportIFC.export([obj], filename)
            styles = ifcopenshell.open(filename).by_type("IfcSurfaceStyleRendering")
        transparencies = {
            tuple(style.SurfaceColour)[1:]: style.Transparency or 0.0 for style in styles
        }
        self.assertAlmostEqual(transparencies[(1.0, 0.0, 0.0)], 0.0, places=3)
        self.assertAlmostEqual(transparencies[(0.0, 0.0, 1.0)], 0.2, places=3)

    def test_native_ifc2x3_dimension(self):
        """Moving a point of a dimension changes the IFC file, also in an IFC2X3 project."""
        try:
            import ifcopenshell
        except ImportError:
            self.skipTest("IfcOpenShell is not installed")
        import Draft
        from nativeifc import ifc_tools

        for schema in ("IFC4", "IFC2X3"):
            with self.subTest(schema=schema):
                document = App.newDocument("IfcDimension")
                try:
                    project = ifc_tools.create_document_object(document, silent=True)
                    if schema != "IFC4":
                        project.Proxy.silent = True
                        project.Schema = schema
                    dimension = Draft.make_dimension(
                        App.Vector(0, 0, 0), App.Vector(2000, 0, 0), App.Vector(1000, 500, 0)
                    )
                    document.recompute()
                    dimension = ifc_tools.aggregate(dimension, project)
                    document.recompute()
                    for name, x in (("Start", -1000), ("End", 3000)):
                        point = App.Vector(getattr(dimension, name))
                        point.x = x
                        setattr(dimension, name, point)
                    ifcfile = ifc_tools.get_ifcfile(project)
                    self.assertEqual(ifcfile.schema, schema)
                    element = ifc_tools.get_ifc_element(dimension)
                    from nativeifc import ifc_export

                    _, start, end = ifc_export.get_dimension(element)[:3]
                    self.assertAlmostEqual(start.x, -1000, places=3)
                    self.assertAlmostEqual(end.x, 3000, places=3)
                finally:
                    App.closeDocument(document.Name)

    def test_multi_material_transparency(self):
        """The transparency of the layers of a wall is a percentage."""
        import Arch

        glass = Arch.makeMaterial("Glass", color=(0.0, 0.0, 1.0), transparency=40)
        brick = Arch.makeMaterial("Brick", color=(1.0, 0.0, 0.0))
        layers = Arch.makeMultiMaterial()
        layers.Materials = [glass, brick]
        layers.Thicknesses = [100.0, 100.0]
        layers.Names = ["Glass", "Brick"]
        wall = Arch.makeWall(length=1000, width=200, height=1000)
        wall.Material = layers
        self.document.recompute()
        self.assertEqual(len(wall.Shape.Solids), 2)
        alphas = sorted({round(color[3], 2) for color in wall.ViewObject.DiffuseColor})
        self.assertEqual(alphas, [0.6, 1.0])


SH3D_HOME = """<?xml version='1.0'?>
<home version='7200' name='0-JoinWall.sh3d' camera='topCamera' wallHeight='250.0'>
  <property name='com.eteks.sweethome3d.SweetHome3D.CatalogPaneDividerLocation' value='327'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.ColumnWidths' value='100,84,82,85,84'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.FrameHeight' value='576'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.FrameMaximized' value='true'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.FrameWidth' value='1092'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.FrameX' value='50'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.FrameY' value='87'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.MainPaneDividerLocation' value='441'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.PlanPaneDividerLocation' value='263'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.PlanScale' value='0.21343713'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.PlanViewportX' value='0'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.PlanViewportY' value='0'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.ScreenHeight' value='720'/>
  <property name='com.eteks.sweethome3d.SweetHome3D.ScreenWidth' value='1366'/>
  <furnitureVisibleProperty name='NAME'/>
  <furnitureVisibleProperty name='WIDTH'/>
  <furnitureVisibleProperty name='DEPTH'/>
  <furnitureVisibleProperty name='HEIGHT'/>
  <furnitureVisibleProperty name='VISIBLE'/>
  <environment groundColor='FFB78744' skyColor='00CCE4FC' lightColor='00D0D0D0' ceillingLightColor='00D0D0D0' photoWidth='400' photoHeight='300' photoAspectRatio='VIEW_3D_RATIO' photoQuality='0' videoWidth='320' videoAspectRatio='RATIO_4_3' videoQuality='0' videoFrameRate='25'>
    <texture attribute='skyTexture' name='Cloudy' creator='eTeks' catalogId='eTeks#cloudy' width='100.0' height='27.6' image='0'/>
  </environment>
  <compass x='-100.0' y='50.0' diameter='100.0' northDirection='0.0' longitude='-0.06428629' latitude='0.70511305' timeZone='Europe/Madrid'/>
  <observerCamera attribute='observerCamera' lens='PINHOLE' x='50.0' y='50.0' z='170.0' yaw='5.4977875' pitch='0.19634955' fieldOfView='1.0995575' time='1729080000000'/>
  <camera attribute='topCamera' lens='PINHOLE' x='1304.082' y='1936.5889' z='1526.6199' yaw='8.98363' pitch='0.7049999' fieldOfView='1.0995575' time='1729080000000'/>
  <wall id='wall0' wallAtEnd='wall1' xStart='0.0' yStart='0.0' xEnd='100.0' yEnd='0.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall1' wallAtStart='wall0' wallAtEnd='wall2' xStart='100.0' yStart='0.0' xEnd='200.0' yEnd='0.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall2' wallAtStart='wall1' xStart='200.0' yStart='0.0' xEnd='300.0' yEnd='0.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall3' wallAtEnd='wall4' xStart='0.0' yStart='50.0' xEnd='100.0' yEnd='100.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall4' wallAtStart='wall3' wallAtEnd='wall5' xStart='100.0' yStart='100.0' xEnd='200.0' yEnd='100.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall5' wallAtStart='wall4' xStart='200.0' yStart='100.0' xEnd='300.0' yEnd='50.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall6' wallAtEnd='wall7' xStart='0.0' yStart='200.0' xEnd='100.0' yEnd='300.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall7' wallAtStart='wall6' wallAtEnd='wall8' xStart='100.0' yStart='300.0' xEnd='200.0' yEnd='300.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall8' wallAtStart='wall7' xStart='200.0' yStart='300.0' xEnd='300.0' yEnd='200.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall9' wallAtEnd='wall10' xStart='100.0' yStart='400.0' xEnd='100.0' yEnd='500.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall10' wallAtStart='wall9' wallAtEnd='wall11' xStart='100.0' yStart='500.0' xEnd='200.0' yEnd='500.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall11' wallAtStart='wall10' xStart='200.0' yStart='500.0' xEnd='200.0' yEnd='400.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall12' wallAtStart='wall14' wallAtEnd='wall13' xStart='150.0' yStart='600.0' xEnd='100.0' yEnd='700.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall13' wallAtStart='wall12' wallAtEnd='wall14' xStart='100.0' yStart='700.0' xEnd='200.0' yEnd='700.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall14' wallAtStart='wall13' wallAtEnd='wall12' xStart='200.0' yStart='700.0' xEnd='150.0' yEnd='600.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall15' wallAtEnd='wall16' xStart='400.0' yStart='150.0' xEnd='500.0' yEnd='100.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall16' wallAtStart='wall15' wallAtEnd='wall17' xStart='500.0' yStart='100.0' xEnd='600.0' yEnd='100.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall17' wallAtStart='wall16' xStart='600.0' yStart='100.0' xEnd='700.0' yEnd='50.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall18' wallAtEnd='wall19' xStart='400.0' yStart='400.0' xEnd='500.0' yEnd='300.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall19' wallAtStart='wall18' wallAtEnd='wall20' xStart='500.0' yStart='300.0' xEnd='600.0' yEnd='300.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall20' wallAtStart='wall19' xStart='600.0' yStart='300.0' xEnd='700.0' yEnd='200.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall21' wallAtEnd='wall22' xStart='400.0' yStart='600.0' xEnd='400.0' yEnd='500.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall22' wallAtStart='wall21' wallAtEnd='wall23' xStart='400.0' yStart='500.0' xEnd='600.0' yEnd='500.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall23' wallAtStart='wall22' xStart='600.0' yStart='500.0' xEnd='600.0' yEnd='400.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall24' wallAtEnd='wall25' xStart='600.0' yStart='800.0' xEnd='500.0' yEnd='700.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall25' wallAtStart='wall24' wallAtEnd='wall26' xStart='500.0' yStart='700.0' xEnd='600.0' yEnd='700.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall26' wallAtStart='wall25' xStart='600.0' yStart='700.0' xEnd='500.0' yEnd='600.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall27' wallAtStart='wall30' wallAtEnd='wall28' xStart='800.0' yStart='0.0' xEnd='1000.0' yEnd='0.0' height='250.0' thickness='10.0' arcExtent='1.0471976' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall28' wallAtStart='wall27' wallAtEnd='wall29' xStart='1000.0' yStart='0.0' xEnd='1000.0' yEnd='100.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall29' wallAtStart='wall28' wallAtEnd='wall30' xStart='1000.0' yStart='100.0' xEnd='800.0' yEnd='100.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall30' wallAtStart='wall29' wallAtEnd='wall27' xStart='800.0' yStart='100.0' xEnd='800.0' yEnd='0.0' height='250.0' thickness='10.0' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall31' wallAtEnd='wall32' xStart='800.0' yStart='400.0' xEnd='1000.0' yEnd='200.0' height='250.0' thickness='10.0' arcExtent='1.5707964' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall32' wallAtStart='wall31' wallAtEnd='wall33' xStart='1000.0' yStart='200.0' xEnd='1200.0' yEnd='400.0' height='250.0' thickness='10.0' arcExtent='1.5707964' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall33' wallAtStart='wall32' wallAtEnd='wall34' xStart='1200.0' yStart='400.0' xEnd='1000.0' yEnd='600.0' height='250.0' thickness='10.0' arcExtent='1.5707964' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall34' wallAtStart='wall33' xStart='1000.0' yStart='600.0' xEnd='800.0' yEnd='400.0' height='250.0' thickness='10.0' arcExtent='1.5707964' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall35' wallAtEnd='wall36' xStart='800.0' yStart='800.0' xEnd='900.0' yEnd='900.0' height='250.0' thickness='10.0' arcExtent='-3.1415927' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall36' wallAtStart='wall35' wallAtEnd='wall37' xStart='900.0' yStart='900.0' xEnd='1000.0' yEnd='800.0' height='250.0' thickness='10.0' arcExtent='-3.1415927' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall37' wallAtStart='wall36' wallAtEnd='wall38' xStart='1000.0' yStart='800.0' xEnd='900.0' yEnd='700.0' height='250.0' thickness='10.0' arcExtent='-3.1415927' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
  <wall id='wall38' wallAtStart='wall37' xStart='900.0' yStart='700.0' xEnd='800.0' yEnd='800.0' height='250.0' thickness='10.0' arcExtent='-3.1415927' pattern='hatchUp' topColor='FF0000FF' leftSideColor='FF00FF00' rightSideColor='FFFF0000'/>
</home>
"""

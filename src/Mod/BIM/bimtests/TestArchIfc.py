# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

"""Unit tests for the IFC helpers of the BIM workbench (need ifcopenshell)."""

import os
import tempfile
import unittest

import FreeCAD
from bimtests import TestArchBase

try:
    import ifcopenshell
    import ifcopenshell.api

    _HAS_IFCOPENSHELL = True
except ImportError:
    _HAS_IFCOPENSHELL = False


def _make_wall_file():
    """Returns an in-memory IFC4 file containing one wall with a body representation"""

    run = ifcopenshell.api.run
    model = run("project.create_file", version="IFC4")
    project = run("root.create_entity", model, ifc_class="IfcProject", name="Project")
    run("unit.assign_unit", model)
    ctx = run("context.add_context", model, context_type="Model")
    body = run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=ctx,
    )
    site = run("root.create_entity", model, ifc_class="IfcSite")
    building = run("root.create_entity", model, ifc_class="IfcBuilding")
    storey = run("root.create_entity", model, ifc_class="IfcBuildingStorey")
    run("aggregate.assign_object", model, relating_object=project, products=[site])
    run("aggregate.assign_object", model, relating_object=site, products=[building])
    run("aggregate.assign_object", model, relating_object=building, products=[storey])
    wall = run("root.create_entity", model, ifc_class="IfcWall", name="TestWall")
    rep = run(
        "geometry.add_wall_representation",
        model,
        context=body,
        length=5,
        height=3,
        thickness=0.2,
    )
    run("geometry.assign_representation", model, product=wall, representation=rep)
    run("spatial.assign_container", model, relating_structure=storey, products=[wall])
    return model, wall


def _make_length_attributes_file():
    """Returns the path of an IFC4 file in meters with length attributes:
    an IfcBuilding (ElevationOfRefHeight 2.5 m) and an IfcReinforcingMesh (3 x 2 m)"""

    run = ifcopenshell.api.run
    model = run("project.create_file", version="IFC4")
    project = run("root.create_entity", model, ifc_class="IfcProject", name="Project")
    length_unit = run("unit.add_si_unit", model, unit_type="LENGTHUNIT")
    run("unit.assign_unit", model, units=[length_unit])
    ctx = run("context.add_context", model, context_type="Model")
    body = run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=ctx,
    )
    site = run("root.create_entity", model, ifc_class="IfcSite")
    building = run("root.create_entity", model, ifc_class="IfcBuilding", name="Building")
    building.ElevationOfRefHeight = 2.5
    run("aggregate.assign_object", model, relating_object=project, products=[site])
    run("aggregate.assign_object", model, relating_object=site, products=[building])
    mesh = run("root.create_entity", model, ifc_class="IfcReinforcingMesh", name="Mesh")
    mesh.MeshLength = 3.0
    mesh.MeshWidth = 2.0
    rep = run(
        "geometry.add_wall_representation",
        model,
        context=body,
        length=2,
        height=1,
        thickness=1,
    )
    run("geometry.assign_representation", model, product=mesh, representation=rep)
    run("spatial.assign_container", model, relating_structure=building, products=[mesh])
    path = os.path.join(tempfile.mkdtemp(), "length_attributes.ifc")
    model.write(path)
    return path


@unittest.skipUnless(_HAS_IFCOPENSHELL, "ifcopenshell not available")
class TestArchIfc(TestArchBase.TestArchBase):

    def test_get_psets_enumerated_value(self):
        """IfcPropertyEnumeratedValue has no NominalValue and must not break get_psets.
        https://github.com/FreeCAD/FreeCAD/issues/31872"""
        from nativeifc import ifc_psets

        model, wall = _make_wall_file()
        pset = ifcopenshell.api.run("pset.add_pset", model, product=wall, name="Pset_Custom")
        single = model.createIfcPropertySingleValue("Single", None, model.createIfcLabel("one"))
        empty = model.createIfcPropertySingleValue("Empty", None, None)
        enum1 = model.createIfcPropertyEnumeratedValue(
            "Condition", None, (model.createIfcLabel("btaHeated"),)
        )
        enum2 = model.createIfcPropertyEnumeratedValue(
            "Several", None, (model.createIfcLabel("a"), model.createIfcLabel("b"))
        )
        pset.HasProperties = [single, empty, enum1, enum2]

        psets = ifc_psets.get_psets(wall)
        self.assertEqual(
            psets["Pset_Custom"],
            {
                "Single": "IfcLabel('one')",
                "Condition": "IfcLabel('btaHeated')",
                "Several": "IfcLabel('a::b')",
            },
        )

    def test_remove_property_keeps_valueless_properties(self):
        """Removing a property must not delete the property set while it still holds
        properties that get_psets() leaves out because they have no value."""
        from nativeifc import ifc_psets
        from nativeifc import ifc_tools

        model, wall = _make_wall_file()
        pset = ifcopenshell.api.run("pset.add_pset", model, product=wall, name="Pset_Custom")
        single = model.createIfcPropertySingleValue("Single", None, model.createIfcLabel("one"))
        empty = model.createIfcPropertySingleValue("Empty", None, None)
        pset.HasProperties = [single, empty]
        path = os.path.join(tempfile.mkdtemp(), "remove_property.ifc")
        model.write(path)

        ifc_tools.create_document(self.document, path, shapemode=1, strategy=2, silent=True)
        self.document.recompute()
        obj = [o for o in self.document.Objects if getattr(o, "IfcClass", "") == "IfcWall"][0]
        ifcfile = ifc_tools.get_ifcfile(obj)

        # what ifc_observer does when the user deletes the dynamic property
        ifc_psets.remove_property(obj, "Single")
        psets = [p for p in ifcfile.by_type("IfcPropertySet") if p.Name == "Pset_Custom"]
        self.assertEqual(len(psets), 1, "the property set was deleted with its valueless property")
        self.assertEqual([p.Name for p in psets[0].HasProperties], ["Empty"])

        # removing the last property still removes the property set
        ifcopenshell.api.run("pset.edit_pset", ifcfile, pset=psets[0], properties={"Empty": "x"})
        ifc_psets.remove_property(obj, "Empty")
        psets = [p for p in ifcfile.by_type("IfcPropertySet") if p.Name == "Pset_Custom"]
        self.assertEqual(psets, [])

    def test_show_psets_length_in_file_units(self):
        """A length property of an IFC file in meters is shown in mm, and showing it does
        not change the file; it used to be read as mm and written back divided by 1000."""
        from nativeifc import ifc_psets
        from nativeifc import ifc_tools

        run = ifcopenshell.api.run
        model = run("project.create_file", version="IFC4")
        project = run("root.create_entity", model, ifc_class="IfcProject", name="Project")
        length_unit = run("unit.add_si_unit", model, unit_type="LENGTHUNIT")
        run("unit.assign_unit", model, units=[length_unit])
        site = run("root.create_entity", model, ifc_class="IfcSite")
        run("aggregate.assign_object", model, relating_object=project, products=[site])
        wall = run("root.create_entity", model, ifc_class="IfcWall", name="TestWall")
        run("spatial.assign_container", model, relating_structure=site, products=[wall])
        pset = ifcopenshell.api.run("pset.add_pset", model, product=wall, name="Pset_Custom")
        pset.HasProperties = [
            model.createIfcPropertySingleValue("Thick", None, model.createIfcLengthMeasure(0.2))
        ]
        path = os.path.join(tempfile.mkdtemp(), "length_property.ifc")
        model.write(path)

        ifc_tools.create_document(self.document, path, shapemode=1, strategy=2, silent=True)
        self.document.recompute()
        obj = [o for o in self.document.Objects if getattr(o, "IfcClass", "") == "IfcWall"][0]
        element = ifc_tools.get_ifc_element(obj)
        self.assertAlmostEqual(ifc_tools.get_scale(ifc_tools.get_ifcfile(obj)), 0.001)

        ifc_psets.show_psets(obj)
        self.assertAlmostEqual(obj.Thick.Value, 200, places=6)
        value = ifc_psets.get_pset("Pset_Custom", element).HasProperties[0].NominalValue
        self.assertAlmostEqual(value.wrappedValue, 0.2, places=9)

        # editing the property writes it back in file units
        obj.Thick = 250
        value = ifc_psets.get_pset("Pset_Custom", element).HasProperties[0].NominalValue
        self.assertAlmostEqual(value.wrappedValue, 0.25, places=9)

    def test_show_psets_length_does_not_rewrite_file(self):
        """Showing a length property of an IFC file in meters must leave the file as it is,
        even when the value does not survive a mm round trip exactly (0.009 m shown as 9 mm
        was written back as 0.009000000000000001 m and flagged the file as modified)."""
        from nativeifc import ifc_psets
        from nativeifc import ifc_tools

        run = ifcopenshell.api.run
        model = run("project.create_file", version="IFC4")
        project = run("root.create_entity", model, ifc_class="IfcProject", name="Project")
        length_unit = run("unit.add_si_unit", model, unit_type="LENGTHUNIT")
        run("unit.assign_unit", model, units=[length_unit])
        site = run("root.create_entity", model, ifc_class="IfcSite")
        run("aggregate.assign_object", model, relating_object=project, products=[site])
        wall = run("root.create_entity", model, ifc_class="IfcWall", name="TestWall")
        run("spatial.assign_container", model, relating_structure=site, products=[wall])
        pset = ifcopenshell.api.run("pset.add_pset", model, product=wall, name="Pset_Custom")
        pset.HasProperties = [
            model.createIfcPropertySingleValue("Thick", None, model.createIfcLengthMeasure(0.009))
        ]
        path = os.path.join(tempfile.mkdtemp(), "length_property_roundtrip.ifc")
        model.write(path)

        ifc_tools.create_document(self.document, path, shapemode=1, strategy=2, silent=True)
        self.document.recompute()
        obj = [o for o in self.document.Objects if getattr(o, "IfcClass", "") == "IfcWall"][0]
        projects = [o for o in self.document.Objects if hasattr(o, "IfcFilePath")]
        element = ifc_tools.get_ifc_element(obj)
        for project_obj in projects:
            project_obj.Modified = False

        ifc_psets.show_psets(obj)
        self.assertAlmostEqual(obj.Thick.Value, 9, places=6)
        value = ifc_psets.get_pset("Pset_Custom", element).HasProperties[0].NominalValue
        self.assertEqual(value.wrappedValue, 0.009)
        self.assertEqual([p.Modified for p in projects], [False] * len(projects))

        # a real edit is still written, in file units
        obj.Thick = 12
        value = ifc_psets.get_pset("Pset_Custom", element).HasProperties[0].NominalValue
        self.assertAlmostEqual(value.wrappedValue, 0.012, places=12)
        self.assertEqual([p.Modified for p in projects], [True] * len(projects))

    def test_show_psets_enumerated_value_does_not_rewrite_file(self):
        """Showing an enumerated property with several selected values (a string list)
        must leave the file as it is; the list used to be compared with the joined
        "a::b" file value and written back, flagging the file as modified."""
        from nativeifc import ifc_psets
        from nativeifc import ifc_tools

        model, wall = _make_wall_file()
        pset = ifcopenshell.api.run("pset.add_pset", model, product=wall, name="Pset_Custom")
        pset.HasProperties = [
            model.createIfcPropertyEnumeratedValue(
                "Several", None, (model.createIfcLabel("a"), model.createIfcLabel("b"))
            )
        ]
        path = os.path.join(tempfile.mkdtemp(), "enumerated_property.ifc")
        model.write(path)

        ifc_tools.create_document(self.document, path, shapemode=1, strategy=2, silent=True)
        self.document.recompute()
        obj = [o for o in self.document.Objects if getattr(o, "IfcClass", "") == "IfcWall"][0]
        projects = [o for o in self.document.Objects if hasattr(o, "IfcFilePath")]
        element = ifc_tools.get_ifc_element(obj)
        for project_obj in projects:
            project_obj.Modified = False

        ifc_psets.show_psets(obj)
        self.assertEqual(obj.Several, ["a", "b"])
        self.assertFalse(ifc_psets.edit_pset(obj, "Several"))
        self.assertEqual([p.Modified for p in projects], [False] * len(projects))

        # a real edit is still written
        obj.Several = ["a", "c"]
        prop = ifc_psets.get_pset("Pset_Custom", element).HasProperties[0]
        self.assertEqual([v.wrappedValue for v in prop.EnumerationValues], ["a", "c"])
        self.assertEqual([p.Modified for p in projects], [True] * len(projects))

    def test_export_app_part_skips_base_objects(self):
        """The base objects of BIM objects inside an App::Part must not be exported.
        https://github.com/FreeCAD/FreeCAD/issues/28368"""
        import Arch
        import Draft
        from importers import exportIFC

        rect = Draft.makeRectangle(1000, 500)
        ext = self.document.addObject("Part::Extrusion", "Extrusion")
        ext.Base = rect
        ext.DirMode = "Custom"
        ext.Dir = FreeCAD.Vector(0, 0, 1)
        ext.LengthFwd = 50
        ext.Solid = True
        equipment = Arch.makeEquipment(ext)
        part = self.document.addObject("App::Part", "Part")
        part.addObject(equipment)
        level = Arch.makeFloor([part])
        building = Arch.makeBuilding([level])
        site = Arch.makeSite([building])
        self.document.recompute()
        # the App::Part also holds the base objects of the equipment
        self.assertIn(ext, part.Group)
        self.assertEqual(Arch.pruneIncluded(part.Group, strict=True, silent=True), [equipment])

        path = os.path.join(tempfile.mkdtemp(), "app_part.ifc")
        exportIFC.export([site], path)
        ifcfile = ifcopenshell.open(path)
        # every element apart from the assembly itself
        elements = [
            e
            for e in ifcfile.by_type("IfcElement")
            if not e.is_a("IfcElementAssembly") and not e.is_a("IfcOpeningElement")
        ]
        names = sorted(e.Name for e in elements)
        self.assertEqual(names, [equipment.Label])

    def _export_extrusion(self, name, as_space=False, **props):
        """Exports a Part::Extrusion of a 1000 x 500 rectangle along Dir (0, 0, 3000), alone
        or as the base of a space. Returns the IfcExtrudedAreaSolid items of the file."""
        import Arch
        import Draft
        from importers import exportIFC

        rect = Draft.make_rectangle(1000, 500)
        ext = self.document.addObject("Part::Extrusion", name)
        ext.Base = rect
        ext.DirMode = "Custom"
        ext.Dir = FreeCAD.Vector(0, 0, 3000)
        ext.Solid = True
        for prop, value in props.items():
            setattr(ext, prop, value)
        obj = Arch.makeSpace(ext) if as_space else ext
        self.document.recompute()
        path = os.path.join(tempfile.mkdtemp(), name + ".ifc")
        exportIFC.export([obj], path)
        return ifcopenshell.open(path).by_type("IfcExtrudedAreaSolid")

    def test_export_extrusion_length_from_dir(self):
        """A Part::Extrusion with a zero LengthFwd (Draft.extrude, BIM_ExtrudeFace) extrudes
        by its Dir vector, also when it is the base of a BIM object.
        https://github.com/FreeCAD/FreeCAD/issues/33414"""
        for as_space in (False, True):
            with self.subTest(as_space=as_space):
                name = "Space" if as_space else "Extrusion"
                solids = self._export_extrusion(name, as_space)
                self.assertEqual(len(solids), 1)
                self.assertAlmostEqual(solids[0].Depth, 3.0, places=6)

                solids = self._export_extrusion(name + "Reversed", as_space, Reversed=True)
                self.assertEqual(len(solids), 1)
                self.assertAlmostEqual(solids[0].Depth, 3.0, places=6)
                # the direction is local to the profile placement, not rotated for an XY profile
                axis = solids[0].Position.Axis
                if axis is not None:
                    self.assertAlmostEqual(axis.DirectionRatios[2], 1.0, places=6)
                self.assertLess(solids[0].ExtrudedDirection.DirectionRatios[2], 0)

                # extruded to both sides: the profile starts half the length below the base
                solids = self._export_extrusion(name + "Symmetric", as_space, Symmetric=True)
                self.assertEqual(len(solids), 1)
                self.assertAlmostEqual(solids[0].Depth, 3.0, places=6)
                self.assertAlmostEqual(solids[0].Position.Location.Coordinates[2], -1.5, places=6)
                self.assertGreater(solids[0].ExtrudedDirection.DirectionRatios[2], 0)

    def _export_hidden_objects_model(self, exclude_hidden):
        """Exports a site with visible and hidden boxes, directly in a level and in an App::Part.
        Returns the sorted names of the exported elements."""
        import Arch
        from importers import exportIFC

        def box(name, x, visible):
            obj = self.document.addObject("Part::Box", name)
            obj.Placement.Base = FreeCAD.Vector(x, 0, 0)
            obj.Visibility = visible
            return obj

        part = self.document.addObject("App::Part", "Part")
        part.addObject(box("PartVisible", 0, True))
        part.addObject(box("PartHidden", 100, False))
        level = Arch.makeFloor(
            [part, box("LevelVisible", 200, True), box("LevelHidden", 300, False)]
        )
        site = Arch.makeSite([Arch.makeBuilding([level])])
        self.document.recompute()

        preferences = exportIFC.getPreferences()
        preferences["EXCLUDE_HIDDEN"] = exclude_hidden
        path = os.path.join(tempfile.mkdtemp(), "hidden_objects.ifc")
        exportIFC.export([site], path, preferences=preferences)
        ifcfile = ifcopenshell.open(path)
        return sorted(e.Name for e in ifcfile.by_type("IfcElement"))

    def test_export_hidden_objects_by_default(self):
        """Hidden objects are exported unless the option asks otherwise.
        https://github.com/FreeCAD/FreeCAD/issues/16293"""
        self.assertEqual(
            self._export_hidden_objects_model(False),
            ["LevelHidden", "LevelVisible", "Part", "PartHidden", "PartVisible"],
        )

    def test_export_exclude_hidden_objects(self):
        """With the "Exclude hidden objects" option, hidden objects are not exported.
        https://github.com/FreeCAD/FreeCAD/issues/16293"""
        self.assertEqual(
            self._export_hidden_objects_model(True),
            ["LevelVisible", "Part", "PartVisible"],
        )

    def test_remove_hidden_objects_keeps_containers_and_selection(self):
        """Hidden containers and explicitly exported hidden objects are kept.
        https://github.com/FreeCAD/FreeCAD/issues/16293"""
        from importers import exportIFC

        group = self.document.addObject("App::DocumentObjectGroup", "EmptyGroup")
        group.Visibility = False
        hidden = self.document.addObject("Part::Box", "Hidden")
        hidden.Visibility = False
        selected = self.document.addObject("Part::Box", "Selected")
        selected.Visibility = False
        visible = self.document.addObject("Part::Box", "Visible")
        objects = [group, hidden, selected, visible]
        self.assertEqual(
            exportIFC._remove_hidden_objects(objects, [selected]), [group, selected, visible]
        )
        self.assertEqual(
            exportIFC._remove_hidden_objects(objects, selected), [group, selected, visible]
        )

    def test_export_exclude_hidden_preference(self):
        """The EXCLUDE_HIDDEN export preference follows Mod/Arch/IfcExportExcludeHidden,
        which is off by default. https://github.com/FreeCAD/FreeCAD/issues/16293"""
        from importers import exportIFC

        group = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Arch")
        stored = group.GetBools()
        old = group.GetBool("IfcExportExcludeHidden", False)
        try:
            if "IfcExportExcludeHidden" in stored:
                group.RemBool("IfcExportExcludeHidden")
            self.assertFalse(exportIFC.getPreferences()["EXCLUDE_HIDDEN"])
            group.SetBool("IfcExportExcludeHidden", True)
            self.assertTrue(exportIFC.getPreferences()["EXCLUDE_HIDDEN"])
        finally:
            if "IfcExportExcludeHidden" in stored:
                group.SetBool("IfcExportExcludeHidden", old)
            else:
                group.RemBool("IfcExportExcludeHidden")

    def _export_storeys(self, name, objects):
        """Exports the objects. Returns { storey name: names of the buildings it is part of }"""
        from importers import exportIFC

        self.document.recompute()
        path = os.path.join(tempfile.mkdtemp(), name + ".ifc")
        exportIFC.export(objects, path)
        return {
            storey.Name: [rel.RelatingObject.Name for rel in storey.Decomposes]
            for storey in ifcopenshell.open(path).by_type("IfcBuildingStorey")
        }

    def test_export_storeys_in_their_own_building(self):
        """With several buildings, each storey is part of the building it is in.
        https://github.com/FreeCAD/FreeCAD/issues/21399"""
        import Arch

        buildings = []
        for i in range(2):
            wall = Arch.makeWall(None, 1000, 200, 3000)
            levels = [Arch.makeFloor([wall], name="Level%d0" % i)]
            levels.append(Arch.makeFloor(name="Level%d1" % i))
            buildings.append(Arch.makeBuilding(levels, name="Building%d" % i))
        loose = Arch.makeFloor(name="Loose")
        site = Arch.makeSite(buildings)
        self.assertEqual(
            self._export_storeys("buildings", [site]),
            {
                "Level00": ["Building0"],
                "Level01": ["Building0"],
                "Level10": ["Building1"],
                "Level11": ["Building1"],
            },
        )
        # A storey outside of the buildings goes to the first one of the file
        storeys = self._export_storeys("loose", [buildings[0], loose])
        self.assertEqual(
            storeys, {"Level00": ["Building0"], "Level01": ["Building0"], "Loose": ["Building0"]}
        )

    def _check_imported_wall(self):
        walls = [o for o in self.document.Objects if o.Label == "TestWall"]
        self.assertEqual(len(walls), 1, "the IFC wall was not imported")
        self.assertFalse(walls[0].Shape.isNull())
        self.assertAlmostEqual(walls[0].Shape.Volume, 5000 * 3000 * 200, delta=1)

    def test_export_wall_on_single_edge_base(self):
        """A wall whose base shape is a single edge (e.g. a Draft arc) must export its
        axis; scaling the read-only base shape used to raise ReferenceError."""
        import Arch
        import Draft
        from importers import exportIFC

        arc = Draft.make_circle(2000, startangle=0, endangle=90)
        wall = Arch.makeWall(arc, width=200, height=3000)
        site = Arch.makeSite([Arch.makeBuilding([Arch.makeFloor([wall])])])
        self.document.recompute()
        self.assertEqual(arc.Shape.ShapeType, "Edge")

        path = os.path.join(tempfile.mkdtemp(), "arc_wall.ifc")
        exportIFC.export([site], path)
        ifcfile = ifcopenshell.open(path)
        walls = ifcfile.by_type("IfcWall")
        self.assertEqual(len(walls), 1)
        reps = walls[0].Representation.Representations
        axes = [r for r in reps if r.RepresentationIdentifier == "Axis"]
        self.assertEqual(len(axes), 1)
        curve = axes[0].Items[0]
        self.assertTrue(curve.is_a("IfcCompositeCurve"))
        circle = curve.Segments[0].ParentCurve.BasisCurve
        self.assertTrue(circle.is_a("IfcCircle"))
        # the axis is scaled to meters, the base arc itself is untouched
        self.assertAlmostEqual(circle.Radius, 2.0, places=6)
        self.assertAlmostEqual(arc.Shape.Curve.Radius, 2000, places=6)

    def test_export_wall_cut_by_roof_and_draft_clone(self):
        """Roofs and Draft clones of windows also give the volume they cut out of a wall."""
        import Arch
        import Draft
        import Part
        from importers import exportIFC

        line = Draft.make_line(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(6000, 0, 0))
        wall = Arch.makeWall(line, width=200, height=3000)
        box = self.document.addObject("Part::Box", "RoofBase")
        box.Length, box.Width, box.Height = 7000, 2000, 100
        box.Placement.Base = FreeCAD.Vector(-500, -1000, 2500)
        roof = Arch.makeRoof(box)
        points = [(0, 0, 0), (500, 0, 0), (500, 0, 400), (0, 0, 400)]
        base = self.document.addObject("Part::Feature", "HoleBase")
        base.Shape = Part.makePolygon([FreeCAD.Vector(p) for p in points], True)
        window = Arch.makeWindow(base)
        self.document.recompute()
        clone = Draft.make_clone(window, forcedraft=True)
        clone.Placement.Base = FreeCAD.Vector(1000, 0, 500)
        wall.Subtractions = [roof, clone]
        self.document.recompute()

        path = os.path.join(tempfile.mkdtemp(), "wall_cut.ifc")
        exportIFC.export([wall], path)
        voids = ifcopenshell.open(path).by_type("IfcRelVoidsElement")
        openings = {rel.RelatedOpeningElement.Name: rel for rel in voids}
        self.assertEqual(set(openings), {roof.Label, clone.Label})
        for rel in voids:
            self.assertEqual(rel.RelatingBuildingElement.Name, wall.Label)
            self.assertIsNotNone(rel.RelatedOpeningElement.Representation)

    def test_export_closed_wire_curve_is_closed(self):
        """The polyline curve of a closed wire ends at its first point, otherwise
        the closing segment is lost (e.g. in 2D annotations and closed profiles)."""
        import Arch
        import Draft
        from importers import exportIFC

        rect = Draft.make_rectangle(1000, 500)
        site = Arch.makeSite([Arch.makeBuilding([Arch.makeFloor([rect])])])
        self.document.recompute()

        preferences = exportIFC.getPreferences()
        preferences["EXPORT_2D"] = True
        path = os.path.join(tempfile.mkdtemp(), "closed_wire.ifc")
        exportIFC.export([site], path, preferences=preferences)
        ifcfile = ifcopenshell.open(path)
        curves = ifcfile.by_type("IfcIndexedPolyCurve")
        self.assertEqual(len(curves), 1)
        coords = curves[0].Points.CoordList
        self.assertEqual(len(coords), 5)
        self.assertEqual(coords[0], coords[-1])
        corners = sorted(set((round(c[0], 6), round(c[1], 6)) for c in coords))
        self.assertEqual(corners, [(0.0, 0.0), (0.0, 0.5), (1.0, 0.0), (1.0, 0.5)])

    def test_export_2d_linework_edges_once(self):
        """The edges of a 2D object are exported once, in the curve set of its wires,
        and only edges outside any wire are added as separate curves."""
        import Arch
        import Draft
        import Part
        from importers import exportIFC

        wire = Draft.make_wire(
            [FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1000, 0, 0), FreeCAD.Vector(1000, 500, 0)]
        )
        loose = self.document.addObject("Part::Feature", "Loose")
        loose.Shape = Part.makeCompound(
            [
                Part.makePolygon([FreeCAD.Vector(0, 1000, 0), FreeCAD.Vector(500, 1000, 0)]),
                Part.makeLine(FreeCAD.Vector(0, 2000, 0), FreeCAD.Vector(500, 2000, 0)),
            ]
        )
        site = Arch.makeSite([Arch.makeBuilding([Arch.makeFloor([wire, loose])])])
        self.document.recompute()

        preferences = exportIFC.getPreferences()
        preferences["EXPORT_2D"] = True
        path = os.path.join(tempfile.mkdtemp(), "linework.ifc")
        exportIFC.export([site], path, preferences=preferences)
        ifcfile = ifcopenshell.open(path)
        curve_counts = {}
        for anno in ifcfile.by_type("IfcAnnotation"):
            sets = [
                item
                for rep in anno.Representation.Representations
                for item in rep.Items
                if item.is_a("IfcGeometricCurveSet")
            ]
            curve_counts[anno.Name] = [len(s.Elements) for s in sets]
        # the wire: one curve set with one curve; the compound: its wire, then its loose edge
        self.assertEqual(curve_counts, {wire.Label: [1], loose.Label: [1, 1]})

    def test_export_skips_malformed_ifc_property(self):
        """An IfcProperties value that is not "type;;value" or "pset;;type;;value" is
        skipped; it used to raise UnboundLocalError and abort the whole export."""
        import Arch
        import Draft
        from importers import exportIFC

        wall = Arch.makeWall(Draft.make_line(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1000, 0, 0)))
        wall.IfcProperties = {
            "Good;;Pset_Custom": "IfcLabel;;ok",
            "Untyped;;Pset_Custom": "no type",
        }
        site = Arch.makeSite([Arch.makeBuilding([Arch.makeFloor([wall])])])
        self.document.recompute()

        path = os.path.join(tempfile.mkdtemp(), "malformed_property.ifc")
        exportIFC.export([site], path)
        ifcfile = ifcopenshell.open(path)
        psets = {
            p.Name: sorted(prop.Name for prop in p.HasProperties)
            for p in ifcfile.by_type("IfcPropertySet")
        }
        self.assertEqual(psets.get("Pset_Custom"), ["Good"])

    def test_export_length_attributes_in_file_units(self):
        """Length IFC attributes (OverallHeight, OverallWidth...) are written in the file's
        length unit like the geometry, not in millimeters."""
        import Arch
        import Draft
        from importers import exportIFC

        wall = Arch.makeWall(Draft.make_line(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(4000, 0, 0)))
        placement = FreeCAD.Placement(
            FreeCAD.Vector(1000, 0, 800), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90)
        )
        window = Arch.makeWindowPreset(
            "Fixed", 1000, 1200, 50, 50, 50, 100, 50, 0, 50, placement=placement
        )
        window.Hosts = [wall]
        level = Arch.makeFloor([wall, window])
        level.Placement.Base.z = 3000
        site = Arch.makeSite([Arch.makeBuilding([level])])
        self.document.recompute()

        for unit, scale in (("metre", 0.001), ("foot", 0.00328084)):
            with self.subTest(unit=unit):
                preferences = exportIFC.getPreferences()
                preferences["IFC_UNIT"] = unit
                preferences["SCALE_FACTOR"] = scale
                path = os.path.join(tempfile.mkdtemp(), "attributes_%s.ifc" % unit)
                exportIFC.export([site], path, preferences=preferences)
                ifcfile = ifcopenshell.open(path)
                ifcwindow = ifcfile.by_type("IfcWindow")[0]
                self.assertAlmostEqual(ifcwindow.OverallHeight, 1200 * scale, places=6)
                self.assertAlmostEqual(ifcwindow.OverallWidth, 1000 * scale, places=6)
                storey = ifcfile.by_type("IfcBuildingStorey")[0]
                self.assertAlmostEqual(storey.Elevation, 3000 * scale, places=6)

        import Part

        sketch = self.document.addObject("Sketcher::SketchObject", "RebarSketch")
        sketch.addGeometry(
            Part.LineSegment(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(500, 0, 0)), False
        )
        self.document.recompute()
        rebar = Arch.makeRebar(sketch=sketch, diameter=6)
        self.document.recompute()
        for writer in (exportIFC.exportIfcAttributes, exportIFC.exportIFC2X3Attributes):
            with self.subTest(writer=writer.__name__):
                attributes = writer(rebar, {}, 0.001)
                self.assertAlmostEqual(attributes["NominalDiameter"], 0.006, places=9)
                self.assertAlmostEqual(
                    attributes["BarLength"], rebar.Length.Value * 0.001, places=9
                )

    def test_legacy_import_length_attributes_in_mm(self):
        """Length IFC attributes read by the legacy importer from a file in meters are
        converted to mm, so that exporting them again gives the original values (3 m was
        read as 3 mm and written back as 0.003 m)."""
        from importers import importIFC, importIFCHelper

        path = _make_length_attributes_file()
        prefs = importIFCHelper.getPreferences()
        prefs["MULTICORE"] = 0
        importIFC.insert(path, self.document.Name, preferences=prefs)
        self.document.recompute()
        self._check_length_attributes()

    def test_legacy_import_multicore_length_attributes_in_mm(self):
        """Same as test_legacy_import_length_attributes_in_mm with the multicore importer."""
        from importers import importIFCmulticore, importIFCHelper

        path = _make_length_attributes_file()
        prefs = importIFCHelper.getPreferences()
        prefs["MULTICORE"] = 1
        importIFCmulticore.insert(path, self.document.Name, preferences=prefs)
        self.document.recompute()
        self._check_length_attributes()

    def _check_length_attributes(self):
        from importers import exportIFC

        meshes = [o for o in self.document.Objects if hasattr(o, "MeshLength")]
        buildings = [o for o in self.document.Objects if hasattr(o, "ElevationOfRefHeight")]
        self.assertEqual((len(meshes), len(buildings)), (1, 1))
        self.assertAlmostEqual(meshes[0].MeshLength.Value, 3000, places=6)
        self.assertAlmostEqual(meshes[0].MeshWidth.Value, 2000, places=6)
        self.assertAlmostEqual(buildings[0].ElevationOfRefHeight.Value, 2500, places=6)

        attributes = exportIFC.exportIfcAttributes(meshes[0], {}, 0.001)
        self.assertAlmostEqual(attributes["MeshLength"], 3, places=9)
        self.assertAlmostEqual(attributes["MeshWidth"], 2, places=9)
        attributes = exportIFC.exportIfcAttributes(buildings[0], {}, 0.001)
        self.assertAlmostEqual(attributes["ElevationOfRefHeight"], 2.5, places=9)

    def test_export_classification_codes(self):
        """Objects with the same classification code share one reference, and a code
        without its system in front of it is exported too. Both aborted the export."""
        import Arch
        from importers import exportIFC

        codes = ["Uniclass Ss_20_05", "Uniclass Ss_20_05", "Uniclass Ss_20_10", "Ss_30"]
        walls = []
        for i, code in enumerate(codes):
            wall = Arch.makeWall(None, 1000, 200, 3000)
            wall.Label = "Wall%d" % i
            wall.Placement.Base.x = i * 2000
            wall.StandardCode = code
            walls.append(wall)
        site = Arch.makeSite([Arch.makeBuilding([Arch.makeFloor(walls)])])
        self.document.recompute()

        path = os.path.join(tempfile.mkdtemp(), "classification.ifc")
        exportIFC.export([site], path)
        ifcfile = ifcopenshell.open(path)

        self.assertEqual([c.Name for c in ifcfile.by_type("IfcClassification")], ["Uniclass"])
        classified = {}
        for rel in ifcfile.by_type("IfcRelAssociatesClassification"):
            ref = rel.RelatingClassification
            system = ref.ReferencedSource.Name if ref.ReferencedSource else None
            key = (system, ref.Identification)
            self.assertNotIn(key, classified)
            classified[key] = sorted(o.Name for o in rel.RelatedObjects)
        self.assertEqual(
            classified,
            {
                ("Uniclass", "Ss_20_05"): ["Wall0", "Wall1"],
                ("Uniclass", "Ss_20_10"): ["Wall2"],
                (None, "Ss_30"): ["Wall3"],
            },
        )

    def test_export_classification_ifc2x3(self):
        """A classified object does not abort an IFC2X3 export."""
        import Arch
        from importers import exportIFC

        wall = Arch.makeWall(None, 1000, 200, 3000)
        wall.StandardCode = "Uniclass Ss_20_05"
        site = Arch.makeSite([Arch.makeBuilding([Arch.makeFloor([wall])])])
        self.document.recompute()

        preferences = exportIFC.getPreferences()
        preferences["SCHEMA"] = "IFC2X3"
        path = os.path.join(tempfile.mkdtemp(), "classification_ifc2x3.ifc")
        exportIFC.export([site], path, preferences=preferences)
        ifcfile = ifcopenshell.open(path)
        self.assertEqual(ifcfile.schema, "IFC2X3")
        refs = ifcfile.by_type("IfcClassificationReference")
        self.assertEqual(
            [(r.ItemReference, r.ReferencedSource.Name) for r in refs], [("Ss_20_05", "Uniclass")]
        )
        self.assertEqual(len(ifcfile.by_type("IfcRelAssociatesClassification")), 1)

    def test_export_polylines_ifc2x3(self):
        """Profiles and lines are written as polylines in IFC2X3, it has no indexed curves."""
        import Arch
        import Draft
        from importers import exportIFC

        points = [FreeCAD.Vector(p) for p in ((0, 0, 0), (3000, 0, 0), (3000, 2000, 0))]
        wire = Draft.make_wire(points, closed=True, face=True)
        self.document.recompute()
        slab = Arch.makeStructure(wire, height=200)
        line = Draft.make_line(FreeCAD.Vector(0, 5000, 0), FreeCAD.Vector(3000, 5000, 0))
        self.document.recompute()

        preferences = exportIFC.getPreferences()
        preferences["SCHEMA"] = "IFC2X3"
        path = os.path.join(tempfile.mkdtemp(), "polylines_ifc2x3.ifc")
        exportIFC.export([slab, line], path, preferences=preferences)
        ifcfile = ifcopenshell.open(path)
        self.assertEqual(ifcfile.schema, "IFC2X3")
        profiles = ifcfile.by_type("IfcArbitraryClosedProfileDef")
        self.assertEqual(len(profiles), 1)
        outline = [p.Coordinates for p in profiles[0].OuterCurve.Points]
        self.assertEqual(len(outline), 4)
        self.assertEqual(outline[0], outline[-1])
        self.assertEqual(len(ifcfile.by_type("IfcAnnotation")), 1)

    def test_export_profiles_with_curves(self):
        """Extrusions keep the form of ellipses and splines in their profile, and the points of
        a profile are 2D."""
        import math

        import Arch
        import Part
        from importers import exportIFC, importIFC, importIFCHelper

        vector = FreeCAD.Vector
        ellipse = Part.Ellipse(vector(0, 0, 0), 900, 400)
        spline = Part.BSplineCurve()
        spline.interpolate([vector(0, 0, 0), vector(900, 0, 0), vector(700, 800, 0)], True)
        base_line = Part.makeLine(vector(-900, 0, 0), vector(900, 0, 0))
        outlines = {
            "HalfEllipse": [ellipse.toShape(0, math.pi), base_line],
            "HalfCircle": [Part.makeCircle(900, vector(), vector(0, 0, 1), 0, 180), base_line],
            "Arc": [Part.Arc(vector(900, 0, 0), vector(0, 300, 0), vector(-900, 0, 0)), base_line],
            "Below": [
                Part.Arc(vector(900, 0, 0), vector(0, -300, 0), vector(-900, 0, 0)),
                base_line,
            ],
            # no rectangle
            "Slot": [
                Part.makeLine(vector(-600, -200, 0), vector(600, -200, 0)),
                Part.makeCircle(200, vector(600, 0, 0), vector(0, 0, 1), -90, 90),
                Part.makeLine(vector(600, 200, 0), vector(-600, 200, 0)),
                Part.makeCircle(200, vector(-600, 0, 0), vector(0, 0, 1), 90, 270),
            ],
            "Spline": [spline.toShape()],
            # an IfcEllipseProfileDef
            "TurnedEllipse": [ellipse.toShape()],
        }
        outlines["TurnedEllipse"][0].rotate(vector(), vector(0, 0, 1), 30)
        # two profiles with the same vertices and the same center
        for name, height in (("Flat", 400), ("High", 900)):
            sides = [Part.BSplineCurve(), Part.BSplineCurve()]
            for side, sign in zip(sides, (1, -1)):
                side.buildFromPoles(
                    [
                        vector(900 * sign, 300 * sign, 0),
                        vector(0, height * sign, 0),
                        vector(-900 * sign, 300 * sign, 0),
                    ]
                )
            ends = [
                Part.makeLine(vector(-900, 300, 0), vector(-900, -300, 0)),
                Part.makeLine(vector(900, -300, 0), vector(900, 300, 0)),
            ]
            outlines[name] = [sides[0].toShape(), ends[0], sides[1].toShape(), ends[1]]
        # a rectangle after a scaling: its lines are splines
        points = [vector(p) for p in ((0, 0, 0), (800, 0, 0), (800, 300, 0), (0, 300, 0))]
        matrix = FreeCAD.Matrix()
        matrix.scale(1, 2, 1)
        rectangle = Part.makePolygon([*points, points[0]]).transformGeometry(matrix)
        self.assertIsInstance(rectangle.Edges[0].Curve, Part.BSplineCurve)
        outlines["Rectangle"] = rectangle.Edges
        solids = []
        for name, edges in outlines.items():
            edges = [edge if hasattr(edge, "Vertexes") else edge.toShape() for edge in edges]
            base = self.document.addObject("Part::Feature", name + "Base")
            base.Shape = Part.Face(Part.Wire(edges))
            solids.append(Arch.makeStructure(base, height=200, name=name))
        # the outline and the hole
        base = self.document.addObject("Part::Feature", "HoleBase")
        hole = Part.Wire([Part.Ellipse(vector(0, 0, 0), 300, 100).toShape()])
        base.Shape = Part.Face(Part.Wire([ellipse.toShape()])).cut(Part.Face(hole)).Faces[0]
        solids.append(Arch.makeStructure(base, height=200, name="Hole"))
        self.document.recompute()

        import_preferences = importIFCHelper.getPreferences()
        import_preferences["MULTICORE"] = 0
        for schema in ("IFC4", "IFC2X3"):
            preferences = exportIFC.getPreferences()
            preferences["SCHEMA"] = schema
            path = os.path.join(tempfile.mkdtemp(), "curves_%s.ifc" % schema)
            exportIFC.export(solids, path, preferences=preferences)
            ifcfile = ifcopenshell.open(path)
            self.assertEqual(len(ifcfile.by_type("IfcArbitraryClosedProfileDef")), 9)
            self.assertEqual(len(ifcfile.by_type("IfcEllipseProfileDef")), 1)
            self.assertEqual(len(ifcfile.by_type("IfcRectangleProfileDef")), 1)
            for profile in ifcfile.by_type("IfcArbitraryClosedProfileDef"):
                for entity in ifcfile.traverse(profile):
                    self.assertFalse(entity.is_a("IfcCartesianPointList3D"))
                    if entity.is_a("IfcCartesianPoint"):
                        self.assertEqual(len(entity.Coordinates), 2)
            target = FreeCAD.newDocument("IfcCurves")
            try:
                importIFC.insert(path, target.Name, preferences=import_preferences)
                for solid in solids:
                    with self.subTest(schema=schema, solid=solid.Label):
                        obj = target.getObjectsByLabel(solid.Label)[0]
                        self.assertAlmostEqual(
                            obj.Shape.Volume / solid.Shape.Volume, 1.0, delta=0.002
                        )
                        box = obj.Shape.optimalBoundingBox()
                        expected = solid.Shape.optimalBoundingBox()
                        self.assertLess(box.Center.distanceToPoint(expected.Center), 2)
                        self.assertAlmostEqual(box.XLength / expected.XLength, 1, delta=0.01)
                        self.assertAlmostEqual(box.YLength / expected.YLength, 1, delta=0.01)
            finally:
                FreeCAD.closeDocument(target.Name)
                FreeCAD.setActiveDocument(self.document.Name)

    def test_export_several_outlines(self):
        """Walls and structures on a base with several faces keep all their solids in place."""
        import Arch
        import Part
        from importers import exportIFC, importIFC, importIFCHelper

        vector = FreeCAD.Vector
        faces = [
            Part.makePlane(800, 300, vector(0, 0, 0)),
            Part.Face(Part.Wire([Part.makeCircle(200, vector(2000, 0, 0))])),
            Part.Face(Part.Wire([Part.makeCircle(100, vector(3000, 0, 0))])),
        ]
        base = self.document.addObject("Part::Feature", "Outlines")
        base.Shape = Part.makeCompound(faces)
        sources = [
            Arch.makeWall(base, height=200, name="LowWall"),
            Arch.makeWall(base, height=500, name="HighWall"),
            Arch.makeStructure(base, height=200, name="LowStructure"),
            Arch.makeStructure(base, height=500, name="HighStructure"),
        ]
        for index, source in enumerate(sources):
            source.Placement.Base = vector(100 * index, 5000 * index, 0)
        self.document.recompute()
        self.assertEqual([len(source.Shape.Solids) for source in sources], [3] * 4)

        path = os.path.join(tempfile.mkdtemp(), "outlines.ifc")
        exportIFC.export(sources, path)
        self.assertEqual(len(ifcopenshell.open(path).by_type("IfcExtrudedAreaSolid")), 12)
        preferences = importIFCHelper.getPreferences()
        preferences["MULTICORE"] = 0
        target = FreeCAD.newDocument("IfcOutlines")
        try:
            importIFC.insert(path, target.Name, preferences=preferences)
            for source in sources:
                with self.subTest(source=source.Label):
                    copy = target.getObjectsByLabel(source.Label)[0]
                    solids, expected = (
                        sorted(obj.Shape.Solids, key=lambda solid: solid.CenterOfMass.x)
                        for obj in (copy, source)
                    )
                    self.assertEqual(len(solids), 3)
                    for solid, other in zip(solids, expected):
                        self.assertAlmostEqual(solid.Volume / other.Volume, 1.0, delta=0.01)
                        distance = solid.CenterOfMass.distanceToPoint(other.CenterOfMass)
                        self.assertLess(distance, 1)
        finally:
            FreeCAD.closeDocument(target.Name)
            FreeCAD.setActiveDocument(self.document.Name)

    def test_export_styles(self):
        """The styles of materials and objects have the class and the transparency asked for."""
        import Arch
        from importers import exportIFC, exportIFCHelper

        recycler = exportIFCHelper.recycler(ifcopenshell.file(schema="IFC4"), template=False)
        arguments = ("Paint", 1.0, 0.0, 0.0, 0.0)
        for ifc4, name in (
            (True, "IfcSurfaceStyle"),
            (False, "IfcPresentationStyleAssignment"),
            (True, "IfcSurfaceStyle"),
        ):
            style = recycler.createIfcPresentationStyleAssignment(*arguments, ifc4=ifc4)
            self.assertTrue(style.is_a(name))
        for transparency in (None, 0.0, 0.4, 1.0):
            style = recycler.createIfcSurfaceStyle("Glass", 0.0, 0.0, 1.0, transparency)
            self.assertEqual(style.Styles[0].Transparency, transparency)

        # a dictionary of colors has the transparency of faces, not their opacity
        box = self.document.addObject("Part::Box", "Box")
        wall = Arch.makeWall(length=1000, width=200, height=1000)
        wall.Material = Arch.makeMaterial("Air", color=(0.0, 1.0, 0.0), transparency=100)
        self.document.recompute()
        for color in ((1.0, 0.0, 0.0, 0.25), [(1.0, 0.0, 0.0, 0.25)] * 6):
            path = os.path.join(tempfile.mkdtemp(), "styles.ifc")
            exportIFC.export([box, wall], path, colors={box.Name: color})
            transparencies = {
                tuple(style.SurfaceColour)[1:]: style.Transparency
                for style in ifcopenshell.open(path).by_type("IfcSurfaceStyleRendering")
            }
            self.assertEqual(transparencies, {(1.0, 0.0, 0.0): 0.25, (0.0, 1.0, 0.0): 1.0})

    def test_export_rebar_ifc2x3(self):
        """IFC2X3 requires the parameters of the start and the end of a rebar."""
        import Arch
        import Part
        from importers import exportIFC

        vector = FreeCAD.Vector
        bent = self.document.addObject("Part::Feature", "BentBase")
        arc = Part.makeCircle(100, vector(500, 100, 0), vector(0, 0, 1), 270, 360)
        bent.Shape = Part.Wire(
            [
                Part.makeLine(vector(0, 0, 0), vector(500, 0, 0)),
                arc,
                Part.makeLine(vector(600, 100, 0), vector(600, 400, 0)),
            ]
        )
        straight = self.document.addObject("Part::Feature", "StraightBase")
        straight.Shape = Part.makePolygon([vector(0, 900, 0), vector(500, 900, 0)])
        rebars = [Arch.makeRebar(sketch=base, diameter=20) for base in (bent, straight)]
        self.document.recompute()

        preferences = exportIFC.getPreferences()
        preferences["SCHEMA"] = "IFC2X3"
        path = os.path.join(tempfile.mkdtemp(), "rebar_ifc2x3.ifc")
        exportIFC.export(rebars, path, preferences=preferences)
        solids = ifcopenshell.open(path).by_type("IfcSweptDiskSolid")
        self.assertEqual([solid.StartParam for solid in solids], [0.0, 0.0])
        # a polyline has the length 1 for each segment, an arc its angle in degrees
        self.assertAlmostEqual(solids[0].EndParam, 92.0, places=6)
        self.assertAlmostEqual(solids[1].EndParam, 1.0, places=6)

    def test_export_site_geolocation_keeps_fractions_of_seconds(self):
        """The site latitude and longitude keep the millionths of seconds of
        IfcCompoundPlaneAngleMeasure; whole seconds put the site up to 30 m off."""
        import Arch
        from importers import exportIFC, importIFCHelper

        site = Arch.makeSite([Arch.makeBuilding([Arch.makeFloor()])])
        site.Latitude = 48.858370
        site.Longitude = -2.294481
        self.document.recompute()

        path = os.path.join(tempfile.mkdtemp(), "geolocation.ifc")
        exportIFC.export([site], path)
        ifcsite = ifcopenshell.open(path).by_type("IfcSite")[0]
        self.assertEqual(tuple(ifcsite.RefLatitude), (48, 51, 30, 132000))
        self.assertEqual(tuple(ifcsite.RefLongitude), (-2, -17, -40, -131600))
        self.assertAlmostEqual(importIFCHelper.dms2dd(*ifcsite.RefLatitude), 48.858370, places=9)
        self.assertAlmostEqual(importIFCHelper.dms2dd(*ifcsite.RefLongitude), -2.294481, places=9)

    def test_legacy_import_multicore(self):
        """The legacy (non-native) IFC importer must work with IfcOpenShell 0.8.
        https://github.com/FreeCAD/FreeCAD/issues/33854"""
        from importers import importIFC, importIFCHelper

        model, _ = _make_wall_file()
        path = os.path.join(tempfile.mkdtemp(), "legacy_import.ifc")
        model.write(path)
        prefs = importIFCHelper.getPreferences()
        prefs["MULTICORE"] = 1
        importIFC.insert(path, self.document.Name, preferences=prefs)
        self._check_imported_wall()

    def test_legacy_import_multicore_preference_zero(self):
        """With the number of cores set to 0 (the default), importing an IFC file
        uses the full importer, which keeps the site location and the property
        sets; the multicore importer drops them."""
        from importers import importIFC, importIFCHelper

        model, wall = _make_wall_file()
        site = model.by_type("IfcSite")[0]
        site.Name = "TestSite"
        site.RefLatitude = (48, 51, 30, 132000)
        pset = ifcopenshell.api.run("pset.add_pset", model, product=wall, name="Pset_Custom")
        ifcopenshell.api.run("pset.edit_pset", model, pset=pset, properties={"Colour": "red"})
        path = os.path.join(tempfile.mkdtemp(), "multicore_zero.ifc")
        model.write(path)

        group = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Arch")
        stored = "ifcMulticore" in group.GetInts()
        old = group.GetInt("ifcMulticore", 0)
        try:
            group.SetInt("ifcMulticore", 0)
            prefs = importIFCHelper.getPreferences()
        finally:
            if stored:
                group.SetInt("ifcMulticore", old)
            else:
                group.RemInt("ifcMulticore")
        self.assertEqual(prefs["MULTICORE"], 0)
        prefs["IMPORT_PROPERTIES"] = False  # properties in the IfcProperties map
        importIFC.insert(path, self.document.Name, preferences=prefs)

        self._check_imported_wall()
        sites = [o for o in self.document.Objects if o.Label == "TestSite"]
        self.assertEqual(len(sites), 1)
        self.assertAlmostEqual(sites[0].Latitude, 48.858370, places=6)
        imported = [o for o in self.document.Objects if o.Label == "TestWall"][0]
        self.assertEqual(imported.IfcProperties, {"Colour;;Pset_Custom": "IfcLabel;;red"})

    def test_legacy_import_singlecore(self):
        """Same as above, through the single-core code path of importIFC.insert.
        https://github.com/FreeCAD/FreeCAD/issues/33854"""
        from importers import importIFC, importIFCHelper

        model, _ = _make_wall_file()
        prefs = importIFCHelper.getPreferences()
        importIFC.insert(model, self.document.Name, preferences=prefs)
        self._check_imported_wall()

    def test_legacy_import_structural_curve_member(self):
        """The single-core legacy importer asks IfcOpenShell for the curve geometry of
        structural members; with IfcOpenShell 0.8 (no INCLUDE_CURVES setting) the edge
        of an IfcStructuralCurveMember was not imported."""
        from importers import importIFC, importIFCHelper

        model, _ = _make_wall_file()
        context = model.by_type("IfcGeometricRepresentationContext")[0]
        edge = model.createIfcEdge(
            model.createIfcVertexPoint(model.createIfcCartesianPoint((0.0, 0.0, 0.0))),
            model.createIfcVertexPoint(model.createIfcCartesianPoint((5000.0, 0.0, 0.0))),
        )
        member = ifcopenshell.api.run(
            "root.create_entity", model, ifc_class="IfcStructuralCurveMember", name="Member"
        )
        member.PredefinedType = "RIGID_JOINED_MEMBER"
        member.Axis = model.createIfcDirection((0.0, 0.0, 1.0))
        member.ObjectPlacement = model.createIfcLocalPlacement(
            None, model.createIfcAxis2Placement3D(model.createIfcCartesianPoint((0.0, 0.0, 0.0)))
        )
        member.Representation = model.createIfcProductDefinitionShape(
            None,
            None,
            [model.createIfcTopologyRepresentation(context, "Reference", "Edge", [edge])],
        )
        prefs = importIFCHelper.getPreferences()
        prefs["MULTICORE"] = 0
        prefs["MERGE_MODE_STRUCT"] = 2  # structural shapes joined in one Part::Feature
        importIFC.insert(model, self.document.Name, preferences=prefs)

        edges = [
            e
            for o in self.document.Objects
            if o.TypeId == "Part::Feature" and o.Name.startswith("UnclaimedStruct")
            for e in o.Shape.Edges
        ]
        self.assertEqual(len(edges), 1)

    def test_lock_document_keeps_empty_building_parts(self):
        """Converting to strict IFC mode keeps an empty building and its levels
        when there is no site.
        https://github.com/FreeCAD/FreeCAD/issues/24926"""
        import Arch
        from nativeifc import ifc_status

        level1 = Arch.makeFloor()
        level1.Label = "Level1"
        level2 = Arch.makeFloor()
        level2.Label = "Level2"
        building = Arch.makeBuilding([level1, level2])
        building.Label = "Building"
        self.document.recompute()

        ifc_status.lock_document()

        self.assertIn("IfcFilePath", self.document.PropertiesList)
        ifcfile = self.document.Proxy.ifcfile
        self.assertEqual(
            sorted(e.Name for e in ifcfile.by_type("IfcBuildingStorey")), ["Level1", "Level2"]
        )
        self.assertEqual([e.Name for e in ifcfile.by_type("IfcBuilding")], ["Building"])
        self.assertIn("IfcBuilding", [getattr(o, "IfcClass", None) for o in self.document.Objects])

    def test_can_expand_site_with_expanded_building(self):
        """A site whose only child (the building) is already loaded cannot be expanded.
        https://github.com/FreeCAD/FreeCAD/issues/21913"""
        import Arch
        from nativeifc import ifc_status
        from nativeifc import ifc_tools

        wall = Arch.makeWall(None, 2000, 200, 3000)
        level = Arch.makeFloor([wall])
        building = Arch.makeBuilding([level])
        Arch.makeSite([building])
        self.document.recompute()

        ifc_status.lock_document()
        ifcfile = self.document.Proxy.ifcfile
        objs = {getattr(o, "IfcClass", None): o for o in self.document.Objects}
        site = objs["IfcSite"]
        building = objs["IfcBuilding"]
        self.assertIn(building, site.Group)
        self.assertFalse(ifc_tools.can_expand(site, ifcfile))
        # the building's storey is not loaded yet
        self.assertNotIn("IfcBuildingStorey", objs)
        self.assertTrue(ifc_tools.can_expand(building, ifcfile))

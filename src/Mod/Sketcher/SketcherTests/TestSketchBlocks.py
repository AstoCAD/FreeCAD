# SPDX-License-Identifier: LGPL-2.1-or-later

import math
from pathlib import Path
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher
import SketcherBlock


class TestSketchBlocks(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.file = Path(self.directory.name) / "block 'é.txt"
        self.doc = App.newDocument("SketchBlocksTest")
        self.doc.UndoMode = 1
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.write()

    def tearDown(self):
        App.closeDocument(self.doc.Name)
        self.directory.cleanup()

    def write(self, replacement=False):
        geometries = (
            ["Part.Circle(App.Vector(5, 5, 0), App.Vector(0, 0, 1), 5)"]
            if replacement
            else [
                "Part.LineSegment(App.Vector(0, 0, 0), App.Vector(10, 0, 0))",
                "Part.LineSegment(App.Vector(10, 0, 0), App.Vector(10, 5, 0))",
            ]
        )
        text = "# Copied from sketcher. From:\nlastGeoId = len(objectStr.Geometry)\ngeoList = []\n"
        text += "\n".join("geoList.append(" + geo + ")" for geo in geometries)
        text += "\nobjectStr.addGeometry(geoList, False)\ndel geoList\nconstraintList = []\n"
        self.file.write_text(text, encoding="utf-8")

    def insert(self):
        return SketcherBlock.insert_geometry(self.sketch, SketcherBlock.read(self.file), self.file)

    def snapshot(self):
        return [geo.Content for geo in self.sketch.Geometry]

    def testMetadataAndLegacyGroup(self):
        legacy = Sketcher.Constraint("Group", [0, 0, 1, 0])
        self.assertEqual(legacy.File, "")
        self.assertFalse(legacy.FileHeight)
        group = Sketcher.Constraint("Group", [0, 0, 1, 0], str(self.file), True, False)
        self.assertEqual(group.File, str(self.file))
        self.assertTrue(group.FileHeight)
        self.assertFalse(group.IsActive)
        group.File = ""
        self.assertEqual(group.File, "")
        self.assertFalse(group.FileHeight)

    def testReloadPreservesHandleDimensionsAndExpressions(self):
        s = self.sketch
        unrelated = s.addGeometry(Part.Circle(App.Vector(-5, -5, 0), App.Vector(0, 0, 1), 1))
        index = self.insert()
        group = s.Constraints[index]
        handle = group.First
        # This dimension is dormant under the Group and must disappear on replacement.
        s.addConstraint(Sketcher.Constraint("Distance", group.Second, 10.0))
        length = s.addConstraint(Sketcher.Constraint("Distance", handle, 20.0))
        s.renameConstraint(length, "BlockWidth")
        s.addProperty("App::PropertyLength", "DesiredWidth")
        s.DesiredWidth = 20
        s.setExpression("Constraints.BlockWidth", "DesiredWidth")
        s.addConstraint(Sketcher.Constraint("Angle", handle, math.pi / 2))
        self.assertEqual(s.solve(), 0)
        before = s.Geometry[handle]
        outside = s.Geometry[unrelated].Content
        self.write(True)
        result = SketcherBlock.reload(s, index)
        self.assertEqual(s.solve(), 0)
        updated = s.Constraints[result]
        self.assertEqual(updated.Name, group.Name)
        self.assertEqual(updated.File, group.File)
        after = s.Geometry[updated.First]
        self.assertLess((after.StartPoint - before.StartPoint).Length, 1e-6)
        self.assertLess((after.EndPoint - before.EndPoint).Length, 1e-6)
        self.assertEqual(s.Geometry[unrelated].Content, outside)
        self.assertEqual(s.GeometryCount, 3)
        self.assertAlmostEqual(s.Geometry[updated.Second].Radius, 10, places=5)
        s.DesiredWidth = 30
        self.doc.recompute()
        self.assertAlmostEqual(s.Geometry[s.Constraints[result].Second].Radius, 15, places=5)

    def testHeightAndConstruction(self):
        index = self.insert()
        s = self.sketch
        constraints = s.Constraints
        group = constraints[index]
        group.FileHeight = True
        constraints[index] = group
        s.Constraints = constraints
        s.setConstruction(group.Second, True)
        s.setConstruction(group.Third, True)
        self.write(True)
        result = SketcherBlock.reload(s, index)
        self.assertEqual(s.solve(), 0)
        self.assertTrue(s.getConstruction(s.Constraints[result].Second))
        self.assertTrue(s.Constraints[result].FileHeight)

    def testReloadUndoRedo(self):
        index = self.insert()
        before = self.snapshot()
        self.write(True)
        self.doc.openTransaction("Reload block")
        SketcherBlock.reload(self.sketch, index)
        self.doc.commitTransaction()
        self.assertEqual(self.sketch.solve(), 0)
        after = self.snapshot()
        self.doc.undo()
        self.assertEqual(self.snapshot(), before)
        self.doc.redo()
        self.assertEqual(self.snapshot(), after)

    def testSaveRestoreWithoutSource(self):
        index = self.insert()
        target = str(Path(self.directory.name) / "block.FCStd")
        self.doc.recompute()
        self.doc.saveAs(target)
        App.closeDocument(self.doc.Name)
        self.file.unlink()
        self.doc = App.openDocument(target)
        self.sketch = self.doc.Sketch
        self.assertEqual(self.sketch.Constraints[index].File, str(self.file))
        self.assertEqual(self.sketch.solve(), 0)
        before = self.snapshot()
        with self.assertRaises(FileNotFoundError):
            SketcherBlock.reload(self.sketch, index)
        self.assertEqual(self.snapshot(), before)

    def testReloadNestedGroup(self):
        index = self.insert()
        s = self.sketch
        group = s.Constraints[index]
        outer = s.addGeometry(Part.LineSegment(App.Vector(20, 0, 0), App.Vector(20, 10, 0)), True)
        s.addConstraint(Sketcher.Constraint("Group", [outer, 0, group.First, 0]))
        self.assertEqual(s.solve(), 0)
        self.write(True)
        SketcherBlock.reload(s, index)
        self.assertEqual(s.solve(), 0)
        self.assertEqual(sum(c.Type == "Group" for c in s.Constraints), 2)
        parent = s.Constraints[1]
        s.addConstraint(Sketcher.Constraint("Distance", parent.First, 20.0))
        self.assertEqual(s.solve(), 0)
        self.assertAlmostEqual(s.Geometry[s.Constraints[0].Second].Radius, 10, places=5)

    def testReloadWithFewerGeometriesKeepsConstraints(self):
        # After a first reload the members follow the handle. Reloading then with fewer
        # geometries left a dropped member in the group's Third index, past the last geometry:
        # the next index check rejected every constraint and adding one replaced them all.
        s = self.sketch
        index = SketcherBlock.reload(s, self.insert())
        self.write(True)
        index = SketcherBlock.reload(s, index)
        self.doc.recompute()
        group = s.Constraints[index]
        self.assertEqual((s.GeometryCount, group.Third), (2, -2000))
        s.addConstraint(Sketcher.Constraint("Distance", group.First, 20.0))
        self.doc.recompute()
        self.assertEqual([c.Type for c in s.Constraints], ["Group", "Distance"])
        self.assertEqual(s.solve(), 0)
        self.assertAlmostEqual(s.Geometry[s.Constraints[index].Second].Radius, 10, places=5)

    def testInvalidSourceLeavesGroupUnchanged(self):
        index = self.insert()
        before = self.snapshot()
        for text in (
            "",
            "# Copied from sketcher.\nimport os\n",
            "# Copied from sketcher.\nobjectStr.Document.clearUndos()\n",
            "# Copied from sketcher.\ngeoList=[]\n",
        ):
            with self.subTest(text=text):
                self.file.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    SketcherBlock.reload(self.sketch, index)
                self.assertEqual(self.snapshot(), before)
        with self.assertRaises(ValueError):
            self.sketch.replaceGroupGeometry(index, [])
        self.assertEqual(self.snapshot(), before)

    def testLibrary(self):
        directory = Path(App.getResourceDir()) / "Mod/Sketcher/Blocks"
        names = (
            "CE",
            "FCC",
            "Open hardware (no text)",
            "Open hardware",
            "Recycling",
            "Sign - Attention",
            "Sign - High voltage",
            "Tidyman",
            "WEEE",
        )
        # The default folder may also contain blocks saved by the user.
        for name in names:
            filename = directory / (name + ".txt")
            self.assertTrue(filename.is_file())
            with self.subTest(filename=filename.name):
                geometry = SketcherBlock.read(filename)
                self.assertFalse(SketcherBlock.metadata(filename)["fixed_size"])
                self.assertTrue(geometry)
                self.assertTrue(all(geo.toShape().isValid() for geo in geometry))

    def testBlockInsertionDefaults(self):
        self.assertFalse(SketcherBlock.metadata(self.file)["fixed_size"])
        for value in ("true", "false"):
            self.write()
            text = self.file.read_text(encoding="utf-8")
            text = text.replace(
                "# Copied from sketcher. From:",
                "# Copied from sketcher. From:\n# Sketcher block fixed size: " + value,
            )
            self.file.write_text(text, encoding="utf-8")
            self.assertEqual(SketcherBlock.metadata(self.file)["fixed_size"], value == "true")
            self.assertEqual(len(SketcherBlock.read(self.file)), 2)

    def testScaledBlockReloadUsesSourceOrigin(self):
        self.file.write_text(
            "# Copied from sketcher.\n"
            "objectStr.addGeometry([Part.Circle(App.Vector(-2,3,0),App.Vector(0,0,1),5)],False)\n",
            encoding="utf-8",
        )
        index = self.insert()
        group = self.sketch.Constraints[index]
        handle = self.sketch.Geometry[group.First]
        self.assertLess(handle.StartPoint.Length, 1e-7)
        self.sketch.moveGeometry(group.First, 1, App.Vector(20, 30, 0), 0)
        self.sketch.moveGeometry(group.First, 2, App.Vector(40, 30, 0), 0)
        self.assertEqual(self.sketch.solve(), 0)
        index = SketcherBlock.reload(self.sketch, index)
        circle = self.sketch.Geometry[self.sketch.Constraints[index].Second]
        self.assertLess((circle.Center - App.Vector(16, 36, 0)).Length, 1e-6)
        self.assertAlmostEqual(circle.Radius, 10, places=6)

    def testCustomHandleInsertionAndReload(self):
        self.file.write_text(
            "# Copied from sketcher.\n# Sketcher block handle: 6 8\n"
            "objectStr.addGeometry([Part.Circle(App.Vector(-2,3,0),App.Vector(0,0,1),5)],False)\n",
            encoding="utf-8",
        )
        index = self.insert()
        group = self.sketch.Constraints[index]
        self.assertLess(
            (self.sketch.Geometry[group.First].EndPoint - App.Vector(6, 8, 0)).Length, 1e-7
        )
        # Double the scale, rotate 90 degrees, and move away from the source origin.
        self.sketch.moveGeometry(group.First, 1, App.Vector(20, 30, 0), 0)
        self.sketch.moveGeometry(group.First, 2, App.Vector(4, 42, 0), 0)
        self.assertEqual(self.sketch.solve(), 0)
        index = SketcherBlock.reload(self.sketch, index)
        group = self.sketch.Constraints[index]
        circle = self.sketch.Geometry[group.Second]
        self.assertLess((circle.Center - App.Vector(14, 26, 0)).Length, 1e-6)
        self.assertAlmostEqual(circle.Radius, 10, places=6)
        # Changing the source bounds must not change the scale defined by the handle.
        self.file.write_text(
            self.file.read_text(encoding="utf-8").replace(",5)]", ",7)]"), encoding="utf-8"
        )
        index = SketcherBlock.reload(self.sketch, index)
        circle = self.sketch.Geometry[self.sketch.Constraints[index].Second]
        self.assertAlmostEqual(circle.Radius, 14, places=6)
        self.assertLess((circle.Center - App.Vector(14, 26, 0)).Length, 1e-6)

    def testInvalidHandleMetadataLeavesGroupUnchanged(self):
        index = self.insert()
        before = self.snapshot()
        original = self.file.read_text(encoding="utf-8")
        for handle in ("0 0", "nan 2", "1 inf", "1", "1 2 3", "text 2"):
            with self.subTest(handle=handle):
                self.file.write_text(
                    original + "# Sketcher block handle: " + handle + "\n", encoding="utf-8"
                )
                with self.assertRaises(ValueError):
                    SketcherBlock.reload(self.sketch, index)
                self.assertEqual(self.snapshot(), before)

    def testNonBlockGroupKeepsBoundsOrigin(self):
        geometry = [Part.Circle(App.Vector(-2, 3, 0), App.Vector(0, 0, 1), 5)]
        index = SketcherBlock.insert_geometry(self.sketch, geometry, self.file.with_suffix(".svg"))
        group = self.sketch.Constraints[index]
        self.assertLess(
            (self.sketch.Geometry[group.First].StartPoint - App.Vector(-7, -2, 0)).Length, 1e-6
        )
        index = self.sketch.replaceGroupGeometry(index, geometry)
        self.assertLess(
            (
                self.sketch.Geometry[self.sketch.Constraints[index].Second].Center
                - App.Vector(-2, 3, 0)
            ).Length,
            1e-6,
        )

    def testWeldEndpointsClosesGaps(self):
        # https://github.com/AstoCAD/FreeCAD/issues/79: the members of a group are not moved by
        # the solver, so an outline with gaps can only be closed by moving its end points.
        v = App.Vector
        spline = Part.BSplineCurve()
        spline.buildFromPoles([v(10.00004, 5, 0), v(8, 8, 0), v(2, 8, 0), v(0, 5.00003, 0)])
        arc = Part.ArcOfCircle(Part.Circle(v(5, -5, 0), v(0, 0, 1), 5), 0, math.pi)
        arcEnds = (arc.StartPoint, arc.EndPoint)
        geometry = [
            Part.LineSegment(v(0, 0, 0), v(10, 0.00005, 0)),
            Part.LineSegment(v(10, 0, 0), v(10, 5, 0)),
            spline,
            Part.LineSegment(v(0, 5, 0), v(0, 0.00002, 0)),
            arc,
            Part.LineSegment(v(10.00003, -5, 0), v(20, -5, 0)),
            # too far to be the same point
            Part.LineSegment(v(20.01, -5, 0), v(30, -5, 0)),
            # shorter than the tolerance
            Part.LineSegment(v(40, 0, 0), v(40.00005, 0, 0)),
        ]
        self.assertEqual(SketcherBlock.count_near_coincident(geometry, 1e-6), 0)
        self.assertEqual(SketcherBlock.count_near_coincident(geometry, 1e-3), 6)
        self.assertEqual(SketcherBlock.weld_endpoints(geometry, 1e-3), 6)

        self.assertEqual(geometry[0].EndPoint, geometry[1].StartPoint)
        self.assertEqual(geometry[1].EndPoint, geometry[2].StartPoint)
        self.assertEqual(geometry[2].EndPoint, geometry[3].StartPoint)
        self.assertEqual(geometry[3].EndPoint, geometry[0].StartPoint)
        # an arc keeps its ends: the line is moved onto it
        self.assertEqual((arc.StartPoint, arc.EndPoint), arcEnds)
        self.assertEqual(geometry[5].StartPoint, arc.StartPoint)
        self.assertEqual(geometry[6].StartPoint, v(20.01, -5, 0))
        self.assertEqual(geometry[7].EndPoint, v(40.00005, 0, 0))
        self.assertEqual(SketcherBlock.count_near_coincident(geometry[:7], 1e-3), 0)

        for geo in geometry[:4]:
            self.sketch.addGeometry(geo, False)
        self.doc.recompute()
        self.assertEqual(len(self.sketch.Shape.Wires), 1)
        self.assertTrue(self.sketch.Shape.Wires[0].isClosed())

    def testOutlineWithLargeArcsStaysClosed(self):
        """Rounded numbers in the block file left gaps between large arcs and their lines."""
        v = App.Vector
        angle, radius = math.radians(37), 200.0
        along = v(math.cos(angle), math.sin(angle), 0)
        across = v(-along.y, along.x, 0) * radius
        first, second = v(3.3, 7.7, 0), v(3.3, 7.7, 0) + along * 60
        source = self.doc.addObject("Sketcher::SketchObject", "Source")
        source.addGeometry(
            [
                Part.LineSegment(first - across, second - across),
                Part.ArcOfCircle(
                    Part.Circle(second, v(0, 0, 1), radius),
                    angle - math.pi / 2,
                    angle + math.pi / 2,
                ),
                Part.LineSegment(second + across, first + across),
                Part.ArcOfCircle(
                    Part.Circle(first, v(0, 0, 1), radius),
                    angle + math.pi / 2,
                    angle + 3 * math.pi / 2,
                ),
            ],
            False,
        )
        commands = [line.replace("ActiveSketch", "objectStr") for line in source.toPythonCommands()]
        self.file.write_text(
            "# Copied from sketcher.\n" + "\n".join(commands) + "\n", encoding="utf-8"
        )
        SketcherBlock.insert_geometry(
            self.sketch, SketcherBlock.read(self.file), self.file, fixed_size=True
        )
        scaled = self.doc.addObject("Sketcher::SketchObject", "Scaled")
        index = SketcherBlock.insert_geometry(scaled, SketcherBlock.read(self.file), self.file)
        handle = scaled.Constraints[index].First
        scaled.addConstraint(
            Sketcher.Constraint("Distance", handle, scaled.Geometry[handle].length() * 20)
        )
        self.doc.recompute()
        for sketch in (self.sketch, scaled):
            with self.subTest(sketch=sketch.Name):
                self.assertEqual(len(sketch.Shape.Wires), 1)
                self.assertTrue(sketch.Shape.Wires[0].isClosed())

    def testFixedBlockRejectsNonPlanarReload(self):
        index = SketcherBlock.insert_geometry(
            self.sketch, SketcherBlock.read(self.file), self.file, fixed_size=True
        )
        before = self.snapshot()
        invalid = [Part.Circle(App.Vector(0, 0, 4), App.Vector(0, 0, 1), 2)]
        with self.assertRaises(ValueError):
            self.sketch.replaceGroupGeometry(index, invalid)
        self.assertEqual(self.snapshot(), before)

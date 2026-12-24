# SPDX-License-Identifier: LGPL-2.1-or-later

import math
import os
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

import FreeCAD as App
import Part
import Sketcher
import Surface


class TestIntersectionCurve(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TestIntersectionCurve")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def profiles(self):
        first = self.doc.addObject("Sketcher::SketchObject", "First")
        first.addGeometry(Part.LineSegment(App.Vector(0, 0, 0), App.Vector(10, 10, 0)))
        second = self.doc.addObject("Sketcher::SketchObject", "Second")
        second.addGeometry(Part.LineSegment(App.Vector(0, 0, 0), App.Vector(10, 20, 0)))
        second.Placement.Rotation = App.Rotation(App.Vector(1, 0, 0), 90)
        curve = self.doc.addObject("Surface::IntersectionCurve", "IntersectionCurve")
        curve.Curve1 = first
        curve.Curve2 = second
        self.doc.recompute()
        return first, second, curve

    def assertCurve(self, curve):
        self.assertNotIn("Invalid", curve.State)
        self.assertFalse(curve.Shape.isNull())
        self.assertTrue(curve.Shape.isValid())
        self.assertEqual(len(curve.Shape.Wires), 1)
        self.assertEqual(len(curve.Shape.Faces), 0)

    def test_sketch_normals_and_recompute(self):
        first, second, curve = self.profiles()
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.Length, App.Vector(10, 10, 20).Length, places=6)
        second.Placement.Base = App.Vector(0, 0, 1000)
        self.doc.recompute()
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.BoundBox.ZMin, 1000, places=5)
        self.assertAlmostEqual(curve.Shape.BoundBox.ZMax, 1020, places=5)

    def test_explicit_directions_for_edges(self):
        first = self.doc.addObject("Part::Feature", "First")
        first.Shape = Part.makeLine(App.Vector(), App.Vector(10, 10, 0))
        second = self.doc.addObject("Part::Feature", "Second")
        second.Shape = Part.makeLine(App.Vector(), App.Vector(10, 0, 20))
        curve = self.doc.addObject("Surface::IntersectionCurve", "IntersectionCurve")
        curve.Curve1, curve.Curve2 = first, second
        curve.Direction1 = App.Vector(0, 0, 1)
        curve.Direction2 = App.Vector(0, 1, 0)
        self.doc.recompute()
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.Length, App.Vector(10, 10, 20).Length, places=6)

    def test_bspline_wires(self):
        profiles = []
        for points in (
            [App.Vector(0, 0, 0), App.Vector(5, 4, 0), App.Vector(10, 0, 0)],
            [App.Vector(0, 0, 1), App.Vector(5, 0, 6), App.Vector(10, 0, 2)],
        ):
            spline = Part.BSplineCurve()
            spline.interpolate(points)
            profile = self.doc.addObject("Part::Feature", "Profile")
            profile.Shape = Part.Wire(spline.toShape())
            profiles.append(profile)
        curve = self.doc.addObject("Surface::IntersectionCurve", "IntersectionCurve")
        curve.Curve1, curve.Curve2 = profiles
        self.doc.recompute()
        self.assertCurve(curve)
        for point in curve.Shape.discretize(20):
            xy = Part.Vertex(App.Vector(point.x, point.y, 0))
            xz = Part.Vertex(App.Vector(point.x, 0, point.z))
            self.assertLess(xy.distToShape(profiles[0].Shape)[0], 1e-5)
            self.assertLess(xz.distToShape(profiles[1].Shape)[0], 1e-5)

    def test_rotated_profile_from_face_edges(self):
        # The edges of a face boundary keep their curves on the face plane; the profile normal
        # must follow the object's rotation like the normal of the same wire without them.
        square = self.doc.addObject("Part::Feature", "Square")
        square.Shape = Part.makePlane(10, 10).OuterWire
        square.Placement.Rotation = App.Rotation(App.Vector(1, 0, 0), 90)
        circle = self.doc.addObject("Part::Feature", "Circle")
        circle.Shape = Part.Wire(Part.makeCircle(3, App.Vector(5, 0, 0)))
        curve = self.doc.addObject("Surface::IntersectionCurve", "IntersectionCurve")
        curve.Curve1, curve.Curve2 = square, circle
        self.doc.recompute()
        self.assertNotIn("Invalid", curve.State, curve.getStatusString())
        self.assertTrue(curve.Shape.isValid())
        self.assertEqual(len(curve.Shape.Wires), 2)
        self.assertAlmostEqual(curve.Shape.Length, 12 * math.pi, places=5)
        self.assertAlmostEqual(curve.Shape.BoundBox.ZMin, 0, places=6)
        self.assertAlmostEqual(curve.Shape.BoundBox.ZMax, 10, places=6)

    def test_invalid_inputs_clear_result(self):
        first, second, curve = self.profiles()
        second.Placement.Rotation = App.Rotation()
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isNull())
        curve.Curve2 = first
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)
        curve.Curve2 = None
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)

    def test_no_intersection(self):
        first, second, curve = self.profiles()
        second.Placement.Base = App.Vector(100, 0, 0)
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isNull())

    def test_oblique_directions(self):
        first, second, curve = self.profiles()
        second.Placement = App.Placement(App.Vector(0, 10, 0), App.Rotation())
        curve.Direction1 = App.Vector(0, 0, 1)
        curve.Direction2 = App.Vector(0, 0.01, 1)
        self.doc.recompute()
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.BoundBox.ZMin, -2000, places=5)
        self.assertAlmostEqual(curve.Shape.BoundBox.ZMax, -1000, places=5)

    def test_disconnected_intersections(self):
        first, second, curve = self.profiles()
        first.delGeometry(0)
        for start, end in ((0, 4), (6, 10)):
            first.addGeometry(
                Part.LineSegment(App.Vector(start, start, 0), App.Vector(end, end, 0))
            )
        self.doc.recompute()
        self.assertNotIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isValid())
        self.assertEqual(len(curve.Shape.Wires), 2)

    def test_empty_input_and_curve_plane(self):
        first, second, curve = self.profiles()
        invalid = self.doc.addObject("Part::Feature", "InvalidProfile")
        curve.Curve1 = invalid
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isNull())
        invalid.Shape = Part.makePlane(10, 10)
        self.doc.recompute()
        self.assertNotIn("Invalid", curve.State)
        self.assertEqual(len(curve.Shape.Edges), 0)
        self.assertEqual(len(curve.Shape.Vertexes), 1)
        self.assertLess(curve.Shape.Vertexes[0].Point.Length, 1e-6)

    def feature(self, shape):
        obj = self.doc.addObject("Part::Feature", "Input")
        obj.Shape = shape
        return obj

    def intersection(self, first, second, mode="Automatic"):
        curve = self.doc.addObject("Surface::IntersectionCurve", "IntersectionCurve")
        curve.Curve1, curve.Curve2 = first, second
        curve.Mode = mode
        self.doc.recompute()
        return curve

    def test_plane_plane(self):
        first = self.feature(Part.makePlane(10, 10))
        second = self.feature(Part.makePlane(10, 10))
        second.Placement = App.Placement(
            App.Vector(0, 5, -5), App.Rotation(App.Vector(1, 0, 0), 90)
        )
        curve = self.intersection(first, second)
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.Length, 10, places=6)
        self.assertAlmostEqual(curve.Shape.BoundBox.YMin, 5, places=6)
        self.assertAlmostEqual(curve.Shape.BoundBox.ZMin, 0, places=6)
        second.Placement.Base.y = 20
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isNull())

    def test_curved_surface_plane_and_solid(self):
        cylinder = Part.makeCylinder(5, 10)
        surface = self.feature(cylinder.Faces[0])
        plane = self.feature(Part.makePlane(20, 20, App.Vector(-10, -10, 5)))
        for shape in (cylinder.Faces[0], Part.makeShell([cylinder.Faces[0]]), cylinder):
            with self.subTest(shape=shape.ShapeType):
                surface.Shape = shape
                curve = self.intersection(surface, plane)
                self.assertCurve(curve)
                self.assertAlmostEqual(curve.Shape.Length, 10 * 3.141592653589793, places=5)
                self.assertAlmostEqual(curve.Shape.BoundBox.ZMin, 5, places=6)

    def test_curve_surface_both_orders(self):
        line = self.feature(Part.makeLine(App.Vector(5, 5, -5), App.Vector(5, 5, 5)))
        plane = self.feature(Part.makePlane(10, 10))
        for inputs in ((line, plane), (plane, line)):
            with self.subTest(reverse=inputs[0] == plane):
                curve = self.intersection(*inputs)
                self.assertNotIn("Invalid", curve.State)
                self.assertEqual(len(curve.Shape.Edges), 0)
                self.assertEqual(len(curve.Shape.Vertexes), 1)
                self.assertLess((curve.Shape.Vertexes[0].Point - App.Vector(5, 5, 0)).Length, 1e-6)

    def test_datum_plane_and_curve(self):
        """Accept an unbounded datum plane and retain its intersection with an edge."""
        plane = self.doc.addObject("App::Plane", "DatumPlane")
        line = self.feature(Part.makeLine(App.Vector(5, 5, -5), App.Vector(5, 5, 5)))
        curve = self.intersection(line, plane)
        self.assertNotIn("Invalid", curve.State)
        self.assertEqual(len(curve.Shape.Vertexes), 1)
        self.assertLess((curve.Shape.Vertexes[0].Point - App.Vector(5, 5, 0)).Length, 1e-6)

    def test_datum_plane_plane(self):
        """Keep the unbounded intersection line of two perpendicular datum planes."""
        first = self.doc.addObject("App::Plane", "FirstDatumPlane")
        second = self.doc.addObject("App::Plane", "SecondDatumPlane")
        second.Placement.Rotation = App.Rotation(App.Vector(1, 0, 0), 90)
        curve = self.intersection(first, second)
        self.assertNotIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isValid())
        self.assertEqual(len(curve.Shape.Edges), 1)
        self.assertEqual(len(curve.Shape.Vertexes), 0)
        self.assertAlmostEqual(abs(curve.Shape.Edges[0].Curve.Direction.x), 1, places=6)

    def test_direct_curves_and_mode_recompute(self):
        first = self.feature(Part.makeLine(App.Vector(), App.Vector(10, 10, 0)))
        second = self.feature(Part.makeLine(App.Vector(0, 10, 0), App.Vector(10, 0, 0)))
        curve = self.intersection(first, second, "Direct")
        self.assertNotIn("Invalid", curve.State)
        self.assertEqual(len(curve.Shape.Vertexes), 1)
        self.assertLess((curve.Shape.Vertexes[0].Point - App.Vector(5, 5, 0)).Length, 1e-6)
        curve.Mode = "ExtrudedProfiles"
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isNull())
        curve.Mode = "Direct"
        self.doc.recompute()
        self.assertNotIn("Invalid", curve.State)

    def test_subelements_of_same_object(self):
        box = self.feature(Part.makeBox(10, 10, 10))
        curve = self.intersection((box, ["Face1"]), (box, ["Face3"]))
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.Length, 10, places=6)
        curve.Curve2 = (box, ["Face1"])
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isNull())
        curve.Curve2 = (box, ["MissingFace"])
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)
        curve.Curve2 = (box, ["Face2", "Face3"])
        self.doc.recompute()
        self.assertIn("Invalid", curve.State)

    def test_selected_edges_intersect_directly(self):
        shape = Part.makeCompound(
            [
                Part.makeLine(App.Vector(), App.Vector(10, 10, 0)),
                Part.makeLine(App.Vector(0, 10, 0), App.Vector(10, 0, 0)),
            ]
        )
        obj = self.feature(shape)
        curve = self.intersection((obj, ["Edge1"]), (obj, ["Edge2"]))
        self.assertNotIn("Invalid", curve.State)
        self.assertEqual(len(curve.Shape.Vertexes), 1)

    @unittest.skipUnless(App.GuiUp, "Requires the GUI command")
    def test_gui_command_selection(self):
        import FreeCADGui as Gui

        __import__("SurfaceGui")
        box = self.feature(Part.makeBox(10, 10, 10))
        plane = self.feature(Part.makePlane(20, 20, App.Vector(-5, -5, 5)))
        for inputs, length in (
            (((box, "Face1"), (box, "Face3")), 10),
            (((box, ""), (plane, "")), 40),
            (((box, "Face1"), (plane, "")), 10),
        ):
            with self.subTest(inputs=inputs):
                Gui.Selection.clearSelection()
                for obj, sub in inputs:
                    Gui.Selection.addSelection(obj, sub)
                before = set(self.doc.Objects)
                Gui.runCommand("Surface_IntersectionCurve", 0)
                added = set(self.doc.Objects) - before
                self.assertEqual(len(added), 1)
                curve = added.pop()
                self.assertCurve(curve)
                self.assertAlmostEqual(curve.Shape.Length, length, places=5)
                self.doc.removeObject(curve.Name)
        Gui.Selection.clearSelection()

    def test_mixed_wire_and_point_result(self):
        first = self.feature(
            Part.makeCompound(
                [
                    Part.makePlane(10, 10),
                    Part.makeLine(App.Vector(15, 0, 0), App.Vector(15, 10, 0)),
                ]
            )
        )
        second = self.feature(Part.makePlane(20, 10))
        second.Placement = App.Placement(
            App.Vector(0, 5, -5), App.Rotation(App.Vector(1, 0, 0), 90)
        )
        curve = self.intersection(first, second)
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.Length, 10, places=6)
        self.assertEqual(len(curve.Shape.Vertexes), 3)

    def test_link_placement_and_selected_face_restore(self):
        surface = self.feature(Part.makeCylinder(5, 10))
        link = self.doc.addObject("App::Link", "SurfaceLink")
        link.LinkedObject = surface
        link.LinkPlacement.Base = App.Vector(20, 0, 0)
        plane = self.feature(Part.makePlane(20, 20, App.Vector(10, -10, 5)))
        curve = self.intersection((link, ["Face1"]), plane)
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.CenterOfMass.x, 20, places=5)
        self.assertAlmostEqual(curve.Shape.Length, 10 * 3.141592653589793, places=5)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "SelectedIntersection.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.doc.IntersectionCurve.touch()
            self.doc.recompute()
            self.assertCurve(self.doc.IntersectionCurve)
            self.assertEqual(self.doc.IntersectionCurve.Curve1[1], ["Face1"])
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("TestIntersectionCurve")

    def frames(self):
        rotation = App.Rotation(App.Vector(1, 2, 3), 40)
        return (
            App.Placement(),
            App.Placement(App.Vector(100, 0, 0), App.Rotation()),
            App.Placement(App.Vector(100, -20, 5), rotation),
        )

    def part(self, placement, *objects):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = placement
        for obj in objects:
            part.addObject(obj)
        return part

    def assertGlobalPoints(self, curve, points):
        """The curve passes through points, given in document coordinates."""
        self.assertCurve(curve)
        frame = curve.getGlobalPlacement() * curve.Placement.inverse()
        for point in points:
            local = Part.Vertex(frame.inverse().multVec(point))
            self.assertLess(curve.Shape.distToShape(local)[0], 1e-5)

    def test_face_in_placed_groups(self):
        """The result follows the placement of the groups containing the inputs and the curve."""

        def box(typeName="Part::Box"):
            obj = self.doc.addObject(typeName, "Box")
            obj.Length = obj.Width = obj.Height = 10
            return obj

        def inBody(placement):
            body = self.doc.addObject("PartDesign::Body", "Body")
            body.Placement = placement
            solid = box("PartDesign::AdditiveBox")
            body.addObject(solid)
            return body, solid

        def atRoot(frame):
            solid = box()
            solid.Placement = frame
            return solid

        def bodyFeature(frame):
            return inBody(frame)[1]

        def partFeature(frame):
            solid = box()
            self.part(frame, solid)
            return solid

        def nestedFeature(frame):
            offset = App.Placement(App.Vector(3, 4, 5), App.Rotation(App.Vector(0, 1, 0), 25))
            body, solid = inBody(offset)
            self.part(frame * offset.inverse(), body)
            return solid

        def linkInPart(frame):
            offset = App.Placement(App.Vector(0, 7, 0), App.Rotation(App.Vector(1, 0, 0), 15))
            link = self.doc.addObject("App::Link", "BoxLink")
            link.LinkedObject = box()
            link.LinkPlacement = offset
            self.part(frame * offset.inverse(), link)
            return link

        other = App.Placement(App.Vector(-30, 8, 2), App.Rotation(App.Vector(1, 1, 0), 70))
        circle = [
            App.Vector(5 + 2 * math.cos(angle), 5 + 2 * math.sin(angle), 0)
            for angle in (0, 1, 2.5, 4)
        ]
        for makeInput in (atRoot, bodyFeature, partFeature, nestedFeature, linkInPart):
            for index, frame in enumerate(self.frames()):
                for inside in (False, True):
                    with self.subTest(input=makeInput.__name__, frame=index, inside=inside):
                        solid = makeInput(frame)
                        tool = self.doc.addObject("Part::Cylinder", "Cylinder")
                        tool.Radius, tool.Height = 2, 6
                        tool.Placement = frame * App.Placement(
                            App.Vector(5, 5, -3), App.Rotation()
                        )
                        self.doc.recompute()
                        faces = Part.makeBox(10, 10, 10).Faces
                        face = next(
                            "Face%d" % (i + 1)
                            for i, item in enumerate(faces)
                            if abs(item.CenterOfMass.z) < 1e-6
                        )
                        curve = self.doc.addObject("Surface::IntersectionCurve", "Curve")
                        curve.Curve1, curve.Curve2 = (solid, [face]), tool
                        if inside:
                            self.part(other, curve)
                        self.doc.recompute()
                        self.assertGlobalPoints(curve, [frame.multVec(p) for p in circle])
                        self.assertAlmostEqual(curve.Shape.Length, 4 * math.pi, places=5)

    def test_same_placed_part(self):
        """Inputs and curve of one Part give the result of the unplaced Part."""
        for index, frame in enumerate(self.frames()):
            with self.subTest(frame=index):
                first, second, curve = self.profiles()
                expected = [vertex.Point for vertex in curve.Shape.Vertexes]
                self.part(frame, first, second, curve)
                self.doc.recompute()
                self.assertCurve(curve)
                points = [vertex.Point for vertex in curve.Shape.Vertexes]
                self.assertEqual(points, expected)

    def test_profile_normals_in_placed_part(self):
        """The profile normals follow the placement of the Part containing the sketches."""
        ends = (App.Vector(0, 0, 0), App.Vector(10, 10, 20))
        for index, frame in enumerate(self.frames()):
            for both in (False, True):
                with self.subTest(frame=index, both=both):
                    first, second, curve = self.profiles()
                    if both:
                        self.part(frame, first, second)
                    else:
                        self.part(frame, first)
                        second.Placement = frame * second.Placement
                    self.doc.recompute()
                    self.assertGlobalPoints(curve, [frame.multVec(p) for p in ends])
                    self.assertAlmostEqual(
                        curve.Shape.Length, App.Vector(10, 10, 20).Length, places=6
                    )

    def test_moving_a_group_recomputes(self):
        """The curve follows when a Part moves, or when it gets into another Part itself."""
        ends = (App.Vector(0, 0, 0), App.Vector(10, 10, 20))
        frames = self.frames()
        first, second, curve = self.profiles()
        part = self.part(frames[1], first, second)
        self.doc.recompute()
        self.assertGlobalPoints(curve, [frames[1].multVec(p) for p in ends])
        part.Placement = frames[2]
        self.doc.recompute()
        self.assertGlobalPoints(curve, [frames[2].multVec(p) for p in ends])
        part_name = part.Name
        self.part(frames[1], curve)
        self.doc.recompute()
        self.assertGlobalPoints(curve, [frames[2].multVec(p) for p in ends])

        def reopen():
            with tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, "MovedPart.FCStd")
                self.doc.saveAs(path)
                App.closeDocument(self.doc.Name)
                self.doc = App.openDocument(path)
            return self.doc.IntersectionCurve, self.doc.getObject(part_name)

        curve, part = reopen()
        self.assertFalse(curve.MustExecute)
        # by a small angle only, and saved before the recompute
        moved = App.Placement(App.Vector(), App.Rotation(App.Vector(0, 0, 1), 0.01)) * frames[2]
        part.Placement = moved
        curve, part = reopen()
        self.assertTrue(curve.MustExecute)
        self.doc.recompute()
        self.assertFalse(curve.MustExecute)
        self.assertGlobalPoints(curve, [moved.multVec(p) for p in ends])

        copies = self.doc.copyObject([curve, curve.Curve1[0], curve.Curve2[0]])
        self.doc.recompute()
        copy = next(obj for obj in copies if obj.TypeId == curve.TypeId)
        first = copy.Curve1[0]
        self.assertIn(first, copies)
        frame = first.getGlobalPlacement() * first.Placement.inverse()
        self.assertGlobalPoints(copy, [frame.multVec(p) for p in ends])

    def test_same_face_in_placed_part(self):
        """A face used for both inputs is still recognized in a placed Part."""
        box = self.feature(Part.makeBox(10, 10, 10))
        self.part(App.Placement(App.Vector(100, 0, 0), App.Rotation()), box)
        curve = self.intersection((box, ["Face1"]), (box, ["Face1"]))
        self.assertIn("Invalid", curve.State)
        self.assertTrue(curve.Shape.isNull())
        curve.Curve2 = (box, ["Face3"])
        self.doc.recompute()
        self.assertCurve(curve)
        self.assertAlmostEqual(curve.Shape.BoundBox.XMin, 100, places=5)

    def test_restore_legacy_object_links(self):
        self.profiles()
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "LegacyIntersection.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            with zipfile.ZipFile(path) as archive:
                files = {name: archive.read(name) for name in archive.namelist()}
            root = ET.fromstring(files["Document.xml"])
            for obj in root.findall("./ObjectData/Object"):
                if obj.get("name") == "IntersectionCurve":
                    props = obj.find("Properties")
                    for prop in list(props):
                        if prop.get("name") in ("Curve1", "Curve2"):
                            value = prop.find("LinkSub").get("value")
                            prop.set("type", "App::PropertyLink")
                            prop.remove(prop.find("LinkSub"))
                            ET.SubElement(prop, "Link", value=value)
                        elif prop.get("name") == "Mode":
                            props.remove(prop)
                    props.set("Count", str(len(props.findall("Property"))))
            ET.indent(root)
            files["Document.xml"] = (
                ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"
            )
            with zipfile.ZipFile(path, "w") as archive:
                for name, data in files.items():
                    archive.writestr(name, data)
            self.doc = App.openDocument(path)
            self.doc.IntersectionCurve.touch()
            self.doc.recompute()
            self.assertCurve(self.doc.IntersectionCurve)
            self.assertEqual(self.doc.IntersectionCurve.Mode, "Automatic")
            self.assertEqual(self.doc.IntersectionCurve.Curve1[0], self.doc.First)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("TestIntersectionCurve")

    def test_save_restore(self):
        first, second, curve = self.profiles()
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "Intersection.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.doc.Second.Placement.Base = App.Vector(0, 0, 5)
            self.doc.recompute()
            self.assertCurve(self.doc.IntersectionCurve)
            self.assertAlmostEqual(self.doc.IntersectionCurve.Shape.BoundBox.ZMin, 5, places=5)
            # Release the document's file handles before removing the temporary directory.
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("TestIntersectionCurve")

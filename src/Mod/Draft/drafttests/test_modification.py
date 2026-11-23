# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2013 Yorik van Havre <yorik@uncreated.net>              *
# *   Copyright (c) 2019 Eliud Cabrera Castillo <e.cabrera-castillo@tum.de> *
# *   Copyright (c) 2025 FreeCAD Project Association                        *
# *                                                                         *
# *   This file is part of the FreeCAD CAx development system.              *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful,            *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with FreeCAD; if not, write to the Free Software        *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

"""Unit tests for the Draft Workbench, object modification tests."""

## @package test_modification
# \ingroup drafttests
# \brief Unit tests for the Draft Workbench, object modification tests.

## \addtogroup drafttests
# @{

import math

import FreeCAD as App
import Part
import Draft
from FreeCAD import Vector
from drafttests import auxiliary as aux
from drafttests import test_base
from draftutils import utils
from draftutils.messages import _msg


class DraftModification(test_base.DraftTestCaseDoc):
    """Test Draft modification tools."""

    def test_trimex_unsupported_reason_compatibility(self):
        """The legacy subobjects argument remains accepted."""
        line = Draft.make_line(Vector(), Vector(1, 0, 0))
        self.doc.recompute()
        self.assertIsNone(utils.get_trimex_unsupported_reason(line, []))

    def test_move(self):
        """Create a line and move it."""
        operation = "Draft Move"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 2, 0)
        b = Vector(2, 2, 0)
        _msg("  Line")
        _msg("  a={0}, b={1}".format(a, b))
        obj = Draft.make_line(a, b)
        self.doc.recompute()

        c = Vector(3, 1, 0)
        _msg("  Translation vector")
        _msg("  c={}".format(c))
        Draft.move(obj, c)
        self.doc.recompute()
        self.assertTrue(obj.Start.isEqual(Vector(3, 3, 0), 1e-6), "'{}' failed".format(operation))

    def test_copy(self):
        """Create a line, then copy and move it."""
        operation = "Draft Move with copy"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 3, 0)
        b = Vector(2, 3, 0)
        _msg("  Line")
        _msg("  a={0}, b={1}".format(a, b))
        line = Draft.make_line(a, b)

        c = Vector(2, 2, 0)
        _msg("  Translation vector (copy)")
        _msg("  c={}".format(c))
        obj = Draft.move(line, c, copy=True)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_rotate(self):
        """Create a line, then rotate it."""
        operation = "Draft Rotate"
        _msg("  Test '{}'".format(operation))
        a = Vector(1, 1, 0)
        b = Vector(3, 1, 0)
        _msg("  Line")
        _msg("  a={0}, b={1}".format(a, b))
        obj = Draft.make_line(a, b)
        self.doc.recompute()

        c = Vector(-1, 1, 0)
        rot = 90
        _msg("  Rotation")
        _msg("  angle={} degrees".format(rot))
        Draft.rotate(obj, rot)
        self.doc.recompute()
        self.assertTrue(obj.Start.isEqual(c, 1e-6), "'{}' failed".format(operation))

    def test_process_subselection_accepts_only_wires(self):
        """Subelement modifiers process Draft wires and skip other objects."""

        class SelectionObject:
            def __init__(self, target, name):
                self.target = target
                self.Name = name

            def getSubObject(self, sub, mode):
                return self.target if mode == 1 else App.Placement()

        class Selection:
            def __init__(self, target, name, sub):
                self.Object = SelectionObject(target, name)
                self.SubElementNames = [sub]

        unsupported = Draft.make_rectangle(10, 10)
        supported = Draft.make_wire([Vector(), Vector(1, 0, 0)])
        selections = [
            Selection(unsupported, unsupported.Name, "Edge1"),
            Selection(supported, supported.Name, "Vertex1"),
        ]

        data_list, selection_info = utils._modifiers_process_subselection(selections, False)

        self.assertEqual(len(data_list), 1)
        self.assertIs(data_list[0][0], supported)
        self.assertEqual(selection_info, [("", supported.Name, "Vertex1")])

    def test_offset_open(self):
        """Create an open wire, then produce an offset copy."""
        operation = "Draft Offset"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 2, 0)
        b = Vector(2, 4, 0)
        c = Vector(5, 2, 0)
        _msg("  Open wire")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  c={0}".format(c))
        wire = Draft.make_wire([a, b, c])
        self.doc.recompute()

        offset = Vector(-1, 1, 0)
        _msg("  Offset")
        _msg("  vector={}".format(offset))
        obj = Draft.offset(wire, offset, copy=True)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_offset_bspline_occ(self):
        """The OCC option is ignored for a BSpline, which is offset by its points."""
        # Regression test for:
        # https://github.com/FreeCAD/FreeCAD/issues/17429
        points = [Vector(0, 0, 0), Vector(10, 5, 0), Vector(20, 0, 0)]
        spline = Draft.make_bspline(points)
        self.doc.recompute()

        new_points = [point.add(Vector(0, 1, 0)) for point in points]
        copy = Draft.offset(spline, new_points, copy=True, occ=True)
        self.doc.recompute()
        self.assertEqual(utils.get_type(copy), "BSpline")
        for vec_copy, vec in zip(copy.Points, new_points):
            self.assertTrue(vec_copy.isEqual(vec, 1e-6))

    def test_offset_closed_with_reversed_edge(self):
        """Create a closed wire with a reversed edge, then produce an offset copy."""
        # Regression test for:
        # https://github.com/FreeCAD/FreeCAD/pull/5496
        operation = "Draft Offset"
        _msg("  Test '{}'".format(operation))
        _msg("  Closed wire with reversed edge")
        a = Vector(0, 0, 0)
        b = Vector(10, 0, 0)
        c = Vector(10, 4, 0)
        d = Vector(0, 4, 0)
        edges = [Part.makeLine(a, b), Part.makeLine(b, c), Part.makeLine(c, d), Part.makeLine(a, d)]
        wire = Part.Wire(edges)
        obj = self.doc.addObject("Part::Feature")
        obj.Shape = wire

        offset = Vector(0, -1, 0)
        new = Draft.offset(obj, offset, copy=True)
        self.assertTrue(len(new.Points) == 4, "'{}' failed".format(operation))

    def test_offset_bspline_with_placement(self):
        """Offset copies of a moved BSpline are made where the BSpline is."""
        points = [Vector(0, 0, 0), Vector(10, 5, 0), Vector(20, 0, 0)]
        place = App.Placement(Vector(1, 2, 3), App.Rotation(Vector(1, 0, 0), 90))
        spline = Draft.make_bspline(points, placement=place)
        self.doc.recompute()

        new_points = [point.add(Vector(0, 1, 0)) for point in points]
        copy = Draft.offset(spline, new_points, copy=True)
        self.doc.recompute()
        self.assertEqual(utils.get_type(copy), "BSpline")
        # An offset in place moves the points within the same placement.
        Draft.offset(spline, new_points, copy=False)
        self.doc.recompute()
        for vec_copy, vec in zip(copy.Shape.Vertexes, spline.Shape.Vertexes):
            self.assertTrue(vec_copy.Point.isEqual(vec.Point, 1e-6))
        self.assertTrue(copy.Shape.Vertexes[0].Point.isEqual(Vector(1, 2, 4), 1e-6))

    def test_offset_circle_occ(self):
        """OCC-style offsets of a circle and an arc, which get their new radius."""
        # Regression test for:
        # https://github.com/FreeCAD/FreeCAD/issues/10435
        place = App.Placement(Vector(1, 2, 3), App.Rotation(Vector(1, 0, 0), 90))
        for radius in (12.0, 8.0):
            msg = "radius={}".format(radius)
            # The OCC-style offset of a circle is the concentric circle
            circle = Draft.make_circle(10, placement=place)
            self.doc.recompute()
            new = Draft.offset(circle, radius, copy=True, occ=True)
            self.doc.recompute()
            self.assertEqual(utils.get_type(new), "Circle", msg)
            self.assertAlmostEqual(new.Radius.Value, radius, 6, msg)
            self.assertTrue(new.Placement.isSame(place, 1e-6), msg)
            # That of an arc goes around it, 2 mm on both sides: two arcs
            # of radius 8 and 12, joined by two half circles of radius 2
            arc = Draft.make_circle(10, placement=place, startangle=0, endangle=90)
            self.doc.recompute()
            new = Draft.offset(arc, radius, copy=True, occ=True)
            self.doc.recompute()
            self.assertTrue(new.Shape.isValid(), msg)
            self.assertTrue(new.Shape.Wires[0].isClosed(), msg)
            self.assertAlmostEqual(new.Shape.Length, 14 * math.pi, 6, msg)
            for vertex in new.Shape.Vertexes:
                distance = vertex.Point.distanceToPlane(place.Base, Vector(0, -1, 0))
                self.assertAlmostEqual(distance, 0, 6, msg)

    def test_offset_line_occ(self):
        """OCC-style offsets of straight lines, which do not define a plane."""
        # Regression test for:
        # https://github.com/FreeCAD/FreeCAD/issues/10435
        start = Vector(1, 2, 3)
        for end, delta, normal in (
            (Vector(11, 2, 3), Vector(0, 2, 0), Vector(0, 0, 1)),
            (Vector(1, 2, 13), Vector(-2, 0, 0), Vector(0, 1, 0)),
        ):
            msg = "end={}".format(end)
            line = Draft.make_line(start, end)
            self.doc.recompute()
            new = Draft.offset(line, delta, copy=True, occ=True)
            self.doc.recompute()
            # Like that of an open wire, it goes around the line, 2 mm on
            # both sides, in the plane of the line and delta: two lines of
            # length 10 joined by two half circles of radius 2
            self.assertTrue(new.Shape.isValid(), msg)
            self.assertTrue(new.Shape.Wires[0].isClosed(), msg)
            self.assertAlmostEqual(new.Shape.Length, 20 + 4 * math.pi, 6, msg)
            face = Part.Face(new.Shape.Wires[0])
            self.assertAlmostEqual(face.Area, 40 + 4 * math.pi, 6, msg)
            for vertex in new.Shape.Vertexes:
                self.assertAlmostEqual(vertex.Point.distanceToPlane(start, normal), 0, 6, msg)
                self.assertAlmostEqual(vertex.Point.distanceToLine(start, end - start), 2, 6, msg)

    def test_offset_occ_failure(self):
        """An OCC-style offset that cannot be made leaves no object."""
        # A wire that is not planar
        points = [Vector(0, 0, 0), Vector(10, 0, 0), Vector(10, 10, 0), Vector(10, 10, 10)]
        wire = Draft.make_wire(points)
        self.doc.recompute()
        count = len(self.doc.Objects)
        self.assertIsNone(Draft.offset(wire, Vector(0, 2, 0), copy=True, occ=True))
        self.assertEqual(len(self.doc.Objects), count)

    def test_offset_rectangle_with_face(self):
        """Create a rectangle with a face, then produce an offset copy."""
        # Regression test for:
        # https://github.com/FreeCAD/FreeCAD/pull/7670
        operation = "Draft Offset"
        _msg("  Test '{}'".format(operation))
        length = 10
        width = 4
        _msg("  Rectangle with face")
        _msg("  length={0}, width={1}".format(length, width))
        rect = Draft.make_rectangle(length, width)
        rect.MakeFace = True
        self.doc.recompute()

        offset = Vector(0, -1, 0)
        _msg("  Offset")
        _msg("  vector={}".format(offset))
        obj = Draft.offset(rect, offset, copy=True)
        self.doc.recompute()
        obj_is_ok = (
            obj.Shape.CenterOfGravity == Vector(5, 2, 0) and obj.Length == 12 and obj.Height == 6
        )
        self.assertTrue(obj_is_ok, "'{}' failed".format(operation))

    def test_offset_polygon_rotated(self):
        """Offset a polygon that does not lie in the XY plane."""
        rotations = [
            App.Rotation(),
            App.Rotation(Vector(1, 0, 0), 90),
            App.Rotation(Vector(1, 0, 0), 180),
        ]
        for rot in rotations:
            for inscribed in (True, False):
                place = App.Placement(Vector(1, 2, 3), rot)
                poly = Draft.make_polygon(6, 10, inscribed=inscribed, placement=place)
                self.doc.recompute()
                # Offset by 1 outwards, perpendicular to the first edge.
                edge = poly.Shape.Edges[0]
                delta = edge.CenterOfMass.sub(place.Base)
                apothem = delta.Length
                delta.normalize()
                for copy in (True, False):
                    new = Draft.offset(poly, delta, copy=copy)
                    self.doc.recompute()
                    edge = new.Shape.Edges[0]
                    msg = "{} inscribed={} copy={}".format(rot.getYawPitchRoll(), inscribed, copy)
                    self.assertAlmostEqual(
                        edge.CenterOfMass.distanceToPoint(place.Base), apothem + 1, 6, msg
                    )
                    self.assertEqual(new.DrawMode, poly.DrawMode)

    def test_offset_wire_with_fillet_in_place(self):
        """Offset in place a wire with fillets, chamfers or subdivisions.

        The Points must be offset like those of a plain wire, the fillets,
        chamfers or subdivisions are then applied once to them.
        """
        open_points = [Vector(0, 0, 0), Vector(10, 0, 0), Vector(10, 10, 0)]
        closed_points = open_points + [Vector(0, 10, 0)]
        props = [("FilletRadius", 2), ("ChamferSize", 2), ("Subdivisions", 2)]
        for points, closed in ((open_points, False), (closed_points, True)):
            for delta in (Vector(0, -1, 0), Vector(0, 1, 0)):
                plain = Draft.make_wire(points, closed=closed)
                self.doc.recompute()
                Draft.offset(plain, delta)
                self.doc.recompute()
                for prop, value in props:
                    msg = "{} closed={} delta={}".format(prop, closed, delta)
                    wire = Draft.make_wire(points, closed=closed)
                    setattr(wire, prop, value)
                    self.doc.recompute()
                    Draft.offset(wire, delta)
                    self.doc.recompute()
                    self.assertEqual(len(wire.Points), len(plain.Points), msg)
                    for point, expected in zip(wire.Points, plain.Points):
                        self.assertTrue(point.isEqual(expected, 1e-6), msg)
                    self.assertEqual(getattr(wire, prop), value, msg)
                    self.assertFalse(wire.Shape.isNull(), msg)

    def test_offset_rectangle_with_fillet(self):
        """Offset a rectangle with fillets or chamfers."""
        from draftgeoutils import offsets

        delta = Vector(0, -1, 0)
        for prop in ("FilletRadius", "ChamferSize"):
            rect = Draft.make_rectangle(10, 4)
            setattr(rect, prop, 1)
            self.doc.recompute()
            # A copy has the exact offset shape
            exact = offsets.offsetWire(rect.Shape, delta)
            new = Draft.offset(rect, delta, copy=True)
            self.doc.recompute()
            self.assertEqual(new.TypeId, "Part::Feature", prop)
            self.assertAlmostEqual(new.Shape.Length, exact.Length, 6, prop)
            # An offset in place changes the size, the corners stay rounded
            Draft.offset(rect, delta)
            self.doc.recompute()
            self.assertAlmostEqual(rect.Length.Value, 12, 6, prop)
            self.assertAlmostEqual(rect.Height.Value, 6, 6, prop)
            self.assertTrue(rect.Placement.Base.isEqual(Vector(-1, -1, 0), 1e-6), prop)
            self.assertEqual(getattr(rect, prop).Value, 1, prop)

    def test_offset_polygon_with_fillet(self):
        """Offset a polygon with fillets or chamfers like a plain polygon."""
        for prop in ("FilletRadius", "ChamferSize"):
            for inscribed in (True, False):
                msg = "{} inscribed={}".format(prop, inscribed)
                plain = Draft.make_polygon(6, 10, inscribed=inscribed)
                poly = Draft.make_polygon(6, 10, inscribed=inscribed)
                setattr(poly, prop, 1)
                self.doc.recompute()
                # Offset by 1 outwards, perpendicular to the first edge.
                edge = plain.Shape.Edges[0]
                delta = edge.CenterOfMass.normalize()
                expected = Draft.offset(plain, delta, copy=True).Radius.Value
                new = Draft.offset(poly, delta, copy=True)
                self.assertAlmostEqual(new.Radius.Value, expected, 6, msg)
                Draft.offset(poly, delta)
                self.assertAlmostEqual(poly.Radius.Value, expected, 6, msg)
                self.assertEqual(getattr(poly, prop).Value, 1, msg)

    def test_trim(self):
        """Trim a line. NOT IMPLEMENTED."""
        operation = "Draft Trimex trim"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(3, 3, 0)

        _msg("  Line")
        _msg("  a={0}, b={1}".format(a, b))
        line = Draft.make_line(a, b)

        c = Vector(2, 2, 0)
        d = Vector(4, 2, 0)
        _msg("  Line 2")
        _msg("  c={0}, d={1}".format(c, d))
        line2 = Draft.make_line(c, d)
        self.doc.recompute()

        obj = aux.fake_function(line, line2)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_extend(self):
        """Extend a line. NOT IMPLEMENTED."""
        operation = "Draft Trimex extend"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(1, 1, 0)
        _msg("  Line")
        _msg("  a={0}, b={1}".format(a, b))
        line = Draft.make_line(a, b)

        c = Vector(2, 2, 0)
        d = Vector(4, 2, 0)
        _msg("  Line 2")
        _msg("  c={0}, d={1}".format(c, d))
        line2 = Draft.make_line(c, d)
        self.doc.recompute()

        obj = aux.fake_function(line, line2)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_join(self):
        """Join two lines into a single Draft Wire."""
        operation = "Draft Join"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        _msg("  Line 1")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  Line 2")
        _msg("  b={0}, c={1}".format(b, c))
        line_1 = Draft.make_line(a, b)
        line_2 = Draft.make_line(b, c)

        # obj = Draft.join_wires([line_1, line_2])  # Multiple wires
        obj = Draft.join_two_wires(line_1, line_2)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_fuse_coplanar(self):
        """Fuse two overlapping coplanar faces into a valid Draft Wire."""
        rect_1 = Draft.make_rectangle(2, 2, face=True)
        rect_2 = Draft.make_rectangle(
            2, 2, placement=App.Placement(Vector(1, 1, 0), App.Rotation()), face=True
        )
        self.doc.recompute()
        obj = Draft.fuse(rect_1, rect_2)
        self.doc.recompute()
        self.assertEqual(utils.get_type(obj), "Wire")
        self.assertNotIn("Invalid", obj.State)
        self.assertAlmostEqual(obj.Shape.Area, 7.0, places=6)

    def test_print_shape_and_compare_objects(self):
        """print_shape and compare_objects print without errors."""
        line_1 = Draft.make_line(Vector(0, 0, 0), Vector(1, 0, 0))
        line_2 = Draft.make_line(Vector(0, 1, 0), Vector(1, 1, 0))
        rect = Draft.make_rectangle(2, 1, face=True)
        self.doc.recompute()
        Draft.print_shape(rect.Shape)
        Draft.print_shape(line_1.Shape)
        Draft.compare_objects(line_1, line_2)
        Draft.compare_objects(line_1, rect)

    def test_scale_filter_move_base(self):
        """Scale filtering of an object with MoveBase must hand over its Wire base."""
        base = Draft.make_wire([Vector(0, 0, 0), Vector(2, 0, 0), Vector(2, 2, 0)])
        obj = self.doc.addObject("Part::FeaturePython", "MoveBaseObject")
        obj.addProperty("App::PropertyLink", "Base", "Test")
        obj.addProperty("App::PropertyBool", "MoveBase", "Test")
        obj.Base = base
        obj.MoveBase = True
        self.doc.recompute()
        self.assertEqual(utils._modifiers_filter_objects([obj], False, scale=True), [base])
        self.assertEqual(utils._modifiers_filter_objects([obj], False, scale=False), [base])

    def test_join_closing_same_direction(self):
        """Join two wires that share both end points and run in the same direction."""
        a = Vector(0, 0, 0)
        b = Vector(4, 0, 0)
        c = Vector(4, 4, 0)
        d = Vector(0, 4, 0)
        e = Vector(-2, 2, 0)
        wire_1 = Draft.make_wire([a, b, c], face=True)
        wire_2 = Draft.make_wire([a, e, d, c], face=True)
        self.doc.recompute()
        self.assertTrue(Draft.join_two_wires(wire_1, wire_2))
        self.assertTrue(wire_1.Closed)
        self.assertEqual(len(wire_1.Points), 5)
        for point, expected in zip(wire_1.Points, [a, b, c, d, e]):
            self.assertTrue(point.isEqual(expected, 1e-7), f"{point} != {expected}")
        self.doc.recompute()
        self.assertTrue(wire_1.Shape.isValid())
        self.assertEqual(len(wire_1.Shape.Faces), 1)
        self.assertAlmostEqual(wire_1.Shape.Area, 20.0, places=6)

    def test_join_wires_chain(self):
        """join_wires returns only the remaining wires when joins need several passes."""
        a = Vector(0, 0, 0)
        b = Vector(4, 0, 0)
        c = Vector(4, 4, 0)
        d = Vector(8, 4, 0)
        line_1 = Draft.make_line(a, b)
        line_2 = Draft.make_line(c, b)
        line_3 = Draft.make_line(c, d)
        self.doc.recompute()
        wires = Draft.join_wires([line_1, line_2, line_3])
        self.assertEqual(len(wires), 1)
        self.assertIs(wires[0], line_1)
        self.assertEqual(line_1.Points, [a, b, c, d])
        self.assertEqual(len(self.doc.Objects), 1)

    def test_join_closed_wire(self):
        """A closed wire has no end points and is not joined."""
        a = Vector(0, 0, 0)
        b = Vector(4, 0, 0)
        c = Vector(4, 4, 0)
        d = Vector(8, 8, 0)
        for closed_first in (True, False):
            closed = Draft.make_wire([a, b, c], closed=True)
            line = Draft.make_line(c, d)
            self.doc.recompute()
            wires = [closed, line] if closed_first else [line, closed]
            self.assertFalse(Draft.join_two_wires(*wires))
            self.assertEqual(len(Draft.join_wires(wires)), 2)
            self.doc.recompute()
            self.assertEqual(closed.Points, [a, b, c])
            self.assertEqual(line.Points, [c, d])
            self.assertTrue(closed.Shape.isValid())

    def test_join_in_inactive_document(self):
        """Joining wires of a document that is not the active one removes the joined
        wire from that document, not an object with the same name in the active one."""
        a = Vector(0, 0, 0)
        b = Vector(4, 0, 0)
        c = Vector(4, 4, 0)
        line_1 = Draft.make_line(a, b)
        line_2 = Draft.make_line(b, c)
        self.doc.recompute()
        other_doc = App.newDocument("DraftJoinOtherDoc")
        try:
            other_1 = Draft.make_line(a, c)
            other_2 = Draft.make_line(a, c)
            self.assertEqual(other_2.Name, line_2.Name)
            App.setActiveDocument(other_doc.Name)
            self.assertTrue(Draft.join_two_wires(line_1, line_2))
            self.assertEqual([obj.Name for obj in self.doc.Objects], [line_1.Name])
            self.assertEqual(line_1.Points, [a, b, c])
            self.assertEqual(
                [obj.Name for obj in other_doc.Objects], [other_1.Name, other_2.Name]
            )
        finally:
            App.closeDocument(other_doc.Name)
            App.setActiveDocument(self.doc.Name)

    def test_split(self):
        """Split a Draft Wire into two Draft Wires."""
        operation = "Draft_Split"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        d = Vector(6, 4, 0)
        _msg("  Wire")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  c={0}, d={1}".format(c, d))
        wire = Draft.make_wire([a, b, c, d])
        self.doc.recompute()

        index = 1
        _msg("  Split at")
        _msg("  p={0}, index={1}".format(b, index))
        obj = Draft.split(wire, b, index)
        # TODO: split needs to be modified so that it returns True or False.
        # Then checking for Wire001 is not needed
        if self.doc.Wire001:
            obj = True
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_split_at_vertex(self):
        """Split a Draft Wire at an inner vertex without duplicating it."""
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        d = Vector(6, 4, 0)
        e = Vector(2, 3, 0)

        def check_points(points, expected):
            self.assertEqual(len(points), len(expected), points)
            for point, exp in zip(points, expected):
                self.assertTrue(point.isEqual(exp, 1e-9), points)

        for index in (1, 2):  # b ends edge 1 and starts edge 2
            wire = Draft.make_wire([a, b, c, d])
            self.doc.recompute()
            new = Draft.split(wire, b, index)
            self.doc.recompute()
            check_points(wire.Points, [a, b])
            check_points(new.Points, [b, c, d])
            # The new wire splits correctly again: its edges match its points.
            newer = Draft.split(new, e, 1)
            self.doc.recompute()
            check_points(new.Points, [b, e])
            check_points(newer.Points, [e, c, d])

    def test_split_at_endpoint(self):
        """Split a Draft Wire at its endpoints should be a no-op."""
        operation = "Draft_Split endpoint"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(4, 0, 0)
        wire = Draft.make_wire([a, b, c])
        self.doc.recompute()
        original_points = list(wire.Points)
        obj_count = len(self.doc.Objects)

        result = Draft.split(wire, a, 1)
        self.assertIsNone(result, "'{}' first endpoint should return None".format(operation))
        self.assertEqual(
            wire.Points, original_points, "'{}' wire should be unchanged".format(operation)
        )
        self.assertEqual(
            len(self.doc.Objects),
            obj_count,
            "'{}' no new object should be created".format(operation),
        )

        result = Draft.split(wire, c, 2)
        self.assertIsNone(result, "'{}' last endpoint should return None".format(operation))
        self.assertEqual(
            wire.Points, original_points, "'{}' wire should be unchanged".format(operation)
        )
        self.assertEqual(
            len(self.doc.Objects),
            obj_count,
            "'{}' no new object should be created".format(operation),
        )

    def test_upgrade(self):
        """Upgrade two Lines into a closed Wire, then draftify it."""
        operation = "Draft Upgrade"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        _msg("  Line 1")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  Line 2")
        _msg("  b={0}, c={1}".format(b, c))
        shape_line_1 = Part.makeLine(a, b)
        shape_line_2 = Part.makeLine(b, c)
        line_1 = self.doc.addObject("Part::Feature")
        line_2 = self.doc.addObject("Part::Feature")
        line_1.Shape = shape_line_1
        line_2.Shape = shape_line_2
        self.doc.recompute()

        # upgrade to wire
        obj = Draft.upgrade([line_1, line_2], delete=True)
        self.doc.recompute()
        s = obj[0][0]
        _msg("  1: Result '{0}' ({1})".format(s.Shape.ShapeType, s.TypeId))
        self.assertTrue(bool(obj[0]), "'{}' failed".format(operation))

        # upgrade to closed wire
        obj2 = Draft.upgrade(obj[0], delete=True)
        self.doc.recompute()
        s2 = obj2[0][0]
        _msg("  2: Result '{0}' ({1})".format(s2.Shape.ShapeType, s2.TypeId))
        self.assertTrue(bool(obj2[0]), "'{}' failed".format(operation))

        # upgrade to face
        obj3 = Draft.upgrade(obj2[0], delete=True)
        self.doc.recompute()
        s3 = obj3[0][0]
        _msg("  3: Result '{0}' ({1})".format(s3.Shape.ShapeType, s3.TypeId))
        self.assertTrue(bool(obj3[0]), "'{}' failed".format(operation))

        # upgrade to Draft_Wire
        Draft.upgrade(obj3[0], delete=True)
        # when draftifying, upgrade doesn't return a new object
        wire = self.doc.ActiveObject
        wire.MakeFace = True  # make test independent of MakeFaceMode parameter
        self.doc.recompute()
        _msg("  4: Result '{0}' ({1})".format(wire.Proxy.Type, wire.TypeId))
        self.assertTrue(bool(wire), "'{}' failed".format(operation))

        # Draft_Wire with face cannot be upgraded
        obj4 = Draft.upgrade(wire, delete=True)
        self.doc.recompute()
        _msg("  The last object cannot be upgraded further")
        self.assertFalse(bool(obj4[0]), "'{}' failed".format(operation))

    def test_downgrade(self):
        """Downgrade a closed Draft Wire into three simple Part Edges."""
        operation = "Draft Downgrade"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        _msg("  Closed wire")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  c={0}, a={1}".format(c, a))
        wire = Draft.make_wire([a, b, c, a])
        wire.MakeFace = True  # make test independent of MakeFaceMode parameter
        self.doc.recompute()

        # downgrade to face
        obj = Draft.downgrade(wire, delete=True)
        self.doc.recompute()
        s = obj[0][0]
        _msg("  1: Result '{0}' ({1})".format(s.Shape.ShapeType, s.TypeId))
        self.assertTrue(bool(obj[0]), "'{}' failed".format(operation))

        # downgrade to wire
        obj2 = Draft.downgrade(obj[0], delete=True)
        self.doc.recompute()
        s2 = obj2[0][0]
        _msg("  2: Result '{0}' ({1})".format(s2.Shape.ShapeType, s2.TypeId))
        self.assertTrue(bool(obj2[0]), "'{}' failed".format(operation))

        # downgrade to edges
        obj3 = Draft.downgrade(obj2[0], delete=True)
        self.doc.recompute()
        s3 = obj3[0][0]
        _msg("  3: Result 3 x '{0}' ({1})".format(s3.Shape.ShapeType, s3.TypeId))
        self.assertTrue(len(obj3[0]) == 3, "'{}' failed".format(operation))

        # edges cannot be downgraded
        obj4 = Draft.downgrade(obj3[0], delete=True)
        self.doc.recompute()
        s4 = obj4[0]
        _msg("  4: Result '{}'".format(s4))
        _msg("  The last objects cannot be downgraded further")
        self.assertFalse(bool(obj4[0]), "'{}' failed".format(operation))

    def test_wire_to_bspline(self):
        """Convert a polyline to BSpline and back."""
        operation = "Draft WireToBSpline"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        _msg("  Wire")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  c={}".format(c))
        wire = Draft.make_wire([a, b, c])

        obj = Draft.make_bspline(wire.Points)
        self.doc.recompute()
        _msg("  1: Result '{0}' ({1})".format(obj.Proxy.Type, obj.TypeId))
        self.assertTrue(obj, "'{}' failed".format(operation))

        obj2 = Draft.make_wire(obj.Points)
        _msg("  2: Result '{0}' ({1})".format(obj2.Proxy.Type, obj2.TypeId))
        self.assertTrue(obj2, "'{}' failed".format(operation))

    def test_shape_2d_view(self):
        """Create a prism and then a 2D projection of it."""
        operation = "Draft Shape2DView"
        _msg("  Test '{}'".format(operation))
        prism = self.doc.addObject("Part::Prism")
        prism.Polygon = 5
        # Rotate the prism 45 degrees around the Y axis
        prism.Placement.Rotation.Axis = Vector(0, 1, 0)
        prism.Placement.Rotation.Angle = 45 * (3.14159 / 180)
        _msg("  Prism")
        _msg("  n_sides={}".format(prism.Polygon))
        _msg("  placement={}".format(prism.Placement))

        direction = Vector(0, 0, 1)
        _msg("  Projection 2D view")
        _msg("  direction={}".format(direction))
        obj = Draft.make_shape_2d_view(prism, direction)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_draft_to_sketch(self):
        """Convert a Draft object to a Sketch and back."""
        operation = "Draft Draft2Sketch"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        _msg("  Wire")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  c={}".format(c))
        wire = Draft.make_wire([a, b, c])
        self.doc.recompute()

        obj = Draft.make_sketch(wire, autoconstraints=True)
        self.doc.recompute()
        _msg("  1: Result '{0}' ({1})".format(obj.Shape.ShapeType, obj.TypeId))
        self.assertTrue(obj, "'{}' failed".format(operation))

        obj2 = Draft.draftify(obj, delete=False)
        self.doc.recompute()
        _msg("  2: Result '{0}' ({1})".format(obj2.Proxy.Type, obj2.TypeId))
        self.assertTrue(obj2, "'{}' failed".format(operation))

    def test_rectangular_array(self):
        """Create a rectangle, and a rectangular array."""
        operation = "Draft OrthoArray"
        _msg("  Test '{}'".format(operation))
        length = 4
        width = 2
        _msg("  Rectangle")
        _msg("  length={0}, width={1}".format(length, width))
        rect = Draft.make_rectangle(length, width)
        self.doc.recompute()

        dir_x = Vector(5, 0, 0)
        dir_y = Vector(0, 4, 0)
        dir_z = Vector(0, 0, 6)
        number_x = 3
        number_y = 4
        number_z = 6
        _msg("  Array")
        _msg("  direction_x={}".format(dir_x))
        _msg("  direction_y={}".format(dir_y))
        _msg("  direction_z={}".format(dir_z))
        _msg("  number_x={0}, number_y={1}, number_z={2}".format(number_x, number_y, number_z))
        obj = Draft.make_ortho_array(rect, dir_x, dir_y, dir_z, number_x, number_y, number_z)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_polar_array(self):
        """Create a rectangle, and a polar array."""
        operation = "Draft PolarArray"
        _msg("  Test '{}'".format(operation))
        length = 4
        width = 2
        _msg("  Rectangle")
        _msg("  length={0}, width={1}".format(length, width))
        rect = Draft.make_rectangle(length, width)
        self.doc.recompute()

        center = Vector(-4, 0, 0)
        angle = 180
        number = 5
        _msg("  Array")
        _msg("  number={0}, polar_angle={1}".format(number, angle))
        _msg("  center={}".format(center))
        obj = Draft.make_polar_array(rect, number, angle, center)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_circular_array(self):
        """Create a rectangle, and a circular array."""
        operation = "Draft CircularArray"
        _msg("  Test '{}'".format(operation))
        length = 4
        width = 2
        _msg("  Rectangle")
        _msg("  length={0}, width={1}".format(length, width))
        rect = Draft.make_rectangle(length, width)
        self.doc.recompute()

        rad_distance = 10
        tan_distance = 8
        axis = Vector(0, 0, 1)
        center = Vector(0, 0, 0)
        number = 3
        symmetry = 1
        _msg("  Array")
        _msg("  radial_distance={0}, " "tangential_distance={1}".format(rad_distance, tan_distance))
        _msg("  number={0}, symmetry={1}".format(number, symmetry))
        _msg("  axis={}".format(axis))
        _msg("  center={}".format(center))
        obj = Draft.make_circular_array(
            rect, rad_distance, tan_distance, number, symmetry, axis, center
        )
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_path_array(self):
        """Create a wire, a polygon, and a path array."""
        operation = "Draft PathArray"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        d = Vector(8, 4, 0)
        _msg("  Wire")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  c={0}, d={1}".format(c, d))
        wire = Draft.make_wire([a, b, c, d])

        n_faces = 3
        radius = 1
        _msg("  Polygon")
        _msg("  n_faces={0}, radius={1}".format(n_faces, radius))
        poly = Draft.make_polygon(n_faces, radius)

        number = 4
        translation = Vector(0, 1, 0)
        subelements = "Edge1"
        align = False
        _msg("  Path Array")
        _msg("  number={}, translation={}".format(number, translation))
        _msg("  subelements={}, align={}".format(subelements, align))
        obj = Draft.make_path_array(poly, wire, number, translation, subelements, align)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_point_array(self):
        """Create a polygon, various point, and a point array."""
        operation = "Draft PointArray"
        _msg("  Test '{}'".format(operation))
        a = Vector(0, 0, 0)
        b = Vector(2, 2, 0)
        c = Vector(2, 4, 0)
        d = Vector(8, 4, 0)
        _msg("  Points")
        _msg("  a={0}, b={1}".format(a, b))
        _msg("  c={0}, d={1}".format(c, d))
        points = [
            Draft.make_point(a),
            Draft.make_point(b),
            Draft.make_point(c),
            Draft.make_point(d),
        ]

        _msg("  Upgrade")
        add, delete = Draft.upgrade(points)
        compound = add[0]

        n_faces = 3
        radius = 1
        _msg("  Polygon")
        _msg("  n_faces={0}, radius={1}".format(n_faces, radius))
        poly = Draft.make_polygon(n_faces, radius)

        _msg("  Point Array")
        obj = Draft.make_point_array(poly, compound)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_clone(self):
        """Create a box, then create a clone of it.

        Test for a bug introduced by changes in attachment code.
        """
        operation = "Draft Clone"
        _msg("  Test '{}'".format(operation))
        box = self.doc.addObject("Part::Box")
        self.doc.recompute()
        _msg("  object: '{0}' ({1})".format(box.Shape.ShapeType, box.TypeId))

        obj = Draft.make_clone(box)
        _msg("  clone: '{0}' ({1})".format(obj.Proxy.Type, obj.TypeId))
        self.assertTrue(obj, "'{}' failed".format(operation))
        self.assertTrue(obj.hasExtension("Part::AttachExtension"), "'{}' failed".format(operation))

    def test_attached_clone_behavior(self):
        """Check if an attached clone behaves correctly.

        Test for https://github.com/FreeCAD/FreeCAD/issues/8771.
        """
        operation = "Check attached Draft Clone behavior"
        _msg("  Test '{}'".format(operation))

        box1 = self.doc.addObject("Part::Box")
        box1.Length = 10
        box2 = self.doc.addObject("Part::Box")
        self.doc.recompute()

        obj = Draft.make_clone(box1)
        obj.MapMode = "ObjectXY"
        obj.AttachmentSupport = [(box2, ("",))]
        self.doc.recompute()

        box1.Length = 1
        self.doc.recompute()

        self.assertTrue(obj.Shape.BoundBox.XLength == 1, "'{}' failed".format(operation))

    def test_draft_to_techdraw(self):
        """Create a solid, and then a DraftView on a TechDraw page."""
        operation = "TechDraw DraftView (relies on Draft code)"
        _msg("  Test '{}'".format(operation))
        prism = self.doc.addObject("Part::Prism")
        prism.Polygon = 5
        # Rotate the prism 45 degrees around the Y axis
        prism.Placement.Rotation.Axis = Vector(0, 1, 0)
        prism.Placement.Rotation.Angle = 45 * (3.14159 / 180)
        _msg("  Prism")
        _msg("  n_sides={}".format(prism.Polygon))
        _msg("  placement={}".format(prism.Placement))

        page = self.doc.addObject("TechDraw::DrawPage")
        _msg("  page={}".format(page.TypeId))
        template = self.doc.addObject("TechDraw::DrawSVGTemplate")
        template.Template = (
            App.getResourceDir()
            + "Mod/TechDraw/Templates/Blank/A3/landscape/A3_blank_landscape.svg"
        )
        page.Template = template
        _msg("  template={}".format(template.TypeId))
        view = self.doc.addObject("TechDraw::DrawViewDraft")
        view.Source = prism
        view.Direction = App.Vector(0, 0, 1)
        page.addView(view)
        _msg("  view={}".format(view.TypeId))
        self.assertTrue(view, "'{}' failed".format(operation))
        self.assertTrue(view in page.OutList, "'{}' failed".format(operation))

    def test_mirror(self):
        """Create a rectangle, then a mirrored shape."""
        operation = "Draft Mirror"
        _msg("  Test '{}'".format(operation))
        length = 4
        width = 2
        _msg("  Rectangle")
        _msg("  length={0}, width={1}".format(length, width))
        rect = Draft.make_rectangle(length, width)
        # self.doc.recompute()

        p1 = Vector(6, -2, 0)
        p2 = Vector(6, 2, 0)
        _msg("  Mirror axis")
        _msg("  p1={}".format(p1))
        _msg("  p2={}".format(p2))
        obj = Draft.mirror(rect, p1, p2)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_stretch(self):
        """Stretch a line. NOT IMPLEMENTED."""
        operation = "Draft Stretch"
        _msg("  Test '{}'".format(operation))
        _msg("  This test requires an object and a selection")
        a = Vector(0, 0, 0)
        b = Vector(1, 1, 0)
        _msg("  Line")
        _msg("  a={0}, b={1}".format(a, b))
        line = Draft.make_line(a, b)
        direction = Vector(4, 1, 0)

        obj = aux.fake_function(line, direction)
        self.assertTrue(obj, "'{}' failed".format(operation))

    def test_scale_part_feature_arcs(self):
        """Create and scale a part feature (arcs)."""
        operation = "Draft Scale part feature (arcs)"
        _msg("  Test '{}'".format(operation))

        base = Vector(3.5, 2.5, 0.0)
        cen = Vector(2.0, 1.0, 0.0)  # center for scaling
        sca = Vector(2.0, 3.0, 1.0)
        ends = [
            Vector(0.0, 0.0, 0.0),
            Vector(4.0, 0.0, 0.0),
            Vector(4.0, 3.0, 0.0),
            Vector(0.0, 3.0, 0.0),
        ]
        mids = [
            Vector(2.0, -0.5, 0.0),
            Vector(4.5, 1.5, 0.0),
            Vector(2.0, 3.5, 0.0),
            Vector(-0.5, 1.5, 0.0),
        ]  # arc midpoints

        shp = Part.Shape(
            [
                Part.Arc(ends[0], mids[0], ends[1]),
                Part.Arc(ends[1], mids[1], ends[2]),
                Part.Arc(ends[2], mids[2], ends[3]),
                Part.Arc(ends[3], mids[3], ends[0]),
            ]
        )
        obj = self.doc.addObject("Part::Feature")
        obj.Shape = shp
        obj.Placement.Base = base
        self.doc.recompute()
        obj = Draft.scale(obj, sca, cen, False)
        self.doc.recompute()

        # check endpoints of arcs:
        newEnds = [
            Vector(5.0, 5.5, 0.0),
            Vector(13.0, 5.5, 0.0),
            Vector(13.0, 14.5, 0.0),
            Vector(5.0, 14.5, 0.0),
        ]
        vrts = obj.Shape.Vertexes
        for i in range(4):
            self.assertTrue(
                vrts[i].Point.isEqual(newEnds[i], 1e-6), "'{}' failed".format(operation)
            )
        # check midpoints of arcs:
        newMids = [
            Vector(9.0, 4.0, 0.0),
            Vector(14.0, 10.0, 0.0),
            Vector(9.0, 16.0, 0.0),
            Vector(4.0, 10.0, 0.0),
        ]
        for i in range(4):
            edge = obj.Shape.Edges[i]
            par = (edge.LastParameter - edge.FirstParameter) / 2.0
            self.assertTrue(
                edge.valueAt(par).isEqual(newMids[i], 1e-6), "'{}' failed".format(operation)
            )

    def test_scale_part_feature_lines(self):
        """Create and scale a part feature (lines)."""
        operation = "Draft Scale part feature (lines)"
        _msg("  Test '{}'".format(operation))

        base = Vector(3.5, 2.5, 0.0)
        cen = Vector(2.0, 1.0, 0.0)  # center for scaling
        sca = Vector(2.0, 3.0, 1.0)
        pts = [
            Vector(0.0, 0.0, 0.0),
            Vector(4.0, 0.0, 0.0),
            Vector(4.0, 3.0, 0.0),
            Vector(0.0, 3.0, 0.0),
        ]

        shp = Part.Shape(
            [
                Part.LineSegment(pts[0], pts[1]),
                Part.LineSegment(pts[1], pts[2]),
                Part.LineSegment(pts[2], pts[3]),
                Part.LineSegment(pts[3], pts[0]),
            ]
        )
        obj = self.doc.addObject("Part::Feature")
        obj.Shape = shp
        obj.Placement.Base = base
        self.doc.recompute()
        obj = Draft.scale(obj, sca, cen, False)
        self.doc.recompute()

        newPts = [
            Vector(5.0, 5.5, 0.0),
            Vector(13.0, 5.5, 0.0),
            Vector(13.0, 14.5, 0.0),
            Vector(5.0, 14.5, 0.0),
        ]
        vrts = obj.Shape.Vertexes
        for i in range(4):
            self.assertTrue(vrts[i].Point.isEqual(newPts[i], 1e-6), "'{}' failed".format(operation))

    def test_scale_rectangle(self):
        """Create and scale a rectangle."""
        operation = "Draft Scale rectangle"
        _msg("  Test '{}'".format(operation))

        base = Vector(3.5, 2.5, 0.0)
        cen = Vector(2.0, 1.0, 0.0)  # center for scaling
        sca = Vector(2.0, 3.0, 1.0)
        len = 4.0
        hgt = 3.0

        obj = Draft.make_rectangle(len, hgt)
        obj.Placement.Base = base
        self.doc.recompute()
        obj = Draft.scale(obj, sca, cen, False)
        self.doc.recompute()

        newBase = Vector(5.0, 5.5, 0.0)
        newLen = 8.0
        newHgt = 9.0
        self.assertTrue(obj.Placement.Base.isEqual(newBase, 1e-6), "'{}' failed".format(operation))
        self.assertAlmostEqual(obj.Length, newLen, delta=1e-6, msg="'{}' failed".format(operation))
        self.assertAlmostEqual(obj.Height, newHgt, delta=1e-6, msg="'{}' failed".format(operation))

    def test_scale_rectangle_mirrored(self):
        """Scale rectangles with mirroring factors or negative sides."""
        cen = Vector(1.0, 2.0, 3.0)
        places = [
            App.Placement(Vector(3.5, 2.5, 0.0), App.Rotation()),
            App.Placement(Vector(1.0, 2.0, 3.0), App.Rotation(Vector(1, 0, 0), 90)),
        ]
        for place in places:
            for length, height in ((4.0, 3.0), (-4.0, 3.0), (4.0, -3.0)):
                for sca in (Vector(-1, 1, 1), Vector(-2, -2, -2), Vector(2, 2, 2)):
                    obj = Draft.make_rectangle(length, height, placement=place)
                    self.doc.recompute()
                    mtx = App.Matrix()
                    mtx.move(-cen)
                    mtx.scale(sca)
                    mtx.move(cen)
                    expected = [mtx.multVec(v.Point) for v in obj.Shape.Vertexes]
                    new = Draft.scale(obj, sca, cen, copy=True)
                    self.doc.recompute()
                    msg = "{} {} {} {}".format(place, length, height, sca)
                    self.assertEqual(utils.get_type(new), "Rectangle", msg)
                    self.assertEqual(len(new.Shape.Vertexes), 4, msg)
                    for vec in new.Shape.Vertexes:
                        self.assertTrue(
                            any(vec.Point.isEqual(exp, 1e-6) for exp in expected), msg
                        )

    def test_scale_spline(self):
        """Create and scale a spline."""
        operation = "Draft Scale spline"
        _msg("  Test '{}'".format(operation))

        base = Vector(3.5, 2.5, 0.0)
        cen = Vector(2.0, 1.0, 0.0)  # center for scaling
        sca = Vector(2.0, 3.0, 1.0)
        pts = [Vector(0.0, 0.0, 0.0), Vector(2.0, 3.0, 0.0), Vector(4.0, 0.0, 0.0)]

        obj = Draft.make_bspline(pts, False)
        obj.Placement.Base = base
        self.doc.recompute()
        obj = Draft.scale(obj, sca, cen, False)
        self.doc.recompute()
        pla = obj.Placement

        newPts = [Vector(5.0, 5.5, 0.0), Vector(9.0, 14.5, 0.0), Vector(13.0, 5.5, 0.0)]
        for i in range(3):
            self.assertTrue(
                pla.multVec(obj.Points[i]).isEqual(newPts[i], 1e-6), "'{}' failed".format(operation)
            )

    def test_scale_wire(self):
        """Create and scale a wire."""
        operation = "Draft Scale wire"
        _msg("  Test '{}'".format(operation))

        base = Vector(3.5, 2.5, 0.0)
        cen = Vector(2.0, 1.0, 0.0)  # center for scaling
        sca = Vector(2.0, 3.0, 1.0)
        pts = [
            Vector(0.0, 0.0, 0.0),
            Vector(4.0, 0.0, 0.0),
            Vector(4.0, 3.0, 0.0),
            Vector(0.0, 3.0, 0.0),
        ]

        obj = Draft.make_wire(pts, True)
        obj.Placement.Base = base
        self.doc.recompute()
        obj = Draft.scale(obj, sca, cen, False)
        self.doc.recompute()

        newPts = [
            Vector(5.0, 5.5, 0.0),
            Vector(13.0, 5.5, 0.0),
            Vector(13.0, 14.5, 0.0),
            Vector(5.0, 14.5, 0.0),
        ]
        vrts = obj.Shape.Vertexes
        for i in range(4):
            self.assertTrue(vrts[i].Point.isEqual(newPts[i], 1e-6), "'{}' failed".format(operation))


## @}

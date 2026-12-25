# SPDX-License-Identifier: LGPL-2.1-or-later

"""Tests for the constraints that SketchObject.split() and trim() give to the new pieces.

The pieces must keep the meaning of the constraints of the original curve: solving the sketch
right after the operation must not move any geometry.
"""

import math
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector


class TestSketchSplitTrimConstraints(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchSplitTrimConstraints")
        self.addCleanup(self._closeDocument)
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def _closeDocument(self):
        if self.doc and self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)

    def _points(self):
        result = []
        for geoId, geo in enumerate(self.sketch.Geometry):
            if isinstance(geo, Part.Point):
                result.append(V(geo.X, geo.Y, geo.Z))
            elif hasattr(geo, "StartPoint"):
                # the end points as the sketch reads them (CCW arcs)
                result.extend((self.sketch.getPoint(geoId, 1), self.sketch.getPoint(geoId, 2)))
            else:
                result.append(geo.value(geo.FirstParameter))
        return result

    def _assertSolveKeepsGeometry(self):
        before = self._points()
        self.assertEqual(self.sketch.solve(), 0)
        self.assertEqual(self.sketch.MalformedConstraints, [])
        after = self._points()
        self.assertEqual(len(before), len(after))
        for a, b in zip(before, after):
            self.assertLess((a - b).Length, 1e-6, "solving moved the geometry")

    def _edgeDistances(self):
        return [
            (c.First, c.Second, c.Value)
            for c in self.sketch.Constraints
            if c.Type == "Distance" and c.FirstPos == 0 and c.SecondPos == 0
        ]

    def testSplitLineKeepsCircleToLineDistance(self):
        self.sketch.addGeometry(Part.LineSegment(V(-10, 0, 0), V(10, 0, 0)))  # 0
        self.sketch.addGeometry(Part.Circle(V(0, 8, 0), V(0, 0, 1), 3))  # 1
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 1, 0, 5.0))
        self.doc.recompute()

        self.sketch.split(0, V(-2, 0, 0))

        self.assertEqual(len(self.sketch.Geometry), 3)
        self.assertEqual(self._edgeDistances(), [(1, 0, 5.0)])
        self._assertSolveKeepsGeometry()
        self.assertAlmostEqual(self.sketch.Geometry[0].StartPoint.x, -10.0)
        self.assertAlmostEqual(self.sketch.Geometry[2].EndPoint.x, 10.0)

    def testSplitArcKeepsArcToLineDistance(self):
        arc = Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 6), 0.3, 2.8)
        self.sketch.addGeometry(arc)  # 0
        self.sketch.addGeometry(Part.LineSegment(V(-10, 9, 0), V(10, 9, 0)))  # 1
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 1, 3.0))
        self.doc.recompute()

        self.sketch.split(0, arc.value(1.5))

        self.assertEqual(self._edgeDistances(), [(0, 1, 3.0)])
        self._assertSolveKeepsGeometry()

    def testSplitArcKeepsArcToCircleDistance(self):
        arc = Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 6), 0.3, 2.8)
        self.sketch.addGeometry(arc)  # 0
        self.sketch.addGeometry(Part.Circle(V(0, 12, 0), V(0, 0, 1), 3))  # 1
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 1, 3.0))
        self.doc.recompute()

        self.sketch.split(0, arc.value(1.5))

        self.assertEqual(self._edgeDistances(), [(0, 1, 3.0)])
        self._assertSolveKeepsGeometry()

    def _splitLineConstrainedToLine(self, constraint, otherLine):
        """Split a horizontal line (geometry 0) that has the constraint with another line."""
        for first, second in ((0, 1), (1, 0)):
            with self.subTest(first=first, second=second):
                self.sketch.deleteAllGeometry()
                self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)))  # 0
                self.sketch.addGeometry(otherLine)  # 1
                self.sketch.addConstraint(Sketcher.Constraint(constraint, first, second))
                self.doc.recompute()

                self.sketch.split(0, V(3, 0, 0))

                self.assertEqual(len(self.sketch.Geometry), 3)
                # once is enough: the two pieces are tangent to each other
                self.assertEqual(
                    [
                        c.Type
                        for c in self.sketch.Constraints
                        if 1 in (c.First, c.Second) and c.FirstPos == 0 and c.SecondPos == 0
                    ],
                    [constraint],
                )
                self._assertSolveKeepsGeometry()
                self.assertEqual(self.sketch.RedundantConstraints, [])

    def testSplitLineKeepsPerpendicularLineThatDoesNotCross(self):
        self._splitLineConstrainedToLine(
            "Perpendicular", Part.LineSegment(V(20, 5, 0), V(20, 15, 0))
        )

    def testSplitLineKeepsCollinearLineThatDoesNotTouch(self):
        self._splitLineConstrainedToLine("Tangent", Part.LineSegment(V(15, 0, 0), V(25, 0, 0)))

    def testSplitLineKeepsPerpendicularOnThePieceThatMeetsTheLine(self):
        for start in (8, 10):  # crossing the right piece, or at its end like a corner
            with self.subTest(start=start):
                self.sketch.deleteAllGeometry()
                self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)))  # 0
                self.sketch.addGeometry(Part.LineSegment(V(start, 0, 0), V(start, 5, 0)))  # 1
                self.sketch.addConstraint(Sketcher.Constraint("Perpendicular", 0, 1))
                self.doc.recompute()

                self.sketch.split(0, V(3, 0, 0))

                left = next(
                    i
                    for i, line in enumerate(self.sketch.Geometry)
                    if (line.StartPoint - V(0, 0, 0)).Length < 1e-6
                )
                self.sketch.delGeometry(left)
                self.assertIn("Perpendicular", [c.Type for c in self.sketch.Constraints])

    def testSplitLineKeepsOverlappingCollinearLine(self):
        self._splitLineConstrainedToLine("Tangent", Part.LineSegment(V(5, 0, 0), V(25, 0, 0)))

    def testTrimArcInTwoKeepsArcToLineDistance(self):
        arc = Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 6), 0.3, 2.8)
        self.sketch.addGeometry(arc)  # 0
        self.sketch.addGeometry(Part.LineSegment(V(-10, 9, 0), V(10, 9, 0)))  # 1
        self.sketch.addGeometry(Part.LineSegment(V(-1, -10, 0), V(-1, 10, 0)))  # 2
        self.sketch.addGeometry(Part.LineSegment(V(1, -10, 0), V(1, 10, 0)))  # 3
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 1, 3.0))
        self.doc.recompute()

        # remove the middle of the arc, between the two vertical lines
        self.sketch.trim(0, arc.value(math.pi / 2))

        self.assertEqual(len(self.sketch.Geometry), 5)
        self.assertEqual(self._edgeDistances(), [(0, 1, 3.0)])
        self._assertSolveKeepsGeometry()

    def testSplitLineKeepsItsLength(self):
        # control: a length is turned into the distance between the outer end points
        self.sketch.addGeometry(Part.LineSegment(V(-10, 0, 0), V(10, 0, 0)))
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 20.0))
        self.doc.recompute()

        self.sketch.split(0, V(-2, 0, 0))

        lengths = [
            (c.First, c.FirstPos, c.Second, c.SecondPos)
            for c in self.sketch.Constraints
            if c.Type == "Distance"
        ]
        self.assertEqual(lengths, [(0, 1, 1, 2)])
        self._assertSolveKeepsGeometry()

    def testSplitArcKeepsTheExpressionsOfItsConstraints(self):
        # The radius and the edge distance move to the first piece: their expressions must move
        # with them, as they do in trim(). The expressions differ from the current values, so
        # only the recompute after the split gives the expected values.
        arc = Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 6), 0.3, 2.8)
        self.sketch.addGeometry(arc)  # 0
        self.sketch.addGeometry(Part.Circle(V(0, 12, 0), V(0, 0, 1), 3))  # 1
        radius = self.sketch.addConstraint(Sketcher.Constraint("Radius", 0, 6.0))
        self.sketch.renameConstraint(radius, "r")
        self.sketch.setExpression(".Constraints.r", "2 mm * 4")
        distance = self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 1, 3.0))
        self.sketch.setExpression("Constraints[%d]" % distance, "1 mm * 2")
        # control: a constraint of another curve, renumbered by the split
        other = self.sketch.addConstraint(Sketcher.Constraint("Radius", 1, 3.0))
        self.sketch.setExpression("Constraints[%d]" % other, "1 mm * 4")

        self.sketch.split(0, arc.value(1.5))
        self.doc.recompute()

        self.assertEqual(len(self.sketch.ExpressionEngine), 3)
        values = {}
        for c in self.sketch.Constraints:
            if c.Type in ("Radius", "Distance"):
                values[(c.Type, c.First, c.Name)] = c.Value
        self.assertEqual(
            values,
            {("Radius", 0, "r"): 8.0, ("Distance", 0, ""): 2.0, ("Radius", 1, ""): 4.0},
        )
        self.assertEqual(self.sketch.solve(), 0)
        self.assertAlmostEqual(self.sketch.Geometry[0].Radius, 8.0)
        self.assertAlmostEqual(self.sketch.Geometry[2].Radius, 8.0)
        self.assertAlmostEqual(self.sketch.Geometry[1].Radius, 4.0)

    def testSplitLineKeepsTheExpressionOfItsLength(self):
        self.sketch.addGeometry(Part.LineSegment(V(-10, 0, 0), V(10, 0, 0)))  # 0
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        length = self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 20.0))
        self.sketch.setExpression("Constraints[%d]" % length, "4 mm * 6")

        self.sketch.split(0, V(-2, 0, 0))
        self.doc.recompute()

        self.assertEqual(len(self.sketch.ExpressionEngine), 1)
        lengths = [c.Value for c in self.sketch.Constraints if c.Type == "Distance"]
        self.assertEqual(lengths, [24.0])
        self.assertEqual(self.sketch.solve(), 0)
        start = self.sketch.Geometry[0].StartPoint
        end = self.sketch.Geometry[1].EndPoint
        self.assertAlmostEqual((end - start).Length, 24.0)

    def _bspline(self):
        poles = [V(-10, 0, 0), V(-5, 6, 0), V(0, 6, 0), V(5, 6, 0), V(10, 0, 0)]
        curve = Part.BSplineCurve()
        curve.buildFromPolesMultsKnots(poles, [4, 1, 4], [0, 0.5, 1], False, 3)
        return curve

    def _trimBSplineStart(self, expose):
        curve = self._bspline()
        self.sketch.addGeometry(curve)  # 0
        self.sketch.addGeometry(Part.LineSegment(V(0, -20, 0), V(0, 20, 0)))  # 1
        if expose:
            self.sketch.exposeInternalGeometry(0)
        self.doc.recompute()

        # remove the part of the spline left of the vertical line
        self.sketch.trim(0, curve.value(curve.parameter(V(-8, 2.5, 0))))

        splines = [g for g in self.sketch.Geometry if isinstance(g, Part.BSplineCurve)]
        self.assertEqual(len(splines), 1)
        self.assertAlmostEqual(splines[0].StartPoint.x, 0.0)
        self.assertLess((splines[0].EndPoint - V(10, 0, 0)).Length, 1e-6)
        self.assertEqual(self.sketch.solve(), 0)

    def testTrimBSplineIsNotCutByItsControlPolygon(self):
        # the circles of the poles must not stop the trim
        self._trimBSplineStart(True)

    def testTrimBSplineWithoutInternalGeometry(self):
        # control
        self._trimBSplineStart(False)

    def testTrimEllipseStopsAtItsAxes(self):
        # unlike the poles of a B-spline, the axes of an ellipse still stop a trim
        self.sketch.addGeometry(Part.Ellipse(V(0, 0, 0), 12, 6))  # 0
        self.sketch.addGeometry(Part.LineSegment(V(5, -20, 0), V(5, 20, 0)))  # 1
        self.sketch.exposeInternalGeometry(0)
        self.doc.recompute()
        internal = len(self.sketch.Geometry) - 2
        majorAxis = [
            c.First
            for c in self.sketch.Constraints
            if c.Type == "InternalAlignment" and c.Second == 0 and c.FirstPos == 0
            and abs(self.sketch.Geometry[c.First].StartPoint.y) < 1e-6
            and abs(self.sketch.Geometry[c.First].EndPoint.y) < 1e-6
        ]
        self.assertEqual(len(majorAxis), 1)

        # remove the piece between the vertical line and the end of the major axis
        self.sketch.trim(0, V(12 * math.cos(0.2), 6 * math.sin(0.2), 0))

        arc = self.sketch.Geometry[0]
        self.assertIsInstance(arc, Part.ArcOfEllipse)
        self.assertLess((arc.StartPoint - V(5, 6 * math.sqrt(1 - (5 / 12) ** 2), 0)).Length, 1e-6)
        self.assertLess((arc.EndPoint - V(12, 0, 0)).Length, 1e-6)
        self.assertEqual(len(self.sketch.Geometry), 2 + internal)
        alignments = [c for c in self.sketch.Constraints if c.Type == "InternalAlignment"]
        self.assertEqual(len(alignments), internal)
        self.assertEqual(self._constraintsBetween(0, majorAxis[0]), [("PointOnObject", 0, 2)])
        self._assertSolveKeepsGeometry()
        self.assertEqual(self.sketch.PartiallyRedundantConstraints, [])

    def _constraintsBetween(self, geoId, otherGeoId):
        return [
            (c.Type, c.First, c.FirstPos)
            for c in self.sketch.Constraints
            if c.Type != "InternalAlignment" and {c.First, c.Second} == {geoId, otherGeoId}
        ]

    def testTrimRotatedArcOfEllipseAtItsMinorAxisHasNoRedundantConstraint(self):
        # The end of the minor axis is already on the curve through the internal alignment: the
        # new end of the arc is kept on the axis, not made coincident with its end point again.
        ellipse = Part.Ellipse(V(0, 0, 0), 12, 6)
        arc = Part.ArcOfEllipse(ellipse, -2.8, 2.8)
        arc.rotate(App.Placement(V(), App.Rotation(V(0, 0, 1), 20)))
        self.sketch.addGeometry(arc)  # 0
        self.sketch.addGeometry(Part.LineSegment(V(5, -20, 0), V(5, 20, 0)))  # 1
        self.sketch.exposeInternalGeometry(0)
        self.doc.recompute()
        minorAxis = [
            c.First
            for c in self.sketch.Constraints
            if c.Type == "InternalAlignment"
            and c.Second == 0
            and isinstance(self.sketch.Geometry[c.First], Part.LineSegment)
            and abs(self.sketch.Geometry[c.First].length() - 12) < 1e-6
        ]
        self.assertEqual(len(minorAxis), 1)
        minorAxisEnds = (
            self.sketch.Geometry[minorAxis[0]].StartPoint,
            self.sketch.Geometry[minorAxis[0]].EndPoint,
        )

        # remove the piece between the end of the minor axis and the end of the arc
        self.sketch.trim(0, arc.value(arc.parameter(V(-11, 2, 0))))

        trimmed = self.sketch.Geometry[0]
        self.assertIsInstance(trimmed, Part.ArcOfEllipse)
        self.assertLess((trimmed.StartPoint - arc.StartPoint).Length, 1e-6)
        # the trim still stops at the end of the minor axis
        self.assertLess(min((trimmed.EndPoint - p).Length for p in minorAxisEnds), 1e-6)
        self.assertEqual(self._constraintsBetween(0, minorAxis[0]), [("PointOnObject", 0, 2)])
        self._assertSolveKeepsGeometry()
        self.assertEqual(self.sketch.RedundantConstraints, [])
        self.assertEqual(self.sketch.PartiallyRedundantConstraints, [])

    def _splitArc(self, arc, splitParameter, recompute=True):
        self.sketch.addGeometry(arc)  # 0
        if recompute:
            self.doc.recompute()
        start = self.sketch.getPoint(0, 1)
        end = self.sketch.getPoint(0, 2)
        cut = arc.value(splitParameter)

        self.sketch.split(0, cut)

        self.assertEqual(len(self.sketch.Geometry), 2)
        self._assertSolveKeepsGeometry()
        self.assertAlmostEqual(
            self.sketch.Geometry[0].length() + self.sketch.Geometry[1].length(), arc.length()
        )
        # the first piece keeps the start point, the second one the end point
        for geoId, pos, point in ((0, 1, start), (0, 2, cut), (1, 1, cut), (1, 2, end)):
            self.assertLess((self.sketch.getPoint(geoId, pos) - point).Length, 1e-6)

    def testSplitClockwiseArcOfCircle(self):
        arc = Part.ArcOfCircle(Part.Circle(V(1, 2, 0), V(0, 0, -1), 5), 0.3, 2.5)
        self._splitArc(arc, 1.2)

    def testSplitClockwiseArcOfEllipse(self):
        arc = Part.ArcOfEllipse(Part.Ellipse(V(0, 0, 0), 6, 3), 0.3, 2.5)
        arc.mirror(V(0, 0, 0), V(1, 0, 0))
        self.assertLess(arc.Axis.z, 0)
        self._splitArc(arc, 1.2)

    def testSplitCounterClockwiseArcOfCircle(self):
        # control
        arc = Part.ArcOfCircle(Part.Circle(V(1, 2, 0), V(0, 0, 1), 5), 0.3, 2.5)
        self._splitArc(arc, 1.2)

    def _clockwiseArcOfHyperbola(self):
        arc = Part.ArcOfHyperbola(Part.Hyperbola(V(0, 0, 0), 5, 2), -1.0, 1.2)
        arc.mirror(V(0, 0, 0), V(1, 0, 0))
        self.assertLess(arc.Axis.z, 0)
        return arc

    def _clockwiseArcOfParabola(self):
        arc = Part.ArcOfParabola(Part.Parabola(V(0, 1, 0), V(0, 0, 0), V(0, 0, 1)), -2, 3)
        arc.mirror(V(0, 0, 0), V(1, 0, 0))
        self.assertLess(arc.Axis.z, 0)
        return arc

    # A solve turns a clockwise arc of hyperbola or parabola counter-clockwise: these split it
    # as it was added.
    def testSplitClockwiseArcOfHyperbola(self):
        arc = self._clockwiseArcOfHyperbola()
        self._splitArc(arc, (arc.FirstParameter + 2 * arc.LastParameter) / 3, recompute=False)

    def testSplitClockwiseArcOfParabola(self):
        arc = self._clockwiseArcOfParabola()
        self._splitArc(arc, (arc.FirstParameter + 2 * arc.LastParameter) / 3, recompute=False)

    def _trimArc(self, arc, cuttingLines, click, recompute=True):
        """Trim arc (geometry 0) at click; its sketch start and end points are fixed by
        coincident points. Returns the GeoIds of the remaining pieces of the arc."""
        self.sketch.addGeometry(arc)  # 0
        start = self.sketch.getPoint(0, 1)
        end = self.sketch.getPoint(0, 2)
        self.sketch.addGeometry(Part.Point(start))  # 1
        self.sketch.addGeometry(Part.Point(end))  # 2
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 1, 0, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 2, 1, 0, 2))
        for geoId in (1, 2):
            self.sketch.addConstraint(Sketcher.Constraint("Block", geoId))
        for line in cuttingLines:
            geoId = self.sketch.addGeometry(line)
            self.sketch.addConstraint(Sketcher.Constraint("Block", geoId))
        if recompute:
            self.doc.recompute()
            self.assertEqual(arc.Axis.z < 0, self.sketch.Geometry[0].Axis.z < 0)

        self.sketch.trim(0, click)

        self._assertSolveKeepsGeometry()
        pieces = [i for i, g in enumerate(self.sketch.Geometry) if g.TypeId == arc.TypeId]
        edge = arc.toShape()
        for geoId in pieces:
            piece = self.sketch.Geometry[geoId]
            for k in range(5):
                point = piece.value(
                    piece.FirstParameter + k * (piece.LastParameter - piece.FirstParameter) / 4
                )
                self.assertLess(edge.distToShape(Part.Vertex(point))[0], 1e-6, "a piece moved")
        return pieces, start, end

    def _assertOnLine(self, point, line):
        self.assertLess(line.toShape().distToShape(Part.Vertex(point))[0], 1e-6)

    def _trimArcInTwo(self, arc, recompute=True):
        # remove the middle of the arc, between the two vertical lines
        lines = [
            Part.LineSegment(V(-1, -10, 0), V(-1, 10, 0)),
            Part.LineSegment(V(1, -10, 0), V(1, 10, 0)),
        ]
        click = arc.value((arc.FirstParameter + arc.LastParameter) / 2)
        pieces, start, end = self._trimArc(arc, lines, click, recompute)

        self.assertEqual(len(pieces), 2)
        # the first piece keeps the start point, the second one the end point
        self.assertLess((self.sketch.getPoint(pieces[0], 1) - start).Length, 1e-6)
        self.assertLess((self.sketch.getPoint(pieces[1], 2) - end).Length, 1e-6)
        startSide = 0 if start.x < 0 else 1
        self._assertOnLine(self.sketch.getPoint(pieces[0], 2), lines[startSide])
        self._assertOnLine(self.sketch.getPoint(pieces[1], 1), lines[1 - startSide])

    def _trimArcEnd(self, arc, atStart):
        # remove the piece between the vertical line and the start or end point
        line = Part.LineSegment(V(0, -10, 0), V(0, 10, 0))
        first, last = arc.FirstParameter, arc.LastParameter
        nearStart = arc.value(last - 0.1 * (last - first) if arc.Axis.z < 0 else first + 0.1 * (last - first))
        nearEnd = arc.value(first + 0.1 * (last - first) if arc.Axis.z < 0 else last - 0.1 * (last - first))
        pieces, start, end = self._trimArc(arc, [line], nearStart if atStart else nearEnd)

        self.assertEqual(pieces, [0])
        if atStart:
            self._assertOnLine(self.sketch.getPoint(0, 1), line)
            self.assertLess((self.sketch.getPoint(0, 2) - end).Length, 1e-6)
        else:
            self.assertLess((self.sketch.getPoint(0, 1) - start).Length, 1e-6)
            self._assertOnLine(self.sketch.getPoint(0, 2), line)

    def _arcOfCircle(self, clockwise):
        arc = Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 6), 0.3, 2.8)
        if clockwise:
            arc.mirror(V(0, 0, 0), V(1, 0, 0))
            self.assertLess(arc.Axis.z, 0)
        return arc

    def _arcOfEllipse(self, clockwise):
        arc = Part.ArcOfEllipse(Part.Ellipse(V(0, 0, 0), 6, 3), 0.3, 2.8)
        if clockwise:
            arc.mirror(V(0, 0, 0), V(1, 0, 0))
            self.assertLess(arc.Axis.z, 0)
        return arc

    def testTrimClockwiseArcOfCircleInTwo(self):
        self._trimArcInTwo(self._arcOfCircle(True))

    def testTrimClockwiseArcOfCircleAtItsStart(self):
        self._trimArcEnd(self._arcOfCircle(True), True)

    def testTrimClockwiseArcOfCircleAtItsEnd(self):
        self._trimArcEnd(self._arcOfCircle(True), False)

    def testTrimClockwiseArcOfEllipseInTwo(self):
        self._trimArcInTwo(self._arcOfEllipse(True))

    def testTrimClockwiseArcOfEllipseAtItsStart(self):
        self._trimArcEnd(self._arcOfEllipse(True), True)

    def testTrimClockwiseArcOfEllipseAtItsEnd(self):
        self._trimArcEnd(self._arcOfEllipse(True), False)

    def testTrimClockwiseArcOfParabolaInTwo(self):
        self._trimArcInTwo(self._clockwiseArcOfParabola(), recompute=False)

    def testTrimCounterClockwiseArcOfCircleInTwo(self):
        # control
        self._trimArcInTwo(self._arcOfCircle(False))

    def testTrimCounterClockwiseArcOfCircleAtItsStart(self):
        # control
        self._trimArcEnd(self._arcOfCircle(False), True)

    def testTrimCounterClockwiseArcOfEllipseAtItsEnd(self):
        # control
        self._trimArcEnd(self._arcOfEllipse(False), False)

    def _trimClosedConic(self, conic, clockwise, xRadius, yRadius):
        """Trim a circle or ellipse centred on the origin (geometry 0), cut by the lines x = 3
        and y = 4, in the corner between the two lines. A clockwise conic (axis -Z) is read by
        the sketch as the counter-clockwise one, so the result is the same for both."""
        self.assertEqual(conic.Axis.z < 0, clockwise)
        self.sketch.addGeometry(conic)  # 0
        self.sketch.addGeometry(Part.LineSegment(V(3, -20, 0), V(3, 20, 0)))  # 1
        self.sketch.addGeometry(Part.LineSegment(V(-20, 4, 0), V(20, 4, 0)))  # 2
        self.sketch.addConstraint(Sketcher.Constraint("Block", 1))
        self.sketch.addConstraint(Sketcher.Constraint("Block", 2))
        self.doc.recompute()
        self.assertEqual(self.sketch.Geometry[0].Axis.z < 0, clockwise)
        click = V(xRadius * math.cos(1.0), yRadius * math.sin(1.0), 0)
        onVerticalLine = V(3, yRadius * math.sqrt(1 - (3 / xRadius) ** 2), 0)
        onHorizontalLine = V(xRadius * math.sqrt(1 - (4 / yRadius) ** 2), 4, 0)

        self.sketch.trim(0, click)

        self.assertEqual(len(self.sketch.Geometry), 3)
        self.assertEqual(self.sketch.solve(), 0)
        arc = self.sketch.Geometry[0]
        self.assertEqual(arc.Axis.z < 0, clockwise)
        self.assertLess(arc.Center.Length, 1e-6)
        # the arc starts on the vertical line and ends on the horizontal one
        self.assertLess((self.sketch.getPoint(0, 1) - onVerticalLine).Length, 1e-6)
        self.assertLess((self.sketch.getPoint(0, 2) - onHorizontalLine).Length, 1e-6)
        self.assertEqual(self._constraintsBetween(0, 1), [("PointOnObject", 0, 1)])
        self.assertEqual(self._constraintsBetween(0, 2), [("PointOnObject", 0, 2)])
        # the corner is removed, the rest of the curve is kept
        edge = arc.toShape()
        self.assertGreater(edge.distToShape(Part.Vertex(click))[0], 1.0)
        for kept in (V(-xRadius, 0, 0), V(0, -yRadius, 0), V(xRadius, 0, 0), V(0, yRadius, 0)):
            self.assertLess(edge.distToShape(Part.Vertex(kept))[0], 1e-6)
        self._assertSolveKeepsGeometry()
        return arc

    def _trimCircle(self, clockwise):
        circle = Part.Circle(V(0, 0, 0), V(0, 0, -1 if clockwise else 1), 10)
        arc = self._trimClosedConic(circle, clockwise, 10, 10)
        self.assertIsInstance(arc, Part.ArcOfCircle)
        self.assertAlmostEqual(arc.Radius, 10.0)

    def _trimEllipse(self, clockwise):
        if clockwise:
            ellipse = Part.Ellipse(V(12, 0, 0), V(0, -8, 0), V(0, 0, 0))
        else:
            ellipse = Part.Ellipse(V(0, 0, 0), 12, 8)
        arc = self._trimClosedConic(ellipse, clockwise, 12, 8)
        self.assertIsInstance(arc, Part.ArcOfEllipse)
        self.assertAlmostEqual(arc.MajorRadius, 12.0)
        self.assertAlmostEqual(arc.MinorRadius, 8.0)

    def testTrimClockwiseCircle(self):
        self._trimCircle(True)

    def testTrimClockwiseEllipse(self):
        self._trimEllipse(True)

    def testTrimCounterClockwiseCircle(self):
        # control
        self._trimCircle(False)

    def testTrimCounterClockwiseEllipse(self):
        # control
        self._trimEllipse(False)

    def _trimLineAtClosedConic(self, conic, line, click, cutPoint):
        """Trim the start of the line (geometry 1) up to the closed conic (geometry 0)."""
        self.sketch.addGeometry(conic)  # 0
        self.sketch.addGeometry(line)  # 1
        self.sketch.addConstraint(Sketcher.Constraint("Block", 0))
        self.doc.recompute()

        self.sketch.trim(1, click)

        self.assertEqual(self._constraintsBetween(0, 1), [("PointOnObject", 1, 1)])
        self._assertSolveKeepsGeometry()
        self.assertLess((self.sketch.getPoint(1, 1) - cutPoint).Length, 1e-6)
        self.doc.recompute()
        self.assertTrue(self.sketch.isValid())

    def testTrimLineWhereCircleStarts(self):
        # A circle has no start point to be coincident with, wherever it is cut. The horizontal
        # line through its center cuts it where its parametrization starts.
        self._trimLineAtClosedConic(
            Part.Circle(V(0, 0, 0), V(0, 0, 1), 5),
            Part.LineSegment(V(0, 0, 0), V(20, 0, 0)),
            V(2, 0, 0),
            V(5, 0, 0),
        )

    def testTrimLineWhereEllipseStarts(self):
        self._trimLineAtClosedConic(
            Part.Ellipse(V(0, 0, 0), 12, 8),
            Part.LineSegment(V(0, 0, 0), V(20, 0, 0)),
            V(2, 0, 0),
            V(12, 0, 0),
        )

    def testTrimLineAwayFromCircleStart(self):
        # control
        self._trimLineAtClosedConic(
            Part.Circle(V(0, 0, 0), V(0, 0, 1), 5),
            Part.LineSegment(V(0, 0, 0), V(0, 20, 0)),
            V(0, 2, 0),
            V(0, 5, 0),
        )

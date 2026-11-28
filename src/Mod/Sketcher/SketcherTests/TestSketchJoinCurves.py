# SPDX-License-Identifier: LGPL-2.1-or-later

"""Tests for the constraints kept by SketchObject.join().

join() replaces the two curves by one B-spline that takes the index of the first curve. The
constraints on the free ends must follow the ends of the spline, constraints of other geometry
must not move, and constraints that no longer apply to the spline must be dropped instead of
being left malformed.
"""

import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector


class TestSketchJoinCurves(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchJoinCurves")
        self.addCleanup(self._closeDocument)
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def _closeDocument(self):
        if self.doc and self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)

    def _line(self, a, b):
        return self.sketch.addGeometry(Part.LineSegment(V(*a), V(*b)))

    def _constraints(self, ctype):
        return [c for c in self.sketch.Constraints if c.Type == ctype]

    def _assertValid(self):
        self.assertEqual(self.sketch.solve(), 0)
        self.assertEqual(self.sketch.MalformedConstraints, [])

    def testFreeEndOfSecondCurveKeepsItsConstraint(self):
        self._line((0, 0, 0), (4, 0, 0))  # 0
        self._line((4, 0, 0), (10, 0, 0))  # 1
        self._line((10, 0, 0), (10, 5, 0))  # 2
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        self.doc.recompute()

        self.sketch.join(0, 2, 1, 1)

        # line 2 is now geometry 1, its start stays on the end of the spline
        self.assertIsInstance(self.sketch.Geometry[0], Part.BSplineCurve)
        coincidents = [(c.First, c.FirstPos, c.Second, c.SecondPos) for c in self._constraints("Coincident")]
        self.assertTrue(
            (0, 2, 1, 1) in coincidents or (1, 1, 0, 2) in coincidents,
            coincidents,
        )
        self._assertValid()

    def testConstraintsOfFollowingGeometryAreNotMoved(self):
        self._line((0, 0, 0), (4, 0, 0))  # 0
        self._line((4, 0, 0), (10, 0, 0))  # 1
        self._line((10, 2, 0), (10, 5, 0))  # 2, renumbered to 1 by the join
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 2, 1, 2, 2, 0.0))
        self.doc.recompute()

        self.sketch.join(0, 2, 1, 1)

        distances = [(c.First, c.FirstPos, c.Second, c.SecondPos) for c in self._constraints("DistanceX")]
        self.assertEqual(distances, [(1, 1, 1, 2)])
        self._assertValid()
        self.assertAlmostEqual(self.sketch.Geometry[1].StartPoint.y, 2.0, places=6)

    def testFreeEndOfFirstCurveFollowsTheSpline(self):
        # join at the start of the first curve: its end becomes the start of the spline
        self._line((4, 0, 0), (0, 0, 0))  # 0, reversed
        self._line((4, 0, 0), (10, 0, 0))  # 1
        self._line((0, 0, 0), (0, 5, 0))  # 2
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, 1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 2, 1))
        self.doc.recompute()

        self.sketch.join(0, 1, 1, 1)

        coincidents = [(c.First, c.FirstPos, c.Second, c.SecondPos) for c in self._constraints("Coincident")]
        self.assertEqual(coincidents, [(0, 1, 1, 1)])
        self._assertValid()
        spline = self.sketch.Geometry[0]
        self.assertAlmostEqual((spline.StartPoint - V(0, 0, 0)).Length, 0.0, places=6)
        self.assertAlmostEqual((spline.EndPoint - V(10, 0, 0)).Length, 0.0, places=6)

    def testEdgeAndJointConstraintsAreDropped(self):
        self._line((0, 0, 0), (4, 0, 0))  # 0
        self._line((4, 0, 0), (10, 3, 0))  # 1
        self._line((4, 0, 0), (4, -5, 0))  # 2, also at the joint
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 2, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 4.0))
        self.doc.recompute()

        self.sketch.join(0, 2, 1, 1)

        self.assertEqual(self._constraints("Horizontal"), [])
        self.assertEqual(self._constraints("Distance"), [])
        self.assertEqual(self._constraints("Coincident"), [])
        self._assertValid()
        spline = self.sketch.Geometry[0]
        self.assertAlmostEqual((spline.EndPoint - V(10, 3, 0)).Length, 0.0, places=6)
        self.assertAlmostEqual((self.sketch.Geometry[1].StartPoint - V(4, 0, 0)).Length, 0.0, places=6)

    def testConicInternalGeometryIsReleased(self):
        arc = Part.ArcOfEllipse(Part.Ellipse(V(0, 0, 0), 12, 6), 0.2, 2.9)
        self.sketch.addGeometry(arc)  # 0
        start = arc.StartPoint
        self._line((start.x, start.y, 0), (start.x, start.y - 5, 0))  # 1
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, 1, 1))
        self.sketch.exposeInternalGeometry(0)
        self.doc.recompute()
        self.assertTrue(self._constraints("InternalAlignment"))

        self.sketch.join(0, 1, 1, 1)

        # the axes and foci of the ellipse stay as construction geometry, no longer aligned
        self.assertIsInstance(self.sketch.Geometry[0], Part.BSplineCurve)
        for c in self._constraints("InternalAlignment"):
            self.assertEqual(c.Second, 0)
            self.assertIsInstance(self.sketch.Geometry[c.First], (Part.Circle, Part.Point))
        self._assertValid()

    def testPointOnFirstCurveIsKept(self):
        self._line((0, 0, 0), (4, 0, 0))  # 0
        self._line((4, 0, 0), (10, 0, 0))  # 1
        self.sketch.addGeometry(Part.Point(V(2, 0, 0)))  # 2
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        self.sketch.addConstraint(Sketcher.Constraint("PointOnObject", 2, 1, 0))
        self.doc.recompute()

        self.sketch.join(0, 2, 1, 1)

        onObject = [(c.First, c.FirstPos, c.Second) for c in self._constraints("PointOnObject")]
        self.assertEqual(onObject, [(1, 1, 0)])
        self._assertValid()

    def testSecondCurveBeforeFirstCurve(self):
        # The GUI passes the curves in selection order, so geoId2 can be the lower index.
        # Deleting it moves the spline down: the construction flag and the exposed control
        # points must go to the spline, not to the geometry that now has the old index.
        self.sketch.addGeometry(Part.LineSegment(V(0, 10, 0), V(5, 10, 0)), True)  # 0
        self._line((0, 0, 0), (4, 0, 0))  # 1
        self._line((4, 0, 0), (10, 0, 0))  # 2
        self.sketch.addGeometry(Part.LineSegment(V(0, 20, 0), V(5, 20, 0)), True)  # 3
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        self.doc.recompute()

        self.sketch.join(2, 1, 1, 2)

        self.assertIsInstance(self.sketch.Geometry[1], Part.BSplineCurve)
        self.assertFalse(self.sketch.getConstruction(1))
        # the old line 3 is geometry 2 now and stays construction
        self.assertIsInstance(self.sketch.Geometry[2], Part.LineSegment)
        self.assertTrue(self.sketch.getConstruction(2))
        self.assertAlmostEqual((self.sketch.Geometry[2].StartPoint - V(0, 20, 0)).Length, 0.0)
        # the control points of the spline are exposed
        poles = [c for c in self._constraints("InternalAlignment") if c.Second == 1]
        self.assertTrue(poles)
        self._assertValid()

    def _joinSplineWithControlPointsAndLine(self, splinePos):
        # A B-spline with its control points and knots shown (as the GUI creates it) is joined
        # at splinePos to a line that continues it. Solving must not change the joined curve.
        spline = Part.BSplineCurve()
        spline.buildFromPoles([V(0, 0, 0), V(2, 4, 0), V(6, 5, 0), V(9, 1, 0), V(12, 3, 0)], False, 3)
        self.sketch.addGeometry(spline)  # 0
        self.sketch.exposeInternalGeometry(0)
        joint = self.sketch.getPoint(0, splinePos)
        lineEnd = joint + V(-4, -3, 0) if splinePos == 1 else joint + V(4, -3, 0)
        line = self._line((joint.x, joint.y, 0), (lineEnd.x, lineEnd.y, 0))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, splinePos, line, 1))
        self.doc.recompute()
        curves = [spline, Part.LineSegment(joint, lineEnd)]

        self.sketch.join(0, splinePos, line, 1)

        self._assertValid()
        joined = [g for g in self.sketch.Geometry if isinstance(g, Part.BSplineCurve)]
        self.assertEqual(len(joined), 1)
        edge = joined[0].toShape()
        for curve in curves:
            for k in range(11):
                point = curve.value(
                    curve.FirstParameter + k * (curve.LastParameter - curve.FirstParameter) / 10
                )
                self.assertLess(edge.distToShape(Part.Vertex(point))[0], 1e-6, "the curve moved")

    def testJoinAtStartOfSplineKeepsItsControlPoints(self):
        # the spline is reversed to be joined at its start: its control points and knots must
        # stay on the same poles and knots of the joined spline
        self._joinSplineWithControlPointsAndLine(1)

    def testJoinAtEndOfSplineKeepsItsControlPoints(self):
        # control
        self._joinSplineWithControlPointsAndLine(2)

    def _spline(self, poles, degree):
        spline = Part.BSplineCurve()
        spline.buildFromPolesMultsKnots(
            [V(*p) for p in poles], [degree + 1, degree + 1], [0, 1], False, degree
        )
        return spline

    def _assertOneControlPointPerPole(self, splineId):
        poles = self.sketch.Geometry[splineId].getPoles()
        matched = []
        for c in self._constraints("InternalAlignment"):
            geo = self.sketch.Geometry[c.First]
            if c.Second != splineId or not isinstance(geo, Part.Circle):
                continue
            distances = [(geo.Location - pole).Length for pole in poles]
            self.assertLess(min(distances), 1e-6, "a control point is not on a pole")
            matched.append(distances.index(min(distances)))
        self.assertEqual(sorted(matched), list(range(len(poles))))

    def _joinSplinesWithControlPoints(self, first, second, joinAtStart, continuity):
        # The first spline has its control points shown. The degree elevation and the C1
        # joint change its poles: each control point must still be on its pole of the joined
        # spline (join() does not solve, so they are checked as join() leaves them).
        self.sketch.addGeometry(first)  # 0
        self.sketch.exposeInternalGeometry(0)
        second = self.sketch.addGeometry(second)
        self.sketch.join(0, 1 if joinAtStart else 2, second, 1, continuity)

        splines = [i for i, g in enumerate(self.sketch.Geometry) if isinstance(g, Part.BSplineCurve)]
        self.assertEqual(len(splines), 1)
        self._assertOneControlPointPerPole(splines[0])
        poles = self.sketch.Geometry[splines[0]].getPoles()
        self._assertValid()
        for before, after in zip(poles, self.sketch.Geometry[splines[0]].getPoles()):
            self.assertLess((after - before).Length, 1e-6, "the curve moved")
        self._assertOneControlPointPerPole(splines[0])

    def testJoinSplinesWithC1ContinuityRealignsControlPoints(self):
        # the pole of the first spline at the joint is not a pole of the C1 joined spline
        first = self._spline([(0, 0, 0), (10, 10, 0), (20, 10, 0), (30, 0, 0)], 3)
        second = self._spline([(30, 0, 0), (40, -10, 0), (50, -10, 0), (60, 0, 0)], 3)
        self._joinSplinesWithControlPoints(first, second, False, 1)

    def testJoinReversedSplineWithC1ContinuityRealignsControlPoints(self):
        first = self._spline([(30, 0, 0), (20, 10, 0), (10, 10, 0), (0, 0, 0)], 3)
        second = self._spline([(30, 0, 0), (40, -10, 0), (50, -10, 0), (60, 0, 0)], 3)
        self._joinSplinesWithControlPoints(first, second, True, 1)

    def testJoinSplineOfLowerDegreeRealignsControlPoints(self):
        # raising the degree of the first spline moves its inner poles
        first = self._spline([(0, 0, 0), (10, 10, 0), (20, 0, 0)], 2)
        second = self._spline([(20, 0, 0), (30, -10, 0), (40, -10, 0), (50, 0, 0)], 3)
        self._joinSplinesWithControlPoints(first, second, False, 0)

    def testJoinReversedSplineOfLowerDegreeRealignsControlPoints(self):
        first = self._spline([(20, 0, 0), (10, 10, 0), (0, 0, 0)], 2)
        second = self._spline([(20, 0, 0), (30, -10, 0), (40, -10, 0), (50, 0, 0)], 3)
        self._joinSplinesWithControlPoints(first, second, True, 0)

    def _joinArcAndLine(self, arc, arcFirst, recompute=True):
        # the sketch end point of the arc (geometry 0) is joined to a line going down from it
        self.sketch.addGeometry(arc)  # 0
        start = self.sketch.getPoint(0, 1)
        end = self.sketch.getPoint(0, 2)
        lineEnd = V(end.x, end.y - 5, 0)
        if arcFirst:
            self._line((end.x, end.y, 0), (lineEnd.x, lineEnd.y, 0))  # 1
            self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        else:
            self._line((lineEnd.x, lineEnd.y, 0), (end.x, end.y, 0))  # 1
            self.sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 0, 2))
        if recompute:
            self.doc.recompute()
        length = arc.length() + 5

        if arcFirst:
            self.sketch.join(0, 2, 1, 1)
            expectedStart, expectedEnd = start, lineEnd
        else:
            self.sketch.join(1, 2, 0, 2)
            expectedStart, expectedEnd = lineEnd, start

        splines = [g for g in self.sketch.Geometry if isinstance(g, Part.BSplineCurve)]
        self.assertEqual(len(splines), 1)
        spline = splines[0]
        self.assertLess((spline.StartPoint - expectedStart).Length, 1e-6)
        self.assertLess((spline.EndPoint - expectedEnd).Length, 1e-6)
        self.assertAlmostEqual(spline.length(), length, places=4)
        self._assertValid()

    def testJoinClockwiseArcOfCircle(self):
        arc = Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, -1), 5), 0.3, 2.5)
        self._joinArcAndLine(arc, True)

    def testJoinLineToClockwiseArcOfCircle(self):
        arc = Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, -1), 5), 0.3, 2.5)
        self._joinArcAndLine(arc, False)

    def testJoinClockwiseArcOfEllipse(self):
        arc = Part.ArcOfEllipse(Part.Ellipse(V(0, 0, 0), 6, 3), 0.3, 2.5)
        arc.mirror(V(0, 0, 0), V(1, 0, 0))
        self.assertLess(arc.Axis.z, 0)
        self._joinArcAndLine(arc, True)

    # A solve turns a clockwise arc of hyperbola or parabola counter-clockwise: these join it as
    # it was added.
    def testJoinClockwiseArcOfHyperbola(self):
        arc = Part.ArcOfHyperbola(Part.Hyperbola(V(0, 0, 0), 5, 2), -1.0, 1.2)
        arc.mirror(V(0, 0, 0), V(1, 0, 0))
        self.assertLess(arc.Axis.z, 0)
        self._joinArcAndLine(arc, True, recompute=False)

    def testJoinLineToClockwiseArcOfParabola(self):
        arc = Part.ArcOfParabola(Part.Parabola(V(0, 1, 0), V(0, 0, 0), V(0, 0, 1)), -2, 3)
        arc.mirror(V(0, 0, 0), V(1, 0, 0))
        self.assertLess(arc.Axis.z, 0)
        self._joinArcAndLine(arc, False, recompute=False)

    def testJoinCounterClockwiseArcOfCircle(self):
        # control
        arc = Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 5), 0.3, 2.5)
        self._joinArcAndLine(arc, True)

    def testJoinRefusesAPositionThatIsNotAnEnd(self):
        # One edge or center position used to pass the check: the curves were joined at other
        # points than the given ones, and the constraints of the wrong ends moved to the spline.
        self._line((0, 0, 0), (4, 0, 0))  # 0
        self._line((4, 0, 0), (10, 0, 0))  # 1
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        self.doc.recompute()

        for pos1, pos2 in ((3, 1), (2, 3), (0, 1), (2, 0)):
            with self.subTest(pos1=pos1, pos2=pos2):
                with self.assertRaises(ValueError):
                    self.sketch.join(0, pos1, 1, pos2)
                self.assertEqual(self.sketch.GeometryCount, 2)
                self.assertIsInstance(self.sketch.Geometry[0], Part.LineSegment)
                self.assertIsInstance(self.sketch.Geometry[1], Part.LineSegment)
                self.assertEqual(len(self.sketch.Constraints), 1)


if __name__ == "__main__":
    unittest.main()

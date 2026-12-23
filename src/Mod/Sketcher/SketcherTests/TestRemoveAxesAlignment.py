# SPDX-License-Identifier: LGPL-2.1-or-later

"""Regression tests for SketchObject.removeAxesAlignment (FreeCAD#9269)."""

import unittest

import FreeCAD as App
import Part
import Sketcher


class TestRemoveAxesAlignment(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("RemoveAxesAlignment")
        self.addCleanup(App.closeDocument, self.doc.Name)
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")

    def _addLine(self, start, end):
        return self.sketch.addGeometry(
            Part.LineSegment(App.Vector(start[0], start[1], 0), App.Vector(end[0], end[1], 0))
        )

    def testNegativeHorizontalDistanceKeepsSolvableLength(self):
        # The line runs right to left, so its horizontal distance is negative.
        line = self._addLine((10, 1), (0, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", line))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", line, 1, line, 2, -10))
        self.assertEqual(self.sketch.solve(), 0)

        self.sketch.removeAxesAlignment([line])

        constraints = self.sketch.Constraints
        self.assertEqual([c.Type for c in constraints], ["Distance"])
        self.assertAlmostEqual(constraints[0].Value, 10.0)
        self.assertEqual(self.sketch.solve(), 0)
        self.assertAlmostEqual(self.sketch.Geometry[line].length(), 10.0)

    def testPointDistanceToOriginIsKept(self):
        # DistanceX/DistanceY of a single point fix its position relative to the origin.
        # Turning them into Distance constraints would constrain the length of the whole
        # line instead (twice, with conflicting values).
        line = self._addLine((10, 1), (0, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", line))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", line, 1, 10))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", line, 1, 1))
        self.assertEqual(self.sketch.solve(), 0)

        self.sketch.removeAxesAlignment([line])

        constraints = self.sketch.Constraints
        self.assertEqual([c.Type for c in constraints], ["DistanceX", "DistanceY"])
        self.assertEqual(self.sketch.solve(), 0)
        self.assertEqual(list(self.sketch.ConflictingConstraints), [])
        start = self.sketch.Geometry[line].StartPoint
        self.assertAlmostEqual(start.x, 10.0)
        self.assertAlmostEqual(start.y, 1.0)
        self.assertAlmostEqual(self.sketch.Geometry[line].length(), 10.0)

    def _assertSolvedWithoutMoving(self, expectedGeometry):
        self.assertEqual(self.sketch.solve(), 0)
        self.assertEqual(list(self.sketch.ConflictingConstraints), [])
        for geo, (start, end) in zip(self.sketch.Geometry, expectedGeometry):
            for point, expected in ((geo.StartPoint, start), (geo.EndPoint, end)):
                self.assertAlmostEqual(point.x, expected[0])
                self.assertAlmostEqual(point.y, expected[1])

    def testDistancesAcrossTheAxisOfUnalignedPointsAreKept(self):
        # The end points of a slanted line are 8 apart horizontally and 6 vertically. Distance
        # constraints of 8 and 6 between the same points would conflict.
        geometry = [((0, 0), (8, 6))]
        line = self._addLine(*geometry[0])
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", line, 1, line, 2, 8))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", line, 1, line, 2, 6))
        self.assertEqual(self.sketch.solve(), 0)

        self.sketch.removeAxesAlignment([line])

        constraints = self.sketch.Constraints
        self.assertEqual([c.Type for c in constraints], ["DistanceX", "DistanceY"])
        self.assertEqual([c.Value for c in constraints], [8, 6])
        self._assertSolvedWithoutMoving(geometry)

    def testZeroDistanceOfUnalignedPointsDoesNotMergeThem(self):
        # The start points are vertically aligned, 10 apart: a Distance of 0 would merge them.
        geometry = [((0, 0), (20, 0)), ((0, 10), (10, 10))]
        first = self._addLine(*geometry[0])
        second = self._addLine(*geometry[1])
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", first))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", first, 1, second, 1, 0))
        self.assertEqual(self.sketch.solve(), 0)

        self.sketch.removeAxesAlignment([first, second])

        types = [c.Type for c in self.sketch.Constraints]
        self.assertEqual(types, ["DistanceX"])
        self._assertSolvedWithoutMoving(geometry)

    def testOnlyDistancesAlongTheirAxisBecomeDistances(self):
        # FreeCAD#9269: the vertical distance between end points that are not above each other,
        # and the horizontal length of a slanted line, are not their true distances.
        geometry = [((0, 0), (0, 5)), ((10, 0), (30, 10)), ((40, 0), (40, 7))]
        vertical = self._addLine(*geometry[0])
        slanted = self._addLine(*geometry[1])
        other = self._addLine(*geometry[2])
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", vertical, 5))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", slanted, 20))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", vertical, 1, slanted, 2, 10))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", other, 1, other, 2, 7))
        self.assertEqual(self.sketch.solve(), 0)

        self.sketch.removeAxesAlignment([vertical, slanted, other])

        constraints = self.sketch.Constraints
        self.assertEqual(
            [c.Type for c in constraints], ["Distance", "DistanceX", "DistanceY", "Distance"]
        )
        self.assertEqual([c.Value for c in constraints], [5, 20, 10, 7])
        self._assertSolvedWithoutMoving(geometry)

    def _addRectangle(self):
        # The constraints 4 to 7 are Horizontal, Horizontal, Vertical, Vertical.
        points = [(0, 0), (10, 0), (10, 5), (0, 5)]
        for i in range(4):
            self._addLine(points[i], points[(i + 1) % 4])
        for i in range(4):
            self.sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 2))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 1))
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 3))
        self.assertEqual(self.sketch.solve(), 0)

    def testRectangleStaysRectangular(self):
        # Regression from upstream #27451: the horizontal and vertical references lost the
        # Perpendicular constraint that keeps their angle.
        self._addRectangle()

        self.sketch.removeAxesAlignment([0, 1, 2, 3])

        types = [c.Type for c in self.sketch.Constraints]
        self.assertEqual(types.count("Parallel"), 2)
        self.assertEqual(types.count("Perpendicular"), 1)
        self.assertNotIn("Horizontal", types)
        self.assertNotIn("Vertical", types)
        self.assertEqual(self.sketch.solve(), 0)

        # Rotate the rectangle: a corner moved off-axis must keep every angle at 90 degrees.
        self.sketch.addConstraint(Sketcher.Constraint("Angle", 0, 0.3))
        self.assertEqual(self.sketch.solve(), 0)
        edges = [g.EndPoint - g.StartPoint for g in self.sketch.Geometry]
        for i in range(4):
            self.assertAlmostEqual(edges[i].dot(edges[(i + 1) % 4]), 0.0, places=6)

    def testHiddenConstraintsStayHidden(self):
        # FreeCAD#34004. The first Horizontal and the first Vertical become the Perpendicular,
        # which is hidden only if both were.
        for hidden, expected in (
            ([], [False, False, False]),
            ([4, 5, 6, 7], [True, True, True]),
            ([4, 7], [False, True, False]),
        ):
            with self.subTest(hidden=hidden):
                self.sketch = self.doc.addObject("Sketcher::SketchObject", "Hidden")
                self._addRectangle()
                for index in hidden:
                    self.sketch.setVisibility(index, False)
                    self.sketch.setVirtualSpace(index, True)

                self.sketch.removeAxesAlignment([0, 1, 2, 3])

                created = self.sketch.Constraints[4:]
                self.assertEqual(
                    [c.Type for c in created], ["Parallel", "Parallel", "Perpendicular"]
                )
                self.assertEqual(['IsVisible="0"' in c.Content for c in created], expected)
                self.assertEqual([c.InVirtualSpace for c in created], expected)

    def testInactiveConstraintsStayInactive(self):
        # The first Horizontal and the Vertical are inactive and their lines are slanted: the
        # new constraints must not enforce them, nor turn the lines that are horizontal.
        for start, end in (((0, 0), (10, 0)), ((0, 10), (10, 10)), ((0, 20), (10, 20))):
            self._addLine(start, end)
        self._addLine((20, 0), (20, 10))
        for index, kind in enumerate(("Horizontal", "Horizontal", "Horizontal", "Vertical")):
            self.sketch.addConstraint(Sketcher.Constraint(kind, index))
        for index in (0, 3):
            self.sketch.setActive(index, False)
        self.assertEqual(self.sketch.solve(), 0)
        self.sketch.moveGeometry(0, 2, App.Vector(10, 4, 0), 0)
        self.sketch.moveGeometry(3, 2, App.Vector(24, 10, 0), 0)
        self.assertEqual(self.sketch.solve(), 0)
        lines = self.sketch.Geometry
        self.assertGreater(abs(lines[0].EndPoint.y - lines[0].StartPoint.y), 1)
        self.assertGreater(abs(lines[3].EndPoint.x - lines[3].StartPoint.x), 1)
        geometry = [
            ((g.StartPoint.x, g.StartPoint.y), (g.EndPoint.x, g.EndPoint.y)) for g in lines
        ]

        self.sketch.removeAxesAlignment([0, 1, 2, 3])

        self.assertEqual(
            [(c.Type, c.First, c.Second, c.IsActive) for c in self.sketch.Constraints],
            [
                ("Parallel", 1, 0, False),
                ("Parallel", 1, 2, True),
                ("Perpendicular", 1, 3, False),
            ],
        )
        self._assertSolvedWithoutMoving(geometry)


if __name__ == "__main__":
    unittest.main()

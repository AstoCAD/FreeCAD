# SPDX-License-Identifier: LGPL-2.1-or-later
"""Complex sections are generated without the GUI.

The aligned pieces are made in a worker thread whose completion is reported by
a Qt signal. Without the GUI there is no event loop to deliver it, so the
section never finished and stayed empty.
"""

import unittest

import FreeCAD
import Part

from .TechDrawTestUtilities import createPageWithSVGTemplate


class DrawComplexSectionAlignedHeadlessTest(unittest.TestCase):
    def setUp(self):
        if FreeCAD.GuiUp:
            # with the gui the section is cut in threads
            self.skipTest("console mode only")
        self.doc = FreeCAD.newDocument("TDComplexSectionAligned")
        self.box = self.doc.addObject("Part::Box", "Box")
        self.page = createPageWithSVGTemplate(self.doc)
        self.view = self.doc.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(self.view)
        self.view.Source = [self.box]
        self.view.Direction = FreeCAD.Vector(0, 0, 1)
        self.doc.recompute()

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def testAlignedSectionUnfoldsProfile(self):
        profile = self.doc.addObject("Part::Feature", "AlignedProfile")
        profile.Shape = Part.makePolygon(
            [FreeCAD.Vector(0.0, 5.0, 5.0),
             FreeCAD.Vector(5.0, 5.0, 5.0),
             FreeCAD.Vector(10.0, 10.0, 5.0)]
        )
        section = self.doc.addObject("TechDraw::DrawComplexSection", "AlignedSection")
        self.page.addView(section)
        section.Source = [self.box]
        section.BaseView = self.view
        section.CuttingToolWireObject = profile
        section.ProjectionStrategy = "Aligned"
        section.Direction = FreeCAD.Vector(0, 1, 0)
        section.SectionNormal = FreeCAD.Vector(0, 1, 0)
        section.ScaleType = "Custom"
        section.Scale = 1.0
        self.doc.recompute()

        edges = section.getVisibleEdges()
        self.assertTrue(edges, "Aligned section did not generate")
        xs = [vertex.Point.x for edge in edges for vertex in edge.Vertexes]
        # Both profile segments cross the box completely: 5 + 5 * sqrt(2) unfolded.
        self.assertAlmostEqual(max(xs) - min(xs), 5.0 + 5.0 * 2.0**0.5, places=2)

    def _alignedStepPoints(self, shape, profilePoints, normal, xDirection):
        """Section shape, seen from the front, and return the drawn vertices (Y up)."""
        source = self.doc.addObject("Part::Feature", "Step")
        source.Shape = shape
        base = self.doc.addObject("TechDraw::DrawViewPart", "FrontView")
        self.page.addView(base)
        base.Source = [source]
        base.Direction = FreeCAD.Vector(0, -1, 0)
        base.XDirection = FreeCAD.Vector(1, 0, 0)
        profile = self.doc.addObject("Part::Feature", "StepProfile")
        profile.Shape = Part.makePolygon(profilePoints)
        section = self.doc.addObject("TechDraw::DrawComplexSection", "StepSection")
        self.page.addView(section)
        section.Source = [source]
        section.BaseView = base
        section.CuttingToolWireObject = profile
        section.ProjectionStrategy = "Aligned"
        section.SectionOrigin = profilePoints[1]
        section.Direction = normal
        section.SectionNormal = normal
        section.XDirection = xDirection
        section.ScaleType = "Custom"
        section.Scale = 1.0
        self.doc.recompute()
        edges = section.getVisibleEdges(True)
        points = [vertex.Point for edge in edges for vertex in edge.Vertexes]
        self.assertTrue(points, "Aligned section did not generate")
        return points

    def _assertSpan(self, values, expected):
        self.assertAlmostEqual(min(values), min(expected), places=3)
        self.assertAlmostEqual(max(values), max(expected), places=3)

    def testPiecesKeepTheirDepthForHorizontalProfile(self):
        """Pieces of different depth stay in place, whichever way the section looks."""
        # 10 deep on the left, 30 deep on the right, both starting at y = 0
        step = Part.makeBox(10, 10, 10).fuse(Part.makeBox(10, 30, 10, FreeCAD.Vector(10, 0, 0)))
        profile = [FreeCAD.Vector(0, 0, 5), FreeCAD.Vector(10, 0, 5), FreeCAD.Vector(20, 0, 2)]
        # the page's Y direction is world Y for the first normal, and -Y for the second
        for normalZ in (1, -1):
            with self.subTest(normalZ=normalZ):
                points = self._alignedStepPoints(
                    step, profile, FreeCAD.Vector(0, 0, normalZ), FreeCAD.Vector(1, 0, 0)
                )
                left = min(point.x for point in points)
                right = max(point.x for point in points)
                self._assertSpan(
                    [point.y for point in points if point.x < left + 0.001], (0, normalZ * 10)
                )
                self._assertSpan(
                    [point.y for point in points if point.x > right - 0.001], (0, normalZ * 30)
                )

    def testPiecesKeepTheirDepthForVerticalProfile(self):
        """The same for a profile that runs up the page."""
        step = Part.makeBox(10, 10, 10).fuse(Part.makeBox(10, 30, 10, FreeCAD.Vector(0, 0, 10)))
        profile = [FreeCAD.Vector(5, 0, 0), FreeCAD.Vector(5, 0, 10), FreeCAD.Vector(2, 0, 20)]
        # the page's X direction is world Y for the first normal, and -Y for the second
        for normalX in (1, -1):
            with self.subTest(normalX=normalX):
                points = self._alignedStepPoints(
                    step, profile, FreeCAD.Vector(normalX, 0, 0), FreeCAD.Vector(0, normalX, 0)
                )
                bottom = min(point.y for point in points)
                top = max(point.y for point in points)
                self._assertSpan(
                    [point.x for point in points if point.y < bottom + 0.001], (0, normalX * 10)
                )
                self._assertSpan(
                    [point.x for point in points if point.y > top - 0.001], (0, normalX * 30)
                )

    def _frontSection(self, shape, profilePoints, strategy="Aligned"):
        """Section shape along a profile in the XY plane, and look at it from the front."""
        source = self.doc.addObject("Part::Feature", "Plate")
        source.Shape = shape
        base = self.doc.addObject("TechDraw::DrawViewPart", "TopView")
        self.page.addView(base)
        base.Source = [source]
        base.Direction = FreeCAD.Vector(0, 0, 1)
        base.XDirection = FreeCAD.Vector(1, 0, 0)
        profile = self.doc.addObject("Part::Feature", "PlateProfile")
        profile.Shape = Part.makePolygon([FreeCAD.Vector(x, y, 10) for x, y in profilePoints])
        section = self.doc.addObject("TechDraw::DrawComplexSection", "PlateSection")
        self.page.addView(section)
        section.Source = [source]
        section.BaseView = base
        section.CuttingToolWireObject = profile
        section.ProjectionStrategy = strategy
        section.SectionOrigin = FreeCAD.Vector(0, 0, 10)
        section.Direction = FreeCAD.Vector(0, -1, 0)
        section.SectionNormal = FreeCAD.Vector(0, -1, 0)
        section.XDirection = FreeCAD.Vector(1, 0, 0)
        section.ScaleType = "Custom"
        section.Scale = 1.0
        self.doc.recompute()
        return section

    def _outlineSpans(self, section):
        """The spans in X that the upper outline of a section covers."""
        ends = [
            sorted((edge.Vertexes[0].Point, edge.Vertexes[-1].Point), key=lambda point: point.x)
            for edge in section.getVisibleEdges(True)
        ]
        self.assertTrue(ends, "Section did not generate")
        top = max(point.y for pair in ends for point in pair)
        spans = []
        for start, end in sorted(
            (first.x, last.x)
            for first, last in ends
            if first.y > top - 0.001 and last.y > top - 0.001 and last.x > first.x + 0.001
        ):
            if spans and start < spans[-1][1] + 0.001:
                spans[-1][1] = max(spans[-1][1], end)
            else:
                spans.append([start, end])
        return spans

    def _assertSpans(self, section, expected):
        spans = self._outlineSpans(section)
        self.assertEqual(len(spans), len(expected), spans)
        for span, expectedSpan in zip(spans, expected):
            self.assertAlmostEqual(span[0], expectedSpan[0], places=2)
            self.assertAlmostEqual(span[1], expectedSpan[1], places=2)

    PLATE = ((-60, -5), (-10, 0), (10, 0), (60, -5))
    PLATE_HALF = 10 + 2525**0.5  # half of the unfolded length of the profile

    def testSegmentInsideHoleShowsTheWallBehindIt(self):
        """The outline does not stop where a segment lies in the middle of a hole."""
        plate = Part.makeBox(120, 60, 20, FreeCAD.Vector(-60, -30, 0))
        round_hole = Part.makeCylinder(20, 20)
        square_hole = Part.makeBox(40, 40, 20, FreeCAD.Vector(-20, -20, 0))
        for name, hole in (("round", round_hole), ("square", square_hole)):
            for strategy in ("Aligned", "NoParallel"):
                with self.subTest(hole=name, strategy=strategy):
                    section = self._frontSection(plate.cut(hole), self.PLATE, strategy)
                    self._assertSpans(section, [(-self.PLATE_HALF, self.PLATE_HALF)])

    def testDetailOfAScaledSectionHasItsOwnScale(self):
        """The scale of the section is not applied to its detail a second time."""
        plate = Part.makeBox(120, 60, 20, FreeCAD.Vector(-60, -30, 0))
        for strategy in ("Aligned", "NoParallel"):
            with self.subTest(strategy=strategy):
                section = self._frontSection(plate, self.PLATE, strategy)
                section.Scale = 0.5
                detail = self.doc.addObject("TechDraw::DrawViewDetail", "Detail")
                self.page.addView(detail)
                detail.BaseView = section
                detail.Direction = section.Direction
                detail.XDirection = section.XDirection
                detail.Radius = 30
                detail.ScaleType = "Custom"
                detail.Scale = 1.0
                self.doc.recompute()
                heights = [
                    vertex.Point.y for edge in detail.getVisibleEdges() for vertex in edge.Vertexes
                ]
                self.assertTrue(heights)
                self.assertAlmostEqual(max(heights) - min(heights), 20, places=3)

    def testSegmentInGapBetweenSolids(self):
        """A gap between two solids stays empty unless something stands behind it."""
        left = Part.makeBox(40, 60, 20, FreeCAD.Vector(-60, -30, 0))
        right = Part.makeBox(40, 60, 20, FreeCAD.Vector(20, -30, 0))
        # the outer segments are oblique and see the solids up to their corners at y = 30
        inner = self.PLATE_HALF - (40 * 50 + 35 * 5) / 2525**0.5
        outer = [(-self.PLATE_HALF, -inner), (inner, self.PLATE_HALF)]

        with self.subTest("nothing behind"):
            section = self._frontSection(Part.makeCompound([left, right]), self.PLATE)
            self._assertSpans(section, outer)
        with self.subTest("post in front"):
            post = Part.makeCylinder(4, 20, FreeCAD.Vector(3, -15, 0))
            section = self._frontSection(Part.makeCompound([left, right, post]), self.PLATE)
            self._assertSpans(section, outer)
        with self.subTest("post behind"):
            post = Part.makeCylinder(4, 20, FreeCAD.Vector(3, 15, 0))
            section = self._frontSection(Part.makeCompound([left, right, post]), self.PLATE)
            self._assertSpans(section, [outer[0], (-1, 7), outer[1]])

    def testSegmentsBeforeAndAfterTheSourceAddNothing(self):
        """The material behind the ends of a profile outside the source is not shown."""
        plate = Part.makeBox(120, 60, 20, FreeCAD.Vector(-60, -30, 0))
        path = ((-80, -50), (-40, -40), (-20, 0), (20, 0), (40, -40), (80, -50))
        section = self._frontSection(plate, path)
        # the segments from (-40, -40) to (40, -40)
        half = 20 + 2000**0.5
        self._assertSpans(section, [(-half, half)])

    def testProfileThatOnlyPassesHoleIsEmpty(self):
        """There is no section when no segment cuts material."""
        plate = Part.makeBox(120, 60, 20, FreeCAD.Vector(-60, -30, 0)).cut(
            Part.makeCylinder(20, 20)
        )
        section = self._frontSection(plate, ((-12, -3), (-4, 0), (4, 0), (12, -3)))
        self.assertIn("Up-to-date", section.State)
        self.assertEqual(section.getVisibleEdges(), [])

    def _offsetStepPoints(self, sourceHeight, profileHeight, viewDirection):
        """Cut the box along a stepped profile and return the drawn vertices."""
        self.box.Placement.Base = FreeCAD.Vector(0, 0, sourceHeight)
        self.view.Direction = viewDirection
        profile = self.doc.addObject("Part::Feature", "OffsetProfile")
        profile.Shape = Part.makePolygon(
            [
                FreeCAD.Vector(-5, 3, profileHeight),
                FreeCAD.Vector(5, 3, profileHeight),
                FreeCAD.Vector(5, 7, profileHeight),
                FreeCAD.Vector(15, 7, profileHeight),
            ]
        )
        section = self.doc.addObject("TechDraw::DrawComplexSection", "OffsetSection")
        self.page.addView(section)
        section.Source = [self.box]
        section.BaseView = self.view
        section.CuttingToolWireObject = profile
        section.ProjectionStrategy = "Offset"
        section.SectionOrigin = FreeCAD.Vector(5, 5, sourceHeight + 5)
        section.Direction = FreeCAD.Vector(0, 1, 0)
        section.SectionNormal = FreeCAD.Vector(0, 1, 0)
        section.XDirection = FreeCAD.Vector(1, 0, 0)
        section.ScaleType = "Custom"
        section.Scale = 1.0
        self.doc.recompute()
        return {
            (round(vertex.Point.x, 4), round(vertex.Point.y, 4))
            for edge in section.getVisibleEdges()
            for vertex in edge.Vertexes
        }

    def testOffsetSectionDoesNotDependOnHeights(self):
        """The profile and the source may lie anywhere along the view direction."""
        corners = {(-5, -5), (-5, 5), (5, -5), (5, 5)}
        # the step of the profile shows in the middle of the box
        step = {(0, -5), (0, 5)}
        for viewZ in (1, -1):
            for sourceHeight, profileHeight in ((0, 5), (0, 50), (0, -50), (100, 105), (100, 0)):
                with self.subTest(
                    viewZ=viewZ, sourceHeight=sourceHeight, profileHeight=profileHeight
                ):
                    points = self._offsetStepPoints(
                        sourceHeight, profileHeight, FreeCAD.Vector(0, 0, viewZ)
                    )
                    self.assertLessEqual(corners | step, points)


if __name__ == "__main__":
    unittest.main()

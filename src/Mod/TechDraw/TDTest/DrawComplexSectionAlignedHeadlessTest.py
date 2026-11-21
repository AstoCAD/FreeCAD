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

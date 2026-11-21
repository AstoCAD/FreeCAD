# SPDX-License-Identifier: LGPL-2.1-or-later
"""A broken-out section that cannot be applied leaves its view intact."""

import unittest

import FreeCAD
import Part
import TechDraw  # noqa: F401

from .TechDrawTestUtilities import createPageWithSVGTemplate


class DrawBrokenOutSectionTest(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("TDBrokenOutSection")
        self.page = createPageWithSVGTemplate(self.doc)
        self.source = self.doc.addObject("Part::Feature", "Source")
        # away from the origin, so that a wrong centring shows
        self.source.Shape = Part.makeBox(20, 20, 40, FreeCAD.Vector(50, -10, 0))

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def _addView(self, typeName):
        view = self.doc.addObject(typeName, "View")
        self.page.addView(view)
        view.Source = [self.source]
        view.Direction = FreeCAD.Vector(0, -1, 0)
        view.XDirection = FreeCAD.Vector(1, 0, 0)
        view.ScaleType = "Custom"
        view.Scale = 1.0
        self.doc.recompute()
        return view

    def _addSection(self, view, outline):
        section = self.doc.addObject("TechDraw::DrawViewBrokenOutSection", "BrokenOutSection")
        section.Outline = outline
        section.Depth = 4.0
        view.BrokenOutSections = [section]
        self.doc.recompute()
        return section

    @staticmethod
    def _points(view):
        return sorted(
            (round(vertex.Point.x, 6), round(vertex.Point.y, 6))
            for edge in view.getVisibleEdges()
            for vertex in edge.Vertexes
        )

    def testRepeatedOutlinePointKeepsViewValid(self):
        """An outline point given twice is skipped instead of failing the view."""
        view = self._addView("TechDraw::DrawViewPart")
        before = len(view.getVisibleEdges())
        self._addSection(
            view,
            [
                FreeCAD.Vector(55, 0, 15),
                FreeCAD.Vector(65, 0, 15),
                FreeCAD.Vector(65, 0, 15),
                FreeCAD.Vector(65, 0, 25),
                FreeCAD.Vector(55, 0, 25),
            ],
        )
        self.assertIn("Up-to-date", view.State)
        self.assertEqual(len(view.getVisibleEdges()), before)

    def testBrokenViewListingASectionKeepsItsGeometry(self):
        """A broken view does not apply broken-out sections; listing one does not move it."""
        view = self._addView("TechDraw::DrawBrokenView")
        before = self._points(view)
        self.assertTrue(before)
        self._addSection(
            view,
            [
                FreeCAD.Vector(55, 0, 15),
                FreeCAD.Vector(65, 0, 15),
                FreeCAD.Vector(65, 0, 25),
                FreeCAD.Vector(55, 0, 25),
            ],
        )
        self.assertIn("Up-to-date", view.State)
        self.assertEqual(self._points(view), before)

    def testAutomaticScaleKeepsViewCentred(self):
        """A view scaled down to fit the page stays centred on its position."""
        if FreeCAD.GuiUp:
            # with the gui the projection runs in a thread
            self.skipTest("console mode only")
        self.source.Shape = Part.makeBox(200, 200, 1000, FreeCAD.Vector(500, -100, 0))
        section = self.doc.addObject("TechDraw::DrawViewBrokenOutSection", "BrokenOutSection")
        section.Outline = [
            FreeCAD.Vector(550, 0, 150),
            FreeCAD.Vector(650, 0, 150),
            FreeCAD.Vector(650, 0, 250),
            FreeCAD.Vector(550, 0, 250),
        ]
        section.Depth = 40.0
        viewBreak = self.doc.addObject("TechDraw::DrawViewBreak", "Break")
        viewBreak.StartPoint = FreeCAD.Vector(500, 0, 400)
        viewBreak.EndPoint = FreeCAD.Vector(500, 0, 600)
        viewBreak.Direction = FreeCAD.Vector(0, 0, 1)
        viewBreak.Gap = 10

        for sections, breaks in (([section], []), ([], [viewBreak])):
            with self.subTest(sections=len(sections), breaks=len(breaks)):
                view = self.doc.addObject("TechDraw::DrawViewPart", "AutomaticView")
                self.page.addView(view)
                view.Source = [self.source]
                view.Direction = FreeCAD.Vector(0, -1, 0)
                view.XDirection = FreeCAD.Vector(1, 0, 0)
                view.BrokenOutSections = sections
                view.Breaks = breaks
                view.ScaleType = "Automatic"
                self.doc.recompute()

                self.assertLess(view.Scale, 1.0)
                points = self._points(view)
                self.assertTrue(points)
                for index in (0, 1):
                    values = [point[index] for point in points]
                    self.assertAlmostEqual(min(values) + max(values), 0.0, places=3)


if __name__ == "__main__":
    unittest.main()

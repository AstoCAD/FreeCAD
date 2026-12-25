#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import tempfile
import unittest

import FreeCAD

from .TechDrawTestUtilities import createPageWithSVGTemplate


class DrawViewScaleTypeTest(unittest.TestCase):
    """Regression test for issue #30186: a symbol-style view (DrawViewSymbol and
    its DraftView / ArchView subclasses) whose ScaleType is set to 'Page' must
    keep that ScaleType across a save/reload cycle instead of reverting to
    'Custom'."""

    def setUp(self):
        self.document = FreeCAD.newDocument("TDScaleType")
        self.page = createPageWithSVGTemplate(self.document)
        self.page.Scale = 0.05
        self.savedFile = None

    def tearDown(self):
        for name in list(FreeCAD.listDocuments().keys()):
            FreeCAD.closeDocument(name)
        if self.savedFile and os.path.exists(self.savedFile):
            os.remove(self.savedFile)

    def _addPageSymbol(self):
        sym = self.document.addObject("TechDraw::DrawViewSymbol", "ScaleSym")
        path = os.path.dirname(os.path.abspath(__file__))
        with open(path + "/TestSymbol.svg", "r", encoding="utf-8") as f:
            sym.Symbol = f.read()
        self.page.addView(sym)
        sym.ScaleType = "Page"
        return sym

    def testScaleTypePageSyncsStoredScale(self):
        """Setting ScaleType to 'Page' must write the page scale into the stored
        Scale property rather than leaving it at the default."""
        sym = self._addPageSymbol()
        self.assertEqual(sym.ScaleType, "Page")
        self.assertAlmostEqual(sym.Scale, self.page.Scale)

    def testScaleTypePagePersistsOnReload(self):
        """ScaleType 'Page' must survive a save / close / reopen cycle (#30186)."""
        self._addPageSymbol()
        self.document.recompute()

        self.savedFile = os.path.join(tempfile.gettempdir(), "td_scaletype_30186.FCStd")
        self.document.saveAs(self.savedFile)
        FreeCAD.closeDocument(self.document.Name)

        reloaded = FreeCAD.openDocument(self.savedFile)
        sym = reloaded.getObject("ScaleSym")
        self.assertEqual(sym.ScaleType, "Page")
        self.assertAlmostEqual(sym.Scale, reloaded.getObject("Page").Scale)

    def testAutomaticScaleOfSectionAndDetail(self):
        """A section or a detail that does not fit the page is scaled down once, like a
        plain view. It was projected again without end, and the program ended."""
        if FreeCAD.GuiUp:
            # with the gui the projection runs in a thread
            self.skipTest("console mode only")
        box = self.document.addObject("Part::Box", "Box")
        box.Length = 1000
        box.Width = 700
        box.Height = 600
        view = self.document.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(view)
        view.Source = [box]
        view.ScaleType = "Automatic"
        self.document.recompute()

        section = self.document.addObject("TechDraw::DrawViewSection", "Section")
        self.page.addView(section)
        section.BaseView = view
        section.Source = [box]
        section.Direction = FreeCAD.Vector(1, 0, 0)
        section.SectionNormal = FreeCAD.Vector(1, 0, 0)
        section.XDirection = FreeCAD.Vector(0, 1, 0)
        section.SectionOrigin = FreeCAD.Vector(500, 350, 300)
        section.Scale = 1.0
        section.ScaleType = "Automatic"

        detail = self.document.addObject("TechDraw::DrawViewDetail", "Detail")
        self.page.addView(detail)
        detail.BaseView = view
        detail.Direction = view.Direction
        detail.XDirection = view.XDirection
        detail.Radius = 400
        detail.Scale = 1.0
        detail.ScaleType = "Automatic"
        self.document.recompute()

        width, height = self.page.PageWidth, self.page.PageHeight
        for item in (section, detail):
            with self.subTest(view=item.Name):
                self.assertIn("Up-to-date", item.State)
                self.assertLess(item.Scale, 1.0)
                bounds = [edge.BoundBox for edge in item.getVisibleEdges()]
                self.assertTrue(bounds)
                # the edges have the size they have on the page
                spanX = max(b.XMax for b in bounds) - min(b.XMin for b in bounds)
                spanY = max(b.YMax for b in bounds) - min(b.YMin for b in bounds)
                self.assertGreater(spanX, width / 5)
                self.assertLessEqual(spanX, width)
                self.assertLessEqual(spanY, height)
                if item == section:
                    self.assertAlmostEqual(spanX, box.Width.Value * item.Scale, 3)
                    self.assertAlmostEqual(spanY, box.Height.Value * item.Scale, 3)
                else:
                    # the circle of the detail is higher than the view
                    self.assertAlmostEqual(spanY, self._height(view) / view.Scale * item.Scale, 3)

    @staticmethod
    def _height(view):
        bounds = [edge.BoundBox for edge in view.getVisibleEdges()]
        return max(b.YMax for b in bounds) - min(b.YMin for b in bounds)


if __name__ == "__main__":
    unittest.main()

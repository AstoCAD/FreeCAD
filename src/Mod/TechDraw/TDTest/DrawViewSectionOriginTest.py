# SPDX-License-Identifier: LGPL-2.1-or-later
"""A section cuts along its whole plane, wherever SectionOrigin lies on it.

The cutting tool was a finite block centred on SectionOrigin, so an origin far to
the side of the source gave a partial cut or none.
"""

import unittest

import FreeCAD
import Part

from .TechDrawTestUtilities import createPageWithSVGTemplate


class DrawViewSectionOriginTest(unittest.TestCase):
    def setUp(self):
        if FreeCAD.GuiUp:
            # with the gui the section is cut in threads
            self.skipTest("console mode only")
        self.doc = FreeCAD.newDocument("TDSectionOrigin")
        self.page = createPageWithSVGTemplate(self.doc)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def _sectionHeight(self, shape, normal, origin):
        source = self.doc.addObject("Part::Feature", "Source")
        source.Shape = shape
        view = self.doc.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(view)
        view.Source = [source]
        view.Direction = FreeCAD.Vector(0, 0, 1)
        section = self.doc.addObject("TechDraw::DrawViewSection", "Section")
        self.page.addView(section)
        section.Source = [source]
        section.BaseView = view
        section.SectionOrigin = origin
        section.SectionNormal = normal
        section.Direction = normal
        section.XDirection = FreeCAD.Vector(0, normal.x, 0)
        section.ScaleType = "Custom"
        section.Scale = 1.0
        self.doc.recompute()
        ys = [vertex.Point.y for edge in section.getVisibleEdges() for vertex in edge.Vertexes]
        self.assertTrue(ys, "Section did not generate")
        return max(ys) - min(ys)

    def testOriginBesideSource(self):
        """The tall half is removed, so the section is as high as the low half."""
        low = Part.makeBox(10, 10, 10)
        for normalX, tallFrom, cutAt in ((1, 5, 4), (-1, 0, 6)):
            shape = low.fuse(Part.makeBox(5, 10, 10, FreeCAD.Vector(tallFrom, 0, 10)))
            # in the middle of the source, partly beside it, and entirely beside it
            for originY in (5, 30, -300):
                with self.subTest(normalX=normalX, originY=originY):
                    height = self._sectionHeight(
                        shape, FreeCAD.Vector(normalX, 0, 0), FreeCAD.Vector(cutAt, originY, 5)
                    )
                    self.assertAlmostEqual(height, 10.0, places=3)


if __name__ == "__main__":
    unittest.main()

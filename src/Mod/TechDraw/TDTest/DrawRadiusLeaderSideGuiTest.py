# SPDX-License-Identifier: LGPL-2.1-or-later
"""The leader of a radius dimension that refers to an arc of the model.

The arc was taken to run the other way on the paper, so the leader could end on the missing part
of the circle. It must be drawn like the one of a dimension that refers to the drawn arc.
"""

from pathlib import Path
import re
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    import Part
    import TechDrawGui
    from PySide import QtCore


@unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
class DrawRadiusLeaderSideGuiTest(unittest.TestCase):
    def setUp(self):
        self.previous_document = App.ActiveDocument.Name if App.ActiveDocument else None
        workbench = Gui.activeWorkbench()
        self.previous_workbench = workbench.name() if workbench else None
        Gui.activateWorkbench("TechDrawWorkbench")
        self.directory = tempfile.TemporaryDirectory(prefix="radius-leader-")
        self.addCleanup(self.directory.cleanup)
        self.doc = App.newDocument("TDRadiusLeaderSide")
        self.addCleanup(self._cleanup)
        self.page = self.doc.addObject("TechDraw::DrawPage", "Page")
        template = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        template.Template = str(Path(__file__).with_name("TestTemplate.svg"))
        self.page.Template = template
        self.page.ViewObject.show()

    def _cleanup(self):
        App.closeDocument(self.doc.Name)
        self._pump(100)
        if self.previous_document and self.previous_document in App.listDocuments():
            App.setActiveDocument(self.previous_document)
        if self.previous_workbench:
            Gui.activateWorkbench(self.previous_workbench)

    @staticmethod
    def _pump(milliseconds=50):
        # A nested loop skips the deleteLater() calls made outside it
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(milliseconds, loop.quit)
        loop.exec_()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)

    def _dimension(self, view, name, model=None):
        dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dimension")
        self.page.addView(dim)
        dim.Type = "Radius"
        dim.MeasureType = "Projected"
        dim.References2D = [(view, name)]
        if model:
            dim.References3D = [model]
        dim.ViewObject.Color = (1.0, 0.0, 0.0)
        return dim

    def _leader(self, dim, place):
        """The numbers in the red paths of the exported page: the dimension is the only red item."""
        dim.X, dim.Y = place
        self.doc.recompute()
        self._pump(200)
        path = Path(self.directory.name) / "page.svg"
        TechDrawGui.exportPageAsSvg(self.page, str(path))
        numbers = []

        def collect(element, stroke):
            stroke = element.get("stroke", stroke)
            if element.tag.endswith("path") and stroke.lower() == "#ff0000":
                numbers.extend(
                    float(value)
                    for value in re.findall(
                        r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", element.get("d", "")
                    )
                )
            for child in element:
                collect(child, stroke)

        collect(ET.parse(path).getroot(), "")
        self.assertTrue(numbers, "no leader")
        return numbers

    def test_leader_like_the_one_of_the_drawn_arc(self):
        fillet = Part.makeBox(40, 40, 10)
        fillet = fillet.makeFillet(
            12,
            [
                edge
                for edge in fillet.Edges
                if edge.BoundBox.ZLength > 9 and edge.BoundBox.XMin > 39 and edge.BoundBox.YMin > 39
            ],
        )
        sector = Part.makeCylinder(15, 10, App.Vector(), App.Vector(0, 0, 1), 270)
        for shape, radius in ((fillet, 12), (sector, 15)):
            for side in (1, -1):
                part = self.doc.addObject("Part::Feature", "Part")
                part.Shape = shape
                view = self.doc.addObject("TechDraw::DrawViewPart", "View")
                self.page.addView(view)
                view.Source = [part]
                view.Direction = App.Vector(0, 0, side)
                view.XDirection = App.Vector(1, 0, 0)
                view.ScaleType, view.Scale = "Custom", 1
                view.X, view.Y = 100, 100
                self.doc.recompute()
                deadline = time.monotonic() + 20
                while not (view.isProjectionReady() and view.getVisibleEdges()):
                    self.assertLess(time.monotonic(), deadline, "The projection did not finish")
                    self._pump()

                def is_arc(edge):
                    return abs(getattr(edge.Curve, "Radius", 0) - radius) < 1e-3

                drawn = next(i for i, e in enumerate(view.getVisibleEdges()) if is_arc(e))
                model = next(
                    i
                    for i, e in enumerate(part.Shape.Edges, 1)
                    if is_arc(e) and abs(e.BoundBox.ZMin - (10 if side > 0 else 0)) < 1e-6
                )
                for place in ((30, 30), (-30, 30), (-30, -30), (30, -30)):
                    with self.subTest(radius=radius, side=side, place=place):
                        leaders = []
                        for references in (
                            ("Edge%d" % drawn, None),
                            ("", (part, "Edge%d" % model)),
                        ):
                            dim = self._dimension(view, *references)
                            leaders.append(self._leader(dim, place))
                            self.doc.removeObject(dim.Name)
                        self.assertEqual(len(leaders[0]), len(leaders[1]))
                        # a hundredth of a millimetre is 0.1
                        for expected, actual in zip(*leaders):
                            self.assertAlmostEqual(actual, expected, delta=0.2)
                self.doc.removeObject(view.Name)
                self.doc.removeObject(part.Name)


if __name__ == "__main__":
    unittest.main()

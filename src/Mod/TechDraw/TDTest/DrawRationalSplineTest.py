# SPDX-License-Identifier: LGPL-2.1-or-later
"""A rational spline is drawn with its weights (#35249)."""

import re
import tempfile
import unittest
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
import Part
import TechDrawGui
from PySide import QtCore

from .TechDrawTestUtilities import createPageWithSVGTemplate


class DrawRationalSplineTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="FreeCADRationalSpline-")
        self.addCleanup(self.directory.cleanup)
        self.doc = App.newDocument("DrawRationalSplineTest")
        self.addCleanup(App.closeDocument, self.doc.Name)
        self.page = createPageWithSVGTemplate(self.doc)

    @staticmethod
    def _onCurve(p0, p1, p2, p3, t):
        s = 1 - t
        return tuple(
            s**3 * a + 3 * s**2 * t * b + 3 * s * t**2 * c + t**3 * d
            for a, b, c, d in zip(p0, p1, p2, p3)
        )

    def _drawnSize(self, shape):
        """Width and height of the only curve that the exported page draws for the shape."""
        feature = self.doc.addObject("Part::Feature", "Shape")
        feature.Shape = shape
        view = self.doc.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(view)
        view.Source = [feature]
        view.Direction = (1, -1, 1)  # seen from above, the view would find the circle itself
        view.ScaleType = "Custom"
        view.Scale = 1
        self.doc.recompute()
        timer = QtCore.QElapsedTimer()
        timer.start()
        while not view.getVisibleEdges() and timer.elapsed() < 10000:  # hidden lines are threaded
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(20, loop.quit)
            loop.exec_()
        self.assertEqual(len(view.getVisibleEdges()), 1)
        Gui.updateGui()
        path = Path(self.directory.name) / (view.Name + ".svg")
        TechDrawGui.exportPageAsSvg(self.page, path.as_posix())
        self.page.removeView(view)

        points = []
        for data in re.findall(r'<path[^>]* d="(M[^"]*C[^"]*)"', path.read_text("utf-8")):
            current = None
            for command, numbers in re.findall(r"([MLC])([^MLCZ]*)", data):
                values = [float(n) for n in re.findall(r"-?[\d.]+(?:e-?\d+)?", numbers)]
                pairs = list(zip(values[::2], values[1::2]))
                if command == "C":
                    for i in range(0, len(pairs), 3):
                        for k in range(1, 33):
                            points.append(self._onCurve(current, *pairs[i : i + 3], k / 32))
                        current = pairs[i + 2]
                else:
                    current = pairs[-1]
        self.assertTrue(points, "the exported page has no curve")
        xs, ys = zip(*points)
        return max(xs) - min(xs), max(ys) - min(ys)

    def testNurbsCircleIsRound(self):
        """A circle converted to NURBS has the same drawing as the circle."""
        circle = Part.makeCircle(20)
        nurbs = circle.toNurbs()
        self.assertTrue(nurbs.Edges[0].Curve.isRational())
        expected = self._drawnSize(circle)
        drawn = self._drawnSize(nurbs)
        self.assertAlmostEqual(drawn[0] / expected[0], 1, 2)
        self.assertAlmostEqual(drawn[1] / expected[1], 1, 2)

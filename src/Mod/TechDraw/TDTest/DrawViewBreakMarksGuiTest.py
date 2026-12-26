# SPDX-License-Identifier: LGPL-2.1-or-later
"""Section lines and detail highlights on a base view with a break.

They were drawn where the view would draw them without the break, 15 to 30 mm beside the place
that they mark. The marks are read from an SVG export, in mm from the centre of the base view.
"""

import math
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
    from PySide import QtCore, QtGui, QtWidgets


V = App.Vector


@unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
class DrawViewBreakMarksGuiTest(unittest.TestCase):
    def setUp(self):
        self.previous_document = App.ActiveDocument.Name if App.ActiveDocument else None
        workbench = Gui.activeWorkbench()
        self.previous_workbench = workbench.name() if workbench else None
        Gui.activateWorkbench("TechDrawWorkbench")
        self.directory = tempfile.TemporaryDirectory(prefix="view-break-marks-")
        self.addCleanup(self.directory.cleanup)
        self.doc = App.newDocument("TDViewBreakMarks")
        self.addCleanup(self._cleanup)
        self.page = self.doc.addObject("TechDraw::DrawPage", "Page")
        template = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        template.Template = str(Path(__file__).with_name("TestTemplate.svg"))
        self.page.Template = template
        self.box = self.doc.addObject("Part::Box", "Box")
        self.box.Length, self.box.Width, self.box.Height = 100, 20, 10

    def _cleanup(self):
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            self._pump(100)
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

    def _finish(self):
        """Recompute, and wait for the projections and the sections."""
        self.doc.recompute()
        views = [obj for obj in self.doc.Objects if obj.isDerivedFrom("TechDraw::DrawViewPart")]
        deadline = time.monotonic() + 20
        while not all(view.isProjectionReady() and view.getVisibleEdges() for view in views):
            self.assertLess(time.monotonic(), deadline, "The projection did not finish")
            self._pump()
        self._pump(300)

    def _view(self, rotation=0, gap=10, scale=1):
        # a subtest that failed leaves its task and its views
        if Gui.Control.activeDialog():
            Gui.ActiveDocument.resetEdit()
            Gui.Control.closeDialog()
            self._pump(100)
        for name in [obj.Name for obj in self.doc.Objects]:
            # a view removes its breaks and its sections
            if name not in ("Page", "Template", "Box", "Profile") and self.doc.getObject(name):
                self.doc.removeObject(name)
        self._pump(100)
        view = self.doc.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(view)
        view.Source = [self.box]
        view.Direction, view.XDirection = V(0, 0, 1), V(1, 0, 0)
        view.ScaleType, view.Scale = "Custom", scale
        view.Rotation = rotation
        view.X, view.Y = 150, 150
        view.ViewObject.IncludeCutLine = True
        view.ViewObject.SectionLineColor = (1.0, 0.0, 0.0)
        view.ViewObject.HighlightLineColor = (0.0, 0.0, 1.0)
        view_break = self.doc.addObject("TechDraw::DrawViewBreak", "Break")
        view_break.StartPoint, view_break.EndPoint = V(30, 0, 0), V(70, 0, 0)
        view_break.Direction = V(1, 0, 0)
        view_break.Gap = gap
        view.Breaks = [view_break]
        self.view = view
        self.page.ViewObject.show()
        return view

    def _section(self, view, origin, normal, type_id="DrawViewSection", profile=None):
        section = self.doc.addObject("TechDraw::" + type_id, "Section")
        self.page.addView(section)
        section.BaseView = view
        section.Source = [self.box]
        if profile:
            section.CuttingToolWireObject = profile
        section.SectionOrigin = origin
        section.SectionNormal = section.Direction = normal
        section.XDirection = V(0, 0, 1).cross(normal)
        section.ScaleType, section.Scale = "Custom", 1
        section.X, section.Y = 60, 60
        return section

    @staticmethod
    def _drawn(view, x, y):
        """The place of a model point in mm from the centre of the view, with Y upwards."""
        gap = view.Breaks[0].Gap.Value
        x += (40 - gap) * min(max((70 - x) / 40, 0), 1)
        point = V(x - (140 - gap) / 2, y - 10, 0) * view.Scale
        return App.Rotation(V(0, 0, 1), view.Rotation).multVec(point)

    def _paths(self, color):
        """The paths of the exported page in this colour: lists of (command, point).

        self.circles gets the (centre, radius) of its circles.
        """
        path = Path(self.directory.name) / "page.svg"
        TechDrawGui.exportPageAsSvg(self.page, str(path))
        root = ET.parse(path).getroot()
        page_height = float(root.get("viewBox").split()[3])
        view = self.view
        number = r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?"
        result = []
        self.circles = []

        def toView(transform, x, y):
            point = transform.multVec(V(x, y, 0)) / 10
            return V(point.x - view.X.Value, page_height / 10 - point.y - view.Y.Value, 0)

        def collect(element, stroke, transform):
            stroke = element.get("stroke", stroke)
            match = re.match(r"matrix\((.*)\)", element.get("transform", ""))
            if match:
                a, b, c, d, e, f = (float(value) for value in re.findall(number, match[1]))
                transform = transform * App.Matrix(a, c, 0, e, b, d, 0, f, 0, 0, 1, 0, 0, 0, 0, 1)
            if element.tag.endswith("path") and stroke.lower() == color:
                points = []
                for command, x, y in re.findall(
                    r"([MLC ])\s*(%s)[ ,](%s)" % (number, number), element.get("d", "")
                ):
                    points.append((command, toView(transform, float(x), float(y))))
                result.append(points)
            elif element.tag.endswith(("circle", "ellipse")) and stroke.lower() == color:
                center = toView(transform, float(element.get("cx")), float(element.get("cy")))
                self.circles.append((center, float(element.get("r") or element.get("rx")) / 10))
            for child in element:
                collect(child, stroke, transform)

        collect(root, "", App.Matrix())
        return result

    def assertPoint(self, actual, expected, tolerance=0.02):
        self.assertLess((actual - expected).Length, tolerance, "%s is not %s" % (actual, expected))

    def testSectionLine(self):
        """The cutting line of a section on either side of the break crosses the drawn place."""
        for rotation, gap, scale in ((0, 10, 1), (0, 0, 2), (30, 10, 2), (30, 0, 1)):
            with self.subTest(rotation=rotation, gap=gap, scale=scale):
                view = self._view(rotation, gap, scale)
                for x in (10, 90):
                    section = self._section(view, V(x, 10, 5), V(1, 0, 0))
                    self._finish()
                    lines = [
                        (points[0][1], points[1][1])
                        for points in self._paths("#ff0000")
                        if len(points) == 2
                    ]
                    self.assertTrue(lines, "no section line")
                    start, end = max(lines, key=lambda line: (line[1] - line[0]).Length)
                    self.assertGreater((end - start).Length, 20 * scale)
                    place = self._drawn(view, x, 10)
                    self.assertAlmostEqual(place.distanceToLine(start, end - start), 0, delta=0.02)
                    self.doc.removeObject(section.Name)

    def testComplexSectionLine(self):
        """The corners of a stepped section line are at the drawn places."""
        corners = [V(10, -5, 5), V(10, 10, 5), V(90, 10, 5), V(90, 25, 5)]
        profile = self.doc.addObject("Part::Feature", "Profile")
        profile.Shape = Part.makePolygon(corners)
        for rotation, gap in ((0, 10), (30, 0)):
            with self.subTest(rotation=rotation, gap=gap):
                view = self._view(rotation, gap)
                section = self._section(
                    view, V(50, 10, 5), V(1, 0, 0), "DrawComplexSection", profile
                )
                self._finish()
                points = [point for path in self._paths("#ff0000") for _, point in path]
                self.assertTrue(points, "no section line")
                for corner in corners[1:3]:
                    place = self._drawn(view, corner.x, corner.y)
                    self.assertPoint(min(points, key=lambda p: (p - place).Length), place)

    def testSlopedSectionLine(self):
        """A sloped section line changes its direction at both ends of the break."""
        ends = [V(10, -5, 5), V(90, 25, 5)]
        profile = self.doc.addObject("Part::Feature", "Profile")
        profile.Shape = Part.makePolygon(ends)
        view = self._view()
        normal = V(3, -8, 0).normalize()
        self._section(view, V(50, 10, 5), normal, "DrawComplexSection", profile)
        self._finish()
        points = [point for path in self._paths("#ff0000") for _, point in path]
        self.assertTrue(points, "no section line")
        for x, y in ((30, 2.5), (70, 17.5)):
            place = self._drawn(view, x, y)
            self.assertPoint(min(points, key=lambda p: (p - place).Length), place)

    def testChamferLabel(self):
        """The angle in the label is the one of the model, also if the page is not updated."""
        for keep_updated in (True, False):
            for command, angle in (
                ("TechDraw_ExtensionCreateHorizChamferDimension", "11"),
                ("TechDraw_ExtensionCreateVertChamferDimension", "79"),
            ):
                with self.subTest(keep_updated=keep_updated, command=command):
                    self.page.KeepUpdated = True
                    view = self._view()
                    self._finish()
                    vertices = [
                        view.getVertexByIndex(index).Point
                        for index in range(len(view.getVisibleVertexes()))
                    ]
                    names = [
                        "Vertex%d" % vertices.index(pick(vertices, key=lambda p: p.x + p.y))
                        for pick in (min, max)
                    ]
                    self.page.KeepUpdated = keep_updated
                    known = {item.Name for item in self.doc.Objects}
                    Gui.Selection.clearSelection()
                    for name in names:
                        Gui.Selection.addSelection(self.doc.Name, view.Name, name)
                    Gui.runCommand(command)
                    self._pump(200)
                    (dim,) = (item for item in self.doc.Objects if item.Name not in known)
                    self.assertTrue(dim.FormatSpec.endswith(" x%s\u00b0" % angle), dim.FormatSpec)
        self.page.KeepUpdated = True

    def _detail(self, view, x):
        """A detail whose anchor is the model point (x, 10): a point of the unbroken view."""
        detail = self.doc.addObject("TechDraw::DrawViewDetail", "Detail")
        self.page.addView(detail)
        detail.BaseView = view
        detail.Source = [self.box]
        detail.Direction, detail.XDirection = V(0, 0, 1), V(1, 0, 0)
        detail.AnchorPoint = App.Rotation(V(0, 0, 1), view.Rotation).multVec(V(x - 50, 0, 0))
        detail.Radius = 12
        detail.X, detail.Y = 60, 60
        return detail

    def testDetailHighlight(self):
        """The circle of a detail is around the place that the detail shows."""
        for rotation, gap, scale in ((0, 10, 1), (0, 0, 2), (30, 10, 2), (30, 0, 1)):
            with self.subTest(rotation=rotation, gap=gap, scale=scale):
                view = self._view(rotation, gap, scale)
                for x in (10, 90):
                    detail = self._detail(view, x)
                    self._finish()
                    self._paths("#0000ff")
                    self.assertEqual(len(self.circles), 1)
                    center, radius = self.circles[0]
                    self.assertAlmostEqual(radius, 12 * scale, delta=0.02)
                    self.assertPoint(center, self._drawn(view, x, 10))
                    self.doc.removeObject(detail.Name)

    def _mouse(self, widget, kind, position, button, buttons):
        viewport = widget.viewport()
        QtWidgets.QApplication.sendEvent(
            viewport,
            QtGui.QMouseEvent(
                kind,
                QtCore.QPointF(position),
                QtCore.QPointF(viewport.mapToGlobal(position)),
                button,
                buttons,
                QtCore.Qt.ControlModifier,  # no snapping
            ),
        )
        self._pump(50)

    def testDragDetailAcrossBreak(self):
        """A detail dragged to the other side of the break shows the material there."""
        for rotation in (0, 30):
            with self.subTest(rotation=rotation):
                view = self._view(rotation)
                detail = self._detail(view, 10)
                self._finish()
                widget = Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, "PageView")
                item = next(
                    item
                    for item in widget.scene().items()
                    if item.data(0) == "QGIV" and item.data(1) == view.Name
                )

                def place(x, y):
                    point = self._drawn(view, x, y) * 10
                    return widget.mapFromScene(item.mapToScene(QtCore.QPointF(point.x, -point.y)))

                Gui.ActiveDocument.setEdit(detail.Name, 0)
                self._pump(300)
                left = QtCore.Qt.LeftButton
                self._mouse(widget, QtCore.QEvent.MouseButtonPress, place(10, 10), left, left)
                for target in ((40, 10), (85, 13)):
                    self._mouse(
                        widget, QtCore.QEvent.MouseMove, place(*target), QtCore.Qt.NoButton, left
                    )
                self._mouse(
                    widget,
                    QtCore.QEvent.MouseButtonRelease,
                    place(85, 13),
                    left,
                    QtCore.Qt.NoButton,
                )
                Gui.Control.activeTaskDialog().accept()
                self._pump(300)
                anchor = App.Rotation(V(0, 0, 1), -rotation).multVec(detail.AnchorPoint)
                # a step of the mouse is a pixel
                pixel = 0.1 / widget.transform().m11()
                self.assertPoint(anchor, V(35, 3, 0), 1.5 * pixel + 0.01)

    def testSectionTask(self):
        """The task shows and takes the centre of the section line as it is drawn."""
        for rotation, gap in ((0, 10), (30, 10), (0, 0)):
            with self.subTest(rotation=rotation, gap=gap):
                view = self._view(rotation, gap)
                section = self._section(view, V(10, 10, 5), V(1, 0, 0))
                self._finish()
                Gui.ActiveDocument.setEdit(section.Name, 0)
                self._pump(500)
                fields = [
                    Gui.getMainWindow().findChild(QtWidgets.QAbstractSpinBox, name)
                    for name in ("sbCenterX", "sbCenterY")
                ]
                self.assertTrue(all(fields), "no section task")
                shown = V(*(float(field.property("rawValue")) for field in fields), 0)
                self.assertPoint(shown, self._drawn(view, 10, 10), 1e-4)
                target = self._drawn(view, 85, 13)
                for field, value in zip(fields, (target.x, target.y)):
                    field.setProperty("rawValue", value)
                    self._pump(300)
                Gui.Control.activeTaskDialog().accept()
                self._pump(500)
                origin = section.SectionOrigin
                self.assertPoint(V(origin.x, origin.y, 0), V(85, 13, 0), 1e-3)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: LGPL-2.1-or-later

"""The "Reset section line" button of the Section View edit task.

The edit task hides the existing section view and its cutting line while its
own preview replaces them. "Reset section line" dropped the base view item
without showing them again, so Cancel left the section invisible on the page.
Without the page view, Reset and the position modes cleared the base view with
no way to pick a new line.

Leaving a task from the page, with a right click or Esc, closed it without
cancelling: the changes and the open transaction stayed.
"""

from pathlib import Path
import time
import unittest

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui, QtWidgets


TEMPLATE = Path(__file__).with_name("TestTemplate.svg")


@unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
class DrawSectionResetCancelGuiTest(unittest.TestCase):
    def setUp(self):
        import Part  # noqa: F401
        import TechDraw  # noqa: F401
        import TechDrawGui  # noqa: F401

        self._delete_closed_views()  # page tabs of earlier tests
        workbench = Gui.activeWorkbench()
        self.previous_workbench = workbench.name() if workbench else None
        self.previous_document = App.ActiveDocument.Name if App.ActiveDocument else None
        Gui.activateWorkbench("TechDrawWorkbench")
        self.doc = App.newDocument("TDSectionResetCancel")
        self.box = self.doc.addObject("Part::Box", "Box")
        self.page = self.doc.addObject("TechDraw::DrawPage", "Page")
        template = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        template.Template = str(TEMPLATE)
        self.page.Template = template
        self.base = self.doc.addObject("TechDraw::DrawViewPart", "BaseView")
        self.page.addView(self.base)
        self.base.Source = [self.box]
        self.base.Direction = App.Vector(0, 0, 1)
        self.base.X, self.base.Y = 80, 100
        self.section = self.doc.addObject("TechDraw::DrawViewSection", "Section")
        self.page.addView(self.section)
        self.section.BaseView = self.base
        self.section.Source = [self.box]
        self.section.SectionNormal = App.Vector(0, -1, 0)
        self.section.SectionOrigin = App.Vector(5, 5, 5)
        self.section.Direction = App.Vector(0, -1, 0)
        self.section.X, self.section.Y = 200, 100
        self.doc.recompute()
        App.setActiveDocument(self.doc.Name)
        self.page.ViewObject.show()
        self.assertTrue(
            self._wait(lambda: len(self.base.getVisibleEdges()) >= 4),
            "The base view was not projected",
        )

    def tearDown(self):
        Gui.Selection.clearSelection()
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            self._pump(100)
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self._pump(100)
        if self.previous_document and self.previous_document in App.listDocuments():
            App.setActiveDocument(self.previous_document)
        if self.previous_workbench:
            Gui.activateWorkbench(self.previous_workbench)

    @staticmethod
    def _delete_closed_views():
        # The tests run inside FreeCAD's event loop. A nested loop skips the deleteLater()
        # calls made outside it, so a closed page tab would live on until the test run ends.
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)

    @classmethod
    def _pump(cls, milliseconds=50):
        cls._delete_closed_views()
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(milliseconds, loop.quit)
        loop.exec_()
        cls._delete_closed_views()

    def _wait(self, predicate, seconds=20):
        deadline = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() > deadline:
                return False
            self._pump()
        return True

    def _scene(self):
        view = Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, self.page.Name + "View")
        return view.scene() if view is not None else None

    def _section_items(self):
        scene = self._scene()
        if scene is None:
            return []
        name = self.section.Name
        return [
            item
            for item in scene.items()
            if (item.data(0) == "QGIV" and item.data(1) == name) or item.data(10) == name
        ]

    def _section_shown(self):
        items = self._section_items()
        return len(items) >= 2 and all(item.isVisible() for item in items)

    def test_cancel_after_reset_shows_section_again(self):
        self.assertTrue(
            self._wait(self._section_shown), "The section view and its cutting line are not shown"
        )
        Gui.ActiveDocument.setEdit(self.section.Name, 0)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
        self._pump(300)
        self.assertFalse(self._section_shown(), "The task preview replaces the section")

        reset = Gui.getMainWindow().findChild(QtWidgets.QPushButton, "pbResetSectionLine")
        self.assertIsNotNone(reset, "No reset button")
        reset.click()
        self._pump(300)
        Gui.Control.activeTaskDialog().reject()
        self.assertTrue(
            self._wait(lambda: not Gui.Control.activeDialog()), "The task did not close"
        )
        self._pump(300)

        self.assertTrue(
            self._section_shown(), "Cancel must show the section view and its cutting line again"
        )

    def test_no_line_controls_without_page_view(self):
        # Without the page view no new line can be picked: Reset and the position
        # modes would only clear the base view and leave a task that cannot be accepted.
        self.page.ViewObject.hide()
        self._pump(300)
        Gui.ActiveDocument.setEdit(self.section.Name, 0)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
        self._pump(300)
        window = Gui.getMainWindow()
        reset = window.findChild(QtWidgets.QPushButton, "pbResetSectionLine")
        modes = window.findChild(QtWidgets.QWidget, "sectionLinePositionButtons")
        self.assertIsNotNone(reset, "No reset button")
        self.assertIsNotNone(modes, "No position mode buttons")
        self.assertTrue(reset.isHidden(), "Reset section line needs the page view")
        self.assertTrue(modes.isHidden(), "The position modes need the page view")

    def _edit(self, obj):
        Gui.ActiveDocument.setEdit(obj.Name, 0)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
        self._pump(300)

    def _assert_cancelled(self):
        self.assertTrue(
            self._wait(lambda: not Gui.Control.activeDialog()), "The task did not close"
        )
        self._pump(300)
        self.assertFalse(self.doc.HasPendingTransaction, "The transaction must be closed")

    def test_ok_without_changes_keeps_rotation(self):
        self.section.Rotation = 7
        self.doc.recompute()
        self._pump(1000)
        self._edit(self.section)
        Gui.Control.activeTaskDialog().accept()
        self.assertTrue(
            self._wait(lambda: not Gui.Control.activeDialog()), "The task did not close"
        )
        self.assertAlmostEqual(self.section.Rotation.Value, 7)

    def test_ok_keeps_label_of_the_user(self):
        self.section.Label = "Cut through the bore"
        self._edit(self.section)
        Gui.Control.activeTaskDialog().accept()
        self.assertTrue(
            self._wait(lambda: not Gui.Control.activeDialog()), "The task did not close"
        )
        self.assertEqual(self.section.Label, "Cut through the bore")

    def test_right_click_after_reset_cancels(self):
        symbol = self.section.SectionSymbol
        self._edit(self.section)
        self.section.SectionSymbol = symbol + "X"
        self.assertTrue(self.doc.HasPendingTransaction)
        Gui.getMainWindow().findChild(QtWidgets.QPushButton, "pbResetSectionLine").click()
        self._pump(300)

        view = Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, self.page.Name + "View")
        viewport = view.viewport()
        position = QtCore.QPoint(3, 3)
        event = QtGui.QMouseEvent(
            QtCore.QEvent.MouseButtonRelease,
            QtCore.QPointF(position),
            QtCore.QPointF(viewport.mapToGlobal(position)),
            QtCore.Qt.RightButton,
            QtCore.Qt.NoButton,
            QtCore.Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, event)

        self._assert_cancelled()
        self.assertEqual(self.section.SectionSymbol, symbol)

    def _press_escape_on_page(self):
        view = Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, self.page.Name + "View")
        event = QtGui.QKeyEvent(
            QtCore.QEvent.KeyPress, QtCore.Qt.Key_Escape, QtCore.Qt.NoModifier
        )
        QtWidgets.QApplication.sendEvent(view, event)

    def test_escape_cancels_detail_edit(self):
        detail = self.doc.addObject("TechDraw::DrawViewDetail", "Detail")
        self.page.addView(detail)
        detail.BaseView = self.base
        detail.Source = [self.box]
        detail.Direction = self.base.Direction
        detail.XDirection = self.base.XDirection
        detail.Radius = 3
        self.doc.recompute()
        self._pump(1000)
        self._edit(detail)
        detail.Radius = 5
        self.assertTrue(self.doc.HasPendingTransaction)

        self._press_escape_on_page()

        self._assert_cancelled()
        self.assertAlmostEqual(detail.Radius, 3)

    def test_escape_cancels_broken_out_section_edit(self):
        section = self.doc.addObject("TechDraw::DrawViewBrokenOutSection", "BrokenOutSection")
        section.Outline = [
            App.Vector(2, 2, 0),
            App.Vector(8, 2, 0),
            App.Vector(8, 8, 0),
            App.Vector(2, 8, 0),
        ]
        section.Depth = 4
        uncut = len(self.base.getVisibleEdges())
        self.base.BrokenOutSections = [section]
        self.doc.recompute()
        self.assertTrue(
            self._wait(lambda: len(self.base.getVisibleEdges()) > uncut), "The view was not cut"
        )
        self._edit(section)
        section.Suppressed = True
        self.doc.recompute()
        self.assertTrue(
            self._wait(lambda: len(self.base.getVisibleEdges()) == uncut),
            "The view was not restored",
        )

        self._press_escape_on_page()

        self._assert_cancelled()
        self.assertFalse(section.Suppressed)
        self.assertTrue(
            self._wait(lambda: len(self.base.getVisibleEdges()) > uncut),
            "The view must show the section again",
        )

    def _mouse(self, event_type, position, button, buttons):
        view = Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, self.page.Name + "View")
        viewport = view.viewport()
        event = QtGui.QMouseEvent(
            event_type,
            QtCore.QPointF(position),
            QtCore.QPointF(viewport.mapToGlobal(position)),
            button,
            buttons,
            QtCore.Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, event)
        self._pump()

    def _move_and_click(self, position):
        left, none = QtCore.Qt.LeftButton, QtCore.Qt.NoButton
        self._mouse(QtCore.QEvent.MouseMove, position, none, none)
        self._mouse(QtCore.QEvent.MouseButtonPress, position, left, left)
        self._mouse(QtCore.QEvent.MouseButtonRelease, position, left, none)

    def test_plain_line_after_reset_replaces_sketch(self):
        import Part

        sketch = self.doc.addObject("Part::Feature", "CutLine")
        sketch.Shape = Part.makePolygon(
            [App.Vector(-5, 3, 0), App.Vector(5, 3, 0), App.Vector(5, 7, 0), App.Vector(15, 7, 0)]
        )
        section = self.doc.addObject("TechDraw::DrawComplexSection", "ComplexSection")
        self.page.addView(section)
        section.BaseView = self.base
        section.Source = [self.box]
        section.CuttingToolWireObject = sketch
        section.SectionNormal = App.Vector(0, -1, 0)
        section.Direction = App.Vector(0, -1, 0)
        section.X, section.Y = 200, 40
        self.doc.recompute()
        self._pump(1000)
        self._edit(section)
        self._draw_line("tbSectionHorizontal", QtCore.QPoint(0, 40))
        Gui.Control.activeTaskDialog().accept()
        self.assertTrue(
            self._wait(lambda: not Gui.Control.activeDialog()), "The task did not close"
        )

        self.assertIsNotNone(self.doc.getObject(sketch.Name))
        profile = section.CuttingToolWireObject
        self.assertNotEqual(profile, sketch, "The section must be cut along the new line")
        ends = [vertex.Point for vertex in profile.Shape.Vertexes]
        self.assertTrue(
            all(abs(point.y - ends[0].y) < 1e-6 for point in ends), "The new line is horizontal"
        )

    def test_half_section_keeps_label_of_the_user(self):
        """A half section needs a complex section, which replaces the simple one."""
        self.section.Label = "Cut through the bore"
        self._edit(self.section)
        self._draw_line("tbSectionCenterPoint", QtCore.QPoint(60, 0))
        Gui.Control.activeTaskDialog().accept()
        self.assertTrue(
            self._wait(lambda: not Gui.Control.activeDialog()), "The task did not close"
        )
        sections = self.doc.findObjects("TechDraw::DrawComplexSection")
        self.assertEqual([section.Label for section in sections], ["Cut through the bore"])

    def _draw_line(self, tool, step):
        """Draw a new section line from the center of the base view."""
        window = Gui.getMainWindow()
        window.findChild(QtWidgets.QPushButton, "pbResetSectionLine").click()
        window.findChild(QtWidgets.QAbstractButton, tool).click()
        self._pump(300)
        view = window.findChild(QtWidgets.QGraphicsView, self.page.Name + "View")
        item = next(
            item
            for item in view.scene().items()
            if item.data(0) == "QGIV" and item.data(1) == self.base.Name
        )
        center = item.sceneBoundingRect().center()
        view.centerOn(center)
        self._pump()
        position = view.mapFromScene(center)
        self._move_and_click(position)
        self._move_and_click(position + step)
        self._pump(300)


if __name__ == "__main__":
    unittest.main()

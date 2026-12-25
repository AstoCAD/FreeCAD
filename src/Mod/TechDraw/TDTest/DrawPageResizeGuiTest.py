# SPDX-License-Identifier: LGPL-2.1-or-later

"""The view of a drawing page must not jump when it is resized or zoomed."""

import unittest
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets


class DrawPageResizeGuiTest(unittest.TestCase):
    def setUp(self):
        preferences = App.ParamGet("User parameter:BaseApp/Preferences/View")
        zoom_at_cursor = preferences.GetBool("ZoomAtCursor", True)
        preferences.SetBool("ZoomAtCursor", True)
        self.addCleanup(preferences.SetBool, "ZoomAtCursor", zoom_at_cursor)
        self.doc = App.newDocument("PageResize")
        self.addCleanup(App.closeDocument, self.doc.Name)
        self.page = self.doc.addObject("TechDraw::DrawPage", "Page")
        template = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        template.Template = str(Path(__file__).with_name("TestTemplate.svg"))
        self.page.Template = template
        self.doc.recompute()

    def _open_page(self):
        """Open the page with the mouse resting over it."""
        self.page.ViewObject.show()
        QtWidgets.QApplication.processEvents()
        view = Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, "PageView")
        self.assertTrue(view.isVisible())
        # The page only jumped when zooming follows the mouse.
        self.assertEqual(view.transformationAnchor(), QtWidgets.QGraphicsView.AnchorUnderMouse)
        view.window().setAttribute(QtCore.Qt.WA_UnderMouse, True)
        view.setAttribute(QtCore.Qt.WA_UnderMouse, True)
        return view

    def test_resize(self):
        view = self._open_page()

        def center():
            return view.mapToScene(view.viewport().rect().center())

        before = center()
        # in pixels of the view, which rounds the centre to whole ones
        tolerance = 3 / view.transform().m11()
        size = view.viewport().size()
        view.resize(view.width() - 20, view.height() - 40)
        self.assertNotEqual(view.viewport().size(), size)
        self.assertLess(abs(center().x() - before.x()), tolerance)
        self.assertLess(abs(center().y() - before.y()), tolerance)

    def test_first_zoom(self):
        self._check_first_zoom(self._open_page())

    def test_first_zoom_right_to_left(self):
        """Arabic and Hebrew mirror the window and the horizontal scroll bar."""
        view = self._open_page()
        view.setLayoutDirection(QtCore.Qt.RightToLeft)
        QtWidgets.QApplication.processEvents()
        self._check_first_zoom(view)

    def _check_first_zoom(self, view):
        viewport = view.viewport()
        self.addCleanup(QtGui.QCursor.setPos, QtGui.QCursor.pos())
        QtGui.QCursor.setPos(viewport.mapToGlobal(viewport.rect().center() + QtCore.QPoint(60, 40)))
        cursor = viewport.mapFromGlobal(QtGui.QCursor.pos())
        before = view.mapToScene(cursor)
        scale = view.transform().m11()
        for _step in range(3):
            event = QtGui.QWheelEvent(
                QtCore.QPointF(cursor),
                QtCore.QPointF(viewport.mapToGlobal(cursor)),
                QtCore.QPoint(),
                QtCore.QPoint(0, 120),
                QtCore.Qt.NoButton,
                QtCore.Qt.NoModifier,
                QtCore.Qt.NoScrollPhase,
                False,
            )
            QtWidgets.QApplication.sendEvent(viewport, event)
        self.assertNotAlmostEqual(view.transform().m11(), scale)
        after = view.mapFromScene(before)
        self.assertLess((after - cursor).manhattanLength(), 8)

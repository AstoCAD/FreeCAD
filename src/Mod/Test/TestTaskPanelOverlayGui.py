# SPDX-License-Identifier: LGPL-2.1-or-later
"""The overlaid task panel stays visible while a task is open, whatever view is in front.

Overlaid panels hide in views that do not support them, like a spreadsheet. The task panel did
so with an open task as well: a command that opens a task without going into edit mode seemed
to do nothing, and the task waited unseen.

To run: FreeCAD -t TestTaskPanelOverlayGui
"""

import time
import unittest

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtCore, QtWidgets


@unittest.skipUnless(App.GuiUp, "GUI tests require FreeCAD GUI mode")
class TestTaskPanelOverlayGui(unittest.TestCase):
    def setUp(self):
        self.window = Gui.getMainWindow()
        if not self.window.isVisible():
            self.skipTest("The main window is not shown")
        docks = self.window.findChildren(QtWidgets.QDockWidget, "Tasks")
        if not docks:
            self.skipTest("There is no separate task panel in this GUI session")
        self.dock = docks[0]
        view = App.ParamGet("User parameter:BaseApp/Preferences/View")
        if not view.GetBool("DockOverlayAutoView", True):
            self.skipTest("Overlaid panels do not hide by view in this GUI session")

        Gui.Control.closeDialog()
        self.doc = App.newDocument("TestTaskPanelOverlay")
        self.addCleanup(self.close_document)
        if not self.is_overlaid():
            self.addCleanup(self.set_overlaid, False, self.dock.isVisible())
            self.set_overlaid(True, True)
        if not self.is_overlaid():
            self.skipTest("Overlay management is disabled in this GUI session")

        self.sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        self.sheet.ViewObject.doubleClicked()
        self.assertTrue(self.wait(lambda: not hasattr(self.active_view(), "getSceneGraph")))

    def close_document(self):
        Gui.Control.closeDialog()
        App.closeDocument(self.doc.Name)

    @staticmethod
    def active_view():
        return Gui.getDocument("TestTaskPanelOverlay").ActiveView

    def is_overlaid(self):
        widget = self.dock.parentWidget()
        while widget:
            if widget.metaObject().className() == "Gui::OverlayTabWidget":
                return True
            widget = widget.parentWidget()
        return False

    def set_overlaid(self, overlaid, visible):
        """The command only takes open panels, and takes all of them back first if there are any."""
        for _ in range(2):
            if self.is_overlaid() == overlaid:
                break
            self.dock.show()
            Gui.runCommand("Std_DockOverlayAll")
            self.wait(lambda: self.is_overlaid() == overlaid, 1)
        self.dock.setVisible(visible)

    def is_shown(self):
        return self.dock.isVisible() and not self.dock.visibleRegion().isEmpty()

    def settle(self):
        """Give an overlaid panel the time to hide, it shows for a moment first."""
        self.wait(lambda: False, 1.5)

    @staticmethod
    def wait(condition, seconds=5):
        end = time.monotonic() + seconds
        while not condition() and time.monotonic() < end:
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(50, loop.quit)
            loop.exec_()
        return condition()

    def show_task(self):
        class Panel:
            def __init__(self):
                self.form = QtWidgets.QLabel("Task")

            def reject(self):
                return True

        panel = Panel()
        Gui.Control.showDialog(panel)
        return panel

    def test_shown_with_task_only(self):
        self.assertTrue(self.wait(lambda: not self.is_shown()), "Shown without a task")
        panel = self.show_task()
        self.settle()
        self.assertTrue(self.is_shown(), "Hidden with an open task")
        self.assertTrue(panel.form.isVisible())
        self.assertFalse(hasattr(self.active_view(), "getSceneGraph"), "Another view in front")
        Gui.Control.closeDialog()
        self.assertTrue(self.wait(lambda: not self.is_shown()), "Shown after the task")

    def test_stays_when_the_view_changes(self):
        """The task was opened in the 3D view, then the user looks at the spreadsheet."""
        view = Gui.getDocument(self.doc.Name).mdiViewsOfType("Gui::View3DInventor")[0]
        self.window.setActiveWindow(view)
        self.assertTrue(self.wait(lambda: hasattr(self.active_view(), "getSceneGraph")))
        self.show_task()
        self.settle()
        self.assertTrue(self.is_shown(), "Hidden in the 3D view")
        self.sheet.ViewObject.doubleClicked()
        self.assertTrue(self.wait(lambda: not hasattr(self.active_view(), "getSceneGraph")))
        self.settle()
        self.assertTrue(self.is_shown(), "Hidden with an open task")

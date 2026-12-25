# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 FreeCAD contributors
# SPDX-FileNotice: Part of the FreeCAD project.

"""GUI regression tests for selection gates of task dialogs and for task watchers.

To run tests:
    FreeCAD -t TestTaskDialogGate
"""

import unittest

import FreeCAD
import FreeCADGui
from PySide6 import QtCore, QtWidgets


class RejectAllGate:
    def allow(self, doc, obj, sub):
        return False


class GatedPanel:
    def __init__(self):
        self.form = QtWidgets.QWidget()
        FreeCADGui.Selection.addSelectionGate(RejectAllGate())


class TestTaskDialogGate(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("TestTaskDialogGate")
        self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        FreeCADGui.ActiveDocument = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.Selection.clearSelection()

    def tearDown(self):
        FreeCADGui.Control.closeDialog()
        FreeCADGui.Selection.removeSelectionGate()
        FreeCADGui.Selection.clearSelection()
        FreeCAD.closeDocument(self.doc.Name)

    def is_box_selectable(self):
        FreeCADGui.Selection.addSelection(self.doc.Name, "Box")
        selected = bool(FreeCADGui.Selection.getSelection())
        FreeCADGui.Selection.clearSelection()
        return selected

    def test_gate_set_before_show_dialog_stays_active(self):
        FreeCADGui.Control.showDialog(GatedPanel())

        self.assertFalse(self.is_box_selectable())

    def test_gate_stays_active_when_document_is_activated_again(self):
        FreeCADGui.Control.showDialog(GatedPanel())
        FreeCAD.setActiveDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = FreeCADGui.getDocument(self.doc.Name)

        self.assertFalse(self.is_box_selectable())


class Panel:
    def __init__(self):
        self.form = QtWidgets.QWidget()


class RenamedButtonPanel(Panel):
    def modifyStandardButtons(self, box):
        box.button(QtWidgets.QDialogButtonBox.Ok).setText("Create")


class TestTaskDialogButtons(unittest.TestCase):
    """OK and Cancel show an icon instead of their text, so they need a name"""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TestTaskDialogButtons")

    def tearDown(self):
        FreeCADGui.Control.closeDialog()
        FreeCAD.closeDocument(self.doc.Name)

    def names(self, panel):
        FreeCADGui.Control.showDialog(panel)
        parent = panel.form.parentWidget()
        while not parent.findChildren(QtWidgets.QDialogButtonBox):
            parent = parent.parentWidget()
        box = parent.findChild(QtWidgets.QDialogButtonBox)
        buttons = [
            box.button(button)
            for button in (QtWidgets.QDialogButtonBox.Ok, QtWidgets.QDialogButtonBox.Cancel)
        ]
        return [(b.text(), b.toolTip(), b.accessibleName()) for b in buttons]

    def test_icon_buttons_have_names(self):
        for text, tool_tip, name in self.names(Panel()):
            self.assertEqual(text, "")
            self.assertTrue(tool_tip)
            self.assertEqual(name, tool_tip)

    def test_renamed_button_keeps_its_text(self):
        self.assertEqual(self.names(RenamedButtonPanel())[0], ("Create", "", ""))


class LabelWatcher:
    def __init__(self, show):
        self.title = "Watcher"
        self.label = QtWidgets.QLabel("Watcher")
        self.widgets = [self.label]
        self.show = show

    def shouldShow(self):
        return self.show


class TestTaskWatcherPreference(unittest.TestCase):
    """Watchers follow the preference 'Suggest actions in the task view' (#33878)."""

    def setUp(self):
        self.parameters = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General")
        self.had_parameter = "ShowTaskWatcher" in self.parameters.GetBools()
        self.show_watcher = self.parameters.GetBool("ShowTaskWatcher", True)
        self.view = next(
            widget
            for widget in FreeCADGui.getMainWindow().findChildren(QtWidgets.QStackedWidget)
            if widget.inherits("Gui::TaskView::TaskView")
        )
        self.matching = LabelWatcher(True)
        self.other = LabelWatcher(False)
        self.doc = None

    def tearDown(self):
        FreeCADGui.Control.clearTaskWatcher()
        if self.doc:
            FreeCAD.closeDocument(self.doc.Name)
        self.parameters.SetBool("ShowTaskWatcher", self.show_watcher)
        if not self.had_parameter:
            self.parameters.RemBool("ShowTaskWatcher")

    def open_document_with_watchers(self):
        FreeCADGui.Control.addTaskWatcher([self.matching, self.other])
        self.doc = FreeCAD.newDocument("TestTaskWatcher")
        # The watchers are added to the panel of a new document after 100 ms
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(300, loop.quit)
        loop.exec()

    def shown(self):
        return [w.label.isVisibleTo(self.view) for w in (self.matching, self.other)]

    def test_only_matching_watcher_is_shown(self):
        self.parameters.SetBool("ShowTaskWatcher", True)
        self.open_document_with_watchers()

        self.assertEqual(self.shown(), [True, False])

    def test_no_watcher_is_shown_when_switched_off(self):
        self.parameters.SetBool("ShowTaskWatcher", False)
        self.open_document_with_watchers()

        self.assertEqual(self.shown(), [False, False])

    def test_switching_on_shows_only_matching_watcher(self):
        self.parameters.SetBool("ShowTaskWatcher", False)
        self.open_document_with_watchers()
        self.parameters.SetBool("ShowTaskWatcher", True)

        self.assertEqual(self.shown(), [True, False])

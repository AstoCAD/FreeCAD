# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI regressions for Std_IsolateSelection and Std_EndIsolation.

Isolation works on any document, not only in an assembly
(https://github.com/FreeCAD/FreeCAD/issues/12142).
"""

import os
import shutil
import tempfile
import unittest
import zipfile

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    from pivy import coin
    from PySide import QtCore, QtWidgets


def _wait(ms):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec_()


def _delete_removed_widgets():
    # The task view deletes a removed task box later, as Qt does for a widget that may be
    # handling the click that removed it
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)


def _shown(widget):
    # Shown on the current page of the task view (its other pages are hidden)
    while widget is not None and not isinstance(widget, QtWidgets.QStackedWidget):
        if widget.isHidden():
            return False
        widget = widget.parentWidget()
    return True


def _is_selectable(obj):
    # Isolation blocks the selection in the scene only, not with the Selectable property
    root = obj.ViewObject.RootNode
    children = [root.getChild(i) for i in range(root.getNumChildren())]
    style = next(node for node in children if isinstance(node, coin.SoPickStyle))
    return style.style.getValue() != coin.SoPickStyle.UNPICKABLE


@unittest.skipUnless(App.GuiUp, "requires GUI")
class TestIsolationGui(unittest.TestCase):
    def setUp(self):
        self.previous = App.ActiveDocument.Name if App.ActiveDocument else None
        self.tmp = tempfile.mkdtemp()
        self.doc = App.newDocument("IsolationTest")
        self.boxes = []
        for i in range(3):
            box = self.doc.addObject("Part::Box", "Box%d" % i)
            box.Placement.Base = App.Vector(20 * i, 0, 0)
            self.boxes.append(box)
        self.doc.recompute()
        self.gui_doc = Gui.getDocument(self.doc.Name)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        Gui.Selection.clearSelection()
        for name in list(App.listDocuments()):
            if name.startswith("IsolationTest"):
                App.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)
        if self.previous in App.listDocuments():
            App.setActiveDocument(self.previous)

    def _selectable(self):
        return [_is_selectable(box) for box in self.boxes]

    def _isolate(self, obj, sub=""):
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, obj.Name, sub)
        Gui.runCommand("Std_IsolateSelection")

    def test_isolates_plain_objects(self):
        self._isolate(self.boxes[1], "Face1")
        self.assertEqual(self._selectable(), [False, True, False])
        self.assertTrue(Gui.Command.get("Std_EndIsolation").isActive())

        Gui.runCommand("Std_EndIsolation")
        self.assertEqual(self._selectable(), [True, True, True])
        self.assertFalse(Gui.Command.get("Std_EndIsolation").isActive())

    def test_keeps_previous_selectability(self):
        self.boxes[2].ViewObject.Selectable = False
        self._isolate(self.boxes[0])
        Gui.runCommand("Std_EndIsolation")
        self.assertEqual(self._selectable(), [True, True, False])

    def test_isolating_a_container_keeps_its_children(self):
        part = self.doc.addObject("App::Part", "Part")
        part.addObject(self.boxes[0])
        part.addObject(self.boxes[1])
        self.doc.recompute()
        self._isolate(part)
        self.assertEqual(self._selectable(), [True, True, False])
        Gui.runCommand("Std_EndIsolation")

        # A child picked through its container keeps only itself
        self._isolate(part, "Box1.Face1")
        self.assertEqual(self._selectable(), [False, True, False])
        Gui.runCommand("Std_EndIsolation")

    def test_isolating_a_link_keeps_the_link(self):
        link = self.doc.addObject("App::Link", "Link")
        link.LinkedObject = self.boxes[2]
        link.Placement.Base = App.Vector(0, 40, 0)
        self.doc.recompute()
        self._isolate(link, "Face1")
        self.assertTrue(_is_selectable(link))
        self.assertEqual(self._selectable(), [False, False, True])
        Gui.runCommand("Std_EndIsolation")
        self.assertTrue(_is_selectable(link))

        self._isolate(self.boxes[0])
        self.assertFalse(_is_selectable(link))
        self.assertTrue(link.ViewObject.Selectable)
        Gui.runCommand("Std_EndIsolation")
        self.assertTrue(_is_selectable(link))

    def test_does_not_modify_the_document(self):
        # The App save leaves the view providers' pending changes: start from a clean state
        self.gui_doc.Modified = False
        self._isolate(self.boxes[0])
        self.assertFalse(self.gui_doc.Modified)
        Gui.runCommand("Std_EndIsolation")
        self.assertFalse(self.gui_doc.Modified)

    def test_saving_keeps_the_isolation_out_of_the_file(self):
        path = os.path.join(self.tmp, "isolation.FCStd")
        self.doc.saveAs(path)
        self._isolate(self.boxes[0])
        self.doc.save()
        # The isolation goes on after the save
        self.assertEqual(self._selectable(), [True, False, False])

        copy = os.path.join(self.tmp, "copy.FCStd")
        shutil.copy(path, copy)
        other = App.openDocument(copy)
        try:
            for name in ("Box0", "Box1", "Box2"):
                self.assertTrue(other.getObject(name).ViewObject.Selectable, name)
        finally:
            App.closeDocument(other.Name)
        Gui.runCommand("Std_EndIsolation")

    def test_recovery_file_keeps_the_isolation_out(self):
        # The recovery file is written without the signals of a normal save
        self._isolate(self.boxes[0])
        self.assertTrue(App.writeRecoverySnapshotToTransientDir(self.doc))
        Gui.runCommand("Std_EndIsolation")

        path = os.path.join(self.tmp, "recovery.FCStd")
        shutil.copy(os.path.join(self.doc.TransientDir, "fc_recovery_file.fcstd"), path)
        with zipfile.ZipFile(path) as recovery:
            self.assertIn("GuiDocument.xml", recovery.namelist())
        other = App.openDocument(path)
        try:
            for name in ("Box0", "Box1", "Box2"):
                self.assertTrue(other.getObject(name).ViewObject.Selectable, name)
        finally:
            App.closeDocument(other.Name)

    def test_undoing_a_deletion_brings_the_object_back_selectable(self):
        params = App.ParamGet("User parameter:BaseApp/Preferences/View")
        previous = params.GetInt("IsolationMode", 0)
        self.addCleanup(params.SetInt, "IsolationMode", previous)
        self.doc.UndoMode = 1

        for mode in (0, 2):
            with self.subTest(mode=mode):
                params.SetInt("IsolationMode", mode)
                self._isolate(self.boxes[0])
                self.doc.openTransaction("Delete")
                self.doc.removeObject("Box1")
                self.doc.commitTransaction()
                Gui.runCommand("Std_EndIsolation")
                self.doc.undo()
                self.boxes[1] = self.doc.getObject("Box1")
                self.assertTrue(self.boxes[1].ViewObject.Selectable)
                self.assertEqual(self._selectable(), [True, True, True])
                self.assertEqual(self._visible_in_scene(), [True, True, True])

    def test_deleting_and_closing_during_isolation(self):
        self._isolate(self.boxes[0])
        self.doc.removeObject(self.boxes[1].Name)
        del self.boxes[1]
        Gui.runCommand("Std_EndIsolation")
        self.assertEqual(self._selectable(), [True, True])

        self._isolate(self.boxes[0])
        App.closeDocument(self.doc.Name)
        if App.ActiveDocument:
            self.assertFalse(Gui.Command.get("Std_EndIsolation").isActive())

    def test_task_box_ends_isolation(self):
        def end_buttons():
            return [
                button
                for button in Gui.getMainWindow().findChildren(QtWidgets.QToolButton)
                if button.defaultAction()
                and button.defaultAction().objectName() == "Std_EndIsolation"
                and _shown(button)
            ]

        self.assertEqual(end_buttons(), [])
        self._isolate(self.boxes[0])
        buttons = end_buttons()
        self.assertEqual(len(buttons), 1)

        # Let the main window's action update enable the command, as it does for a user
        _wait(400)
        self.assertTrue(buttons[0].defaultAction().isEnabled())
        buttons[0].click()
        self.assertEqual(self._selectable(), [True, True, True])
        _delete_removed_widgets()
        self.assertEqual(end_buttons(), [])

    def _mode_box(self):
        boxes = [
            box
            for box in Gui.getMainWindow().findChildren(QtWidgets.QComboBox, "isolationMode")
            if _shown(box)
        ]
        self.assertEqual(len(boxes), 1)
        return boxes[0]

    def _visible_in_scene(self):
        return [bool(box.ViewObject.isVisible()) for box in self.boxes]

    def test_task_box_chooses_the_isolation_mode(self):
        params = App.ParamGet("User parameter:BaseApp/Preferences/View")
        previous = params.GetInt("IsolationMode", 0)
        self.addCleanup(params.SetInt, "IsolationMode", previous)
        params.SetInt("IsolationMode", 0)
        self.gui_doc.Modified = False

        self._isolate(self.boxes[1])
        mode_box = self._mode_box()
        self.assertEqual(
            [mode_box.itemText(i) for i in range(mode_box.count())],
            ["Transparent", "Wireframe", "Hidden"],
        )
        self.assertEqual(mode_box.currentIndex(), 0)
        self.assertEqual(self._visible_in_scene(), [True, True, True])

        # Hidden in the scene only: the objects stay visible in the document
        mode_box.setCurrentIndex(2)
        self.assertEqual(params.GetInt("IsolationMode"), 2)
        self.assertEqual(self._visible_in_scene(), [False, True, False])
        self.assertTrue(all(box.Visibility for box in self.boxes))
        self.assertEqual(self._selectable(), [False, True, False])
        self.assertFalse(self.gui_doc.Modified)

        mode_box.setCurrentIndex(1)
        self.assertEqual(self._visible_in_scene(), [True, True, True])
        self.assertEqual(self._selectable(), [False, True, False])

        mode_box.setCurrentIndex(2)
        Gui.runCommand("Std_EndIsolation")
        self.assertEqual(self._visible_in_scene(), [True, True, True])
        self.assertEqual(self._selectable(), [True, True, True])
        self.assertFalse(self.gui_doc.Modified)
        _delete_removed_widgets()

        # The next isolation uses the mode chosen last
        self._isolate(self.boxes[0])
        self.assertEqual(self._mode_box().currentIndex(), 2)
        self.assertEqual(self._visible_in_scene(), [True, False, False])
        Gui.runCommand("Std_EndIsolation")

    def test_hidden_object_shown_again_during_isolation(self):
        params = App.ParamGet("User parameter:BaseApp/Preferences/View")
        previous = params.GetInt("IsolationMode", 0)
        self.addCleanup(params.SetInt, "IsolationMode", previous)
        params.SetInt("IsolationMode", 2)

        self._isolate(self.boxes[0])
        self.boxes[1].Visibility = False
        self.boxes[1].Visibility = True
        Gui.runCommand("Std_EndIsolation")
        self.assertEqual(self._visible_in_scene(), [True, True, True])

        self._isolate(self.boxes[0])
        self.boxes[2].Visibility = False
        Gui.runCommand("Std_EndIsolation")
        self.assertEqual(self._visible_in_scene(), [True, True, False])

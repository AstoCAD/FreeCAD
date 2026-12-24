# SPDX-License-Identifier: LGPL-2.1-or-later
"""The panel of Insert New Part: how it ends, and what its joint connects."""

import os
import tempfile
import unittest

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    import JointObject
    import UtilsAssembly
    from PySide import QtCore, QtWidgets


@unittest.skipUnless(App.GuiUp, "Requires the native FreeCAD GUI")
class TestInsertNewPartGui(unittest.TestCase):
    def setUp(self):
        preferences = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Assembly")
        new_file = preferences.GetBool("PartInNewFile", True)
        self.addCleanup(preferences.SetBool, "PartInNewFile", new_file)
        preferences.SetBool("PartInNewFile", False)
        Gui.activateWorkbench("AssemblyWorkbench")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.doc = App.newDocument("InsertNewPart")
        self.addCleanup(self.close)
        self.doc.UndoMode = 1
        self.doc.saveAs(os.path.join(folder.name, "assembly.FCStd"))
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.assembly.newObject("Assembly::JointGroup", "Joints")
        self.parts = [self.assembly.newObject("Part::Box", name) for name in ("First", "Second")]
        self.parts[1].Placement.Base.x = 30
        self.doc.recompute()
        self.doc.clearUndos()
        Gui.getDocument(self.doc.Name).setEdit(self.assembly)
        self.pump()

    def close(self):
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        App.closeDocument(self.doc.Name)
        # Do not let a failure here disturb the tests that follow.
        task = JointObject.activeTask
        if task:
            Gui.Selection.removeSelectionGate()
            Gui.Selection.removeObserver(task)
            JointObject.activeTask = None

    @staticmethod
    def pump():
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(50, loop.quit)
        loop.exec_()

    def insert(self):
        Gui.runCommand("Assembly_InsertNewPart")
        self.pump()
        self.assertTrue(Gui.Control.activeDialog())
        return JointObject.activeTask

    def accept(self):
        """Press OK in the task panel, which closes only after accept() has returned."""
        boxes = Gui.getMainWindow().findChildren(QtWidgets.QDialogButtonBox)
        buttons = [box.button(QtWidgets.QDialogButtonBox.Ok) for box in boxes]
        [button for button in buttons if button][-1].click()
        self.pump()

    def assertSelectable(self):
        """The panel is closed, and objects of any document can be selected."""
        self.assertFalse(Gui.Control.activeDialog())
        self.assertIsNone(JointObject.activeTask)
        other = App.newDocument("Other")
        try:
            box = other.addObject("Part::Box", "Box")
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(box)
            self.assertEqual([s.Object for s in Gui.Selection.getSelectionEx()], [box])
        finally:
            Gui.Selection.clearSelection()
            App.closeDocument(other.Name)
            App.setActiveDocument(self.doc.Name)

    def test_undo_closes_the_panel(self):
        names = [obj.Name for obj in self.doc.Objects]
        self.insert()
        Gui.runCommand("Std_Undo")
        self.pump()
        self.assertEqual([obj.Name for obj in self.doc.Objects], names)
        self.assertSelectable()

    def test_ok_after_deleting_the_component(self):
        names = [obj.Name for obj in self.doc.Objects]
        task = self.insert()
        Gui.Selection.addSelection(self.doc.Name, self.assembly.Name, task.link.Name + ".")
        Gui.runCommand("Std_Delete")
        self.accept()
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertEqual([obj.Name for obj in self.doc.Objects], names)
        self.assertSelectable()

    def test_joint_is_for_the_new_part(self):
        """Two faces selected before the command are not joined to each other."""
        placements = [App.Placement(part.Placement) for part in self.parts]
        for path in ("First.Face6", "Second.Face1"):
            Gui.Selection.addSelection(self.doc.Name, self.assembly.Name, path)
        task = self.insert()
        self.assertEqual([ref[0] for ref in task.refs], [task.link])
        for part, placement in zip(self.parts, placements):
            self.assertTrue(part.Placement.isSame(placement, 1e-9))
        self.accept()
        self.assertEqual(UtilsAssembly.getJointGroup(self.assembly).Group, [])
        self.assertSelectable()

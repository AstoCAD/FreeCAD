# SPDX-License-Identifier: LGPL-2.1-or-later
"""Exploded-view task re-entry preserves drafts and ordinary task switching."""

import unittest
from unittest import mock
from uuid import uuid4

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    import Part  # noqa: F401
    import CommandCreateView as Views
    import UtilsAssembly
    from PySide import QtCore, QtWidgets


@unittest.skipUnless(App.GuiUp, "GUI tests require FreeCAD GUI mode")
class TestExplodedViewReentryGui(unittest.TestCase):
    def setUp(self):
        active = App.activeDocument()
        self.previous_document = active.Name if active else None
        workbench = Gui.activeWorkbench()
        self.previous_workbench = workbench.name() if workbench else None
        self.previous_selection = [
            (item.DocumentName, item.ObjectName, tuple(item.SubElementNames))
            for item in Gui.Selection.getSelectionEx()
        ]
        pref = Views.Preferences.preferences()
        self.preferences = {
            key: pref.GetBool(key) if key in pref.GetBools() else None
            for key in (
                "PartsAsSingleSolid",
                "BOMOnlyParts",
                "BOMDetailParts",
                "BOMDetailSubAssemblies",
            )
        }
        self.doc_name = None
        self.retained = []
        self.addCleanup(self._cleanup)
        self.assertFalse(Gui.Control.activeDialog())
        Gui.activateWorkbench("AssemblyWorkbench")
        Gui.Selection.clearSelection()
        self.doc = App.newDocument("ExplodedReentry_" + uuid4().hex[:10])
        self.doc_name = self.doc.Name
        self.doc.UndoMode = 1
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.assembly.newObject("Assembly::JointGroup", "Joints")
        self.first = self.assembly.newObject("Part::Box", "First")
        self.second = self.assembly.newObject("Part::Box", "Second")
        self.second.Placement.Base = App.Vector(15, 0, 0)
        self.doc.recompute()
        Gui.getDocument(self.doc_name).setEdit(self.assembly)
        self._pump()
        self.assertEqual(UtilsAssembly.activeAssembly(), self.assembly)
        self.assertFalse(Gui.Control.activeDialog())
        self.assertEqual(self.doc.FileName, "")
        self.original = App.Placement(self.second.Placement)
        self.doc.clearUndos()

    @staticmethod
    def _pump():
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(30, loop.quit)
        loop.exec_()
        Gui.updateGui()

    def _retain(self, widget):
        while widget is not None:
            self.retained.append(widget)
            widget = widget.parent()

    def _cleanup(self):
        try:
            if self.doc_name in App.listDocuments():
                App.setActiveDocument(self.doc_name)
                task = Gui.Control.activeTaskDialog()
                if task:
                    self.retained.append(task)
                    task.reject()
                    self._pump()
                if self.doc.HasPendingTransaction:
                    self.doc.abortTransaction()
                owner = Gui.getDocument(self.doc_name)
                if owner.getInEdit():
                    owner.resetEdit()
                Gui.Selection.clearSelection()
                App.closeDocument(self.doc_name)
        finally:
            pref = Views.Preferences.preferences()
            for key, value in self.preferences.items():
                if value is None:
                    pref.RemBool(key)
                else:
                    pref.SetBool(key, value)
            if self.previous_document in App.listDocuments():
                App.setActiveDocument(self.previous_document)
            if self.previous_workbench:
                Gui.activateWorkbench(self.previous_workbench)
            for document, name, subnames in self.previous_selection:
                if document in App.listDocuments() and App.getDocument(document).getObject(name):
                    if subnames:
                        for subname in subnames:
                            Gui.Selection.addSelection(document, name, subname)
                    else:
                        Gui.Selection.addSelection(document, name)

    def _assert_original(self):
        self.assertLess((self.second.Placement.Base - self.original.Base).Length, 1e-8)
        self.assertTrue(self.second.Placement.Rotation.isSame(self.original.Rotation, 1e-8))
        self.assertAlmostEqual(self.first.Shape.Volume, 1000)
        self.assertAlmostEqual(self.second.Shape.Volume, 1000)

    def _current_panel(self, view):
        dialog = Gui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog)
        self.retained.append(dialog)
        callback = view.Proxy.stepsChangedCallback
        self.assertIsNotNone(callback)
        panel = callback.__self__
        self.assertIsInstance(panel, Views.TaskAssemblyCreateView)
        self.assertEqual(panel.viewObj, view)
        self.assertIsNotNone(panel.form)
        self.retained.append(panel)
        contents = dialog.getDialogContent()
        self.assertTrue(contents)
        self.assertTrue(
            any(widget == panel.form or widget.isAncestorOf(panel.form) for widget in contents)
        )
        for widget in contents:
            self._retain(widget)
        self._retain(panel.form)
        return panel

    def _create_and_record(self, distance=7):
        self.assertTrue(Gui.Command.get("Assembly_CreateView").isActive())
        Gui.runCommand("Assembly_CreateView")
        self._pump()
        task = Gui.doCommandEval("panel")
        self.assertIsInstance(task, Views.TaskAssemblyCreateView)
        self.retained.append(task)
        self.assertIs(self._current_panel(task.viewObj), task)
        Gui.Selection.addSelection(self.doc_name, self.assembly.Name, self.second.Name + ".")
        self._pump()
        self.assertEqual(task.selectedObjs, [self.second])
        moved = App.Placement(self.assembly.ViewObject.DraggerPlacement)
        moved.Base += App.Vector(distance, 0, 0)
        self.assembly.ViewObject.DraggerPlacement = moved
        task.draggerMoved(None)
        self._pump()
        self.assertEqual(len(task.viewObj.Group), 1)
        self.assertAlmostEqual(self.second.Placement.Base.x, 15 + distance)
        self.assertTrue(self.doc.HasPendingTransaction)
        return task

    @staticmethod
    def _placement(value):
        return (tuple(value.Base), value.Rotation.Q)

    def _draft(self, view):
        return {
            "objects": tuple((obj.Name, obj.TypeId) for obj in self.doc.Objects),
            "parts": tuple(
                (obj.Name, self._placement(obj.Placement), obj.Shape.Volume)
                for obj in (self.first, self.second)
            ),
            "moves": tuple(
                (
                    move.Name,
                    move.MoveType,
                    self._placement(move.MovementTransform),
                    move.References[0].Name,
                    tuple(move.References[1]),
                )
                for move in view.Group
            ),
            "pending": self.doc.HasPendingTransaction,
            "booked": self.doc.getBookedTransactionID(),
            "undo": tuple(self.doc.UndoNames),
            "redo": tuple(self.doc.RedoNames),
            "selection": tuple(
                (item.DocumentName, item.ObjectName, tuple(item.SubElementNames))
                for item in Gui.Selection.getSelectionEx()
            ),
        }

    def _double_click(self, view):
        try:
            result = view.ViewObject.Proxy.doubleClicked(view.ViewObject)
        except Exception as error:
            self.fail("Exploded-view double-click raised " + repr(error))
        self.assertTrue(result)
        self._pump()

    def _reject_current(self):
        dialog = Gui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog)
        self.retained.append(dialog)
        dialog.reject()
        self._pump()
        self.assertIsNone(Gui.Control.activeTaskDialog())

    def _save_view(self, distance=7):
        panel = self._create_and_record(distance)
        view = panel.viewObj
        self.assertTrue(panel.accept())
        self._pump()
        self.assertIsNone(Gui.Control.activeTaskDialog())
        self.assertIsNone(view.Proxy.stepsChangedCallback)
        self._assert_original()
        self.assertFalse(self.doc.HasPendingTransaction)
        return view

    def test_create_record_accept_and_reopen_cancel_control(self):
        view = self._save_view()
        self._double_click(view)
        self._current_panel(view)
        self.assertAlmostEqual(self.second.Placement.Base.x, 22)
        self._reject_current()
        self._assert_original()
        self.assertEqual(self.doc.getObject(view.Name), view)

    def test_reenter_new_current_view_preserves_draft_and_pending_transaction(self):
        panel = self._create_and_record()
        view = panel.viewObj
        view_name = view.Name
        before = self._draft(view)
        for _ in range(3):
            self._double_click(view)
            self.assertEqual(self.doc.getObject(view_name), view)
            self.assertIs(self._current_panel(view), panel)
            self.assertEqual(self._draft(view), before)
        self._reject_current()
        self._assert_original()
        self.assertIsNone(self.doc.getObject(view_name))
        self.assertFalse(self.doc.HasPendingTransaction)

    def test_reenter_saved_current_view_preserves_preview_and_cancel_restores_model(self):
        view = self._save_view()
        self._double_click(view)
        panel = self._current_panel(view)
        self.assertAlmostEqual(self.second.Placement.Base.x, 22)
        self.assertTrue(self.doc.HasPendingTransaction)
        before = self._draft(view)
        for _ in range(3):
            self._double_click(view)
            self.assertIs(self._current_panel(view), panel)
            self.assertEqual(self._draft(view), before)
        self._reject_current()
        self._assert_original()
        self.assertEqual(self.doc.getObject(view.Name), view)
        self.assertEqual(len(view.Group), 1)
        self.assertFalse(self.doc.HasPendingTransaction)

    def _assert_free_selection(self):
        # Neither a selection gate nor the observer of a closed panel is left
        other = App.newDocument("ExplodedFree_" + uuid4().hex[:10])
        try:
            other.addObject("Part::Box", "Free")
            other.recompute()
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(other.Name, "Free", "Face1")
            self.assertEqual(len(Gui.Selection.getSelectionEx(other.Name)), 1)
            Gui.Selection.clearSelection()
        finally:
            App.closeDocument(other.Name)

    def test_closed_document_leaves_no_gate_or_observer(self):
        calls = []
        allow, cleared = Views.ExplodedViewSelGate.allow, Views.TaskAssemblyCreateView.clearSelection
        with (
            mock.patch.object(
                Views.ExplodedViewSelGate,
                "allow",
                lambda *args: calls.append("gate") or allow(*args),
            ),
            mock.patch.object(
                Views.TaskAssemblyCreateView,
                "clearSelection",
                lambda *args: calls.append("observer") or cleared(*args),
            ),
        ):
            self._create_and_record()
            Gui.Selection.clearSelection()
            self.assertEqual(set(calls), {"gate", "observer"})
            App.closeDocument(self.doc_name)
            self._pump()
            calls.clear()
            self._assert_free_selection()
            self.assertEqual(calls, [])

    def test_document_closed_with_a_selected_component(self):
        """The panel hid the dragger of the assembly after its edit mode had ended"""
        Gui.runCommand("Assembly_CreateView")
        self._pump()
        self.retained.append(Gui.doCommandEval("panel"))
        Gui.Selection.addSelection(self.doc_name, self.assembly.Name, self.second.Name + ".")
        self._pump()
        self.assertTrue(self.assembly.ViewObject.DraggerVisibility)
        done = []  # the error itself does not get out of the selection observer
        enable = Views.TaskAssemblyCreateView.enableDragger
        with mock.patch.object(
            Views.TaskAssemblyCreateView,
            "enableDragger",
            lambda panel, value: (done.append("begin"), enable(panel, value), done.append("end")),
        ):
            App.closeDocument(self.doc_name)
            self._pump()
        self.assertEqual(done, ["begin", "end"])
        self.assertNotIn(self.doc_name, App.listDocuments())
        self._assert_free_selection()

    def test_undo_closes_new_view_panel(self):
        panel = self._create_and_record()
        name = panel.viewObj.Name
        self.doc.undo()
        self._pump()
        self.assertIsNone(Gui.Control.activeTaskDialog())
        self.assertIsNone(self.doc.getObject(name))
        self._assert_original()
        self._assert_free_selection()
        App.setActiveDocument(self.doc_name)
        # The view comes back without its panel
        self.doc.redo()
        self._pump()
        view = self.doc.getObject(name)
        self.assertEqual(len(view.Group), 1)
        self.assertIsNone(view.Proxy.stepsChangedCallback)
        self._assert_original()
        self.assertFalse(view.Group[0].Visibility)
        self.doc.undo()

    def test_undo_closes_edit_panel(self):
        view = self._save_view()
        self._double_click(view)
        self._current_panel(view)
        self.doc.undo()
        self._pump()
        self.assertIsNone(Gui.Control.activeTaskDialog())
        self.assertIsNone(view.Proxy.stepsChangedCallback)
        self.assertEqual(len(view.Group), 1)
        self._assert_original()
        self.doc.redo()
        self._pump()
        self._assert_original()

    def test_closed_transaction_keeps_the_preview(self):
        """Another command, for example Delete, ends the transaction while the panel is open"""
        panel = self._create_and_record()
        self.doc.openTransaction("Other")
        self._assert_original()
        panel.onMovesChanged()
        self.assertAlmostEqual(self.second.Placement.Base.x, 22)
        self.assertTrue(panel.viewObj.Group[0].Visibility)
        Gui.Control.activeTaskDialog().accept()
        self._pump()
        self._assert_original()

    def test_cancel_after_a_closed_transaction_restores_the_components(self):
        panel = self._create_and_record()
        view = panel.viewObj
        self.doc.openTransaction("Other")
        self.doc.commitTransaction()
        panel.onMovesChanged()
        self.assertAlmostEqual(self.second.Placement.Base.x, 22)
        self._reject_current()
        self._assert_original()
        self.assertFalse(view.Group[0].Visibility)

    def test_edit_mode_ended_with_the_panel_open(self):
        """The panel used the dragger, which goes away with the edit mode of the assembly"""
        panel = self._create_and_record()
        Gui.getDocument(self.doc_name).resetEdit()
        self._pump()
        self.assertFalse(self.assembly.ViewObject.isInEditMode())
        self.assembly.ViewObject.DraggerPlacement = App.Placement(App.Vector(1, 0, 0), App.Rotation())
        self.assertTrue(self.assembly.ViewObject.DraggerPlacement.isIdentity())
        panel.alignMode = "Center"
        panel.setDraggerObjectPlc()
        self._reject_current()
        self._assert_original()
        self._assert_free_selection()

    def test_component_waiting_for_a_recompute_keeps_waiting(self):
        """The panel took the mark away, and the component kept its old shape for good"""
        # A box has its new shape before the recompute, an extrusion has not
        profile = self.doc.addObject("Part::Plane", "Profile")
        profile.Length = profile.Width = 10
        self.second = self.assembly.newObject("Part::Extrusion", "Extrusion")
        self.second.Base = profile
        self.second.DirMode = "Normal"
        self.second.Solid = True
        self.second.LengthFwd = 10
        self.second.Placement = self.original
        self.doc.recompute()
        self.assertAlmostEqual(self.second.Shape.Volume, 1000)
        for close in ("accept", "reject", "undo"):
            with self.subTest(close=close):
                self.second.LengthFwd = 20
                self._create_and_record()
                self.retained.append(Gui.Control.activeTaskDialog())
                if close == "undo":
                    self.doc.undo()
                else:
                    getattr(Gui.Control.activeTaskDialog(), close)()
                self._pump()
                self.assertFalse(Gui.Control.activeDialog())
                self.assertLess((self.second.Placement.Base - self.original.Base).Length, 1e-8)
                self.doc.recompute()
                self.assertAlmostEqual(self.second.Shape.Volume, 2000)
                self.second.LengthFwd = 10
                self.doc.recompute()

    def test_undo_closes_bill_of_materials_panel(self):
        Gui.runCommand("Assembly_CreateBom")
        self._pump()
        self.assertIsNotNone(Gui.Control.activeTaskDialog())
        self.doc.undo()
        self._pump()
        self.assertIsNone(Gui.Control.activeTaskDialog())
        self.assertFalse([obj for obj in self.doc.Objects if obj.TypeId == "Assembly::BomObject"])

    def test_undo_closes_opened_bill_of_materials_panel(self):
        Gui.runCommand("Assembly_CreateBom")
        self._pump()
        Gui.Control.activeTaskDialog().accept()
        self._pump()
        bom = next(obj for obj in self.doc.Objects if obj.TypeId == "Assembly::BomObject")
        columns = list(bom.columnsNames)
        bom.ViewObject.doubleClicked()
        self._pump()
        self.assertIsNotNone(Gui.Control.activeTaskDialog())
        bom.columnsNames = columns[:2]
        self.doc.undo()
        self._pump()
        self.assertIsNone(Gui.Control.activeTaskDialog())
        self.assertEqual(list(bom.columnsNames), columns)

    def test_other_saved_view_still_switches_and_only_its_preview_is_applied(self):
        first_view = self._save_view(7)
        second_view = self._save_view(11)
        self.assertNotEqual(first_view, second_view)
        undo = tuple(self.doc.UndoNames)
        self._double_click(first_view)
        first_panel = self._current_panel(first_view)
        self.assertAlmostEqual(self.second.Placement.Base.x, 22)
        self._double_click(second_view)
        second_panel = self._current_panel(second_view)
        self.assertIsNot(first_panel, second_panel)
        self.assertIsNone(first_view.Proxy.stepsChangedCallback)
        self.assertAlmostEqual(self.second.Placement.Base.x, 26)
        self.assertEqual(len(first_view.Group), 1)
        self.assertEqual(len(second_view.Group), 1)
        self._reject_current()
        self._assert_original()
        self.assertIsNone(second_view.Proxy.stepsChangedCallback)
        self.assertEqual(tuple(self.doc.UndoNames), undo)
        self.assertFalse(self.doc.HasPendingTransaction)

    def test_bill_of_materials_task_still_switches_to_saved_exploded_view(self):
        view = self._save_view()
        objects = tuple((obj.Name, obj.TypeId) for obj in self.doc.Objects)
        undo = tuple(self.doc.UndoNames)
        command = Gui.Command.get("Assembly_CreateBom")
        self.assertIsNotNone(command)
        self.assertTrue(command.isActive())
        Gui.runCommand("Assembly_CreateBom")
        self._pump()
        dialog = Gui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog)
        self.retained.append(dialog)
        contents = dialog.getDialogContent()
        self.assertTrue(contents)
        self.assertTrue(
            any(widget.findChild(QtWidgets.QListWidget, "columnList") for widget in contents)
        )
        for widget in contents:
            self._retain(widget)
        boms = [obj for obj in self.doc.Objects if obj.TypeId == "Assembly::BomObject"]
        self.assertEqual(len(boms), 1)
        bom_name = boms[0].Name
        self.assertTrue(self.doc.HasPendingTransaction)
        self.assertIsNone(view.Proxy.stepsChangedCallback)
        self._double_click(view)
        self._current_panel(view)
        self.assertIsNone(self.doc.getObject(bom_name))
        self.assertEqual(tuple((obj.Name, obj.TypeId) for obj in self.doc.Objects), objects)
        self.assertAlmostEqual(self.second.Placement.Base.x, 22)
        self._reject_current()
        self._assert_original()
        self.assertEqual(tuple(self.doc.UndoNames), undo)
        self.assertFalse(self.doc.HasPendingTransaction)

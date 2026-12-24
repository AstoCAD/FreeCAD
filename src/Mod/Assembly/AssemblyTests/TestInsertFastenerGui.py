# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Insert Fastener task, with a stand-in for the Fasteners workbench."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    import CommandInsertFastener
    import FastenerLinkObject
    import Part
    from PySide import QtCore, QtWidgets


class FakeScrew:
    """A cylinder in place of a fastener"""

    def __init__(self, obj, kind, _hole):
        obj.addProperty("App::PropertyString", "Type").Type = kind
        obj.addProperty("App::PropertyString", "Diameter")
        obj.addProperty("App::PropertyString", "Length")
        obj.Proxy = self

    def GetCompatibleTypes(self, kind):
        return kind

    def execute(self, obj):
        if obj.Diameter and obj.Length:
            obj.Shape = Part.makeCylinder(float(obj.Diameter[1:]) / 2, float(obj.Length))

    def dumps(self):
        return None

    def loads(self, _state):
        return None


@unittest.skipUnless(App.GuiUp, "GUI tests require FreeCAD GUI mode")
class TestInsertFastenerGui(unittest.TestCase):
    HOLES = (20, 50, 80)

    def setUp(self):
        workbench = Gui.activeWorkbench().name()
        self.addCleanup(Gui.activateWorkbench, workbench)
        Gui.activateWorkbench("AssemblyWorkbench")
        fakes = {
            "FASTENERS_AVAILABLE": True,
            "FastenerBase": SimpleNamespace(
                FSBaseObject=FakeScrew,
                FSFastenerTypeDB={"Screw": SimpleNamespace(items=["ScrewA", "ScrewB"])},
                DiaStr2Num=lambda text: float(text[1:]),
            ),
            "ScrewMaker": SimpleNamespace(
                Instance=SimpleNamespace(
                    GetAllDiams=lambda _kind: ["M4", "M6", "M8"],
                    GetAllLengths=lambda _kind, _diameter, _custom: ["10", "20", "30"],
                )
            ),
            "FastenersCmd": SimpleNamespace(
                FSGetDescription=lambda kind: kind,
                FSGetParams=lambda _kind: ("Type", "Diameter", "Length"),
                FSScrewObject=FakeScrew,
                FSViewProviderTree=lambda _view: None,
            ),
            "FSutils": SimpleNamespace(iconPath=""),
            "FSGetIconAlias": lambda kind: kind,
        }
        patcher = patch.multiple(CommandInsertFastener, create=True, **fakes)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.doc = App.newDocument("TestInsertFastener")
        self.doc.UndoMode = 1
        self.addCleanup(self._close)
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.assembly.newObject("Assembly::JointGroup", "Joints")
        shape = Part.makeBox(100, 40, 5)
        for x in self.HOLES:
            shape = shape.cut(Part.makeCylinder(3, 5, App.Vector(x, 20, 0)))
        self.plate = self.assembly.newObject("Part::Feature", "Plate")
        self.plate.Shape = shape
        self.doc.recompute()
        Gui.getDocument(self.doc.Name).setEdit(self.assembly)
        self._pump()
        Gui.Selection.clearSelection()
        self.doc.clearUndos()

    def _close(self):
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        App.closeDocument(self.doc.Name)
        self._pump()

    @staticmethod
    def _pump():
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(50, loop.quit)
        loop.exec_()
        Gui.updateGui()

    def _select_hole(self, x):
        for index, edge in enumerate(self.plate.Shape.Edges, 1):
            if edge.Curve.TypeId == "Part::GeomCircle":
                if edge.Curve.Location.isEqual(App.Vector(x, 20, 5), 1e-6):
                    Gui.Selection.addSelection(self.doc.Name, "Assembly", f"Plate.Edge{index}")
                    return
        self.fail(f"no hole at {x}")

    def _start(self):
        """Run the command, and return its panel"""
        panels = []
        task_class = CommandInsertFastener.TaskAssemblyInsertFastener

        def make_task(*args):
            panels.append(task_class(*args))
            return panels[-1]

        with patch.object(CommandInsertFastener, "TaskAssemblyInsertFastener", make_task):
            Gui.runCommand("Assembly_InsertFastener")
        self._pump()
        self.assertEqual(len(panels), 1)
        self.assertTrue(Gui.Control.activeDialog())
        return panels[0]

    def _links(self):
        return [obj for obj in self.doc.Objects if FastenerLinkObject.isFastenerLink(obj)]

    def _assert_nothing_left(self):
        self.assertFalse(Gui.Control.activeDialog())
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertEqual(self._links(), [])
        self.assertEqual(self.assembly.Joints, [])
        self.assertIsNone(self.doc.getObject("Source_shapes"))
        self.assertIsNone(self.doc.getObject("Fastener"))

    def test_fasteners_on_selected_holes_are_one_undo_step(self):
        for x in self.HOLES[:2]:
            self._select_hole(x)
        panel = self._start()
        self.assertEqual(panel.form.cb_diameter.currentText(), "M6")
        self.assertEqual(panel.form.lw_refs.count(), 2)
        self._select_hole(self.HOLES[2])
        panel.form.pb_add_selected.click()
        panel.form.cb_length.setCurrentText("20")
        panel.accept()
        Gui.Control.closeDialog()
        self._pump()

        links = self._links()
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].LinkedObject.Label, "ScrewA_M6_20")
        self.assertEqual(len(self.assembly.Joints), 3)
        centers = sorted(round(e.Placement.Base.x, 4) for e in links[0].ElementList)
        self.assertEqual(centers, list(self.HOLES))
        self.assertEqual(self.doc.UndoCount, 1)
        self.doc.undo()
        self._assert_nothing_left()

    def test_undo_closes_the_task(self):
        """An undo takes back what the task made. The task stayed open, with a link that was
        gone: each change was an exception, and left objects in the document"""
        self._select_hole(self.HOLES[0])
        self._start()
        self.assertEqual(len(self._links()), 1)
        Gui.runCommand("Std_Undo")
        self._pump()
        self._assert_nothing_left()

    def _delete(self, obj):
        """Delete an object in the tree. It ends the transaction of the task"""
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, "Assembly", obj.Name + ".")
        timer = QtCore.QTimer()
        timer.timeout.connect(self._answer_yes)
        timer.start(50)
        name = obj.Name
        Gui.runCommand("Std_Delete")
        timer.stop()
        self._pump()
        self.assertIsNone(self.doc.getObject(name))
        self.assertTrue(Gui.Control.activeDialog())
        Gui.Selection.clearSelection()

    @staticmethod
    def _answer_yes():
        box = QtWidgets.QApplication.activeModalWidget()
        if isinstance(box, QtWidgets.QMessageBox):
            box.button(QtWidgets.QMessageBox.Yes).click()

    def _end(self, panel, end):
        self.assertTrue(getattr(panel, end)())
        Gui.Control.closeDialog()
        self._pump()
        self.assertFalse(self.doc.HasPendingTransaction)

    def test_link_deleted_while_the_task_is_open(self):
        """OK was an exception, and the fastener of the link stayed in the document"""
        for end in ("accept", "reject"):
            with self.subTest(end=end):
                self._select_hole(self.HOLES[0])
                panel = self._start()
                self._delete(self._links()[0])
                panel.form.pb_add_unattached.click()  # nothing to add to
                self._end(panel, end)
                self._assert_nothing_left()

    def test_fastener_changed_after_its_link_was_deleted(self):
        """The new link was made outside of any transaction: cancel and undo left it"""
        for end in ("accept", "reject"):
            with self.subTest(end=end):
                self._select_hole(self.HOLES[0])
                panel = self._start()
                self._delete(self._links()[0])
                panel.form.cb_diameter.setCurrentText("M8")
                self.assertEqual(len(self._links()), 1)
                self._end(panel, end)
                if end == "accept":
                    source = self._links()[0].LinkedObject
                    self.assertEqual(source.Diameter, "M8")
                    self.assertEqual(self.doc.getObject("Source_shapes").Group, [source])
                    while self.doc.UndoCount:
                        self.doc.undo()
                self._assert_nothing_left()

    def test_cancel_after_another_object_was_deleted(self):
        """Delete in the tree committed what the task had made: cancel left it"""
        other = self.assembly.newObject("Part::Box", "Other")
        self.doc.recompute()
        self._select_hole(self.HOLES[0])
        self._select_hole(self.HOLES[1])
        panel = self._start()
        count = len(self._links()[0].ElementList)
        self.assertEqual(count, 2)
        self._delete(other)
        self.assertEqual(len(self._links()), 1)
        self._end(panel, "reject")
        self._assert_nothing_left()

    def test_changes_after_a_joint_was_deleted_can_be_undone(self):
        """The buttons of the task changed the link outside of any transaction"""
        self._select_hole(self.HOLES[0])
        panel = self._start()
        self._delete(self.assembly.Joints[0])
        link = self._links()[0]
        steps = self.doc.UndoCount
        changes = (
            lambda: panel.on_reverse(FastenerLinkObject.components(link)[0]),
            panel.form.pb_add_unattached.click,
            lambda: (self._select_hole(self.HOLES[1]), panel.form.pb_add_selected.click()),
            lambda: (panel.form.lw_refs.setCurrentRow(1), panel.on_delete_selected()),
        )
        for index, change in enumerate(changes):
            with self.subTest(change=index):
                change()
                self.assertTrue(self.doc.HasPendingTransaction)
                self.doc.commitTransaction()
                self.assertEqual(self.doc.UndoCount, steps + index + 1)
        self._end(panel, "accept")
        while self.doc.UndoCount:
            self.doc.undo()
        self._assert_nothing_left()


if __name__ == "__main__":
    unittest.main()

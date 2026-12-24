# SPDX-License-Identifier: LGPL-2.1-or-later

"""Assembly isolation state and argument validation regressions."""

import unittest

import FreeCAD as App

if App.GuiUp:
    import Part
    import AssemblyApp
    import AssemblyGui


class _LengthErrorList(list):
    def __len__(self):
        raise ValueError("isolation sequence length failed")


class _ItemErrorList(list):
    def __getitem__(self, index):
        if index == 1:
            raise LookupError("isolation sequence item failed")
        return super().__getitem__(index)


@unittest.skipUnless(App.GuiUp, "Requires a GUI-enabled FreeCAD runtime")
class TestViewProviderAssembly(unittest.TestCase):
    def setUp(self):
        self.previous = App.ActiveDocument.Name if App.ActiveDocument else None
        self.doc = App.newDocument("AssemblyIsolationTest")
        self.addCleanup(self._cleanup)
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.first = self.assembly.newObject("Part::Box", "First")
        self.second = self.assembly.newObject("Part::Box", "Second")
        self.second.Placement.Base = App.Vector(15, 0, 0)
        self.doc.recompute()
        self.provider = self.assembly.ViewObject
        self.first.Visibility = True
        self.second.Visibility = True
        self.first.ViewObject.Selectable = True
        self.second.ViewObject.Selectable = True

    def _cleanup(self):
        if self.doc.Name in App.listDocuments():
            self.assembly.ViewObject.clearIsolate()
            App.closeDocument(self.doc.Name)
        if self.previous in App.listDocuments():
            App.setActiveDocument(self.previous)

    def _state(self):
        return tuple(
            (bool(obj.Visibility), bool(obj.ViewObject.Selectable))
            for obj in (self.first, self.second)
        )

    def _check_rejected_sequence(self, sequence, error_type, message, preexisting=False):
        if preexisting:
            self.provider.isolateComponents([self.second], 2)
            self.assertEqual(self._state(), ((False, True), (True, True)))
        before = self._state()
        error = None
        try:
            self.provider.isolateComponents(sequence, 2)
        except Exception as caught:
            error = caught
        self.assertEqual(
            self._state(), before, "A sequence protocol error changed component isolation"
        )
        self.assertIsInstance(error, error_type)
        self.assertEqual(str(error), message)

    def test_length_error_preserves_visibility_and_original_exception(self):
        self._check_rejected_sequence(
            _LengthErrorList([self.first]), ValueError, "isolation sequence length failed"
        )

    def test_item_error_preserves_visibility_and_original_exception(self):
        self._check_rejected_sequence(
            _ItemErrorList([self.first, self.second]),
            LookupError,
            "isolation sequence item failed",
        )

    def test_item_error_preserves_existing_isolation(self):
        self._check_rejected_sequence(
            _ItemErrorList([self.first, self.second]),
            LookupError,
            "isolation sequence item failed",
            preexisting=True,
        )

    def _check_ordinary(self, values):
        self.provider.isolateComponents(values, 2)
        self.assertEqual(self._state(), ((True, True), (False, True)))
        self.provider.clearIsolate()
        self.assertEqual(self._state(), ((True, True), (True, True)))

    def test_ordinary_list_control(self):
        self._check_ordinary([self.first])

    def test_ordinary_tuple_control(self):
        self._check_ordinary((self.first,))

    def test_ordinary_mixed_sequence_keeps_ignoring_non_objects(self):
        self._check_ordinary([None, self.first, object()])

    def test_empty_sequence_keeps_isolating_no_components(self):
        self.provider.isolateComponents([], 2)
        self.assertEqual(self._state(), ((False, True), (False, True)))
        self.provider.clearIsolate()
        self.assertEqual(self._state(), ((True, True), (True, True)))

    def test_non_sequence_rejection_control(self):
        before = self._state()
        with self.assertRaises(TypeError):
            self.provider.isolateComponents(object(), 2)
        self.assertEqual(self._state(), before)

    def test_invalid_mode_rejection_control(self):
        before = self._state()
        with self.assertRaises(ValueError):
            self.provider.isolateComponents([self.first], 3)
        self.assertEqual(self._state(), before)

    def _change_selection(self):
        import FreeCADGui as Gui

        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.assembly.Name, "First.Face1")
        Gui.Selection.clearSelection()

    def test_selection_clears_temporary_isolation_control(self):
        self.provider.isolateComponents([self.first], 2)
        self.assertFalse(self.provider.hasPersistentIsolation())
        self._change_selection()
        self.assertEqual(self._state(), ((True, True), (True, True)))

    def test_persistent_isolation_survives_selection_and_transactions(self):
        # https://github.com/FreeCAD/FreeCAD/issues/12142
        self.provider.isolateComponents([self.first], 2, True)
        self.assertTrue(self.provider.hasPersistentIsolation())
        self._change_selection()
        self.doc.openTransaction("Edit")
        self.first.Placement.Base = App.Vector(1, 0, 0)
        self.doc.commitTransaction()
        self.assertEqual(self._state(), ((True, True), (False, True)))

        self.provider.clearIsolate()
        self.assertFalse(self.provider.hasPersistentIsolation())
        self.assertEqual(self._state(), ((True, True), (True, True)))

    def test_isolate_selection_in_assembly_edit(self):
        # Std_IsolateSelection isolates a component picked by one of its faces, and the
        # joint isolation of the assembly does not undo it when the selection changes.
        import FreeCADGui as Gui
        from pivy import coin

        def selectable():
            # The selection is blocked in the scene only, not with the Selectable property
            result = []
            for obj in (self.first, self.second):
                root = obj.ViewObject.RootNode
                children = [root.getChild(i) for i in range(root.getNumChildren())]
                style = next(node for node in children if isinstance(node, coin.SoPickStyle))
                result.append(style.style.getValue() != coin.SoPickStyle.UNPICKABLE)
            return result

        Gui.ActiveDocument.setEdit(self.assembly)
        self.addCleanup(Gui.ActiveDocument.resetEdit)
        self.addCleanup(Gui.runCommand, "Std_EndIsolation")
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.assembly.Name, "First.Face1")
        Gui.runCommand("Std_IsolateSelection")
        self.assertEqual(selectable(), [True, False])

        self._change_selection()
        self.assertEqual(selectable(), [True, False])
        self.assertEqual(self._state(), ((True, True), (True, True)))

        Gui.runCommand("Std_EndIsolation")
        self.assertEqual(selectable(), [True, True])
        self.assertEqual(self._state(), ((True, True), (True, True)))

    def _revolute(self, group, first, position, second):
        import JointObject

        joint = group.newObject("App::FeaturePython", "Revolute")
        JointObject.Joint(joint, JointObject.JointTypes.index("Revolute"))
        JointObject.ViewProviderJoint(joint.ViewObject)
        joint.Detach1 = True
        joint.Detach2 = True
        joint.Placement1.Base = position
        joint.Reference1 = (first, [""])
        joint.Reference2 = (second, [""])
        return joint

    @staticmethod
    def _markers(joint):
        proxy = joint.ViewObject.Proxy
        return [
            tuple(switch.transform.translation.getValue().getValue())
            for switch in (proxy.switch_JCS1, proxy.switch_JCS2)
        ]

    def test_drag_moves_markers_of_all_joints(self):
        # https://github.com/FreeCAD/FreeCAD/issues/34741
        import FreeCADGui as Gui
        import JointObject
        from PySide import QtCore, QtGui, QtWidgets

        third = self.assembly.newObject("Part::Box", "Third")
        joints = self.assembly.newObject("Assembly::JointGroup", "Joints")
        grounded = joints.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(grounded, self.first)
        JointObject.ViewProviderGroundedJoint(grounded.ViewObject)
        self._revolute(joints, self.first, App.Vector(0, 0, 10), self.second)
        # Only the joint that leads to the ground is shown and redrawn during the drag.
        outer = self._revolute(joints, self.second, App.Vector(10, 0, 0), third)
        self.doc.recompute()
        self.assembly.solve()

        Gui.ActiveDocument.setEdit(self.assembly)
        self.addCleanup(Gui.ActiveDocument.resetEdit)
        self.addCleanup(QtGui.QCursor.setPos, QtGui.QCursor.pos())
        view = Gui.ActiveDocument.ActiveView
        view.viewTop()
        view.fitAll()
        viewport = view.graphicsView().viewport()

        def mouse(event_type, world, button, buttons):
            x, y = view.getPointOnScreen(world)
            ratio = viewport.devicePixelRatioF()
            point = QtCore.QPointF(x / ratio, viewport.height() - y / ratio)
            global_point = viewport.mapToGlobal(point.toPoint())
            # The dock overlay manager routes mouse events by the real cursor position.
            QtGui.QCursor.setPos(global_point)
            event = QtGui.QMouseEvent(
                event_type,
                point,
                QtCore.QPointF(global_point),
                button,
                buttons,
                QtCore.Qt.NoModifier,
            )
            QtWidgets.QApplication.sendEvent(viewport, event)
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(100, loop.quit)
            loop.exec_()

        left, none = QtCore.Qt.LeftButton, QtCore.Qt.NoButton
        path = [App.Vector(5, 5 - step, 20) for step in range(5)]
        before = self._markers(outer)
        mouse(QtCore.QEvent.MouseMove, path[0], none, none)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.assembly.Name, "Second.Face6")
        mouse(QtCore.QEvent.MouseButtonPress, path[0], left, left)
        for world in path[1:]:
            mouse(QtCore.QEvent.MouseMove, world, none, left)
        mouse(QtCore.QEvent.MouseButtonRelease, path[-1], left, none)

        self.assertGreater(
            abs(self.second.Placement.Rotation.Angle), 0.1, "The drag must turn the part"
        )
        after = self._markers(outer)
        self.assertNotEqual(after, before)
        outer.Proxy.redrawJointPlacements(outer)
        self.assertEqual(after, self._markers(outer), "The markers must be at the joint")

    def test_undo_of_deleting_a_joint_shows_both_markers(self):
        """The placements of the joint may come back before its references. The marker of a
        reference that was not there yet stayed hidden."""
        import JointObject

        joints = self.assembly.newObject("Assembly::JointGroup", "Joints")
        joint = joints.newObject("App::FeaturePython", "Fixed")
        JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
        JointObject.ViewProviderJoint(joint.ViewObject)
        refs = [(self.first, ["Face6", "Vertex7"]), (self.second, ["Face5", "Vertex1"])]
        joint.Proxy.setJointConnectors(joint, refs)
        self.doc.recompute()

        def shown():
            proxy = self.doc.getObject("Fixed").ViewObject.Proxy
            switches = (proxy.switch_JCS1, proxy.switch_JCS2)
            return [switch.whichChild.getValue() != -1 for switch in switches]

        self.assertEqual(shown(), [True, True])
        markers = self._markers(joint)
        self.doc.UndoMode = 1
        self.doc.openTransaction("Delete")
        self.doc.removeObject("Fixed")
        self.doc.commitTransaction()
        self.doc.undo()
        self.assertEqual(shown(), [True, True])
        self.assertEqual(self._markers(self.doc.getObject("Fixed")), markers)

    def test_link_array_of_component_opens_its_panel(self):
        """The link array commands replace a link component by the array. The panel of the
        array did not open then, and the transaction stayed open."""
        import FreeCADGui as Gui
        import PartGui

        link = self.assembly.newObject("App::Link", "Link")
        link.LinkedObject = self.doc.addObject("Part::Box", "Source")
        self.doc.recompute()
        self.doc.UndoMode = 1
        view = Gui.activeDocument().activeView()
        view.setActiveObject("assembly", self.assembly)
        self.addCleanup(Gui.Selection.clearSelection)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.assembly.Name, "Link.")
        Gui.runCommand("Part_LinkArrayLinear")
        self.assertIsNone(self.doc.getObject("Link"))
        opened = Gui.Control.activeDialog()
        if opened:
            Gui.Control.closeDialog()
        self.doc.abortTransaction()
        self.assertTrue(opened, "The panel of the link array did not open")
        self.assertIsNotNone(self.doc.getObject("Link"))

    def test_only_edited_assembly_shows_solver_messages(self):
        # https://github.com/FreeCAD/FreeCAD/issues/34492
        # An assembly that is no longer edited showed its solver messages again when the
        # Assembly workbench was activated.
        import FreeCADGui as Gui
        from PySide import QtCore, QtWidgets

        def panel_count():
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
            return sum(
                widget.metaObject().className() == "AssemblyGui::TaskAssemblyMessages"
                for widget in QtWidgets.QApplication.allWidgets()
            )

        self.addCleanup(Gui.activateWorkbench, Gui.activeWorkbench().name())
        Gui.activateWorkbench("AssemblyWorkbench")
        other = self.doc.addObject("Assembly::AssemblyObject", "Other")
        before = panel_count()

        Gui.ActiveDocument.setEdit(other)
        Gui.ActiveDocument.resetEdit()
        Gui.ActiveDocument.setEdit(self.assembly)
        self.assertEqual(panel_count() - before, 1)

        Gui.activateWorkbench("PartWorkbench")
        self.assertEqual(panel_count() - before, 0)
        Gui.activateWorkbench("AssemblyWorkbench")
        self.assertEqual(panel_count() - before, 1)

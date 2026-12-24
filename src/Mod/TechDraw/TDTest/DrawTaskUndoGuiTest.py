# SPDX-License-Identifier: LGPL-2.1-or-later

"""Undo while a TechDraw task is open.

TechDraw_View and TechDraw_ProjectionGroup create their objects in an open
transaction and then show the projection group task. Std_Undo removes these
objects, but the task kept raw pointers to them: any later click in the task
(e.g. a projection check box) crashed FreeCAD. Likewise, undoing the creation
of a section view while editing it left a task whose OK and Cancel crashed.
These tasks must close on undo.

The interactive tools also kept the graphics item of the view under the cursor,
which is deleted with the view: the next mouse move crashed.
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
class DrawTaskUndoGuiTest(unittest.TestCase):
    def setUp(self):
        import Part  # noqa: F401
        import TechDraw  # noqa: F401
        import TechDrawGui  # noqa: F401

        self._delete_closed_views()  # page tabs of earlier tests
        workbench = Gui.activeWorkbench()
        self.previous_workbench = workbench.name() if workbench else None
        Gui.activateWorkbench("TechDrawWorkbench")
        self.doc = App.newDocument("TDViewCreateUndo")
        self.doc.UndoMode = 1
        self.box = self.doc.addObject("Part::Box", "Box")
        self.page = self.doc.addObject("TechDraw::DrawPage", "Page")
        template = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        template.Template = str(TEMPLATE)
        self.page.Template = template
        self.doc.recompute()
        App.setActiveDocument(self.doc.Name)
        self.page.ViewObject.show()
        self._pump(200)
        self.doc.clearUndos()

    def tearDown(self):
        Gui.Selection.clearSelection()
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            self._pump(100)
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self._pump(100)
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

    def _create_then_undo(self, command):
        names = {obj.Name for obj in self.doc.Objects}
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.box.Name)
        Gui.runCommand(command)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The creation task did not open")
        created = [obj.Name for obj in self.doc.Objects if obj.Name not in names]
        self.assertTrue(created, "The command did not create a view")
        self._pump(300)

        Gui.runCommand("Std_Undo")
        self._pump(300)

        self.assertEqual([obj.Name for obj in self.doc.Objects if obj.Name not in names], [],
                         "Undo must remove the views created by the task")
        self.assertFalse(Gui.Control.activeDialog(),
                         "The task must close when undo removes the view it edits")

    def test_undo_closes_active_view_task(self):
        # Changing the background in the task that stayed open crashed.
        if QtGui.QGuiApplication.platformName() == "offscreen":
            self.skipTest("The picture of the 3D view needs OpenGL")
        self._create_then_undo("TechDraw_ActiveView")

    def test_delete_closes_active_view_task(self):
        if QtGui.QGuiApplication.platformName() == "offscreen":
            self.skipTest("The picture of the 3D view needs OpenGL")
        for name in ("ActiveView", "Page"):
            Gui.Selection.clearSelection()
            Gui.runCommand("TechDraw_ActiveView")
            self.assertTrue(self._wait(Gui.Control.activeDialog), "The task did not open")
            self._pump(300)
            self.doc.openTransaction("Delete")
            self.doc.removeObject(name)
            self.doc.commitTransaction()
            self._pump(300)
            self.assertFalse(Gui.Control.activeDialog(), f"The task must close without {name}")

    def test_undo_closes_view_task(self):
        self._create_then_undo("TechDraw_View")

    def test_undo_closes_projection_group_task(self):
        self._create_then_undo("TechDraw_ProjectionGroup")

    def test_cancel_edit_redraws_view(self):
        """The page showed the cancelled scale until the next recompute"""
        view = self._base_view()
        item = next(item for item in self._page_widget().scene().items()
                    if item.data(0) == "QGIV" and item.data(1) == view.Name)
        width = item.sceneBoundingRect().width()
        Gui.ActiveDocument.setEdit(view.Name, 0)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
        self._pump(300)
        main_window = Gui.getMainWindow()
        main_window.findChild(QtWidgets.QComboBox, "cmbScaleType").setCurrentIndex(2)
        main_window.findChild(QtWidgets.QSpinBox, "sbScaleNum").setValue(9)
        self.assertTrue(
            self._wait(lambda: item.sceneBoundingRect().width() > 1.2 * width, 5),
            "The new scale is not shown",
        )
        Gui.Control.activeTaskDialog().reject()
        self.assertTrue(
            self._wait(lambda: abs(item.sceneBoundingRect().width() - width) < 1, 5),
            "The page still shows the cancelled scale",
        )

    def _base_view(self, type_id="TechDraw::DrawViewPart"):
        view = self.doc.addObject(type_id, "BaseView")
        self.page.addView(view)
        view.Source = [self.box]
        view.Direction = App.Vector(0, 0, 1)
        view.X, view.Y = 80, 100
        self.doc.recompute()
        self.assertTrue(self._wait(lambda: len(view.getVisibleEdges()) >= 4),
                        "The base view was not projected")
        self.doc.clearUndos()
        return view

    def _edit_then_undo(self, make):
        self.doc.openTransaction("Create edited object")
        obj = make()
        self.doc.commitTransaction()
        self.doc.recompute()
        self._pump(1000)
        name = obj.Name
        Gui.ActiveDocument.setEdit(name, 0)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
        self._pump(300)

        Gui.runCommand("Std_Undo")
        self._pump(300)

        self.assertIsNone(self.doc.getObject(name), "Undo must remove the edited object")
        self.assertFalse(Gui.Control.activeDialog(),
                         "The task must close when undo removes the object it edits")

    def test_undo_closes_section_edit_task(self):
        base = self._base_view()

        def make():
            section = self.doc.addObject("TechDraw::DrawViewSection", "Section")
            self.page.addView(section)
            section.BaseView = base
            section.Source = [self.box]
            section.SectionNormal = App.Vector(0, -1, 0)
            section.SectionOrigin = App.Vector(5, 5, 5)
            section.Direction = App.Vector(0, -1, 0)
            section.X, section.Y = 200, 100
            return section

        self._edit_then_undo(make)

    def test_undo_closes_section_create_task(self):
        self._base_view()
        self.doc.openTransaction("Change box")
        self.box.Length = 20
        self.doc.commitTransaction()
        self.doc.recompute()
        self.page.ViewObject.show()
        self._pump(300)

        Gui.Selection.clearSelection()
        Gui.runCommand("TechDraw_SectionView")
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The section task did not open")
        self._pump(300)

        # Undo ends the task's open transaction; Cancel could no longer revert what the
        # task creates afterwards, so the task must close.
        Gui.runCommand("Std_Undo")
        self._pump(300)

        self.assertEqual(self.box.Length.Value, 10, "Undo must revert the last change")
        self.assertFalse(Gui.Control.activeDialog(),
                         "The section creation task must close on undo")

    def test_undo_closes_leader_edit_task(self):
        base = self._base_view()

        def make():
            leader = self.doc.addObject("TechDraw::DrawLeaderLine", "Leader")
            self.page.addView(leader)
            leader.LeaderParent = base
            leader.WayPoints = [App.Vector(0, 0, 0), App.Vector(20, 20, 0)]
            return leader

        self._edit_then_undo(make)

    def test_undo_closes_weld_symbol_edit_task(self):
        base = self._base_view()

        def make():
            leader = self.doc.addObject("TechDraw::DrawLeaderLine", "WeldLeader")
            self.page.addView(leader)
            leader.LeaderParent = base
            leader.WayPoints = [App.Vector(0, 0, 0), App.Vector(20, 20, 0)]
            weld = self.doc.addObject("TechDraw::DrawWeldSymbol", "Weld")
            self.page.addView(weld)
            weld.Leader = leader
            return weld

        self._edit_then_undo(make)

    def _page_widget(self):
        return Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, self.page.Name + "View")

    def _move_mouse(self, position):
        viewport = self._page_widget().viewport()
        event = QtGui.QMouseEvent(
            QtCore.QEvent.MouseMove,
            QtCore.QPointF(position),
            QtCore.QPointF(viewport.mapToGlobal(position)),
            QtCore.Qt.NoButton,
            QtCore.Qt.NoButton,
            QtCore.Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, event)
        self._pump()

    def _press_mouse(self, position):
        viewport = self._page_widget().viewport()
        event = QtGui.QMouseEvent(
            QtCore.QEvent.MouseButtonPress,
            QtCore.QPointF(position),
            QtCore.QPointF(viewport.mapToGlobal(position)),
            QtCore.Qt.LeftButton,
            QtCore.Qt.LeftButton,
            QtCore.Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, event)
        self._pump()

    def _hover_new_view(self, command):
        """Start a tool and move the mouse over a view that the last undo step created."""
        self.doc.openTransaction("Create view")
        view = self.doc.addObject("TechDraw::DrawViewPart", "NewView")
        self.page.addView(view)
        view.Source = [self.box]
        view.X, view.Y = 80, 100
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertTrue(self._wait(lambda: len(view.getVisibleEdges()) >= 4),
                        "The view was not projected")
        self._pump(300)

        Gui.Selection.clearSelection()
        Gui.runCommand(command)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The task did not open")
        widget = self._page_widget()
        item = next(item for item in widget.scene().items()
                    if item.data(0) == "QGIV" and item.data(1) == view.Name)
        center = item.sceneBoundingRect().center()
        widget.centerOn(center)
        self._pump()
        position = widget.mapFromScene(center)
        self._move_mouse(position)
        if command != "TechDraw_SectionView":  # it shows a section line instead
            self.assertTrue(item.isSelected(), "The tool must pick the view under the cursor")
        return view.Name, position

    def _undo_hovered_view(self, command):
        name, position = self._hover_new_view(command)
        Gui.runCommand("Std_Undo")
        self._pump(300)
        self.assertIsNone(self.doc.getObject(name), "Undo must remove the view")
        self.assertFalse(Gui.Control.activeDialog(), "The task must close on undo")
        self._move_mouse(position)

    def _delete_hovered_view(self, command):
        name, position = self._hover_new_view(command)
        self.doc.removeObject(name)
        self._pump(300)
        self._move_mouse(position)
        self._move_mouse(position + QtCore.QPoint(5, 5))
        self.assertTrue(Gui.Control.activeDialog(), "The tool can go on with another view")

    def test_undo_closes_detail_edit_task(self):
        base = self._base_view()

        def make():
            detail = self.doc.addObject("TechDraw::DrawViewDetail", "Detail")
            self.page.addView(detail)
            detail.BaseView = base
            detail.Source = [self.box]
            detail.Direction = base.Direction
            detail.XDirection = base.XDirection
            detail.Radius = 3
            return detail

        self._edit_then_undo(make)

    def test_undo_removes_view_under_detail_tool(self):
        self._undo_hovered_view("TechDraw_DetailView")

    def test_deleted_view_under_detail_tool(self):
        self._delete_hovered_view("TechDraw_DetailView")

    def test_undo_closes_broken_out_section_edit_task(self):
        base = self._base_view()
        self.doc.openTransaction("Create broken-out section")
        section = self.doc.addObject("TechDraw::DrawViewBrokenOutSection", "BrokenOut")
        section.Outline = [
            App.Vector(2, 2, 0),
            App.Vector(8, 2, 0),
            App.Vector(8, 8, 0),
            App.Vector(2, 8, 0),
        ]
        section.Depth = 4
        base.BrokenOutSections = [section]
        self.doc.commitTransaction()
        self.doc.recompute()
        self._pump(1000)
        Gui.ActiveDocument.setEdit(section.Name, 0)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
        self._pump(300)

        # Undo ends the task's transaction: Cancel could no longer revert later changes.
        Gui.runCommand("Std_Undo")
        self._pump(300)

        self.assertFalse(Gui.Control.activeDialog(), "The task must close on undo")
        self.assertFalse(self.doc.HasPendingTransaction)

    def test_undo_removes_view_under_broken_out_section_tool(self):
        self._undo_hovered_view("TechDraw_BrokenOutSectionView")

    def test_deleted_view_under_broken_out_section_tool(self):
        self._delete_hovered_view("TechDraw_BrokenOutSectionView")

    def _delete_while_editing_section(self, get_deleted, by_script=False):
        """Edit a section, delete an object, with the Delete command unless by a script, then use
        the task."""
        base = self._base_view()
        section = self.doc.addObject("TechDraw::DrawViewSection", "Section")
        self.page.addView(section)
        section.BaseView = base
        section.Source = [self.box]
        section.SectionNormal = App.Vector(0, -1, 0)
        section.SectionOrigin = App.Vector(5, 5, 5)
        section.Direction = App.Vector(0, -1, 0)
        section.X, section.Y = 200, 100
        self.doc.recompute()
        self._pump(1000)
        Gui.ActiveDocument.setEdit(section.Name, 0)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
        self._pump(300)
        deleted = get_deleted(section)
        name = deleted.Name

        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, name)
        # the page asks first, because it is not empty
        timer = QtCore.QTimer()
        timer.timeout.connect(self._accept_message)
        timer.start(50)
        if by_script:
            self.doc.removeObject(name)
        else:
            Gui.runCommand("Std_Delete")
        timer.stop()
        self.assertIsNone(self.doc.getObject(name), "The object was not deleted")
        self._pump(300)
        # It stayed open, and Cancel crashed.
        self.assertFalse(Gui.Control.activeDialog(), "The task must close with its section")
        self.assertFalse(self.doc.HasPendingTransaction)

    @staticmethod
    def _accept_message():
        box = QtWidgets.QApplication.activeModalWidget()
        if isinstance(box, QtWidgets.QMessageBox):
            # A refusal has no Yes: close it, and the test sees that the object is still there
            (box.button(QtWidgets.QMessageBox.Yes) or box.buttons()[0]).click()

    def test_delete_section_closes_its_edit_task(self):
        self._delete_while_editing_section(lambda section: section)

    def test_delete_page_closes_section_edit_task(self):
        self._delete_while_editing_section(lambda section: self.page)

    def test_delete_base_view_closes_section_edit_task(self):
        # The Delete command refuses to delete a view that has a section
        self._delete_while_editing_section(lambda section: section.BaseView, by_script=True)

    def test_deleted_view_under_section_tool(self):
        self._delete_hovered_view("TechDraw_SectionView")

    def test_delete_base_view_with_its_section_line_closes_the_tool(self):
        """The tool used the deleted item of the view on the next move of the mouse"""
        name, position = self._hover_new_view("TechDraw_SectionView")
        self._press_mouse(position)
        self._move_mouse(position + QtCore.QPoint(5, 5))
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, name)
        Gui.runCommand("Std_Delete")
        self.assertIsNone(self.doc.getObject(name))
        self._move_mouse(position)
        self._pump(300)
        self._move_mouse(position + QtCore.QPoint(5, 5))
        self.assertFalse(Gui.Control.activeDialog(), "The task must close with its view")
        self.assertFalse(self.doc.HasPendingTransaction)

    def test_section_task_goes_on_in_a_transaction_after_deleting_a_source(self):
        """The Delete command ended the transaction of the task: what was changed afterwards
        could not be undone"""
        other = self.doc.addObject("Part::Box", "OtherBox")
        other.Placement.Base = App.Vector(20, 0, 0)
        section = self.doc.addObject("TechDraw::DrawViewSection", "Section")
        self.page.addView(section)
        section.BaseView = self._base_view()
        section.Source = [self.box, other]
        section.SectionNormal = App.Vector(0, -1, 0)
        section.SectionOrigin = App.Vector(5, 5, 5)
        section.Direction = App.Vector(0, -1, 0)
        self.doc.recompute()
        self._pump(1000)
        # Deleting any object ends the transaction, not only a source of the section
        unrelated = self.doc.addObject("Part::Box", "UnrelatedBox")
        self.doc.recompute()
        for accept, other in ((False, unrelated), (False, other), (True, None)):
            with self.subTest(accept=accept):
                Gui.ActiveDocument.setEdit(section.Name, 0)
                self.assertTrue(self._wait(Gui.Control.activeDialog), "No edit task")
                self._pump(300)
                if other:
                    name = other.Name
                    timer = QtCore.QTimer()
                    timer.timeout.connect(self._accept_message)
                    timer.start(50)
                    Gui.Selection.clearSelection()
                    Gui.Selection.addSelection(self.doc.Name, other.Name)
                    Gui.runCommand("Std_Delete")
                    timer.stop()
                    self.assertIsNone(self.doc.getObject(name))
                    self._pump(300)
                self.assertTrue(Gui.Control.activeDialog(), "The task can go on")
                section.Label2 = "changed"
                dialog = Gui.Control.activeTaskDialog()
                dialog.accept() if accept else dialog.reject()
                self._pump(500)
                self.assertFalse(self.doc.HasPendingTransaction)
                self.assertEqual(section.Label2, "changed" if accept else "")
        self.doc.undo()
        self.assertEqual(section.Label2, "")

    def test_apply_sketch_based_section_after_deleting_its_object(self):
        import Part

        base = self._base_view()
        profile = self.doc.addObject("Part::Feature", "Profile")
        profile.Shape = Part.makePolygon(
            [App.Vector(-2, 5, 0), App.Vector(5, 5, 0), App.Vector(5, 3, 0), App.Vector(12, 3, 0)]
        )
        section = self.doc.addObject("TechDraw::DrawComplexSection", "Section")
        self.page.addView(section)
        section.BaseView = base
        section.Source = [self.box]
        section.CuttingToolWireObject = profile
        section.SectionNormal = App.Vector(0, -1, 0)
        section.SectionOrigin = App.Vector(5, 5, 5)
        section.Direction = App.Vector(0, -1, 0)
        self.doc.recompute()
        self._pump(1000)
        Gui.ActiveDocument.setEdit(section.Name, 0)
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
        self._pump(300)
        self.doc.removeObject(self.box.Name)

        # The task gave the section the deleted object again: "PropertyLinkList: invalid
        # document object" was thrown, and neither Apply nor OK worked any more.
        Gui.getMainWindow().findChild(QtWidgets.QCheckBox, "cbSectionCutOnly").setChecked(True)
        box = next(
            box for box in Gui.getMainWindow().findChildren(QtWidgets.QDialogButtonBox)
            if box.isVisible() and box.button(QtWidgets.QDialogButtonBox.Apply)
        )
        # queued, so that a C++ exception does not pass through Python
        QtCore.QMetaObject.invokeMethod(
            box.button(QtWidgets.QDialogButtonBox.Ok), "click", QtCore.Qt.QueuedConnection
        )
        self._pump(1000)
        self.assertTrue(section.SectionCutOnly, "OK must apply the change")
        self.assertFalse(Gui.Control.activeDialog(), "OK must close the task")

    def _hatch_face(self):
        base = self._base_view()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, base.Name, "Face0")
        Gui.runCommand("TechDraw_HatchFace")
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The hatch task did not open")
        self._pump(300)
        hatches = [obj for obj in self.doc.Objects if "Hatch" in obj.TypeId]
        self.assertEqual(len(hatches), 1, "The task did not create a hatch")
        return hatches[0].Name

    def test_undo_closes_hatch_face_task(self):
        # Changing the pattern in the task that stayed open crashed.
        name = self._hatch_face()
        Gui.runCommand("Std_Undo")
        self._pump(300)
        self.assertIsNone(self.doc.getObject(name), "Undo must remove the hatch")
        self.assertFalse(Gui.Control.activeDialog(), "The hatch task must close on undo")

    def test_delete_hatch_closes_hatch_face_task(self):
        name = self._hatch_face()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, name)
        Gui.runCommand("Std_Delete")
        self._pump(300)
        self.assertIsNone(self.doc.getObject(name), "The hatch was not deleted")
        self.assertFalse(Gui.Control.activeDialog(), "The hatch task must close with its hatch")

    def _finish_new_object(self, type_id, accept):
        """End the task that has created an object: OK makes one undo step, Cancel none"""
        created = [obj.Name for obj in self.doc.Objects if obj.isDerivedFrom(type_id)]
        self.assertEqual(len(created), 1, "The task did not create the object")
        dialog = Gui.Control.activeTaskDialog()
        dialog.accept() if accept else dialog.reject()
        self._pump(500)
        self.assertFalse(Gui.Control.activeDialog())
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertEqual(self.doc.UndoCount, 1 if accept else 0)
        if accept:
            self.doc.undo()
        self.assertIsNone(self.doc.getObject(created[0]))

    def test_new_detail_is_one_undo_step(self):
        """Cancel left two undo steps, and undoing them brought the detail back for a while"""
        view = self._base_view()
        for accept in (True, False):
            self.doc.clearUndos()
            Gui.Selection.clearSelection()
            Gui.runCommand("TechDraw_DetailView")
            self.assertTrue(self._wait(Gui.Control.activeDialog), "The task did not open")
            widget = self._page_widget()
            item = next(item for item in widget.scene().items()
                        if item.data(0) == "QGIV" and item.data(1) == view.Name)
            center = item.sceneBoundingRect().center()
            widget.centerOn(center)
            self._pump()
            for offset in (0, 20):
                position = widget.mapFromScene(center + QtCore.QPointF(offset, 0))
                self._move_mouse(position)
                self._press_mouse(position)
            self._finish_new_object("TechDraw::DrawViewDetail", accept)

    def _check_new_hatch(self, command, type_id):
        self._base_view()
        for accept in (True, False):
            self.doc.clearUndos()
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(self.doc.Name, "BaseView", "Face0")
            Gui.runCommand(command)
            self.assertTrue(self._wait(Gui.Control.activeDialog), "The task did not open")
            self._pump(300)
            # the image hatch is created by the first change
            rotation = next(
                box for box in Gui.getMainWindow().findChildren(
                    QtWidgets.QDoubleSpinBox, "dsbRotation")
                if box.isVisible()
            )
            rotation.setValue(30)
            rotation.setValue(45)
            self._pump(100)
            self._finish_new_object(type_id, accept)

    def test_new_image_hatch_is_one_undo_step(self):
        """Each change was a step, and Cancel left a hatch without a pattern"""
        self._check_new_hatch("TechDraw_Hatch", "TechDraw::DrawHatch")

    def test_new_geometric_hatch_is_one_undo_step(self):
        """Cancel left two undo steps"""
        self._check_new_hatch("TechDraw_GeometricHatch", "TechDraw::DrawGeomHatch")

    def _check_deletion_under_new_hatch(self, command, type_id):
        """The task stayed open, and the next change used the deleted objects"""
        for delete_view in (False, True):
            if not self.doc.getObject("BaseView"):
                self._base_view()
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(self.doc.Name, "BaseView", "Face0")
            Gui.runCommand(command)
            self.assertTrue(self._wait(Gui.Control.activeDialog), "The task did not open")
            self._pump(300)
            rotation = next(
                box for box in Gui.getMainWindow().findChildren(
                    QtWidgets.QDoubleSpinBox, "dsbRotation")
                if box.isVisible()
            )
            rotation.setValue(30)
            hatch = next(obj.Name for obj in self.doc.Objects if obj.isDerivedFrom(type_id))
            self.doc.removeObject("BaseView" if delete_view else hatch)
            rotation.setValue(45)  # before the task has closed
            self._pump(500)
            self.assertFalse(Gui.Control.activeDialog(), "The task must close")
            self.assertIsNone(self.doc.getObject(hatch), "The hatch must not stay or come back")
            self.assertFalse(self.doc.HasPendingTransaction)

    def test_deletion_under_new_image_hatch(self):
        self._check_deletion_under_new_hatch("TechDraw_Hatch", "TechDraw::DrawHatch")

    def test_deletion_under_new_geometric_hatch(self):
        self._check_deletion_under_new_hatch(
            "TechDraw_GeometricHatch", "TechDraw::DrawGeomHatch")

    def test_cancel_view_turned_into_group(self):
        """Cancel used the group that it had just removed"""
        for _ in range(3):
            view = self._base_view("TechDraw::DrawProjGroupItem")  # as TechDraw_View makes it
            scale = view.Scale
            Gui.ActiveDocument.setEdit(view.Name, 0)
            self.assertTrue(self._wait(Gui.Control.activeDialog), "The edit task did not open")
            self._pump(300)
            main_window = Gui.getMainWindow()
            box = next(
                box for box in (main_window.findChild(QtWidgets.QCheckBox, f"chkView{index}")
                                for index in range(10))
                if box and box.isVisible() and box.isEnabled() and not box.isChecked()
            )
            QtCore.QTimer.singleShot(0, box.click)
            self.assertTrue(
                self._wait(lambda: any(obj.isDerivedFrom("TechDraw::DrawProjGroup")
                                       for obj in self.doc.Objects)),
                "The view was not turned into a group",
            )
            self._pump(300)
            Gui.Control.activeTaskDialog().reject()
            self._pump(500)
            self.assertFalse(
                [obj.Name for obj in self.doc.Objects
                 if obj.isDerivedFrom("TechDraw::DrawProjGroup")])
            self.assertEqual(self.page.Views, [view])
            self.assertEqual(view.Scale, scale)
            self.doc.removeObject(view.Name)
            self._pump(100)

    def test_reset_after_deleting_new_broken_out_section(self):
        view = self._base_view()
        Gui.Selection.clearSelection()
        Gui.runCommand("TechDraw_BrokenOutSectionView")
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The task did not open")
        widget = self._page_widget()
        item = next(item for item in widget.scene().items()
                    if item.data(0) == "QGIV" and item.data(1) == view.Name)
        widget.resize(1200, 800)
        widget.fitInView(item.sceneBoundingRect(), QtCore.Qt.KeepAspectRatio)
        center = item.sceneBoundingRect().center()
        self._pump()
        for dx, dy in ((-20, -20), (20, -20), (20, 20), (-20, 20), (-20, -20)):
            position = widget.mapFromScene(center + QtCore.QPointF(dx, dy))
            self._move_mouse(position)
            for kind, buttons in (
                (QtCore.QEvent.MouseButtonPress, QtCore.Qt.LeftButton),
                (QtCore.QEvent.MouseButtonRelease, QtCore.Qt.NoButton),
            ):
                event = QtGui.QMouseEvent(
                    kind,
                    QtCore.QPointF(position),
                    QtCore.QPointF(widget.viewport().mapToGlobal(position)),
                    QtCore.Qt.LeftButton,
                    buttons,
                    QtCore.Qt.NoModifier,
                )
                QtWidgets.QApplication.sendEvent(widget.viewport(), event)
        self._pump(300)
        self.assertEqual(len(view.BrokenOutSections), 1, "The outline made no section")

        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, view.BrokenOutSections[0].Name)
        Gui.runCommand("Std_Delete")
        self._pump(300)
        reset = Gui.getMainWindow().findChild(QtWidgets.QPushButton, "resetButton")
        reset.click()  # used to crash
        self._pump(300)
        self.assertTrue(Gui.Control.activeDialog(), "A new outline can be drawn")

    def test_new_sketch_after_undoing_the_page(self):
        self.doc.openTransaction("Create page")
        page = self.doc.addObject("TechDraw::DrawPage", "NewPage")
        self.doc.commitTransaction()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, page.Name)
        Gui.runCommand("TechDraw_NewSketch")
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The task did not open")
        name = page.Name
        del page
        Gui.runCommand("Std_Undo")
        self.assertIsNone(self.doc.getObject(name))
        # a new step empties the redo list, which held the last copy of the page
        self.doc.openTransaction("Change box")
        self.box.Length = 20
        self.doc.commitTransaction()
        self._pump(300)
        if Gui.Control.activeDialog():
            Gui.Control.activeTaskDialog().accept()  # used to crash
            self._pump(300)
        self.assertFalse([obj for obj in self.doc.Objects if "Sketch" in obj.TypeId])

    def test_closing_document_while_editing_page_sketch_restores_workbench(self):
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.page.Name)
        Gui.runCommand("TechDraw_NewSketch")
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The task did not open")
        self._pump(300)
        ok = next(
            box.button(QtWidgets.QDialogButtonBox.Ok)
            for box in Gui.getMainWindow().findChildren(QtWidgets.QDialogButtonBox)
            if box.isVisible() and box.button(QtWidgets.QDialogButtonBox.Ok)
        )
        ok.click()
        self.assertTrue(self._wait(lambda: Gui.activeDocument().getInEdit()), "No sketch editor")
        self._pump(300)
        self.assertEqual(Gui.activeWorkbench().name(), "SketcherWorkbench")

        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("TDAfterClose")
        self._pump(300)
        self.assertEqual(Gui.activeWorkbench().name(), "TechDrawWorkbench")


if __name__ == "__main__":
    unittest.main()

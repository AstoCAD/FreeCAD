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

    def test_undo_closes_view_task(self):
        self._create_then_undo("TechDraw_View")

    def test_undo_closes_projection_group_task(self):
        self._create_then_undo("TechDraw_ProjectionGroup")

    def _base_view(self):
        view = self.doc.addObject("TechDraw::DrawViewPart", "BaseView")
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


if __name__ == "__main__":
    unittest.main()

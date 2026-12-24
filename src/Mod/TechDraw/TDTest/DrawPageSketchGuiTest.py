# SPDX-License-Identifier: LGPL-2.1-or-later

"""A sketch on a drawing view, from the New Sketch task to undo and redo."""

from pathlib import Path
import time
import unittest

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtCore, QtWidgets


TEMPLATE = Path(__file__).with_name("TestTemplate.svg")


@unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
class DrawPageSketchGuiTest(unittest.TestCase):
    def setUp(self):
        import Part  # noqa: F401
        import TechDraw  # noqa: F401
        import TechDrawGui  # noqa: F401

        self._delete_closed_views()  # page tabs of earlier tests
        workbench = Gui.activeWorkbench()
        self.previous_workbench = workbench.name() if workbench else None
        Gui.activateWorkbench("TechDrawWorkbench")
        self.doc = App.newDocument("TDPageSketch")
        self.doc.UndoMode = 1
        box = self.doc.addObject("Part::Box", "Box")
        self.page = self.doc.addObject("TechDraw::DrawPage", "Page")
        template = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        template.Template = str(TEMPLATE)
        self.page.Template = template
        self.view = self.doc.addObject("TechDraw::DrawViewPart", "BaseView")
        self.page.addView(self.view)
        self.view.Source = [box]
        self.view.Direction = App.Vector(0, 0, 1)
        self.view.X, self.view.Y = 80, 100
        self.doc.recompute()
        App.setActiveDocument(self.doc.Name)
        self.page.ViewObject.show()
        self.assertTrue(
            self._wait(lambda: len(self.view.getVisibleEdges()) >= 4),
            "The base view was not projected",
        )
        self._pump(200)
        self.doc.clearUndos()

    def tearDown(self):
        Gui.Selection.clearSelection()
        if Gui.ActiveDocument and Gui.ActiveDocument.getInEdit():
            Gui.ActiveDocument.resetEdit()
            self._pump(300)
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            self._pump(100)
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

    def _sketches_on_page(self):
        widget = Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, self.page.Name + "View")
        return [item for item in widget.scene().items() if item.data(0) == "QGISketch"]

    def _select_owner(self, label):
        for tree in Gui.getMainWindow().findChildren(QtWidgets.QTreeWidget):
            top = tree.topLevelItem(0)
            if tree.isVisible() and top and top.text(0) == self.page.Label:
                found = tree.findItems(label, QtCore.Qt.MatchExactly | QtCore.Qt.MatchRecursive)
                self.assertEqual(len(found), 1, "The view is not offered as the owner")
                tree.setCurrentItem(found[0])
                return
        self.fail("The task shows no owners")

    def test_sketch_on_view(self):
        import Part

        Gui.Selection.clearSelection()
        Gui.runCommand("TechDraw_NewSketch")
        self.assertTrue(self._wait(Gui.Control.activeDialog), "The New Sketch task did not open")
        self._pump(300)
        self._select_owner(self.view.Label)
        ok = next(
            box.button(QtWidgets.QDialogButtonBox.Ok)
            for box in Gui.getMainWindow().findChildren(QtWidgets.QDialogButtonBox)
            if box.isVisible() and box.button(QtWidgets.QDialogButtonBox.Ok)
        )
        ok.click()
        self.assertTrue(
            self._wait(lambda: Gui.ActiveDocument.getInEdit()), "The sketch is not being edited"
        )
        self._pump(300)
        self.assertEqual(Gui.activeWorkbench().name(), "SketcherWorkbench")
        sketch = Gui.ActiveDocument.getInEdit().Object
        name = sketch.Name
        self.assertEqual([obj.Name for obj in self.view.Sketches], [name])

        self.doc.openTransaction("Draw circle")
        sketch.addGeometry(Part.Circle(App.Vector(5, 5, 0), App.Vector(0, 0, 1), 3))
        self.doc.commitTransaction()
        self.doc.recompute()
        Gui.ActiveDocument.resetEdit()
        self._pump(400)
        self.assertEqual(Gui.activeWorkbench().name(), "TechDrawWorkbench")
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertEqual(len(self._sketches_on_page()), 1, "The page must draw the sketch")

        while self.doc.UndoCount:
            self.doc.undo()
        self._pump(300)
        self.assertIsNone(self.doc.getObject(name))
        self.assertEqual(self._sketches_on_page(), [], "Undo must take the sketch off the page")
        while self.doc.RedoCount:
            self.doc.redo()
        self._pump(300)
        self.assertEqual([obj.Name for obj in self.view.Sketches], [name])
        self.assertEqual(len(self._sketches_on_page()), 1, "Redo must draw the sketch again")

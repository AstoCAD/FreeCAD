# SPDX-License-Identifier: LGPL-2.1-or-later
"""Deleting a view while its background task is running must not abort FreeCAD (#33900).

The view destructor waits for the task. The task reads the name of the view,
which is null once the view has been removed, and failed. waitForFinished()
rethrew that failure inside the destructor, which terminated the process.
With undo, the removed view is kept by the transaction and its task finishes
later, while the view has no name in a document: that must not crash either.
"""

import time
import unittest

import FreeCAD
import Part
import TechDraw  # noqa: F401

from .TechDrawTestUtilities import createPageWithSVGTemplate


def manyBoxes(count=20):
    """A compound of count*count boxes, so that cutting a detail of it takes a while."""
    boxes = []
    for i in range(count):
        for j in range(count):
            boxes.append(Part.makeBox(4, 4, 4, FreeCAD.Vector(i * 5, j * 5, 0)))
    return Part.makeCompound(boxes)


class DrawViewDeleteWhileRunningGuiTest(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("TDDeleteWhileRunning")
        # without undo, removeObject() destroys the view at once
        self.doc.UndoMode = 0
        self.source = self.doc.addObject("Part::Feature", "Boxes")
        self.source.Shape = manyBoxes()
        self.page = createPageWithSVGTemplate(self.doc)
        self.view = self.doc.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(self.view)
        self.view.Source = [self.source]
        # front view: in this direction the detail cut runs long enough in its thread
        self.view.Direction = FreeCAD.Vector(0, -1, 0)
        self.doc.recompute()
        self._waitFor(self.view)

    def tearDown(self):
        if self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def _waitFor(self, view, seconds=60):
        if not FreeCAD.GuiUp:
            return
        import FreeCADGui
        from PySide import QtCore

        deadline = time.monotonic() + seconds
        while not view.isProjectionReady():
            self.assertLess(time.monotonic(), deadline, "projection did not finish")
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(20, loop.quit)
            loop.exec_()
            FreeCADGui.updateGui()

    def testRemoveDetailWhileCutting(self):
        detail = self.doc.addObject("TechDraw::DrawViewDetail", "Detail")
        detail.BaseView = self.view
        detail.Direction = self.view.Direction
        detail.XDirection = self.view.XDirection
        detail.AnchorPoint = FreeCAD.Vector(0, 0, 0)
        detail.Radius = 1000
        self.page.addView(detail)
        self.doc.recompute()
        name = detail.Name
        # no event processing since the recompute: the detail cut is still running
        self.doc.removeObject(name)
        self.assertIsNone(self.doc.getObject(name))
        self.assertIsNotNone(self.doc.getObject(self.view.Name))

    def _removeWhileRunningWithUndo(self, view):
        """Remove view while its task runs, let the task finish, then undo the removal."""
        name = view.Name
        # no event processing since the recompute: the task of the view is still running
        self.doc.openTransaction("Remove view")
        self.doc.removeObject(name)
        self.doc.commitTransaction()
        self.assertIsNone(self.doc.getObject(name))
        # the undo transaction keeps the removed view, whose task finishes now
        self._waitFor(view)

        self.doc.undo()
        restored = self.doc.getObject(name)
        self.assertIsNotNone(restored)
        restored.touch()
        self.doc.recompute()
        self._waitFor(restored)
        self.assertTrue(restored.isProjectionReady())

    def testRemoveDetailWhileCuttingWithUndo(self):
        self.doc.UndoMode = 1
        detail = self.doc.addObject("TechDraw::DrawViewDetail", "Detail")
        detail.BaseView = self.view
        detail.Direction = self.view.Direction
        detail.XDirection = self.view.XDirection
        detail.AnchorPoint = FreeCAD.Vector(0, 0, 0)
        detail.Radius = 1000
        self.page.addView(detail)
        self.doc.recompute()
        self._removeWhileRunningWithUndo(detail)

    def testRemoveSectionWhileCuttingWithUndo(self):
        self.doc.UndoMode = 1
        section = self.doc.addObject("TechDraw::DrawViewSection", "Section")
        section.BaseView = self.view
        section.Source = [self.source]
        section.Direction = FreeCAD.Vector(0, 0, 1)
        section.SectionNormal = FreeCAD.Vector(0, 0, 1)
        section.SectionOrigin = FreeCAD.Vector(50, 50, 2)
        self.page.addView(section)
        self.doc.recompute()
        self._removeWhileRunningWithUndo(section)

    def testRemoveAutomaticScaleViewWhileProjectingWithUndo(self):
        """The end of the projection checks the size of the view against its page."""
        self.doc.UndoMode = 1
        view = self.doc.addObject("TechDraw::DrawViewPart", "AutomaticView")
        self.page.addView(view)
        view.Source = [self.source]
        view.Direction = FreeCAD.Vector(0, -1, 0)
        view.ScaleType = "Automatic"
        self.doc.recompute()
        self._removeWhileRunningWithUndo(view)


if __name__ == "__main__":
    unittest.main()

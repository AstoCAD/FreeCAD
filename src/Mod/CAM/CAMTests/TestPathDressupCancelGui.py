# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

import unittest

import FreeCAD
import FreeCADGui
from PySide import QtWidgets

import Path.Main.Gui.Job as PathJobGui
import Path.Op.Profile as PathProfile


class TestDressupCancel(unittest.TestCase):
    """Cancelling the first panel of the dressups whose command opens one."""

    COMMANDS = (
        "CAM_DressupAxisMap",
        "CAM_DressupDragKnife",
        "CAM_DressupTag",
        "CAM_DressupZCorrect",
    )

    def setUp(self):
        FreeCADGui.activateWorkbench("CAMWorkbench")

    def _run(self, command, check):
        with self.subTest(command=command):
            doc = FreeCAD.newDocument("TestDressupCancel")
            try:
                doc.UndoMode = 1
                box = doc.addObject("Part::Box", "Box")
                doc.recompute()
                job = PathJobGui.Create([box], openTaskPanel=False)
                profile = PathProfile.Create("Profile")
                # The dressup has to take the place of its operation, and give it back.
                last = PathProfile.Create("Last")
                doc.recompute()
                names = {obj.Name for obj in doc.Objects}
                FreeCADGui.Selection.clearSelection()
                FreeCADGui.Selection.addSelection(doc.Name, profile.Name)
                FreeCADGui.runCommand(command)
                self.assertIsNotNone(FreeCADGui.Control.activeTaskDialog())
                (dressup,) = [obj for obj in job.Operations.Group if obj.Name not in names]
                self.assertEqual(job.Operations.Group, [dressup, last])
                check(doc, job, [profile, last], names)
            finally:
                if FreeCADGui.Control.activeTaskDialog():
                    FreeCADGui.Control.closeDialog()
                FreeCAD.closeDocument(doc.Name)

    def _press(self, button):
        """Presses a button of the open panel, as the user does."""
        kind = getattr(QtWidgets.QDialogButtonBox.StandardButton, button)
        buttons = [
            box.button(kind)
            for box in FreeCADGui.getMainWindow().findChildren(QtWidgets.QDialogButtonBox)
            if box.button(kind)
        ]
        self.assertEqual(len(buttons), 1)
        buttons[0].click()
        FreeCADGui.updateGui()
        self.assertIsNone(FreeCADGui.Control.activeTaskDialog())

    def _check_not_created(self, doc, job, operations, names):
        self.assertEqual({obj.Name for obj in doc.Objects}, names)
        self.assertEqual(job.Operations.Group, operations)
        self.assertTrue(operations[0].ViewObject.Visibility)
        self.assertFalse(doc.HasPendingTransaction)
        self.assertIsNone(FreeCADGui.getDocument(doc.Name).getInEdit())

    def test00_cancel_button(self):
        """The Cancel button removes the new dressup."""

        def check(doc, *args):
            self._press("Cancel")
            self._check_not_created(doc, *args)

        for command in self.COMMANDS:
            self._run(command, check)

    def test01_reject(self):
        """Leaving the panel another way removes it too, and so does undo."""

        def check(doc, *args):
            FreeCADGui.Control.activeTaskDialog().reject()
            self._check_not_created(doc, *args)
            doc.undo()
            doc.undo()
            self._check_not_created(doc, *args)

        for command in self.COMMANDS:
            self._run(command, check)

    def test02_ok_then_cancel(self):
        """OK keeps the dressup, and so does Cancel in a later edit."""

        def check(doc, job, operations, names):
            self._press("Ok")
            dressup, last = job.Operations.Group
            self.assertEqual([dressup.Base, last], operations)
            # Nothing left open that the next edit would become a part of.
            self.assertFalse(doc.HasPendingTransaction)
            dressup.ViewObject.Document.setEdit(dressup.ViewObject, 0)
            self._press("Cancel")
            self.assertEqual(job.Operations.Group, [dressup, last])
            self.assertEqual({obj.Name for obj in doc.Objects}, names | {dressup.Name})

        for command in self.COMMANDS:
            self._run(command, check)

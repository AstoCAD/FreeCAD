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
import Path.Dressup.Gui.Tags as PathDressupTagGui
import Path.Main.Gui.Job as PathJobGui
import Path.Op.Profile as PathProfile


class TestDressupHoldingTagsTaskPanel(unittest.TestCase):
    """Tests for the holding tags dressup task panel."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TestDressupHoldingTagsGui")
        FreeCAD.setActiveDocument(self.doc.Name)
        self.doc.UndoMode = 1
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        self.job = PathJobGui.Create([box], openTaskPanel=False)
        self.profile = PathProfile.Create("Profile")
        self.doc.recompute()
        self.names = {obj.Name for obj in self.doc.Objects}

    def tearDown(self):
        FreeCADGui.Control.closeDialog()
        FreeCAD.closeDocument(self.doc.Name)

    def _create(self):
        dressup = PathDressupTagGui.Create(self.profile)
        self.assertIsNotNone(dressup)
        dialog = FreeCADGui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog)
        return dressup, dialog

    def _check_not_created(self):
        self.assertEqual({obj.Name for obj in self.doc.Objects}, self.names)
        self.assertEqual(self.job.Operations.Group, [self.profile])
        self.assertTrue(self.profile.ViewObject.Visibility)

    def test00_cancel_new_dressup(self):
        """Cancelling the panel of a new dressup does not create it."""
        visible = self.job.ViewObject.isVisible()
        dressup, dialog = self._create()
        dialog.reject()

        self._check_not_created()
        self.assertEqual(self.job.ViewObject.isVisible(), visible)
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertIsNone(FreeCADGui.Control.activeTaskDialog())
        self.assertIsNone(FreeCADGui.getDocument(self.doc.Name).getInEdit())

    def test01_ok_new_dressup(self):
        """Accepting the panel of a new dressup keeps it."""
        dressup, dialog = self._create()
        dialog.accept()

        self.assertEqual(self.job.Operations.Group, [dressup])
        self.assertFalse(self.profile.ViewObject.Visibility)

    def test02_cancel_edit_keeps_dressup(self):
        """Cancelling a later edit of the dressup keeps it and its tags."""
        dressup, dialog = self._create()
        dialog.accept()
        positions = list(dressup.Positions)

        dressup.ViewObject.Document.setEdit(dressup.ViewObject, 0)
        dialog = FreeCADGui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog)
        dialog.reject()

        self.assertEqual(self.job.Operations.Group, [dressup])
        self.assertEqual(dressup.Positions, positions)

    def test03_undo_after_cancel(self):
        """Undoing the steps of a cancelled dressup leaves the operation in the job."""
        self.doc.clearUndos()
        dressup, dialog = self._create()
        dialog.reject()
        while self.doc.UndoCount:
            self.doc.undo()

        self._check_not_created()

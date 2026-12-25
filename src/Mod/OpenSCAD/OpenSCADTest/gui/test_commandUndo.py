# SPDX-License-Identifier: LGPL-2.1-or-later
"""Undo of the OpenSCAD commands that change the document."""

import unittest
from unittest import mock

import FreeCAD as App
import FreeCADGui as Gui
import Mesh
import Part
import OpenSCADCommands  # registers the OpenSCAD commands


class TestCommandUndo(unittest.TestCase):
    """Each command must be one undo step that reverts all of its changes."""

    def setUp(self):
        # Built without transactions, like a document opened from a CSG file.
        self.doc = App.newDocument("OpenSCADCommandUndo")
        self.doc.UndoMode = 1
        cube = self.doc.addObject("Part::Box", "Cube")
        cylinder = self.doc.addObject("Part::Cylinder", "Cylinder")
        fusion = self.doc.addObject("Part::MultiFuse", "Fusion")
        fusion.Shapes = [cube, cylinder]
        fusion.Placement.Base = App.Vector(0, 0, 10)
        self.doc.recompute()
        self.before = self._state()

    def tearDown(self):
        Gui.Selection.clearSelection()
        App.closeDocument(self.doc.Name)

    def _state(self):
        state = {obj.Name: obj.Placement.Base.z for obj in self.doc.Objects}
        fusion = self.doc.getObject("Fusion")
        if fusion:
            state["Fusion.Shapes"] = [obj.Name for obj in fusion.Shapes]
        return state

    def _run_undo_redo(self, command, selected="Fusion"):
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.getObject(selected))
        Gui.runCommand(command)
        after = self._state()
        self.assertNotEqual(after, self.before)
        self.assertEqual(len(self.doc.UndoNames), 1)

        self.doc.undo()
        self.assertEqual(self._state(), self.before)

        self.doc.redo()
        self.assertEqual(self._state(), after)
        return after

    def test_explode_group(self):
        after = self._run_undo_redo("OpenSCAD_ExplodeGroup")
        self.assertNotIn("Fusion", after)
        self.assertEqual(after["Cube"], 10)

    def test_expand_placements(self):
        after = self._run_undo_redo("OpenSCAD_ExpandPlacements")
        self.assertEqual(after["Fusion"], 0)
        self.assertEqual(after["Cube"], 10)

    def test_remove_subtree(self):
        after = self._run_undo_redo("OpenSCAD_RemoveSubtree")
        self.assertEqual(after, {})

    def test_refine_shape_feature(self):
        after = self._run_undo_redo("OpenSCAD_RefineShapeFeature")
        self.assertIn("refine", after)

    def test_increase_tolerance_feature(self):
        after = self._run_undo_redo("OpenSCAD_IncreaseToleranceFeature")
        self.assertIn("tolerance", after)

    def test_edges_to_faces(self):
        # Added without a transaction, like the objects of setUp.
        square = self.doc.addObject("Part::Feature", "Square")
        square.Shape = Part.makePolygon(
            [App.Vector(0, 0, 0), App.Vector(10, 0, 0), App.Vector(10, 10, 0),
             App.Vector(0, 10, 0), App.Vector(0, 0, 0)]
        )
        self.doc.recompute()
        self.before = self._state()
        after = self._run_undo_redo("OpenSCAD_Edgestofaces", "Square")
        self.assertIn("facefromedges_0", after)

    def _run_mesh_command(self, command, accepted):
        # Added without a transaction, like the objects of setUp.
        mesh = self.doc.addObject("Mesh::Feature", "Mesh")
        mesh.Mesh = Mesh.createBox(1, 2, 3)
        self.before = self._state()
        # The mesh functions need the OpenSCAD program, which may be missing.
        function = command[len("OpenSCAD_"):-len("Feature")].lower()
        with (
            mock.patch.object(OpenSCADCommands.QtGui, "QInputDialog") as dialog,
            mock.patch.object(OpenSCADCommands.OpenSCADUtils, function, lambda msh, vec: msh),
        ):
            dialog.getItem.return_value = ("[1;1;1]", accepted)
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(mesh)
            Gui.runCommand(command)
            dialog.getItem.assert_called_once()

    def test_mesh_commands(self):
        for name in ("Mirror", "Scale", "Resize"):
            with self.subTest(name):
                self._run_mesh_command(f"OpenSCAD_{name}MeshFeature", True)
                self.assertIn(name.lower(), self._state())
                self.assertEqual(self.doc.UndoNames, [f"{name} Mesh Feature"])
                self.doc.undo()
                self.assertEqual(self._state(), self.before)
                self.doc.clearUndos()
                self.doc.removeObject("Mesh")

    def test_cancelled_mesh_commands_leave_no_undo_step(self):
        for name in ("Mirror", "Scale", "Resize"):
            with self.subTest(name):
                self._run_mesh_command(f"OpenSCAD_{name}MeshFeature", False)
                self.assertEqual(self._state(), self.before)
                self.assertEqual(self.doc.UndoNames, [])
                self.assertFalse(self.doc.HasPendingTransaction)
                self.doc.removeObject("Mesh")

# SPDX-License-Identifier: LGPL-2.1-or-later
# --------------------------------------------------------------------------
#                                                                          *
#    Copyright (c) 2026 Chris Jones github.com/ipatch                      *
#                                                                          *
#    This file is part of FreeCAD.                                         *
#                                                                          *
#    FreeCAD is free software: you can redistribute it and/or modify it    *
#    under the terms of the GNU Lesser General Public License as           *
#    published by the Free Software Foundation, either version 2.1 of the  *
#    License, or (at your option) any later version.                       *
#                                                                          *
#    FreeCAD is distributed in the hope that it will be useful, but        *
#    WITHOUT ANY WARRANTY; without even the implied warranty of            *
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
#    Lesser General Public License for more details.                       *
#                                                                          *
#    You should have received a copy of the GNU Lesser General Public      *
#    License along with FreeCAD. If not, see                               *
#    <https://www.gnu.org/licenses/>.                                      *
#                                                                          *
# --------------------------------------------------------------------------

"""Unit tests for Tree widget 'Select all instances' functionality.

See GitHub issue #26478.
- https://github.com/FreeCAD/FreeCAD/issues/26478

To run tests:
    FreeCAD -t TestTreeSelection.TestSelectAllInstances
"""

import os
import tempfile
import unittest
import FreeCAD
import FreeCADGui
from FreeCADGui import Selection

import Draft
import Part

from PySide6 import QtCore, QtGui, QtTest, QtWidgets
from PySide6.QtCore import QModelIndex, QItemSelectionModel


class TestSelectAllInstances(unittest.TestCase):
    """Test cases for 'Select all instances' tree functionality.

    These tests verify that the Std_TreeSelectAllInstances command
    correctly selects all instances of an object, including those
    that appear under link-like objects (e.g., Part::Mirroring).

    See GitHub issue #26478.
    """

    def setUp(self):
        """Set up test document with objects."""
        self.doc = FreeCAD.newDocument("TestSelectAllInstances")
        FreeCADGui.ActiveDocument = FreeCADGui.getDocument(self.doc.Name)

    def tearDown(self):
        """Clean up test document."""
        Selection.clearSelection()
        FreeCAD.closeDocument(self.doc.Name)

    def _get_tree_widget(self):
        """Get the main tree widget."""
        mw = FreeCADGui.getMainWindow()
        for widget in mw.findChildren(QtWidgets.QTreeWidget):
            if widget.topLevelItemCount() > 0:
                return widget
        return None

    def _count_tree_selections_by_name(self, name):
        """Count how many tree items with given name are selected."""
        tree = self._get_tree_widget()
        if not tree:
            return 0
        selected = tree.selectedItems()
        return len([item for item in selected if item.text(0) == name])

    def test_select_all_instances_with_mirror(self):
        """Test that 'Select all instances' selects objects under Mirror objects.

        test for issue #26478: When an object exists in a Group
        and is also referenced by Mirror objects, 'Select all instances'
        should select all instances including those under the Mirror objects.
        """
        # Create a Draft Rectangle (matches original Part::Part2DObjectPython)
        rect = Draft.make_rectangle(10, 10)
        rect.Label = "Rectangle"

        # Create a group containing the rectangle and mirrors
        group = self.doc.addObject("App::DocumentObjectGroup", "Group")
        group.addObject(rect)

        # Create mirror objects that reference the rectangle
        # Use same naming as original document
        mirror1 = self.doc.addObject("Part::Mirroring", "Rectangle (mirrored)")
        mirror1.Source = rect
        mirror1.Normal = FreeCAD.Vector(1, 0, 0)
        mirror1.Base = FreeCAD.Vector(20, 0, 0)
        group.addObject(mirror1)

        mirror2 = self.doc.addObject("Part::Mirroring", "Rectangle (mirrored)001")
        mirror2.Source = rect
        mirror2.Normal = FreeCAD.Vector(0, 1, 0)
        mirror2.Base = FreeCAD.Vector(0, 20, 0)
        group.addObject(mirror2)

        self.doc.recompute()
        FreeCADGui.updateGui()

        # Get tree widget
        tree = self._get_tree_widget()
        self.assertIsNotNone(tree, "Could not find tree widget")

        # Clear any existing selection
        tree.clearSelection()
        Selection.clearSelection()

        # Select the rectangle via Gui.Selection (this will select it in the tree)
        Selection.addSelection(self.doc.Name, rect.Name)
        FreeCADGui.updateGui()

        # Run the "Select all instances" command
        FreeCADGui.runCommand("Std_TreeSelectAllInstances", 0)
        FreeCADGui.updateGui()

        # Count selected Rectangle items in tree
        count = self._count_tree_selections_by_name("Rectangle")

        # We expect 3 instances:
        # 1. Rectangle directly in Group
        # 2. Rectangle under Rectangle (mirrored)
        # 3. Rectangle under Rectangle (mirrored)001
        self.assertEqual(
            count,
            3,
            f"Expected 3 'Rectangle' instances selected in tree, got {count}. "
            f"See GitHub issue #26478.",
        )

    def test_select_all_instances_with_cuts(self):
        """Test that 'Select all instances' selects objects used in Part::Cut operations.

        When the same object is used as the Tool in multiple Cut operations,
        'Select all instances' should select all instances.

        loosely taken from the below freecad wiki page,
        https://wiki.freecad.org/Std_TreeSelectAllInstances
        """
        # Create the shared cube (tool for all cuts)
        cube = self.doc.addObject("Part::Box", "Cube")
        cube.Length = 10
        cube.Width = 10
        cube.Height = 10

        # Create base shapes
        cylinder = self.doc.addObject("Part::Cylinder", "Cylinder")
        cylinder.Radius = 8
        cylinder.Height = 15

        sphere = self.doc.addObject("Part::Sphere", "Sphere")
        sphere.Radius = 10

        cone = self.doc.addObject("Part::Cone", "Cone")
        cone.Radius1 = 10
        cone.Radius2 = 0
        cone.Height = 15

        # Create cuts - all using the same Cube as the tool
        cut1 = self.doc.addObject("Part::Cut", "Cut")
        cut1.Base = cylinder
        cut1.Tool = cube

        cut2 = self.doc.addObject("Part::Cut", "Cut001")
        cut2.Base = sphere
        cut2.Tool = cube

        cut3 = self.doc.addObject("Part::Cut", "Cut002")
        cut3.Base = cone
        cut3.Tool = cube

        self.doc.recompute()
        FreeCADGui.updateGui()

        # Get tree widget
        tree = self._get_tree_widget()
        self.assertIsNotNone(tree, "Could not find tree widget")

        # Clear any existing selection
        tree.clearSelection()
        Selection.clearSelection()

        # Select the cube
        Selection.addSelection(self.doc.Name, cube.Name)
        FreeCADGui.updateGui()

        # Run the "Select all instances" command
        FreeCADGui.runCommand("Std_TreeSelectAllInstances", 0)
        FreeCADGui.updateGui()

        # Count selected Cube items in tree
        count = self._count_tree_selections_by_name("Cube")

        # We expect 3 instances:
        # 1. Cube under Cut
        # 2. Cube under Cut001
        # 3. Cube under Cut002
        self.assertEqual(
            count,
            3,
            f"Expected 3 'Cube' instances selected in tree, got {count}.",
        )

    def test_select_all_instances_basic(self):
        """Test basic 'Select all instances' with single object in group."""
        # Create a simple box
        box = self.doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10

        # Create a group containing the box
        group = self.doc.addObject("App::DocumentObjectGroup", "Group")
        group.addObject(box)

        self.doc.recompute()
        FreeCADGui.updateGui()

        # Get tree widget
        tree = self._get_tree_widget()
        self.assertIsNotNone(tree, "Could not find tree widget")

        # Clear and select
        tree.clearSelection()
        Selection.clearSelection()
        Selection.addSelection(self.doc.Name, box.Name)
        FreeCADGui.updateGui()

        # Run command
        FreeCADGui.runCommand("Std_TreeSelectAllInstances", 0)
        FreeCADGui.updateGui()

        # Should have at least 1 selection
        count = self._count_tree_selections_by_name("Box")
        self.assertGreaterEqual(
            count, 1, f"Expected at least 1 'Box' instance selected, got {count}."
        )

    def test_subelement_selection_preserved_on_tree_click(self):
        """Issue #30161: selecting an Origin plane in the tree must not
        replace an existing sub-element selection with a whole-object one."""

        # Create Body with Sketch on XZ plane containing a rectangle
        body = self.doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = (body.Origin.OutList[2], "")  # XZ

        sketch.addGeometry(Part.LineSegment(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(10, 0, 0)))
        sketch.addGeometry(Part.LineSegment(FreeCAD.Vector(10, 0, 0), FreeCAD.Vector(10, 10, 0)))
        sketch.addGeometry(Part.LineSegment(FreeCAD.Vector(10, 10, 0), FreeCAD.Vector(0, 10, 0)))
        sketch.addGeometry(Part.LineSegment(FreeCAD.Vector(0, 10, 0), FreeCAD.Vector(0, 0, 0)))
        self.doc.recompute()
        FreeCADGui.updateGui()

        # step 1:
        # Select vertex via Selection API (mimics 3D-view selection effect on Gui::Selection)
        Selection.clearSelection()
        Selection.addSelection(self.doc.Name, body.Name, "Sketch.Vertex1")
        FreeCADGui.updateGui()

        # step 2:
        # re-fetch tree references AFTER selection observers have run.
        # The selection observers may have recreated DocumentObjectItem nodes,
        # so any references obtained earlier could be dangling.
        tree = self._get_tree_widget()
        self.assertIsNotNone(tree, "Could not find tree widget")

        def find_index(parent_index, label):
            """Find the QModelIndex of an item with matching label, recursively."""
            model = tree.model()
            if parent_index.isValid():
                rows = model.rowCount(parent_index)
            else:
                rows = tree.topLevelItemCount()
            for i in range(rows):
                if parent_index.isValid():
                    idx = model.index(i, 0, parent_index)
                else:
                    idx = model.index(i, 0)
                text = model.data(idx)
                if text and (text == label or label in text):
                    return idx
                found = find_index(idx, label)
                if found.isValid():
                    return found
            return QModelIndex()

        xy_index = find_index(QModelIndex(), "XY-plane")
        self.assertTrue(xy_index.isValid(), "Could not locate XY-plane tree item")

        # Step 3:
        # trigger the bug. Qt-selecting the XY-plane item fires
        # QTreeWidget::itemSelectionChanged → DocumentItem::updateItemSelection.
        # Before the #30161 fix, this would push the whole Sketch into Gui::Selection.
        tree.selectionModel().select(xy_index, QItemSelectionModel.Select)
        FreeCADGui.updateGui()

        # The fix: selection must still contain the vertex sub-element, not whole Sketch
        sels = Selection.getSelectionEx(self.doc.Name, 0)  # ResolveMode::NoResolve
        sub_names = []
        for sel in sels:
            for sub in sel.SubElementNames or [""]:
                sub_names.append(sub)

        # No bare "Sketch." (whole-object) entry should appear
        self.assertNotIn(
            "Sketch.",
            sub_names,
            f"Issue #30161 regression: whole Sketch was selected. Got: {sub_names}",
        )
        # The vertex sub-element entry must survive
        self.assertTrue(
            any("Vertex" in s for s in sub_names),
            f"Vertex sub-element selection was lost. Got: {sub_names}",
        )
        # XY_Plane should now also be selected (internal name in SubElementNames)
        self.assertTrue(
            any("XY_Plane" in s for s in sub_names), f"XY_Plane was not added. Got: {sub_names}"
        )


class _TaskPanel:
    """A task panel that, like most of them, keeps other commands from altering the document."""

    def __init__(self):
        self.form = QtWidgets.QWidget()

    def accept(self):
        return True

    def reject(self):
        return True


class TestTreeContextMenu(unittest.TestCase):
    """The context menu of the tree acts on what was clicked, and only when it may."""

    # Positions of the commands in the row of icons at the top of the menu
    PASTE = 2
    RENAME = 3

    def setUp(self):
        self.doc = FreeCAD.newDocument("TestTreeContextMenu")
        self.doc.UndoMode = 1
        self.box = self.doc.addObject("Part::Box", "MenuBox")
        self.doc.recompute()
        FreeCADGui.getMainWindow().activateWindow()
        self._wait()

    def tearDown(self):
        FreeCADGui.Control.closeDialog()
        Selection.clearSelection()
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    @staticmethod
    def _wait(milliseconds=300):
        QtTest.QTest.qWait(milliseconds)

    @staticmethod
    def _find_item(label):
        flags = QtCore.Qt.MatchExactly | QtCore.Qt.MatchRecursive
        return next(
            (tree, items[0])
            for tree in FreeCADGui.getMainWindow().findChildren(QtWidgets.QTreeWidget)
            if (items := tree.findItems(label, flags, 0))
        )

    def _open_menu(self, label, use):
        """Opens the context menu of a tree item and calls use(menu) while it is open."""
        tree, item = self._find_item(label)
        tree.scrollToItem(item)
        center = tree.visualItemRect(item).center()
        errors = []

        def use_menu():
            try:
                use(QtWidgets.QApplication.activePopupWidget())
            except Exception as error:  # an exception in a slot does not fail the test
                errors.append(repr(error))
            finally:
                menu = QtWidgets.QApplication.activePopupWidget()
                if menu:
                    menu.close()

        QtCore.QTimer.singleShot(200, use_menu)
        event = QtGui.QContextMenuEvent(
            QtGui.QContextMenuEvent.Mouse, center, tree.viewport().mapToGlobal(center)
        )
        QtWidgets.QApplication.sendEvent(tree.viewport(), event)
        self._wait()
        self.assertFalse(errors, errors)
        return tree

    def _click_in_row(self, index):
        def click(menu):
            row = next(a for a in menu.actions() if isinstance(a, QtWidgets.QWidgetAction))
            widget = row.defaultWidget()
            step = (widget.width() - 40) / 6  # seven buttons of 32 pixels, margins of 4 pixels
            center = QtCore.QPoint(round(20 + index * step), widget.height() // 2)
            QtTest.QTest.mouseClick(
                widget, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, center
            )

        return self._open_menu("MenuBox", click)

    def test_paste_waits_for_the_task_panel(self):
        """Pasting would commit the changes of the panel, so that Cancel cannot revert them."""
        Selection.addSelection(self.box)
        FreeCADGui.runCommand("Std_Copy")
        self.doc.openTransaction("Edit in the panel")
        self.box.Length = 25
        FreeCADGui.Control.showDialog(_TaskPanel())
        self._wait()

        self._click_in_row(self.PASTE)
        self.assertEqual([obj.Name for obj in self.doc.Objects], ["MenuBox"])
        self.doc.abortTransaction()
        self.assertEqual(self.box.Length.Value, 10)

        FreeCADGui.Control.closeDialog()
        self._wait()
        Selection.addSelection(self.box)
        self._click_in_row(self.PASTE)
        self.assertEqual(len(self.doc.Objects), 2)

    def _rename_in_row(self, name):
        self._type_name(self._click_in_row(self.RENAME), name)

    def _rename_in_tree(self, name):
        tree, item = self._find_item("MenuBox")
        tree.setCurrentItem(item)
        tree.editItem(item, 0)
        self._type_name(tree, name)

    def _type_name(self, tree, name):
        editor = QtWidgets.QApplication.focusWidget()
        self.assertIsInstance(editor, QtWidgets.QLineEdit)
        self.assertTrue(tree.isAncestorOf(editor))
        editor.setText(name)
        QtTest.QTest.keyClick(editor, QtCore.Qt.Key_Return)
        self._wait()

    def test_rename_with_a_task_panel(self):
        """The new name belongs to the open edit, which can still be cancelled."""
        Selection.addSelection(self.box)
        self.doc.openTransaction("Edit in the panel")
        self.box.Length = 25
        FreeCADGui.Control.showDialog(_TaskPanel())
        self._wait()
        self._rename_in_row("Renamed")
        self.assertEqual(self.box.Label, "Renamed")
        self.doc.abortTransaction()
        self.assertEqual(self.box.Length.Value, 10)
        self.assertEqual(self.box.Label, "MenuBox")

    def test_rename_while_editing_through_a_link(self):
        """The edit belongs to the document of the link, its transaction to the linked one."""
        try:
            import PartDesignGui  # noqa: F401
        except ImportError:
            self.skipTest("Requires Part Design")
        body = self.doc.addObject("PartDesign::Body", "MenuBody")
        feature = body.newObject("PartDesign::AdditiveBox", "MenuFeature")
        self.doc.recompute()
        with tempfile.TemporaryDirectory() as folder:
            self.doc.saveAs(os.path.join(folder, "linked.FCStd"))
            other = FreeCAD.newDocument("TestTreeContextMenuActive")
            other.saveAs(os.path.join(folder, "linking.FCStd"))
            link = other.addObject("App::Link", "Link")
            link.LinkedObject = body
            other.recompute()
            self._wait()
            self.doc.openTransaction("Edit")
            gui_other = FreeCADGui.getDocument(other.Name)
            gui_other.setEdit(link, 0, feature.Name + ".")
            self._wait()
            self.assertTrue(FreeCADGui.Control.activeDialog())
            feature.Length = 25
            self._rename_in_tree("Renamed")
            self.assertEqual(self.box.Label, "Renamed")
            self.doc.abortTransaction()
            self.assertEqual(feature.Length.Value, 10)
            self.assertEqual(self.box.Label, "MenuBox")
            gui_other.resetEdit()
            self._wait()
            for name in list(FreeCAD.listDocuments()):
                FreeCAD.closeDocument(name)

    def test_rename_is_one_undo_step(self):
        Selection.addSelection(self.box)
        self._rename_in_row("Renamed")
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertEqual(self.box.Label, "Renamed")
        self.doc.undo()
        self.assertEqual(self.box.Label, "MenuBox")

    def test_rename_after_a_double_click_that_opens_no_task(self):
        """Activating a part with a double click prepares a transaction and leaves it so."""
        part = self.doc.addObject("App::Part", "MenuPart")
        self.doc.recompute()
        self._wait()
        FreeCADGui.ActiveDocument.ActiveView.setActiveObject("part", None)
        tree, item = self._find_item("MenuPart")
        tree.scrollToItem(item)
        center = tree.visualItemRect(item).center()
        for event_type in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonDblClick):
            event = QtGui.QMouseEvent(
                event_type,
                QtCore.QPointF(center),
                QtCore.QPointF(tree.viewport().mapToGlobal(center)),
                QtCore.Qt.LeftButton,
                QtCore.Qt.LeftButton,
                QtCore.Qt.NoModifier,
            )
            QtWidgets.QApplication.sendEvent(tree.viewport(), event)
        self._wait()
        self.assertEqual(FreeCADGui.ActiveDocument.ActiveView.getActiveObject("part"), part)
        self.assertFalse(FreeCADGui.Control.activeDialog())

        self._rename_in_tree("Renamed")
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertEqual(self.box.Label, "Renamed")
        self.doc.undo()
        self.assertEqual(self.box.Label, "MenuBox")

    def test_group_waits_for_the_task_panel_of_its_document(self):
        self.doc.openTransaction("Edit in the panel")
        self.box.Length = 25
        FreeCADGui.Control.showDialog(_TaskPanel())
        other = FreeCAD.newDocument("TestTreeContextMenuActive")
        self._wait()
        self.assertEqual(FreeCAD.ActiveDocument, other)
        enabled = []

        def group_action(menu):
            action = next(a for a in menu.actions() if a.text() == "Create Group")
            enabled.append(action.isEnabled())

        self._open_menu(self.doc.Label, group_action)
        self.assertEqual(enabled, [False])

    def test_new_group_goes_into_the_clicked_document(self):
        other = FreeCAD.newDocument("TestTreeContextMenuActive")
        self._wait()
        self.assertEqual(FreeCAD.ActiveDocument, other)

        def new_group(menu):
            names = ("Std_Group", "Create Group")
            action = next(
                a for a in menu.actions() if a.objectName() in names or a.text() in names
            )
            menu.close()
            action.trigger()

        self._open_menu(self.doc.Label, new_group)
        self.assertEqual(other.Objects, [])
        self.assertEqual(len(self.doc.findObjects("App::DocumentObjectGroup")), 1)

        self._open_menu(other.Label, new_group)
        self.assertEqual(len(other.findObjects("App::DocumentObjectGroup")), 1)
        self.assertEqual(len(self.doc.findObjects("App::DocumentObjectGroup")), 1)


class TestTreeDrop(unittest.TestCase):
    """Objects that are dropped on another item of the tree."""

    def setUp(self):
        self.params = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/TreeView")
        self.sync = self.params.GetBool("SyncPlacement", False)
        self.doc = FreeCAD.newDocument("TestTreeDrop")
        self.doc.UndoMode = 1
        self.part = self.doc.addObject("App::Part", "DropPart")
        self.part.Placement = self._placement(100)
        self.group = self.doc.addObject("App::DocumentObjectGroup", "DropGroup")
        self.part.addObject(self.group)
        self.inner = self._add_box("DropInner", 5)
        self.part.addObject(self.inner)
        self.box = self._add_box("DropBox", 7)
        self.doc.recompute()

    def tearDown(self):
        self.params.SetBool("SyncPlacement", self.sync)
        Selection.clearSelection()
        FreeCAD.closeDocument(self.doc.Name)

    @staticmethod
    def _placement(x):
        axis = FreeCAD.Vector(0, 0, 1)
        return FreeCAD.Placement(FreeCAD.Vector(x, 0, 0), FreeCAD.Rotation(axis, 30))

    def _add_box(self, name, x):
        box = self.doc.addObject("Part::Box", name)
        box.Placement = self._placement(x)
        return box

    @staticmethod
    def _find_item(label):
        flags = QtCore.Qt.MatchExactly | QtCore.Qt.MatchRecursive
        for tree in FreeCADGui.getMainWindow().findChildren(QtWidgets.QTreeWidget):
            if indexes := tree.model().match(
                tree.model().index(0, 0), QtCore.Qt.DisplayRole, label, 1, flags
            ):
                tree.scrollTo(indexes[0])  # opens the items around it
                return tree, indexes[0]
        raise LookupError(label)

    def _drop(self, source, target, height=0.5):
        """Drags an item onto another one. Returns the text of the error message, if there is one."""
        messages = []

        def close_message():
            if message := QtWidgets.QApplication.activeModalWidget():
                messages.append(message.text())
                message.close()

        timer = QtCore.QTimer()
        timer.timeout.connect(close_message)
        timer.start(50)
        QtTest.QTest.qWait(300)
        tree, index = self._find_item(source)
        tree.selectionModel().select(
            index,
            QtCore.QItemSelectionModel.ClearAndSelect | QtCore.QItemSelectionModel.Rows,
        )
        QtTest.QTest.qWait(50)
        tree, index = self._find_item(target)
        rect = tree.visualRect(index)
        pos = QtCore.QPoint(rect.left() + 10, rect.top() + int(rect.height() * height))
        data = QtCore.QMimeData()
        data.setData("application/x-qabstractitemmodeldatalist", b"")
        for event_type in (QtGui.QDragEnterEvent, QtGui.QDragMoveEvent, QtGui.QDropEvent):
            event = event_type(
                pos,
                QtCore.Qt.MoveAction | QtCore.Qt.CopyAction | QtCore.Qt.LinkAction,
                data,
                QtCore.Qt.LeftButton,
                QtCore.Qt.NoModifier,
            )
            QtWidgets.QApplication.sendEvent(tree.viewport(), event)
        # These events leave the view in its dragging state, in which the tree is not updated
        QtWidgets.QApplication.sendEvent(tree.viewport(), QtGui.QDragLeaveEvent())
        QtTest.QTest.qWait(50)
        timer.stop()
        return "".join(messages)

    def test_drop_on_the_origin_of_the_own_part(self):
        # https://github.com/FreeCAD/FreeCAD/issues/23824
        # The origin is an item of the part but not in its Group, so sorting the dropped object
        # next to it took the object out of the part.
        origin = self.part.Origin.Label
        for height in (0.1, 0.5, 0.9):
            for name in ("DropInner", "DropBox"):
                with self.subTest(height=height, name=name):
                    self.assertEqual(self._drop(name, origin, height), "")
                    self.assertIn(self.doc.getObject(name), self.part.Group)
        self.assertEqual(len(self.part.Group), 3)

    def test_drop_keeps_sorting_between_members(self):
        self.assertEqual(self._drop("DropInner", "DropGroup", 0.1), "")
        self.assertEqual(self.part.Group, [self.inner, self.group])
        self.assertEqual(self._drop("DropBox", "DropInner", 0.9), "")
        self.assertEqual(self.part.Group, [self.inner, self.box, self.group])

    def _assert_position(self, obj, expected):
        position = obj.getGlobalPlacement().Base
        self.assertLess(position.distanceToPoint(expected), 1e-7, (position, expected))

    def test_sync_placement_with_groups(self):
        # https://github.com/FreeCAD/FreeCAD/issues/19659
        # A plain group has no placement, but the part around it has one.
        root = self.doc.addObject("App::DocumentObjectGroup", "DropRoot")
        for sync in (True, False):
            with self.subTest(sync=sync):
                self.params.SetBool("SyncPlacement", sync)
                self.box.Placement = self._placement(7)
                local = self.box.Placement.Base
                self.assertEqual(self._drop("DropBox", "DropGroup"), "")
                self.assertIn(self.box, self.group.Group)
                self.assertIn(self.box, self.part.Group)
                inside = self.part.Placement.multVec(local)
                self._assert_position(self.box, local if sync else inside)

                self.assertEqual(self._drop("DropBox", "DropRoot"), "")
                self.assertEqual(root.Group, [self.box])
                self.assertNotIn(self.box, self.part.Group)
                self._assert_position(self.box, local)
                root.removeObject(self.box)

    def test_drop_into_the_object_of_an_input_property(self):
        # https://github.com/FreeCAD/FreeCAD/issues/35339
        params = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General")
        fine_grained = params.GetBool("FineGrainedRecompute", True)
        self.addCleanup(params.SetBool, "FineGrainedRecompute", fine_grained)
        params.SetBool("FineGrainedRecompute", True)

        compound = self.doc.addObject("Part::Compound", "DropCompound")
        for target in (compound, self.group, self.part):
            target.addProperty("App::PropertyLength", "Height")
            target.Height = 12
            box = self._add_box("Reads" + target.Name, 0)
            box.setExpression("Height", target.Name + ".Height")
            self.doc.recompute()

            # a normal property makes the box depend on its container
            self._drop(box.Name, target.Name)
            self.assertNotIn(target, box.InList)

            target.setPropertyStatus("Height", "Input")
            self.assertEqual(self._drop(box.Name, target.Name), "")
            self.assertIn(target, box.InList)
            target.Height = 15
            self.doc.recompute()
            self.assertEqual(box.Height.Value, 15)
            self.assertTrue(box.isValid() and target.isValid())

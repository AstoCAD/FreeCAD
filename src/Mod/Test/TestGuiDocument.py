# SPDX-License-Identifier: LGPL-2.1-or-later
"""**************************************************************************
*                                                                          *
*   Copyright (c) 2024 Ondsel <development@ondsel.com>                     *
*                                                                          *
*   This file is part of FreeCAD.                                          *
*                                                                          *
*   FreeCAD is free software: you can redistribute it and/or modify it     *
*   under the terms of the GNU Lesser General Public License as            *
*   published by the Free Software Foundation, either version 2.1 of the   *
*   License, or (at your option) any later version.                        *
*                                                                          *
*   FreeCAD is distributed in the hope that it will be useful, but         *
*   WITHOUT ANY WARRANTY; without even the implied warranty of             *
*   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU       *
*   Lesser General Public License for more details.                        *
*                                                                          *
*   You should have received a copy of the GNU Lesser General Public       *
*   License along with FreeCAD. If not, see                                *
*   <https://www.gnu.org/licenses/>.                                       *
*                                                                          *
***************************************************************************/"""

import os
import tempfile
import threading
import time
import unittest
import warnings
import zipfile

import FreeCAD
import FreeCADGui
from PySide6 import QtCore, QtWidgets

# ---------------------------------------------------------------------------
# define the functions to test the FreeCAD Gui Document code
# ---------------------------------------------------------------------------


class TestGuiDocument(unittest.TestCase):
    def testLockedViewPropertyAdditionUndoAndAbort(self):
        # https://github.com/FreeCAD/FreeCAD/issues/32285 also applies to ViewObject.
        obj = self.doc.addObject("App::FeaturePython", "LockedViewProperty")
        view = obj.ViewObject
        self.doc.clearUndos()
        self.doc.openTransaction("Add locked view property")
        view.addProperty("App::PropertyInteger", "LockedValue", locked=True)
        view.LockedValue = 123
        self.doc.commitTransaction()
        self.assertFalse(view.removeProperty("LockedValue"))
        self.doc.undo()
        self.assertNotIn("LockedValue", view.PropertiesList)
        self.doc.redo()
        self.assertEqual(view.LockedValue, 123)
        self.assertFalse(view.removeProperty("LockedValue"))
        self.doc.undo()
        self.assertNotIn("LockedValue", view.PropertiesList)

        self.doc.openTransaction("Abort locked view property")
        view.addProperty("App::PropertyInteger", "AbortedValue", locked=True)
        view.AbortedValue = 456
        self.doc.abortTransaction()
        self.assertNotIn("AbortedValue", view.PropertiesList)

    def _runGroupCommandOn(self, objects):
        # https://github.com/FreeCAD/FreeCAD/issues/22091
        FreeCADGui.Selection.clearSelection()
        self.addCleanup(FreeCADGui.Selection.clearSelection)
        for obj in objects:
            FreeCADGui.Selection.addSelection(obj)
        names = {o.Name for o in self.doc.Objects}
        FreeCADGui.runCommand("Std_Group", 0)
        created = [o for o in self.doc.Objects if o.Name not in names]
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].TypeId, "App::DocumentObjectGroup")
        return created[0]

    def testGroupCommandGroupsSelection(self):
        first = self.doc.addObject("App::FeaturePython", "First")
        second = self.doc.addObject("App::FeaturePython", "Second")
        other = self.doc.addObject("App::FeaturePython", "Other")
        self.doc.recompute()

        group = self._runGroupCommandOn([first, second])

        self.assertCountEqual(group.Group, [first, second])
        self.assertIsNone(group.getParent())
        self.assertIsNone(other.getParent())

        # a single transaction: one undo removes the group and frees the objects
        group_name = group.Name
        self.doc.undo()
        self.assertIsNone(self.doc.getObject(group_name))
        self.assertIsNone(first.getParent())
        self.assertIsNone(second.getParent())

    def testGroupCommandWithoutSelection(self):
        obj = self.doc.addObject("App::FeaturePython", "Obj")
        group = self._runGroupCommandOn([])
        self.assertEqual(group.Group, [])
        self.assertIsNone(obj.getParent())

    def testGroupCommandMovesFromCommonParentGroup(self):
        outer = self.doc.addObject("App::DocumentObjectGroup", "Outer")
        first = outer.newObject("App::FeaturePython", "First")
        second = outer.newObject("App::FeaturePython", "Second")
        self.doc.recompute()

        group = self._runGroupCommandOn([first, second])

        self.assertEqual(group.getParent(), outer)
        self.assertCountEqual(group.Group, [first, second])
        self.assertEqual(outer.Group, [group])

    def testGroupCommandMovesOutOfOtherGroups(self):
        outer1 = self.doc.addObject("App::DocumentObjectGroup", "Outer1")
        outer2 = self.doc.addObject("App::DocumentObjectGroup", "Outer2")
        first = outer1.newObject("App::FeaturePython", "First")
        second = outer2.newObject("App::FeaturePython", "Second")
        self.doc.recompute()

        group = self._runGroupCommandOn([first, second])

        self.assertIsNone(group.getParent())
        self.assertCountEqual(group.Group, [first, second])
        self.assertEqual(outer1.Group, [])
        self.assertEqual(outer2.Group, [])

    def testGroupCommandInsidePart(self):
        part = self.doc.addObject("App::Part", "Part")
        first = part.newObject("App::FeaturePython", "First")
        second = part.newObject("App::FeaturePython", "Second")
        self.doc.recompute()

        group = self._runGroupCommandOn([first, second])

        self.assertEqual(group.getParentGeoFeatureGroup(), part)
        self.assertCountEqual(group.Group, [first, second])
        self.assertEqual(first.getParentGeoFeatureGroup(), part)

    def testGroupCommandLeavesOriginAlone(self):
        part = self.doc.addObject("App::Part", "Part")
        self.doc.recompute()
        origin = part.Origin
        features = origin.OriginFeatures

        for selected in (features[3], origin):
            with self.subTest(selected=selected.Name):
                group = self._runGroupCommandOn([selected])
                self.assertIsNone(group.getParent())
                self.assertEqual(group.Group, [])
        self.assertEqual(origin.OriginFeatures, features)

        import Part  # noqa: F401, registers the type

        system = self.doc.addObject("Part::LocalCoordinateSystem", "System")
        self.doc.recompute()
        features = system.OriginFeatures
        group = self._runGroupCommandOn([features[3]])
        self.assertEqual(group.Group, [])
        self.assertEqual(system.OriginFeatures, features)
        # the coordinate system itself can be grouped
        group = self._runGroupCommandOn([system])
        self.assertEqual(group.Group, [system])

    def testGroupCommandKeepsObjectsInTheirPart(self):
        part = self.doc.addObject("App::Part", "Part")
        inside = part.newObject("App::FeaturePython", "Inside")
        outside = self.doc.addObject("App::FeaturePython", "Outside")
        self.doc.recompute()

        group = self._runGroupCommandOn([inside, outside])

        # the group lands at the root, an object of a part is not pulled out of its part
        self.assertIsNone(group.getParent())
        self.assertEqual(group.Group, [outside])
        self.assertEqual(inside.getParentGeoFeatureGroup(), part)

    def testGroupCommandKeepsContentOfSelectedGroup(self):
        # A group selected together with its content (a box selection in the tree) was
        # flattened: the content was moved out of it into the new group
        parent = self.doc.addObject("App::DocumentObjectGroup", "Parent")
        outer = parent.newObject("App::DocumentObjectGroup", "Outer")
        inner = outer.newObject("App::DocumentObjectGroup", "Inner")
        leaf = inner.newObject("App::FeaturePython", "Leaf")
        child = outer.newObject("App::FeaturePython", "Child")
        self.doc.recompute()

        group = self._runGroupCommandOn([leaf, outer, child])

        # the new group takes the place of the top-most selected object
        self.assertEqual(group.getParent(), parent)
        self.assertEqual(group.Group, [outer])
        self.assertCountEqual(outer.Group, [inner, child])
        self.assertEqual(inner.Group, [leaf])

    def testGroupCommandSkipsObjectsOfAnotherDocument(self):
        # A child picked under a link to another document resolves to an object of that
        # document: the group must not try to take it, and the local selection is still moved
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        other = FreeCAD.newDocument("TestDocOther")
        self.addCleanup(FreeCAD.closeDocument, other.Name)
        # A Part: linking to a plain group of another document raises an error
        outer = other.addObject("App::Part", "Outer")
        inner = outer.newObject("App::FeaturePython", "Inner")
        other.recompute()
        other.saveAs(os.path.join(temp_dir.name, "other.FCStd"))
        self.doc.saveAs(os.path.join(temp_dir.name, "owner.FCStd"))
        FreeCADGui.setActiveDocument(self.doc.Name)
        FreeCAD.setActiveDocument(self.doc.Name)

        link = self.doc.addObject("App::Link", "Link")
        link.LinkedObject = outer
        local = self.doc.addObject("App::FeaturePython", "Local")
        self.doc.recompute()

        FreeCADGui.Selection.clearSelection()
        self.addCleanup(FreeCADGui.Selection.clearSelection)
        FreeCADGui.Selection.addSelection(self.doc.Name, link.Name, "Inner.")
        FreeCADGui.Selection.addSelection(local)
        self.assertIn(inner, FreeCADGui.Selection.getSelection(self.doc.Name))
        names = {o.Name for o in self.doc.Objects}
        FreeCADGui.runCommand("Std_Group", 0)
        created = [o for o in self.doc.Objects if o.Name not in names]
        self.assertEqual(len(created), 1)
        group = created[0]

        self.assertEqual(group.Group, [local])
        self.assertEqual(inner.getParent(), outer)
        self.assertEqual(outer.Group, [inner])

    def setUp(self):
        # Create a new document
        self.doc = FreeCAD.newDocument("TestDoc")

    def tearDown(self):
        # Close the document
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def _findAutoSaver(self):
        app = QtWidgets.QApplication.instance()
        self.assertIsNotNone(app)

        for child in app.children():
            meta_object = child.metaObject() if hasattr(child, "metaObject") else None
            if meta_object and meta_object.className() == "Gui::AutoSaver":
                return child

        raise self.failureException("Gui::AutoSaver was not found in the QApplication object tree")

    def _recoveryArchive(self):
        return os.path.join(self.doc.TransientDir, "fc_recovery_file.fcstd")

    def _removeRecoveryArchive(self):
        archive = self._recoveryArchive()
        if os.path.exists(archive):
            os.remove(archive)

    def _invokeAutoSaverFlush(self):
        invoked = QtCore.QMetaObject.invokeMethod(
            self._findAutoSaver(),
            "flushPendingSave",
            QtCore.Qt.ConnectionType.DirectConnection,
            QtCore.Q_ARG(str, self.doc.Name),
        )
        self.assertTrue(invoked)

    def _processEventsUntil(self, predicate, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 50)
            if predicate():
                return True
            time.sleep(0.01)

        return predicate()

    def _assertRecoveryArchiveContains(self, expected_label=None):
        archive = self._recoveryArchive()
        self.assertTrue(os.path.isfile(archive))

        with zipfile.ZipFile(archive) as recovery:
            self.assertIn("Document.xml", recovery.namelist())
            self.assertIn("GuiDocument.xml", recovery.namelist())

            if expected_label is not None:
                document_xml = recovery.read("Document.xml").decode("utf-8", errors="replace")
                self.assertIn(expected_label, document_xml)

    def _writeArchiveWithoutGuiDocument(self, source_path, target_path):
        with zipfile.ZipFile(source_path, "r") as source:
            self.assertIn("Document.xml", source.namelist())
            self.assertIn("GuiDocument.xml", source.namelist())

            with zipfile.ZipFile(target_path, "w") as target:
                for item in source.infolist():
                    if item.filename == "GuiDocument.xml":
                        continue

                    target.writestr(item, source.read(item.filename))

        with zipfile.ZipFile(target_path, "r") as target:
            self.assertIn("Document.xml", target.namelist())
            self.assertNotIn("GuiDocument.xml", target.namelist())

    def testPropertyEditorSelectsQuotedEnum(self):
        from TestPropertyEditorGui import show_property_view

        show_property_view(self)
        obj = self.doc.addObject("App::VarSet", "QuoteTest")
        obj.addProperty("App::PropertyEnumeration", "Size", "Example")
        sizes = ["1/4 in", '3/8"', 'Ø 1/2"', "5/8 in"]
        obj.Size = sizes
        FreeCADGui.Selection.addSelection(obj)

        editor = FreeCADGui.getMainWindow().findChild(QtWidgets.QTreeView, "propertyEditorData")
        self.assertIsNotNone(editor)
        model = editor.model()
        role = QtCore.Qt.ItemDataRole.EditRole

        # Find the initial value independently of the translated property name.
        def sizeIndexes():
            return model.match(
                model.index(0, 1), role, sizes[0], 1, QtCore.Qt.MatchFlag.MatchRecursive
            )

        self.assertTrue(self._processEventsUntil(sizeIndexes))
        index = sizeIndexes()[0]
        for size in sizes[1:]:
            with self.subTest(size=size):
                self.assertTrue(model.setData(index, size, role))
                self.assertEqual(obj.Size, size)

    def testGetTreeRootObject(self):
        # Create objects at the root level
        group1 = self.doc.addObject("App::DocumentObjectGroup", "Group1")
        group2 = self.doc.addObject("App::DocumentObjectGroup", "Group2")
        obj1 = self.doc.addObject("App::FeaturePython", "RootObject1")
        part1 = self.doc.addObject("App::Part", "Part1")

        # Create App::Parts and groups with objects in them
        part1_obj = part1.newObject("App::FeaturePython", "Part1_Object")
        group3 = group2.newObject("App::DocumentObjectGroup", "Group1")
        group1_obj = group3.newObject("App::FeaturePython", "Group1_Object")

        # Fetch the root objects using getTreeRootObjects
        root_objects = FreeCADGui.getDocument("TestDoc").TreeRootObjects

        # Check if the new function returns the correct root objects
        expected_root_objects = [group1, group2, obj1, part1]
        self.assertEqual(set(root_objects), set(expected_root_objects))

    def testRestoreKeepsHiddenDocumentHidden(self):
        # https://github.com/FreeCAD/FreeCAD/issues/33181
        self.doc.addObject("App::FeaturePython", "Object")
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "hidden.FCStd")
            self.doc.saveCopy(path)
            hidden = FreeCAD.openDocument(path, hidden=True, temporary=True)
            try:
                FreeCAD.setActiveDocument(self.doc.Name)
                gui = FreeCADGui.getDocument(hidden.Name)
                self.assertEqual(gui.mdiViewsOfType("Gui::View3DInventor"), [])
                hidden.restore()
                FreeCADGui.updateGui()
                gui = FreeCADGui.getDocument(hidden.Name)
                self.assertEqual(gui.mdiViewsOfType("Gui::View3DInventor"), [])
                self.assertEqual(FreeCAD.ActiveDocument, self.doc)
                self.assertIsNotNone(hidden.getObject("Object"))
            finally:
                FreeCAD.closeDocument(hidden.Name)

    def testRestoreKeepsViewOfShownDocument(self):
        self.doc.addObject("App::FeaturePython", "Object")
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "shown.FCStd")
            self.doc.saveCopy(path)
            shown = FreeCAD.openDocument(path)
            try:
                gui = FreeCADGui.getDocument(shown.Name)
                self.assertEqual(len(gui.mdiViewsOfType("Gui::View3DInventor")), 1)
                shown.restore()
                FreeCADGui.updateGui()
                gui = FreeCADGui.getDocument(shown.Name)
                self.assertEqual(len(gui.mdiViewsOfType("Gui::View3DInventor")), 1)
            finally:
                FreeCAD.closeDocument(shown.Name)

    def testIssue30418(self):
        class ViewProvider:
            def __init__(self, vobj):
                vobj.Proxy = self

            def attach(self, vobj):
                self.ViewObject = vobj
                self.Object = vobj.Object

            def setEdit(self, vobj, mode):
                return True

            def unsetEdit(self, vobj, mode):
                obj = vobj.Object
                doc = obj.Document
                doc.removeObject(obj.Name)
                return True

        gui = FreeCADGui.getDocument(self.doc)

        self.doc.openTransaction("Add object")
        obj = self.doc.addObject("App::FeaturePython", "Object")
        ViewProvider(obj.ViewObject)
        self.doc.commitTransaction()
        gui.setEdit(obj, 0)
        self.doc.undo()

        self.assertTrue(True)

    def testResetEditOfObjectInLinkedDocument(self):
        # https://github.com/FreeCAD/FreeCAD/issues/35038
        # An object that is edited through a link of another document is in edit mode there. Its
        # task dialog resets the edit mode of the document the object is in.
        class ViewProvider:
            def __init__(self, vobj):
                self.editing = False
                vobj.Proxy = self

            def setEdit(self, vobj, mode):
                self.editing = True
                return True

            def unsetEdit(self, vobj, mode):
                self.editing = False
                return True

        def add(doc):
            obj = doc.addObject("App::FeaturePython", "Object")
            return obj, ViewProvider(obj.ViewObject)

        with tempfile.TemporaryDirectory() as temp_dir:
            self.doc.saveAs(os.path.join(temp_dir, "linked.FCStd"))
            linked = self.doc
            linked_gui = FreeCADGui.getDocument(linked.Name)
            obj, proxy = add(linked)
            own, own_proxy = add(linked)
            doc = FreeCAD.newDocument("TestDocWithLink")
            self.addCleanup(FreeCAD.closeDocument, doc.Name)
            doc.saveAs(os.path.join(temp_dir, "links.FCStd"))
            gui = FreeCADGui.getDocument(doc.Name)
            part = doc.addObject("App::Part", "Part")
            link = doc.addObject("App::Link", "Link")
            link.LinkedObject = obj
            part.addObject(link)
            other, other_proxy = add(doc)

            self.assertTrue(gui.setEdit(part, 0, "Link."))
            self.assertTrue(proxy.editing)
            linked_gui.resetEdit()
            self.assertFalse(proxy.editing)
            self.assertIsNone(gui.getInEdit())

            # an object of the document with the link stays in edit mode
            self.assertTrue(gui.setEdit(other, 0))
            linked_gui.resetEdit()
            self.assertTrue(other_proxy.editing)
            gui.resetEdit()
            self.assertFalse(other_proxy.editing)

            # the edit mode of the document itself comes first
            self.assertTrue(gui.setEdit(part, 0, "Link."))
            self.assertTrue(linked_gui.setEdit(own, 0))
            linked_gui.resetEdit()
            self.assertFalse(own_proxy.editing)
            self.assertTrue(proxy.editing)
            # a second call, as the Esc key makes, does not end the edit mode of a document that is
            # not the active one
            self.assertEqual(FreeCADGui.ActiveDocument.Document.Name, linked.Name)
            linked_gui.resetEdit()
            self.assertTrue(proxy.editing)
            gui.resetEdit()
            self.assertFalse(proxy.editing)

    def testIssue33181(self):
        self.doc.addObject("App::FeaturePython", "Object")

        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "hidden.FCStd")
            self.doc.saveCopy(path)
            hidden_doc = FreeCAD.openDocument(path, hidden=True, temporary=True)
            try:
                FreeCAD.setActiveDocument(self.doc.Name)
                hidden_doc.restore()

                gui = FreeCADGui.getDocument(hidden_doc.Name)
                self.assertEqual(gui.mdiViewsOfType("Gui::View3DInventor"), [])
                self.assertEqual(FreeCAD.ActiveDocument, self.doc)
            finally:
                FreeCAD.closeDocument(hidden_doc.Name)

    def testDeleteCopyOnChangeLinkKeepsReferencedObjects(self):
        # https://github.com/FreeCAD/FreeCAD/issues/13501
        # The private copies go with the link, the objects that the copies refer to stay.
        other = self.doc.addObject("App::FeaturePython", "Other")
        other.addProperty("App::PropertyFloat", "Value")
        other.Value = 7.0
        source = self.doc.addObject("App::Part", "Source")
        source.addObject(self.doc.addObject("App::FeaturePython", "Inner"))
        source.addProperty("App::PropertyFloat", "Free")
        source.addProperty("App::PropertyFloat", "Config")
        source.setPropertyStatus("Config", "CopyOnChange")
        self.doc.recompute()
        before = {obj.Name for obj in self.doc.Objects}

        link = self.doc.addObject("App::Link", "Link")
        link.LinkedObject = source
        self.doc.recompute()
        link.LinkCopyOnChange = "Owned"
        self.doc.recompute()
        copy = link.LinkedObject
        self.assertNotEqual(copy, source)
        copy.setExpression("Free", "Other.Value")
        # an object that the user puts into the private copy goes with it
        copy.addObject(self.doc.addObject("App::FeaturePython", "Added"))
        self.doc.recompute()
        self.assertEqual(copy.Free, 7.0)
        names = {obj.Name for obj in self.doc.Objects}
        self.doc.clearUndos()

        FreeCADGui.Selection.clearSelection()
        self.addCleanup(FreeCADGui.Selection.clearSelection)
        FreeCADGui.Selection.addSelection(link)
        FreeCADGui.runCommand("Std_Delete", 0)

        self.assertEqual({obj.Name for obj in self.doc.Objects}, before)

        self.doc.undo()
        self.assertEqual({obj.Name for obj in self.doc.Objects}, names)
        copy = self.doc.getObject("Link").LinkedObject
        self.assertEqual(copy.ExpressionEngine, [("Free", "Other.Value")])
        self.doc.redo()
        self.assertEqual({obj.Name for obj in self.doc.Objects}, before)

    def testViewObjectRequiresMainThread(self):
        obj = self.doc.addObject("App::FeaturePython", "ThreadGuard")

        result = {}

        def access_view_object():
            try:
                _ = obj.ViewObject
            except Exception as exc:  # pragma: no cover - exercised through assertion below
                result["exception"] = exc

        worker = threading.Thread(target=access_view_object)
        worker.start()
        worker.join()

        self.assertIn("exception", result)
        self.assertIsInstance(result["exception"], RuntimeError)
        self.assertIn("main thread", str(result["exception"]).lower())

    def testRefreshFallsBackToSyncForFeaturePython(self):
        params = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Document")
        old_async = params.GetBool("EnableAsyncRecompute", True)

        class RefreshProxy:
            def __init__(self):
                self.executed_thread_id = None

            def execute(self, obj):
                self.executed_thread_id = threading.get_ident()
                time.sleep(0.05)

        proxy = RefreshProxy()
        obj = self.doc.addObject("App::FeaturePython", "PythonFeature")
        obj.Proxy = proxy
        obj.touch()

        try:
            params.SetBool("EnableAsyncRecompute", True)

            start = time.monotonic()
            FreeCADGui.runCommand("Std_Refresh", 0)
            elapsed = time.monotonic() - start
        finally:
            params.SetBool("EnableAsyncRecompute", old_async)

        self.assertEqual(proxy.executed_thread_id, threading.get_ident())
        self.assertGreaterEqual(elapsed, 0.04)

    def testSaveCommandDoesNotUseDeprecatedAPI(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self.doc.saveAs(os.path.join(temp_dir, "TestDoc.FCStd"))
            self.doc.addObject("App::FeaturePython", "ModifiedObject")

            with warnings.catch_warnings(record=True) as caught_warnings:
                warnings.simplefilter("always", DeprecationWarning)
                FreeCADGui.runCommand("Std_Save", 0)

            deprecations = [
                warning
                for warning in caught_warnings
                if issubclass(warning.category, DeprecationWarning)
            ]
            self.assertEqual(deprecations, [])

    def _guiSaveAnswering(self, button):
        """Save the Gui document, answering any message box with the given button."""
        boxes = []
        start = time.monotonic()

        def answer():
            modal = QtWidgets.QApplication.activeModalWidget()
            if isinstance(modal, QtWidgets.QMessageBox):
                boxes.append(modal.text())
                if modal.button(button):
                    modal.button(button).click()
                else:
                    modal.reject()
            elif modal is not None and time.monotonic() - start > 10:
                modal.reject()

        poll = QtCore.QTimer()
        poll.setInterval(50)
        poll.timeout.connect(answer)
        poll.start()
        try:
            result = FreeCADGui.getDocument(self.doc.Name).save()
        finally:
            poll.stop()
        return result, boxes

    def testSaveAsksBeforeOverwritingFileChangedOnDisk(self):
        # https://github.com/FreeCAD/FreeCAD/issues/8924
        yes = QtWidgets.QMessageBox.StandardButton.Yes
        no = QtWidgets.QMessageBox.StandardButton.No
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "ChangedOnDisk.FCStd")
            self.doc.saveAs(path)

            # saving again without outside changes must not ask
            self.doc.addObject("App::FeaturePython", "First")
            result, boxes = self._guiSaveAnswering(no)
            self.assertTrue(result)
            self.assertEqual(boxes, [])

            # another program writes the file
            stat = os.stat(path)
            changed = stat.st_mtime_ns + 10_000_000_000
            os.utime(path, ns=(stat.st_atime_ns, changed))

            self.doc.addObject("App::FeaturePython", "Second")
            result, boxes = self._guiSaveAnswering(no)
            self.assertFalse(result)
            self.assertEqual(len(boxes), 1)
            self.assertIn("ChangedOnDisk.FCStd", boxes[0])
            self.assertEqual(os.stat(path).st_mtime_ns, changed)

            result, boxes = self._guiSaveAnswering(yes)
            self.assertTrue(result)
            self.assertEqual(len(boxes), 1)
            self.assertNotEqual(os.stat(path).st_mtime_ns, changed)

            # the overwritten file is the reference again
            self.doc.addObject("App::FeaturePython", "Third")
            result, boxes = self._guiSaveAnswering(no)
            self.assertTrue(result)
            self.assertEqual(boxes, [])

    def testSaveOfUnmodifiedDocumentDoesNotAskAboutFileChangedOnDisk(self):
        # nothing is written, so there is nothing to overwrite
        no = QtWidgets.QMessageBox.StandardButton.No
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "UnmodifiedChangedOnDisk.FCStd")
            self.doc.saveAs(path)
            self.doc.addObject("App::FeaturePython", "First")
            result, boxes = self._guiSaveAnswering(no)
            self.assertTrue(result)
            self.assertEqual(boxes, [])
            self.assertFalse(FreeCADGui.getDocument(self.doc.Name).Modified)

            # another program writes the file
            stat = os.stat(path)
            changed = stat.st_mtime_ns + 10_000_000_000
            os.utime(path, ns=(stat.st_atime_ns, changed))

            result, boxes = self._guiSaveAnswering(no)
            self.assertTrue(result)
            self.assertEqual(boxes, [])
            self.assertEqual(os.stat(path).st_mtime_ns, changed)

    def testRecoverySnapshotIncludesGuiDocument(self):
        self.doc.addObject("App::FeaturePython", "RecoveryGuiObject")

        self.assertTrue(FreeCAD.writeRecoverySnapshotToTransientDir(self.doc))

        self._assertRecoveryArchiveContains()

    def testRestoreWithoutGuiDocumentFitsViewAndRestoresVisibility(self):
        try:
            from pivy import coin  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest(f"Coin bindings are unavailable: {exc}") from exc

        try:
            import Part  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest(f"Part workbench objects are unavailable: {exc}") from exc

        visible_box = self.doc.addObject("Part::Box", "VisibleBox")
        hidden_cylinder = self.doc.addObject("Part::Cylinder", "HiddenCylinder")

        visible_box.Length = 25
        visible_box.Width = 20
        visible_box.Height = 15
        visible_box.Placement.Base = FreeCAD.Vector(80, 35, 45)
        visible_box.Visibility = True
        visible_box.ViewObject.Visibility = True

        hidden_cylinder.Radius = 5
        hidden_cylinder.Height = 20
        hidden_cylinder.Placement.Base = FreeCAD.Vector(120, 50, 55)
        hidden_cylinder.Visibility = False
        hidden_cylinder.ViewObject.Visibility = False

        self.doc.recompute()

        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = os.path.join(temp_dir, "with_gui_document.FCStd")
            target_path = os.path.join(temp_dir, "without_gui_document.FCStd")

            self.doc.saveAs(source_path)
            self._writeArchiveWithoutGuiDocument(source_path, target_path)

            FreeCAD.closeDocument(self.doc.Name)
            self.doc = None

            restored_doc = FreeCAD.openDocument(target_path)
            self.doc = restored_doc
            try:
                FreeCAD.setActiveDocument(restored_doc.Name)

                view = FreeCADGui.getDocument(restored_doc.Name).ActiveView
                self.assertIsNotNone(view)

                self.assertTrue(restored_doc.VisibleBox.ViewObject.Visibility)
                self.assertFalse(restored_doc.HiddenCylinder.Visibility)
                self.assertFalse(restored_doc.HiddenCylinder.ViewObject.Visibility)

                def cameraIsFitted():
                    position = view.getCameraNode().position.getValue().getValue()
                    return sum(abs(component) for component in position) > 10.0

                self.assertTrue(self._processEventsUntil(cameraIsFitted), view.getCamera())
            finally:
                if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
                    FreeCAD.closeDocument(self.doc.Name)
                self.doc = None

    def testAutoSaverFlushWritesRecoverySnapshot(self):
        obj = self.doc.addObject("App::FeaturePython", "AutoSaveGuiObject")
        obj.Label = "AutoSaveImmediate"
        self._removeRecoveryArchive()

        self._invokeAutoSaverFlush()

        self._assertRecoveryArchiveContains(expected_label="AutoSaveImmediate")

    def testAutoSaverRetriesWhenDocumentBecomesStable(self):
        obj = self.doc.addObject("App::FeaturePython", "AutoSaveBlockedObject")
        self._removeRecoveryArchive()

        self.doc.openTransaction("AutoSaveBlocked")
        obj.Label = "AutoSaveRetried"
        self._invokeAutoSaverFlush()

        self.assertFalse(os.path.exists(self._recoveryArchive()))

        self.doc.abortTransaction()

        self.assertTrue(self._processEventsUntil(lambda: os.path.exists(self._recoveryArchive())))
        self._assertRecoveryArchiveContains()

    def testAutoSaverStableSignalDoesNotBypassTimeout(self):
        obj = self.doc.addObject("App::FeaturePython", "AutoSaveStableObject")
        self._removeRecoveryArchive()

        self.doc.openTransaction("AutoSaveStable")
        obj.Label = "AutoSaveStillPending"
        self.doc.commitTransaction()

        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 50)
        self.assertFalse(os.path.exists(self._recoveryArchive()))

    def testAutoSaverCoalescesBlockedFlushesToLatestCommittedState(self):
        obj = self.doc.addObject("App::FeaturePython", "AutoSaveChurnObject")
        self._removeRecoveryArchive()

        self.doc.openTransaction("AutoSaveChurn")
        for index in range(8):
            obj.Label = f"AutoSaveBurst{index}"
            self._invokeAutoSaverFlush()

        self.assertFalse(os.path.exists(self._recoveryArchive()))

        self.doc.commitTransaction()

        self.assertTrue(self._processEventsUntil(lambda: os.path.exists(self._recoveryArchive())))
        self._assertRecoveryArchiveContains(expected_label="AutoSaveBurst7")

    def testSaveDispatchesToFocusedMacroEditor(self):
        with tempfile.TemporaryDirectory() as temp_dir:

            self.doc.saveAs(os.path.join(temp_dir, "TestDoc.FCStd"))
            doc_path = self.doc.FileName

            macro_path = os.path.join(temp_dir, "test_macro.FCMacro")
            with open(macro_path, "w", encoding="utf-8") as macro_file:
                macro_file.write("# original\n")

            FreeCADGui.open(macro_path)

            main_window = FreeCADGui.getMainWindow()

            def active_type_id():
                view = main_window.getActiveWindow()
                return view.getTypeId() if view else ""

            self.assertTrue(self._processEventsUntil(lambda: "EditorView" in active_type_id()))

            editor = main_window.getActiveWindow()

            self.assertIn("EditorView", editor.getTypeId())

            text_edits = [
                widget
                for widget in main_window.findChildren(QtWidgets.QPlainTextEdit)
                if widget.toPlainText().startswith("# original")
            ]

            self.assertEqual(len(text_edits), 1)

            text_edit = text_edits[0]

            def closeEditor():
                text_edit.document().setModified(False)
                main_window.removeWindow(editor)
                QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)

            self.addCleanup(closeEditor)

            text_edit.insertPlainText("# modified\n")

            QtWidgets.QApplication.processEvents(
                QtCore.QEventLoop.ProcessEventsFlag.AllEvents,
                50,
            )

            self.assertTrue(editor.supportMessage("Save"))

            gui_doc = FreeCADGui.getDocument(self.doc.Name)

            self.doc.addObject("App::FeaturePython", "ModifiedObject")

            self.assertTrue(gui_doc.Modified)

            doc_mtime_before = os.stat(doc_path).st_mtime_ns

            FreeCADGui.runCommand("Std_Save", 0)

            with open(macro_path, encoding="utf-8") as macro_file:
                macro_contents = macro_file.read()

            self.assertIn("# modified", macro_contents)
            self.assertTrue(gui_doc.Modified)

            doc_mtime_after = os.stat(doc_path).st_mtime_ns

            # Std_Save must reach the focused macro editor, not the active document,
            # the macro is written and the document is left untouched
            self.assertEqual(doc_mtime_after, doc_mtime_before)

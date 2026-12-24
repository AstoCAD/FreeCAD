# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 FreeCAD contributors
# SPDX-FileNotice: Part of the FreeCAD project.

"""GUI regression tests for odd arguments given to the FreeCADGui Python API.

These calls used to crash the application instead of raising a Python exception.

To run tests:
    FreeCAD -t TestGuiPythonApiGui
"""

import sys
import unittest

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets


class TestSelectionGateGui(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("TestSelectionGate")
        self.group = self.doc.addObject("App::DocumentObjectGroup", "Group")
        self.other = self.doc.addObject("App::FeaturePython", "Other")
        FreeCADGui.Selection.clearSelection()

    def tearDown(self):
        FreeCADGui.Selection.removeSelectionGate()
        FreeCADGui.Selection.clearSelection()
        FreeCAD.closeDocument(self.doc.Name)

    def test_filter_gate_keeps_filter_alive(self):
        selection_filter = FreeCADGui.Selection.Filter("SELECT App::DocumentObjectGroup")
        refs = sys.getrefcount(selection_filter)
        FreeCADGui.Selection.addSelectionGate(selection_filter)
        # the gate holds a reference to the filter object
        self.assertEqual(sys.getrefcount(selection_filter), refs + 1)
        FreeCADGui.Selection.removeSelectionGate()
        self.assertEqual(sys.getrefcount(selection_filter), refs)

    def test_filter_gate_with_resolve_mode(self):
        selection_filter = FreeCADGui.Selection.Filter("SELECT App::DocumentObjectGroup")
        FreeCADGui.Selection.addSelectionGate(selection_filter, 0)
        FreeCADGui.Selection.addSelection(self.other)
        FreeCADGui.Selection.addSelection(self.group)
        self.assertEqual(FreeCADGui.Selection.getSelection(), [self.group])
        FreeCADGui.Selection.removeSelectionGate()

    def test_filter_gate_outlives_python_reference(self):
        FreeCADGui.Selection.addSelectionGate(
            FreeCADGui.Selection.Filter("SELECT App::DocumentObjectGroup")
        )
        FreeCADGui.Selection.addSelection(self.other)
        FreeCADGui.Selection.addSelection(self.group)
        self.assertEqual(FreeCADGui.Selection.getSelection(), [self.group])
        FreeCADGui.Selection.removeSelectionGate()


class TestViewObjectClassGui(unittest.TestCase):
    """An observer is told about properties set while a view provider is being constructed. The
    Python object made for it then had the class of the base view provider, for good."""

    class Observer:
        def __init__(self):
            self.changes = []

        def slotBeforeChangeObject(self, view, prop):
            self.changes.append(("before", type(view).__name__, prop))

        def slotChangedObject(self, view, prop):
            self.changes.append(("changed", type(view).__name__, prop))

    def view_classes(self):
        doc = FreeCAD.newDocument("TestViewObjectClass")
        try:
            result = {}
            for kind in ("Part::Box", "PartDesign::Body", "Assembly::AssemblyObject"):
                result[kind] = type(doc.addObject(kind, "Object").ViewObject)
            return result
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_observer_does_not_change_the_class(self):
        import Assembly  # noqa: F401
        import AssemblyGui  # noqa: F401
        import Part  # noqa: F401
        import PartDesignGui  # noqa: F401

        expected = self.view_classes()
        observer = self.Observer()
        FreeCADGui.addDocumentObserver(observer)
        try:
            self.assertEqual(self.view_classes(), expected)
            doc = FreeCAD.newDocument("TestViewObjectClassChange")
            try:
                box = doc.addObject("Part::Box", "Box")
                observer.changes.clear()
                box.ViewObject.Transparency = 40
                name = type(box.ViewObject).__name__
                self.assertIn(("before", name, "Transparency"), observer.changes)
                self.assertIn(("changed", name, "Transparency"), observer.changes)
                self.assertTrue(hasattr(box.ViewObject, "DiffuseColor"))
            finally:
                FreeCAD.closeDocument(doc.Name)
        finally:
            FreeCADGui.removeDocumentObserver(observer)


class TestToggleTreeItemGui(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("TestToggleTreeItem")
        self.other_doc = FreeCAD.newDocument("TestToggleTreeItemOther")
        self.group = self.doc.addObject("App::DocumentObjectGroup", "Group")
        self.foreign = self.other_doc.addObject("App::DocumentObjectGroup", "Foreign")
        self.gui_doc = FreeCADGui.getDocument(self.doc.Name)

    def tearDown(self):
        FreeCAD.closeDocument(self.other_doc.Name)
        FreeCAD.closeDocument(self.doc.Name)

    def test_toggle_object_of_this_document(self):
        for mode in range(4):
            self.gui_doc.toggleTreeItem(self.group, mode)

    def test_toggle_object_of_other_document_raises(self):
        with self.assertRaises(ValueError):
            self.gui_doc.toggleTreeItem(self.foreign)

    def test_toggle_deleted_object_raises(self):
        obj = self.doc.addObject("App::DocumentObjectGroup", "Deleted")
        self.doc.removeObject(obj.Name)
        with self.assertRaises(ValueError):
            self.gui_doc.toggleTreeItem(obj, 2)


class TestTaskDialogAfterCloseGui(unittest.TestCase):
    class Panel:
        def __init__(self):
            from PySide import QtWidgets

            self.form = QtWidgets.QWidget()

    def setUp(self):
        self.doc = FreeCAD.newDocument("TestTaskDialogAfterClose")
        FreeCADGui.Control.closeDialog()

    def tearDown(self):
        FreeCADGui.Control.closeDialog()
        FreeCAD.closeDocument(self.doc.Name)

    def show_and_close(self):
        FreeCADGui.Control.showDialog(self.Panel())
        dialog = FreeCADGui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog)
        methods = [dialog.getDocumentName, dialog.getStandardButtons, dialog.accept]
        FreeCADGui.Control.closeDialog()
        FreeCADGui.updateGui()
        return dialog, methods

    def test_repr_after_close_raises(self):
        dialog, _ = self.show_and_close()
        with self.assertRaises(RuntimeError):
            repr(dialog)

    def test_bound_methods_after_close_raise(self):
        _, methods = self.show_and_close()
        for method in methods:
            with self.assertRaises(RuntimeError):
                method()

    def test_methods_while_open(self):
        FreeCADGui.Control.showDialog(self.Panel())
        dialog = FreeCADGui.Control.activeTaskDialog()
        self.assertIn("Task Dialog", repr(dialog))
        dialog.setDocumentName(self.doc.Name)
        self.assertEqual(dialog.getDocumentName(), self.doc.Name)
        self.assertIsInstance(dialog.getStandardButtons(), int)


class TestWidgetsOfClosedPanelGui(unittest.TestCase):
    """The Python objects of the widgets of a closed task panel must not be used for the widgets
    of the next one, which can get the same addresses."""

    UI = """<?xml version="1.0" encoding="UTF-8"?>
<ui version="4.0"><class>Form</class><widget class="QWidget" name="Form">
<layout class="QVBoxLayout" name="layout">
<item><widget class="QLineEdit" name="probeEdit"/></item>
<item><widget class="QCheckBox" name="probeCheck"/></item>
</layout></widget></ui>"""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TestWidgetsOfClosedPanel")

    def tearDown(self):
        FreeCADGui.Control.closeDialog()
        FreeCAD.closeDocument(self.doc.Name)

    def test_open_and_close(self):
        import os
        import tempfile

        class Panel:
            def __init__(self, path):
                self.form = FreeCADGui.PySideUic.loadUi(path)

        main_window = FreeCADGui.getMainWindow()
        kept = []
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "panel.ui")
            with open(path, "w", encoding="utf-8") as file:
                file.write(self.UI)
            for _ in range(30):
                panel = Panel(path)
                widgets = [panel.form, panel.form.probeEdit, panel.form.probeCheck]
                FreeCADGui.Control.showDialog(panel)
                for kind, name in (
                    (QtWidgets.QLineEdit, "probeEdit"),
                    (QtWidgets.QCheckBox, "probeCheck"),
                ):
                    found = main_window.findChild(kind, name)
                    self.assertIs(type(found), kind)
                    self.assertEqual(found.objectName(), name)
                FreeCADGui.Control.closeDialog()
                QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
                kept.append(widgets)
        for widgets in kept:
            for widget in widgets:
                # and not a crash
                self.assertRaises(RuntimeError, widget.objectName)


class TestClosedDocumentObjectGui(unittest.TestCase):
    """Objects of a closed document have no C++ object any more."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TestClosedDocumentObject")
        self.group = self.doc.addObject("App::DocumentObjectGroup", "Group")
        self.gui_doc = FreeCADGui.getDocument(self.doc.Name)
        other_doc = FreeCAD.newDocument("TestClosedDocumentObjectOther")
        self.closed = other_doc.addObject("App::DocumentObjectGroup", "Closed")
        self.closed_view = self.closed.ViewObject
        FreeCAD.closeDocument(other_doc.Name)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def test_toggle_tree_item(self):
        with self.assertRaises(ValueError):
            self.gui_doc.toggleTreeItem(self.closed)
        with self.assertRaises(ValueError):
            self.gui_doc.toggleTreeItem(self.closed, 0, "Face1")

    def test_view_object_of_closed_document(self):
        with self.assertRaises(ValueError):
            self.gui_doc.scrollToTreeItem(self.closed_view)
        with self.assertRaises(ValueError):
            self.gui_doc.toggleInSceneGraph(self.closed_view)

    def test_export(self):
        with self.assertRaises(ValueError):
            FreeCADGui.export([self.closed], "closed_document_object.iv")

    def test_selection_filter(self):
        selection_filter = FreeCADGui.Selection.Filter("SELECT App::DocumentObjectGroup")
        self.assertTrue(selection_filter.test(self.group))
        with self.assertRaises(ValueError):
            selection_filter.test(self.closed)

    def test_drag_and_drop(self):
        view = self.group.ViewObject
        with self.assertRaises(ValueError):
            view.canDragObject(self.closed)
        with self.assertRaises(ValueError):
            view.canDropObject(self.closed)
        with self.assertRaises(ValueError):
            view.canDropObject(self.group, self.closed, "", [])
        with self.assertRaises(ValueError):
            view.canDragAndDropObject(self.closed)
        with self.assertRaises(ValueError):
            view.dropObject(self.closed)
        with self.assertRaises(ValueError):
            view.dragObject(self.closed)


class TestSelectionGateWithoutActiveViewGui(unittest.TestCase):
    """A selection gate must not need an active document view."""

    def setUp(self):
        if FreeCAD.listDocuments():
            self.skipTest("needs no other open document")
        self.doc = FreeCAD.newDocument("TestGateHidden", hidden=True)
        self.obj = self.doc.addObject("App::FeaturePython", "Feature")
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.clearPreselection()

    def tearDown(self):
        FreeCADGui.Selection.removeSelectionGate()
        FreeCADGui.Selection.clearPreselection()
        FreeCADGui.Selection.clearSelection()
        FreeCAD.closeDocument(self.doc.Name)

    def test_preselection_with_gate(self):
        self.assertIsNone(FreeCADGui.ActiveDocument)
        FreeCADGui.Selection.addSelectionGate("SELECT App::FeaturePython")
        FreeCADGui.Selection.setPreselection(self.obj, tp=0)
        FreeCADGui.Selection.clearPreselection()
        FreeCADGui.Selection.addSelectionGate("SELECT App::DocumentObjectGroup")
        FreeCADGui.Selection.setPreselection(self.obj, tp=0)
        self.assertEqual(FreeCADGui.Selection.getPreselection().ObjectName, "")

    def test_rejected_selection_with_gate(self):
        FreeCADGui.Selection.addSelectionGate("SELECT App::DocumentObjectGroup")
        FreeCADGui.Selection.addSelection(self.obj)
        self.assertEqual(FreeCADGui.Selection.getSelection(self.doc.Name), [])


class TestGroupCommandWithoutToolBarGui(unittest.TestCase):
    """Group commands set the icon of their action after running. It did not exist when no menu or
    toolbar with the command had been built, and running the command read a null pointer."""

    def setUp(self):
        import PartGui  # noqa: F401

        self.doc = FreeCAD.newDocument("TestGroupCommand")
        for name in ("First", "Second"):
            self.doc.addObject("Part::Box", name)
        self.doc.recompute()
        self.texts = []
        # Messages wait for the user
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.close_dialog)
        self.timer.start(100)

    def tearDown(self):
        self.timer.stop()
        FreeCADGui.Selection.clearSelection()
        FreeCAD.closeDocument(self.doc.Name)

    def close_dialog(self):
        dialog = QtWidgets.QApplication.activeModalWidget()
        if dialog:
            self.texts.append(dialog.text() if isinstance(dialog, QtWidgets.QMessageBox) else "")
            dialog.close()

    def test_run_command(self):
        for name in ("Part_CompJoinFeatures", "Part_CompSplitFeatures"):
            with self.subTest(command=name):
                self.texts.clear()
                FreeCADGui.Selection.clearSelection()
                for obj in self.doc.Objects:
                    FreeCADGui.Selection.addSelection(obj)
                command = FreeCADGui.Command.get(name)
                self.assertTrue(command.isActive())
                FreeCADGui.runCommand(name, 0)
                self.assertNotIn("Access violation", self.texts)
                self.assertTrue(command.getAction())


class TestCreateCheckedActionGui(unittest.TestCase):
    """FEM_PostApplyChanges checks its action while it is created. That runs the command, which
    must not create the action again."""

    def test_create_action(self):
        try:
            import FemGui  # noqa: F401
        except ImportError:
            self.skipTest("FEM is not available")
        command = FreeCADGui.Command.get("FEM_PostApplyChanges")
        if not command:
            self.skipTest("FEM is built without VTK")
        parameters = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/General")
        before = parameters.GetBool("PostAutoRecompute", True)
        self.addCleanup(parameters.SetBool, "PostAutoRecompute", before)
        parameters.SetBool("PostAutoRecompute", True)
        # Only then is the command active
        document = FreeCAD.newDocument("TestCreateCheckedAction")
        self.addCleanup(FreeCAD.closeDocument, document.Name)
        FreeCADGui.runCommand("FEM_PostApplyChanges", 1)
        actions = command.getAction()
        self.assertEqual(len(actions), 1)
        self.assertTrue(actions[0].isChecked())


class TestToolBarLockCommandGui(unittest.TestCase):
    """The command run by a macro set the state of its action, which ran the command again,
    until the stack was full."""

    def setUp(self):
        self.group = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General")
        self.locked = self.group.GetBool("LockToolBars", False)
        self.errors = []
        # The exception is shown in a message box, which waits for the user
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.close_message_box)
        self.timer.start(100)

    def tearDown(self):
        self.timer.stop()
        self.group.SetBool("LockToolBars", self.locked)

    def close_message_box(self):
        box = QtWidgets.QApplication.activeModalWidget()
        if isinstance(box, QtWidgets.QMessageBox):
            self.errors.append(box.text())
            box.reject()

    def test_run_command_toggles_once(self):
        for locked in (not self.locked, self.locked):
            FreeCADGui.runCommand("Std_ToggleToolBarLock")
            self.assertEqual(self.errors, [])
            self.assertEqual(self.group.GetBool("LockToolBars", False), locked)


class TestNarrowViewGui(unittest.TestCase):
    """A view taller than wide shows more than the height of the camera: Coin fits that height to
    the smaller side of the view."""

    SIZES = ((300, 560), (560, 300))
    ORTHOGRAPHIC = (
        "OrthographicCamera { position 0 0 100 orientation 0 0 1 0 "
        "nearDistance 1 farDistance 200 focalDistance 100 height 160 }"
    )
    PERSPECTIVE = (
        "PerspectiveCamera { position 0 0 100 orientation 0 0 1 0 "
        "nearDistance 1 farDistance 200 focalDistance 100 heightAngle 0.785398 }"
    )

    def setUp(self):
        self.doc = FreeCAD.newDocument("TestNarrowView")
        self.addCleanup(FreeCAD.closeDocument, self.doc.Name)
        self.view = FreeCADGui.getDocument(self.doc.Name).ActiveView
        self.window = self.view.graphicsView()
        while not isinstance(self.window, QtWidgets.QMdiSubWindow):
            self.window = self.window.parentWidget()
        self.window.showNormal()

    def pump(self, milliseconds=60):
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(milliseconds, loop.quit)
        loop.exec_()

    def show_camera(self, size, camera):
        self.window.resize(*size)
        self.pump()
        width, height = self.view.getSize()
        self.assertEqual(width < height, size[0] < size[1])
        self.view.setCamera("#Inventor V2.1 ascii\n" + camera)
        self.pump()
        return width, height

    def test_point_and_pixel_agree(self):
        """The pixel of a point was another one than where the point is drawn."""
        for size in self.SIZES:
            for camera in (self.ORTHOGRAPHIC, self.PERSPECTIVE):
                width, height = self.show_camera(size, camera)
                for pixel in ((width // 5, height // 4), (3 * width // 4, 5 * height // 6)):
                    with self.subTest(size=size, camera=camera[:12], pixel=pixel):
                        back = self.view.getPointOnViewport(self.view.getPoint(*pixel))
                        for a, b in zip(back, pixel):
                            self.assertAlmostEqual(a, b, delta=1)

    def test_size_in_the_status_bar(self):
        """The height in the status bar was made smaller, not larger."""
        if QtGui.QGuiApplication.platformName() == "offscreen":
            self.skipTest("The text changes when the view is painted")

        def shown():
            for widget in FreeCADGui.getMainWindow().findChildren(QtWidgets.QPushButton):
                if widget.metaObject().className().endswith("DimensionWidget"):
                    return widget.text()
            return ""

        for size in self.SIZES:
            with self.subTest(size=size):
                width, height = self.show_camera(size, self.ORTHOGRAPHIC)
                unit = 160 / min(width, height)
                expected = [
                    FreeCAD.Units.Quantity(side * unit, FreeCAD.Units.Length).UserString
                    for side in (width, height)
                ]
                # The text changes when the view is painted, but at most every 100 ms
                for _ in range(20):
                    if shown() == " x ".join(expected):
                        break
                    self.window.resize(size[0] + 1, size[1])
                    self.pump(120)
                    self.window.resize(*size)
                    self.pump(120)
                self.assertEqual(shown(), " x ".join(expected))

    def test_rotation_around_the_point_under_the_cursor(self):
        """With nothing under the cursor, the view turned around a point beside it."""
        parameters = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/View")
        mode = parameters.GetInt("RotationMode", 1)
        self.addCleanup(parameters.SetInt, "RotationMode", mode)
        parameters.SetInt("RotationMode", 1)
        self.view.setNavigationType("Gui::BlenderNavigationStyle")
        viewport = self.view.graphicsView().viewport()
        ratio = viewport.devicePixelRatioF()
        qt, kinds = QtCore.Qt, QtCore.QEvent

        def mouse(kind, position, button, buttons):
            event = QtGui.QMouseEvent(
                kind, position, viewport.mapToGlobal(position), button, buttons, qt.NoModifier
            )
            QtWidgets.QApplication.sendEvent(viewport, event)
            self.pump(20)

        for size in self.SIZES:
            with self.subTest(size=size):
                self.show_camera(size, self.ORTHOGRAPHIC)
                start = QtCore.QPoint(viewport.width() // 4, viewport.height() // 4)
                pixel = (
                    round(start.x() * ratio),
                    round((viewport.height() - start.y() - 1) * ratio),
                )
                centre = self.view.getPoint(*pixel)
                centre.z = 0  # the focal plane; getPoint() may give another depth
                before = self.view.getCameraOrientation()
                mouse(kinds.MouseMove, start, qt.NoButton, qt.NoButton)
                mouse(kinds.MouseButtonPress, start, qt.MiddleButton, qt.MiddleButton)
                for step in range(1, 6):
                    position = start + QtCore.QPoint(8 * step, 5 * step)
                    mouse(kinds.MouseMove, position, qt.NoButton, qt.MiddleButton)
                after = self.view.getCameraOrientation()
                now = self.view.getPointOnViewport(centre)
                mouse(kinds.MouseButtonRelease, position, qt.MiddleButton, qt.NoButton)
                self.assertFalse(after.isSame(before, 0.05), "The view did not turn")
                for a, b in zip(now, pixel):
                    self.assertAlmostEqual(a, b, delta=3)


class TestPointFarOutsideTheViewGui(unittest.TestCase):
    def test_pixel_of_a_point_far_outside(self):
        """Zoomed in, the pixel number of a far point wrapped around: it seemed to be visible."""
        doc = FreeCAD.newDocument("TestPointFarOutsideTheView")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        view = FreeCADGui.getDocument(doc.Name).ActiveView
        view.setCamera(
            "#Inventor V2.1 ascii\nOrthographicCamera { position 0 0 100 "
            "orientation 0 0 1 0 focalDistance 100 height 1 }"
        )
        width, height = view.getSize()
        unit = view.getPointOnViewport(FreeCAD.Vector(1, 0, 0))[0] - width / 2
        self.assertGreater(unit, 0)
        for pixels in (40000, 65536, 131072, 1000000):
            for sign in (1, -1):
                distance = sign * pixels / unit
                for name in ("getPointOnViewport", "getPointOnScreen"):
                    with self.subTest(pixels=sign * pixels, method=name):
                        project = getattr(view, name)
                        x, _ = project(FreeCAD.Vector(distance, 0, 0))
                        _, y = project(FreeCAD.Vector(0, distance, 0))
                        if sign > 0:
                            self.assertGreater(x, width)
                            self.assertGreater(y, height)
                        else:
                            self.assertLess(x, 0)
                            self.assertLess(y, 0)

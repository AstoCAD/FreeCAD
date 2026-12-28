# SPDX-License-Identifier: LGPL-2.1-or-later
"""Editing objects of an assembly while a drawing page or a spreadsheet is in front."""

import unittest

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui
    import CommandCreateSimulation
    import CommandCreateView
    import JointObject
    import UtilsAssembly
    from PySide import QtCore, QtWidgets

    try:
        from PySide6 import QtTest
    except ImportError:
        from PySide2 import QtTest


@unittest.skipUnless(App.GuiUp, "GUI tests require FreeCAD GUI mode")
class TestEditFromOtherViewGui(unittest.TestCase):
    def setUp(self):
        workbench = Gui.activeWorkbench()
        self.addCleanup(Gui.activateWorkbench, workbench.name() if workbench else "NoneWorkbench")
        Gui.activateWorkbench("AssemblyWorkbench")
        self.doc = App.newDocument("EditFromOtherView")
        self.addCleanup(self.close_document)
        self.gui_doc = Gui.getDocument(self.doc.Name)
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.first = self.assembly.newObject("Part::Box", "First")
        self.second = self.assembly.newObject("Part::Box", "Second")
        self.sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        self.page = self.doc.addObject("TechDraw::DrawPage", "Page")
        self.doc.recompute()

    def close_document(self):
        self.close_task()
        if self.gui_doc.getInEdit():
            self.gui_doc.resetEdit()
        App.closeDocument(self.doc.Name)

    @staticmethod
    def pump():
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(50, loop.quit)
        loop.exec_()

    def close_task(self):
        task = Gui.Control.activeTaskDialog()
        if task:
            task.reject()
            self.pump()
        if self.doc.HasPendingTransaction:
            self.doc.abortTransaction()

    def make_joint(self):
        joint = UtilsAssembly.getJointGroup(self.assembly).newObject("App::FeaturePython", "Joint")
        JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
        JointObject.ViewProviderJoint(joint.ViewObject)
        names = ["Face6", "Vertex7"]
        joint.Proxy.setJointConnectors(joint, [[self.first, names], [self.second, names]])
        return joint

    def make_exploded_view(self):
        group = UtilsAssembly.getViewGroup(self.assembly)
        view = group.newObject("App::FeaturePython", "ExplodedView")
        CommandCreateView.ExplodedView(view)
        CommandCreateView.ViewProviderExplodedView(view.ViewObject)
        return view

    def make_simulation(self):
        group = UtilsAssembly.getSimulationGroup(self.assembly)
        simulation = group.newObject("App::FeaturePython", "Simulation")
        CommandCreateSimulation.Simulation(simulation)
        CommandCreateSimulation.ViewProviderSimulation(simulation.ViewObject)
        return simulation

    def views_3d(self):
        return self.gui_doc.mdiViewsOfType("Gui::View3DInventor")

    def bring_to_front(self, obj):
        obj.ViewObject.doubleClicked()
        self.pump()
        self.assertFalse(hasattr(self.gui_doc.ActiveView, "getSceneGraph"), "A 3D view in front")

    def check_editing(self):
        self.pump()
        self.assertTrue(hasattr(self.gui_doc.ActiveView, "getSceneGraph"), "No 3D view in front")
        self.assertTrue(self.assembly.ViewObject.isInEditMode())
        self.assertEqual(UtilsAssembly.activeAssembly(), self.assembly)

    def check_panel(self, obj, form):
        """The double-click opens the panel, also if the assembly is already in edit mode."""
        for front in (self.page, self.sheet):
            for in_edit in (False, True):
                with self.subTest(front=front.Name, in_edit=in_edit):
                    if in_edit:
                        self.gui_doc.setEdit(self.assembly)
                    elif self.gui_doc.getInEdit():
                        self.gui_doc.resetEdit()
                    self.bring_to_front(front)
                    self.assertTrue(obj.ViewObject.Proxy.doubleClicked(obj.ViewObject))
                    self.check_editing()
                    task = Gui.Control.activeTaskDialog()
                    self.assertIsNotNone(task)
                    self.assertTrue(
                        any(
                            widget.objectName() == form or widget.findChild(QtWidgets.QWidget, form)
                            for widget in task.getDialogContent()
                        ),
                        "Not the panel of the object",
                    )
                    self.close_task()

    def test_joint(self):
        self.check_panel(self.make_joint(), "TaskAssemblyCreateJoint")

    def test_exploded_view(self):
        self.check_panel(self.make_exploded_view(), "TaskAssemblyCreateView")

    def test_simulation(self):
        self.check_panel(self.make_simulation(), "TaskAssemblyCreateSimulation")

    def test_assembly(self):
        for front in (self.page, self.sheet):
            with self.subTest(front=front.Name):
                self.bring_to_front(front)
                self.assembly.ViewObject.doubleClicked()
                self.check_editing()
                self.gui_doc.resetEdit()

    def test_without_3d_view(self):
        """A 3D view is made if the user has closed the last one."""
        joint = self.make_joint()
        self.bring_to_front(self.page)
        Gui.getMainWindow().setActiveWindow(self.views_3d()[0])
        Gui.runCommand("Std_CloseActiveWindow")
        self.pump()
        self.assertEqual(self.views_3d(), [])
        self.assertTrue(joint.ViewObject.Proxy.doubleClicked(joint.ViewObject))
        self.check_editing()
        self.assertEqual(len(self.views_3d()), 1)

    def test_second_3d_view_stays_in_front(self):
        """Without a page in front, the edit starts in the 3D view that the user works in."""
        self.gui_doc.createView("Gui::View3DInventor")
        views = self.views_3d()
        self.assertEqual(len(views), 2)
        for index, view in enumerate(views):
            with self.subTest(view=index):
                Gui.getMainWindow().setActiveWindow(view)
                self.pump()
                self.gui_doc.setEdit(self.assembly)
                self.check_editing()
                self.assertEqual(self.gui_doc.ActiveView.getActiveObject("assembly"), self.assembly)
                self.assertEqual(self.gui_doc.ActiveView, view)
                self.gui_doc.resetEdit()

    def tree_double_click(self, obj):
        tree = next(
            widget
            for widget in Gui.getMainWindow().findChildren(QtWidgets.QTreeWidget)
            if widget.metaObject().className() == "Gui::TreeWidget"
        )
        tree.expandAll()
        self.pump()
        iterator = QtWidgets.QTreeWidgetItemIterator(tree)
        while iterator.value() and iterator.value().text(0) != obj.Label:
            iterator += 1
        self.assertIsNotNone(iterator.value(), "Not in the tree")
        tree.scrollToItem(iterator.value())
        point = tree.visualItemRect(iterator.value()).center()
        QtTest.QTest.mouseDClick(tree.viewport(), QtCore.Qt.LeftButton, pos=point)

    def test_double_click_in_tree(self):
        joint = self.make_joint()
        for front in (self.page, self.sheet):
            with self.subTest(front=front.Name):
                self.bring_to_front(front)
                self.tree_double_click(joint)
                self.check_editing()
                self.assertTrue(Gui.Control.activeDialog())
                self.close_task()

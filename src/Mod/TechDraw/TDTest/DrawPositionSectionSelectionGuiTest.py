# SPDX-License-Identifier: LGPL-2.1-or-later
"""Section positioning rejects unsupported selection counts without changing drawings."""

from pathlib import Path
import tempfile
import time
import unittest
from uuid import uuid4

import FreeCAD as App
import FreeCADGui as Gui
import Part  # noqa: F401
import TechDraw  # noqa: F401
from PySide import QtCore, QtGui, QtWidgets


class TestPositionSectionSelectionGui(unittest.TestCase):
    COMMAND = "TechDraw_ExtensionPositionSectionView"

    def setUp(self):
        active = App.activeDocument()
        self.previous_document = active.Name if active else None
        workbench = Gui.activeWorkbench()
        self.previous_workbench = workbench.name() if workbench else None
        self.previous_selection = [
            (item.DocumentName, item.ObjectName, tuple(item.SubElementNames))
            for item in Gui.Selection.getSelectionEx()
        ]
        self.doc_name = None
        # Page tabs of earlier tests: a nested event loop does not run their deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        self.addCleanup(self._cleanup)
        Gui.activateWorkbench("TechDrawWorkbench")
        Gui.Selection.clearSelection()
        self.doc = App.newDocument("PositionSection_" + uuid4().hex[:10])
        self.doc_name = self.doc.Name
        self.doc.UndoMode = 1
        self.source = self.doc.addObject("Part::Box", "Source")
        self.source.Length, self.source.Width, self.source.Height = 20, 30, 10
        self.page = self.doc.addObject("TechDraw::DrawPage", "Page")
        template = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        template.Template = str(Path(__file__).with_name("TestTemplate.svg"))
        self.page.Template = template
        self.base = self._view("BaseView", (0, 0, 1), 60, 100)
        self.section = self.doc.addObject("TechDraw::DrawViewSection", "Section")
        self.page.addView(self.section)
        self.section.Source = [self.source]
        self.section.BaseView = self.base
        self.section.Direction = App.Vector(0, 1, 0)
        self.section.SectionNormal = App.Vector(0, 1, 0)
        self.section.SectionOrigin = App.Vector(10, 15, 5)
        self.section.ScaleType = "Custom"
        self.section.Scale = 1
        self.section.X, self.section.Y = 150, 125
        self.other = self._view("OtherView", (1, 0, 0), 220, 80)
        self.other.XDirection = App.Vector(0, 1, 0)
        self.views = (self.base, self.section, self.other)
        self.doc.recompute()
        self.page.ViewObject.show()
        self.assertTrue(
            self._wait(
                lambda: all(
                    len(view.getVisibleEdges()) == 4 and "Up-to-date" in view.State
                    for view in self.views
                )
            ),
            "The native box views and section must finish their ordinary projections",
        )
        self.assertEqual(self.section.BaseView, self.base)
        self.assertFalse(self.section.LockRelativePositionToSource)
        self.assertAlmostEqual(self.source.Shape.Volume, 6000, places=7)
        self.assertAlmostEqual(self.section.Scale, self.base.Scale)
        self.doc.clearUndos()
        self.assertEqual(self.doc.FileName, "")

    def _view(self, name, direction, x, y):
        view = self.doc.addObject("TechDraw::DrawViewPart", name)
        self.page.addView(view)
        view.Source = [self.source]
        view.Direction = App.Vector(*direction)
        view.ScaleType = "Custom"
        view.Scale = 1
        view.X, view.Y = x, y
        return view

    @staticmethod
    def _pump(milliseconds=30):
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(milliseconds, loop.quit)
        loop.exec_()
        Gui.updateGui()

    def _wait(self, predicate, seconds=20):
        deadline = time.monotonic() + seconds
        while not predicate() and time.monotonic() < deadline:
            self._pump()
        return bool(predicate())

    def _cleanup(self):
        Gui.Selection.clearSelection()
        if self.doc_name in App.listDocuments():
            doc = App.getDocument(self.doc_name)
            if doc.HasPendingTransaction:
                doc.abortTransaction()
            App.closeDocument(self.doc_name)
        if self.previous_document in App.listDocuments():
            App.setActiveDocument(self.previous_document)
        if self.previous_workbench:
            Gui.activateWorkbench(self.previous_workbench)
        for document, obj, names in self.previous_selection:
            if document in App.listDocuments() and App.getDocument(document).getObject(obj):
                if names:
                    for name in names:
                        Gui.Selection.addSelection(document, obj, name)
                else:
                    Gui.Selection.addSelection(document, obj)

    def _selection(self):
        return tuple(
            (item.DocumentName, item.ObjectName, tuple(item.SubElementNames))
            for item in Gui.Selection.getSelectionEx()
        )

    def _select(self, entries):
        Gui.Selection.clearSelection()
        for view, sub in entries:
            if sub:
                Gui.Selection.addSelection(self.doc_name, view.Name, sub)
            else:
                Gui.Selection.addSelection(self.doc_name, view.Name)
        self.assertEqual(
            self._selection(),
            tuple((self.doc_name, view.Name, (sub,) if sub else ()) for view, sub in entries),
        )

    def _positions(self):
        return {view.Name: (view.X.Value, view.Y.Value) for view in self.views}

    def _geometry(self):
        return {
            "objects": tuple((obj.Name, obj.TypeId) for obj in self.doc.Objects),
            "page_views": tuple(view.Name for view in self.page.Views),
            "source_volume": self.source.Shape.Volume,
            "source_dimensions": (
                self.source.Length.Value,
                self.source.Width.Value,
                self.source.Height.Value,
            ),
            "visible_edge_lengths": tuple(
                (view.Name, tuple(edge.Length for edge in view.getVisibleEdges()))
                for view in self.views
            ),
        }

    def _run(self):
        command = Gui.Command.get(self.COMMAND)
        self.assertIsNotNone(command)
        self.assertTrue(command.isActive())
        reports = [
            widget
            for widget in Gui.getMainWindow().findChildren(QtWidgets.QTextEdit)
            if widget.inherits("Gui::DockWnd::ReportOutput")
        ]
        self.assertTrue(reports, "The native Report view must observe caught command errors")
        previous = [widget.toPlainText() for widget in reports]
        Gui.runCommand(self.COMMAND)
        self._pump()
        output = []
        for widget, prior in zip(reports, previous):
            current = widget.toPlainText()
            output.append(current[len(prior) :] if current.startswith(prior) else current)
        delta = "\n".join(output)
        for marker in (
            "traceback",
            "unboundlocalerror",
            "access violation",
            "<exception>",
            "running the python command",
        ):
            self.assertNotIn(marker, delta.lower())

    def _unchanged(self):
        before = (self._positions(), self._geometry(), self._selection())
        self._run()
        after = (self._positions(), self._geometry(), self._selection())
        self.assertEqual(after, before)

    def test_three_actual_views_are_ignored_without_command_error(self):
        self._select([(self.section, ""), (self.base, ""), (self.other, "")])
        self.assertEqual(len(Gui.Selection.getSelectionEx()), 3)
        self._unchanged()

    def test_empty_selection_control(self):
        self.assertEqual(self._selection(), ())
        self._unchanged()

    def test_one_ordinary_view_control(self):
        self._select([(self.base, "")])
        self._unchanged()

    def test_one_section_aligns_y_control(self):
        self._select([(self.section, "")])
        before_positions = self._positions()
        geometry = self._geometry()
        self.assertGreater(abs(self.section.X.Value - self.base.X.Value), 25)
        self._run()
        self.assertAlmostEqual(self.section.X.Value, before_positions[self.section.Name][0])
        self.assertAlmostEqual(self.section.Y.Value, self.base.Y.Value, places=7)
        self.assertEqual(self._positions()[self.base.Name], before_positions[self.base.Name])
        self.assertEqual(self._positions()[self.other.Name], before_positions[self.other.Name])
        self.assertEqual(self._geometry(), geometry)

    def test_one_section_aligns_x_control(self):
        self.section.X, self.section.Y = 75, 180
        self.doc.recompute()
        self._select([(self.section, "")])
        before_positions = self._positions()
        geometry = self._geometry()
        self._run()
        self.assertAlmostEqual(self.section.X.Value, self.base.X.Value, places=7)
        self.assertAlmostEqual(self.section.Y.Value, before_positions[self.section.Name][1])
        self.assertEqual(self._positions()[self.base.Name], before_positions[self.base.Name])
        self.assertEqual(self._positions()[self.other.Name], before_positions[self.other.Name])
        self.assertEqual(self._geometry(), geometry)

    def test_two_views_align_real_straight_edge_to_vertex_control(self):
        edge_name = "Edge0"
        vertex_name = "Vertex0"
        edge = self.section.getEdgeBySelection(edge_name)
        vertex = self.base.getVertexBySelection(vertex_name)
        self.assertEqual(len(edge.Vertexes), 2)
        self.assertEqual(vertex.ShapeType, "Vertex")
        direction = edge.Curve.Direction
        self.assertGreater(direction.Length, 0)
        self.assertAlmostEqual(direction.z, 0, places=7)
        scale = self.base.Scale
        first = edge.Vertexes[0].Point * scale
        base_point = App.Vector(self.base.X.Value, self.base.Y.Value, 0) + vertex.Point * scale
        before_positions = self._positions()
        before_center = App.Vector(self.section.X.Value, self.section.Y.Value, 0)
        self.assertGreater((base_point - before_center - first).cross(direction).Length, 1)
        self._select([(self.section, edge_name), (self.base, vertex_name)])
        self.assertEqual(len(Gui.Selection.getSelectionEx()), 2)
        geometry = self._geometry()
        self._run()
        after_center = App.Vector(self.section.X.Value, self.section.Y.Value, 0)
        self.assertAlmostEqual(
            (base_point - after_center - first).cross(direction).Length, 0, places=7
        )
        self.assertAlmostEqual((after_center - before_center).dot(direction), 0, places=7)
        self.assertEqual(self._positions()[self.base.Name], before_positions[self.base.Name])
        self.assertEqual(self._positions()[self.other.Name], before_positions[self.other.Name])
        self.assertEqual(self._geometry(), geometry)

    def _group(self):
        group = self.doc.addObject("TechDraw::DrawProjGroup", "ProjGroup")
        self.page.addView(group)
        group.Source = [self.source]
        group.ScaleType = "Custom"
        group.Scale = 1
        group.X, group.Y = 90, 180
        front = group.addProjection("Front")
        group.Anchor = front
        right = group.addProjection("Right")
        self.doc.recompute()
        self.assertTrue(
            self._wait(
                lambda: all(
                    view.getVisibleEdges() and "Up-to-date" in view.State
                    for view in (front, right)
                )
            ),
            "The projection group was not projected",
        )
        return group, front, right

    def _lone_item(self):
        """The view that TechDraw_View makes: a projection group item without a group."""
        item = self.doc.addObject("TechDraw::DrawProjGroupItem", "LoneItem")
        self.page.addView(item)
        item.Source = [self.source]
        item.Direction = App.Vector(0, 0, 1)
        item.ScaleType = "Custom"
        item.Scale = 1
        item.X, item.Y = 60, 170
        self.doc.recompute()
        self.assertTrue(
            self._wait(lambda: item.getVisibleEdges() and "Up-to-date" in item.State),
            "The view was not projected",
        )
        return item

    def _check_section_aligns_with(self, base, x, y):
        """Align the section with a base view whose centre is at x, y on the page."""
        self.section.BaseView = base
        self.section.X, self.section.Y = x + 60, y + 15
        self.doc.recompute()
        self._pump(300)
        self._select([(self.section, "")])
        self._run()
        self.assertAlmostEqual(self.section.X.Value, x + 60, places=5)
        self.assertAlmostEqual(self.section.Y.Value, y, places=5)

        self.section.X, self.section.Y = x + 60, y + 15
        edge = self.section.getEdgeBySelection("Edge0")
        point = base.getVertexBySelection("Vertex0").Point * base.Scale
        self._select([(self.section, "Edge0"), (base, "Vertex0")])
        self._run()
        start = edge.Vertexes[0].Point * base.Scale
        offset = (App.Vector(x, y, 0) + point) - (
            App.Vector(self.section.X.Value, self.section.Y.Value, 0) + start
        )
        self.assertAlmostEqual(offset.cross(edge.Curve.Direction).Length, 0, places=5)

    def test_section_of_a_view_without_group(self):
        # https://github.com/FreeCAD/FreeCAD/issues/34977
        item = self._lone_item()
        self._check_section_aligns_with(item, 60, 170)

    def test_section_of_a_group_anchor(self):
        group, front, _right = self._group()
        self._check_section_aligns_with(front, group.X.Value, group.Y.Value)

    def test_section_of_a_secondary_group_view(self):
        group, _front, right = self._group()
        self.assertGreater(abs(right.X.Value), 1)
        self._check_section_aligns_with(
            right, group.X.Value + right.X.Value, group.Y.Value + right.Y.Value
        )

    @staticmethod
    def _mouse(widget, event_type, position, button, buttons):
        viewport = widget.viewport()
        event = QtGui.QMouseEvent(
            event_type,
            QtCore.QPointF(position),
            QtCore.QPointF(viewport.mapToGlobal(position)),
            button,
            buttons,
            QtCore.Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, event)

    def _press_on_view(self, widget, view):
        """Press where the view itself, not one of its faces or edges, takes the mouse."""
        left, none = QtCore.Qt.LeftButton, QtCore.Qt.NoButton
        item = next(
            item
            for item in widget.scene().items()
            if item.data(0) == "QGIV" and item.data(1) == view.Name
        )
        area = widget.mapFromScene(item.sceneBoundingRect()).boundingRect()
        for x in range(area.left(), area.right() + 1, 2):
            for y in range(area.top(), area.bottom() + 1, 2):
                position = QtCore.QPoint(x, y)
                if not widget.viewport().rect().contains(position):
                    continue
                self._mouse(widget, QtCore.QEvent.MouseButtonPress, position, left, left)
                grabber = widget.scene().mouseGrabberItem()
                if grabber is not None and grabber.data(1) == view.Name:
                    return position
                self._mouse(widget, QtCore.QEvent.MouseButtonRelease, position, left, none)
        self.fail("No point of the view can be dragged")

    def _widget(self):
        name = self.page.Name + "View"
        widget = Gui.getMainWindow().findChild(QtWidgets.QGraphicsView, name)
        self.assertIsNotNone(widget)
        return widget

    def _drawn_position(self, view):
        """Where the scene of the page draws the view, in millimetres on the page."""
        positions = {
            item.data(1): item.scenePos()
            for item in self._widget().scene().items()
            if item.data(0) == "QGIV"
        }
        # The other view has no group and is never moved: it gives the scale of the scene.
        other = self.doc.getObject("OtherView")
        millimetre = positions[other.Name].x() / other.X.Value
        origin = positions[view.Name]
        return App.Vector(origin.x() / millimetre, -origin.y() / millimetre, 0)

    def _reopen_page(self):
        self._close_page()
        self.page.ViewObject.show()
        self._pump(300)

    def _close_page(self):
        self.page.ViewObject.hide()
        self._pump()
        # A nested event loop does not run the deleteLater() of the closed tab.
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)

    def _group_with_locked_section(self):
        group, front, right = self._group()
        self.section.BaseView = front
        # perpendicular to the direction of the front view, so that the cutting line has a length
        self.section.SectionNormal = self.section.Direction = App.Vector(1, 0, 0)
        self.section.LockRelativePositionToSource = True
        self.doc.recompute()
        self._pump(300)
        self.doc.clearUndos()
        return group, front, right

    def _assert_drawn_in_place(self, group, front, right, section):
        def page_position(view):
            return App.Vector(view.X.Value, view.Y.Value, 0)

        origin = page_position(group)
        for view, expected in (
            (group, origin),
            (front, origin + page_position(front)),
            (right, origin + page_position(right)),
            (self.section, section),
        ):
            with self.subTest(view=view.Name):
                difference = self._drawn_position(view) - expected
                self.assertLess(difference.Length, 0.01, (self._drawn_position(view), expected))
        self.assertLess((page_position(self.section) - section).Length, 0.01)

    def _drag(self, view):
        widget = self._widget()
        left, none = QtCore.Qt.LeftButton, QtCore.Qt.NoButton
        position = self._press_on_view(widget, view)
        for _step in range(6):
            position = position + QtCore.QPoint(6, 4)
            self._mouse(widget, QtCore.QEvent.MouseMove, position, none, left)
            self._pump()
        self._mouse(widget, QtCore.QEvent.MouseButtonRelease, position, left, none)
        self._pump(300)

    def _drag_group(self, group, front):
        """Drag the group by its front view and check that the locked section comes along."""
        before = App.Vector(group.X.Value, group.Y.Value, 0)
        section = App.Vector(self.section.X.Value, self.section.Y.Value, 0)
        undo_count = self.doc.UndoCount
        self._drag(front)

        movement = App.Vector(group.X.Value, group.Y.Value, 0) - before
        self.assertGreater(movement.Length, 1, "The drag must move the group")
        self.assertAlmostEqual(self.section.X.Value, section.x + movement.x, places=2)
        self.assertAlmostEqual(self.section.Y.Value, section.y + movement.y, places=2)
        self.assertEqual(self.doc.UndoCount, undo_count + 1, "The drag must be one undo step")
        return section + movement

    def test_every_drag_is_an_undo_step(self):
        for view in (self.other, self.section):
            with self.subTest(view=view.Name):
                self.doc.clearUndos()
                positions = [(view.X.Value, view.Y.Value)]
                for count in (1, 2):
                    self._drag(view)
                    self.assertEqual(self.doc.UndoCount, count)
                    self.assertFalse(self.doc.HasPendingTransaction)
                    positions.append((view.X.Value, view.Y.Value))
                self.assertEqual(len(set(positions)), 3)
                for position in positions[1::-1]:
                    self.doc.undo()
                    self.assertEqual((view.X.Value, view.Y.Value), position)

    def test_dragged_group_stores_position_of_locked_section(self):
        # The projections are made while the page is open.
        group, front, right = self._group_with_locked_section()
        self._assert_drawn_in_place(group, front, right, App.Vector(150, 125, 0))
        section = self._drag_group(group, front)
        self._assert_drawn_in_place(group, front, right, section)

    def test_locked_section_stays_when_page_is_opened_again(self):
        group, front, right = self._group_with_locked_section()
        for _attempt in range(2):
            self._reopen_page()
            self._assert_drawn_in_place(group, front, right, App.Vector(150, 125, 0))
        section = self._drag_group(group, front)
        self._reopen_page()
        self._assert_drawn_in_place(group, front, right, section)

    def _save_and_open(self, folder, views):
        names = [view.Name for view in views]
        path = str(Path(folder) / "LockedSection.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc_name)
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        self.doc = App.openDocument(path)
        self.doc_name = self.doc.Name
        self.page = self.doc.getObject("Page")
        self.section = self.doc.getObject("Section")
        self._pump(500)
        return [self.doc.getObject(name) for name in names]

    def _check_saved_file(self, page_open):
        views = self._group_with_locked_section()
        section = self._drag_group(*views[:2])
        if not page_open:
            self._close_page()
        with tempfile.TemporaryDirectory() as folder:
            group, front, right = self._save_and_open(folder, views)
            # Views painted before the page is opened are put into the hidden scene.
            for view in (self.section, right, front, group):
                view.touch()
            self.doc.recompute()
            self._pump(300)
            self.page.ViewObject.show()
            self._pump(300)
            self._assert_drawn_in_place(group, front, right, section)
            section = self._drag_group(group, front)
            self._assert_drawn_in_place(group, front, right, section)
            App.closeDocument(self.doc_name)

    def test_locked_section_stays_in_file_saved_with_open_page(self):
        self._check_saved_file(page_open=True)

    def test_locked_section_stays_in_file_saved_with_closed_page(self):
        self._check_saved_file(page_open=False)

    def test_locked_section_drawn_before_group_of_its_base(self):
        """After a file is opened, views are put into the hidden scene as they are recomputed: the
        base view can be there without its group."""
        views = self._group_with_locked_section()
        self._close_page()
        with tempfile.TemporaryDirectory() as folder:
            group, front, right = self._save_and_open(folder, views)
            for view in (front, self.section, self.section):
                view.recompute()
                self._pump(300)
            self.page.ViewObject.show()
            self._pump(300)
            self._assert_drawn_in_place(group, front, right, App.Vector(150, 125, 0))
            App.closeDocument(self.doc_name)

    def test_locked_section_stays_when_view_becomes_group(self):
        """Ticking a projection in the task turns the base view into a projection group."""
        item = self._edit_base_of_locked_section()
        self._toggle_secondary_projection()
        group = next(v for v in self.page.Views if v.isDerivedFrom("TechDraw::DrawProjGroup"))
        secondary = next(view for view in group.Views if view != item)
        self.assertEqual((item.X.Value, item.Y.Value), (0, 0))
        self._assert_drawn_in_place(group, item, secondary, App.Vector(150, 125, 0))
        Gui.Control.activeTaskDialog().accept()
        self._pump(300)
        section = self._drag_group(group, item)
        self._assert_drawn_in_place(group, item, secondary, section)

    def test_locked_section_stays_when_group_becomes_view(self):
        """Unticking the last projection turns the group back into a view."""
        item = self._edit_base_of_locked_section()
        self._toggle_secondary_projection()
        self._toggle_secondary_projection()
        self.assertFalse([v for v in self.page.Views if v.isDerivedFrom("TechDraw::DrawProjGroup")])
        Gui.Control.activeTaskDialog().accept()
        self._pump(300)
        for view, expected in (
            (item, App.Vector(60, 170, 0)),
            (self.section, App.Vector(150, 125, 0)),
        ):
            self.assertLess((self._drawn_position(view) - expected).Length, 0.01, view.Name)
        self._drag(item)
        self.assertGreater(item.X.Value, 61)
        self.assertAlmostEqual(self.section.X.Value - 150, item.X.Value - 60, places=2)
        self.assertAlmostEqual(self.section.Y.Value - 125, item.Y.Value - 170, places=2)

    def _edit_base_of_locked_section(self):
        item = self._lone_item()
        self.section.BaseView = item
        self.section.LockRelativePositionToSource = True
        self.doc.recompute()
        self._pump(300)
        Gui.ActiveDocument.setEdit(item.Name, 0)
        self.addCleanup(Gui.Control.closeDialog)
        self.assertTrue(self._wait(lambda: Gui.Control.activeDialog()))
        self._pump(300)
        return item

    def _toggle_secondary_projection(self):
        boxes = Gui.getMainWindow().findChildren(QtWidgets.QCheckBox, "chkView5")
        next(box for box in boxes if box.isVisible()).click()
        self._pump(500)

    def test_drag_is_stored_while_another_document_is_active(self):
        """The other document has a view of the same name, which must stay where it is."""
        other = App.newDocument("PositionSectionOther")
        self.addCleanup(App.closeDocument, other.Name)
        view = other.addObject("TechDraw::DrawViewPart", self.other.Name)
        view.X = 10
        App.setActiveDocument(other.Name)
        x = self.other.X.Value
        self._drag(self.other)
        self.assertEqual(App.ActiveDocument.Name, other.Name)
        self.assertGreater(self.other.X.Value, x + 1)
        self.assertEqual(view.X.Value, 10)
        self.assertFalse(self.doc.HasPendingTransaction)

    def test_projection_stays_aligned_on_page_with_sketch(self):
        """The page shows a new projection earlier when it also shows a sketch."""
        self.page.addView(self.doc.addObject("Sketcher::SketchObject", "Sketch"))
        self.doc.recompute()
        group, _front, right = self._group()
        group.AutoDistribute = False
        self._pump(300)
        x, y = right.X.Value, right.Y.Value
        self._drag(right)
        self.assertGreater(abs(right.X.Value - x), 1)
        self.assertAlmostEqual(right.Y.Value, y, places=5)

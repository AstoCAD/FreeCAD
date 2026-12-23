# SPDX-License-Identifier: LGPL-2.1-or-later
"""Transform mode switching in the pattern task panel."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui
import PartDesign
import PartDesignGui
from PySide import QtCore, QtWidgets


class TestTransformedModeGui(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TransformedModeGui")
        self.gui_doc = Gui.getDocument(self.doc.Name)
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        self.box = self.body.newObject("PartDesign::AdditiveBox", "Box")
        self.box.Length = 4
        self.box.Width = 4
        self.box.Height = 4
        self.doc.recompute()

    def tearDown(self):
        Gui.Selection.clearSelection()
        if self.gui_doc.getInEdit():
            self.gui_doc.resetEdit()
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        App.closeDocument(self.doc.Name)

    def pump(self):
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(100, loop.quit)
        loop.exec_()
        Gui.updateGui()

    def featureGroup(self):
        groups = [
            group
            for group in Gui.getMainWindow().findChildren(QtWidgets.QGroupBox, "groupFeatureList")
            if group.isVisible()
        ]
        self.assertEqual(len(groups), 1)
        return groups[0]

    def checkedItems(self, group):
        widget = group.findChild(QtWidgets.QListWidget, "listWidgetFeatures")
        self.assertIsNotNone(widget)
        return [
            widget.item(row).text()
            for row in range(widget.count())
            if widget.item(row).checkState() == QtCore.Qt.Checked
        ]

    def testToolShapesSurviveSwitchToBodyAndBack(self):
        # https://github.com/FreeCAD/FreeCAD/issues/32951
        pattern = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [self.box]
        x_axis = [f for f in self.body.Origin.OriginFeatures if f.Role == "X_Axis"][0]
        pattern.Direction = (x_axis, [""])
        pattern.Length = 10
        pattern.Occurrences = 2
        self.doc.recompute()
        self.assertEqual(pattern.TransformMode, "Features")

        self.gui_doc.setEdit(pattern.Name)
        self.pump()
        group = self.featureGroup()
        self.assertTrue(group.isChecked())
        self.assertEqual(self.checkedItems(group), [self.box.Label])

        # Switching to "Transform body" and back must not drop the selected features.
        group.setChecked(False)
        self.pump()
        self.assertEqual(pattern.TransformMode, "Whole shape")

        group.setChecked(True)
        self.pump()
        self.assertEqual(pattern.TransformMode, "Features")
        self.assertEqual(self.checkedItems(group), [self.box.Label])
        self.assertEqual(pattern.Originals, [self.box])

    def testCheckingFeatureWithUnicodeNameAddsIt(self):
        # The list stores the internal name as UTF-8; it must be looked up as UTF-8
        name = "W\u00fcrfel\u7acb\u65b9"
        other = self.body.newObject("PartDesign::AdditiveBox", name)
        self.assertEqual(other.Name, name)
        pattern = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [self.box]
        x_axis = [f for f in self.body.Origin.OriginFeatures if f.Role == "X_Axis"][0]
        pattern.Direction = (x_axis, [""])
        pattern.Length = 10
        pattern.Occurrences = 2
        self.doc.recompute()

        self.gui_doc.setEdit(pattern.Name)
        self.pump()
        group = self.featureGroup()
        widget = group.findChild(QtWidgets.QListWidget, "listWidgetFeatures")
        items = [
            widget.item(row)
            for row in range(widget.count())
            if widget.item(row).text() == other.Label
        ]
        self.assertEqual(len(items), 1)

        items[0].setCheckState(QtCore.Qt.Checked)
        self.pump()
        self.assertEqual(pattern.Originals, [self.box, other])

    def testInvalidOriginalCanBeUnchecked(self):
        # A pattern is not a valid original, but it can be set: list it so that it can be removed
        mirrored = self.body.newObject("PartDesign::Mirrored", "Mirrored")
        mirrored.Originals = [self.box]
        y_z_plane = [f for f in self.body.Origin.OriginFeatures if f.Role == "YZ_Plane"][0]
        mirrored.MirrorPlane = (y_z_plane, [""])
        pattern = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [mirrored]
        x_axis = [f for f in self.body.Origin.OriginFeatures if f.Role == "X_Axis"][0]
        pattern.Direction = (x_axis, [""])
        pattern.Length = 10
        pattern.Occurrences = 2
        self.doc.recompute()

        self.gui_doc.setEdit(pattern.Name)
        self.pump()
        group = self.featureGroup()
        self.assertEqual(self.checkedItems(group), [mirrored.Label])

        widget = group.findChild(QtWidgets.QListWidget, "listWidgetFeatures")
        for row in range(widget.count()):
            item = widget.item(row)
            checked = item.text() == self.box.Label
            item.setCheckState(QtCore.Qt.Checked if checked else QtCore.Qt.Unchecked)
        self.pump()
        self.assertEqual(pattern.Originals, [self.box])

    def testCheckingFeatureWithoutRecomputeOnChangeAddsIt(self):
        # "Recompute on change" off must only defer the recompute, not drop the change
        other = self.body.newObject("PartDesign::AdditiveBox", "OtherBox")
        pattern = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [self.box]
        x_axis = [f for f in self.body.Origin.OriginFeatures if f.Role == "X_Axis"][0]
        pattern.Direction = (x_axis, [""])
        pattern.Length = 10
        pattern.Occurrences = 2
        self.doc.recompute()

        self.gui_doc.setEdit(pattern.Name)
        self.pump()
        group = self.featureGroup()
        # PySide invalidates a found child together with the Python object of its parent
        panel = group.parentWidget()
        update = panel.findChild(QtWidgets.QCheckBox, "checkBoxUpdateView")
        self.assertIsNotNone(update)
        update.setChecked(False)
        self.pump()

        widget = group.findChild(QtWidgets.QListWidget, "listWidgetFeatures")
        items = [
            widget.item(row)
            for row in range(widget.count())
            if widget.item(row).text() == other.Label
        ]
        self.assertEqual(len(items), 1)

        items[0].setCheckState(QtCore.Qt.Checked)
        self.pump()
        self.assertEqual(pattern.Originals, [self.box, other])

    def spacingPattern(self, spacings):
        pattern = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [self.box]
        x_axis = [f for f in self.body.Origin.OriginFeatures if f.Role == "X_Axis"][0]
        pattern.Direction = (x_axis, [""])
        pattern.Mode = "Spacing"
        pattern.Offset = spacings[0]
        pattern.SpacingPattern = spacings
        pattern.Occurrences = len(spacings) + 1
        self.doc.recompute()
        self.gui_doc.setEdit(pattern.Name)
        self.pump()
        return pattern

    def testAcceptKeepsAllDigitsOfTheSpacings(self):
        # OK wrote the list with 6 significant digits
        pattern = self.spacingPattern([123.45678, 0.1234567])
        Gui.Control.activeTaskDialog().accept()
        self.pump()
        self.assertEqual(pattern.SpacingPattern, [123.45678, 0.1234567])

    def spacingRows(self, count):
        """The fields of the additional spacings, in the order of the list."""
        fields = {
            field.property("binding"): field
            for field in Gui.getMainWindow().findChildren(QtWidgets.QAbstractSpinBox)
            if str(field.property("binding")).startswith("SpacingPattern[")
        }
        paths = [f"SpacingPattern[{index + 1}]" for index in range(count)]
        self.assertEqual(sorted(fields), paths)
        return [fields[path] for path in paths]

    def testAdditionalSpacingsTakeExpressions(self):
        # https://github.com/AstoCAD/FreeCAD/issues/110
        pattern = self.spacingPattern([20, 30, 40])
        pattern.addProperty("App::PropertyLength", "Source")
        pattern.Source = 5
        pattern.setExpression("SpacingPattern[1]", "Source")
        pattern.setExpression("SpacingPattern[2]", "Source * 2")
        first, second = self.spacingRows(2)
        self.assertTrue(first.isReadOnly())
        self.assertTrue(second.isReadOnly())
        self.assertAlmostEqual(first.property("rawValue"), 5)
        self.assertAlmostEqual(second.property("rawValue"), 10)

        # The expression of a removed spacing goes with it, the next one moves up.
        # PySide invalidates a found child together with the Python object of its parent
        row = first.parentWidget()
        row.findChild(QtWidgets.QToolButton).click()
        self.pump()
        self.assertEqual(pattern.SpacingPattern, [20, 10])
        self.assertEqual(pattern.ExpressionEngine, [("SpacingPattern[1]", "Source * 2")])
        (row,) = self.spacingRows(1)
        self.assertTrue(row.isReadOnly())

        # A new spacing takes the offset and has no expression.
        parameters = row.parentWidget().parentWidget()
        parameters.findChild(QtWidgets.QToolButton, "addSpacingButton").click()
        self.pump()
        self.assertEqual(pattern.SpacingPattern, [20, 10, 20])
        self.assertFalse(self.spacingRows(2)[1].isReadOnly())

        Gui.Control.activeTaskDialog().accept()
        self.pump()
        self.assertEqual(pattern.ExpressionEngine, [("SpacingPattern[1]", "Source * 2")])
        pattern.Source = 6
        self.doc.recompute()
        self.assertTrue(pattern.isValid())
        self.assertEqual(pattern.SpacingPattern, [20, 12, 20])

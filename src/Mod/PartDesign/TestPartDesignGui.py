# SPDX-License-Identifier: LGPL-2.1-or-later

# **************************************************************************
#   Copyright (c) 2011 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
#                                                                         *
#   This file is part of the FreeCAD CAx development system.              *
#                                                                         *
#   This program is free software; you can redistribute it and/or modify  *
#   it under the terms of the GNU Lesser General Public License (LGPL)    *
#   as published by the Free Software Foundation; either version 2 of     *
#   the License, or (at your option) any later version.                   *
#   for detail see the LICENCE text file.                                 *
#                                                                         *
#   FreeCAD is distributed in the hope that it will be useful,            *
#   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
#   GNU Library General Public License for more details.                  *
#                                                                         *
#   You should have received a copy of the GNU Library General Public     *
#   License along with FreeCAD; if not, write to the Free Software        *
#   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
#   USA                                                                   *
# **************************************************************************

import FreeCAD
import FreeCADGui
import os
import sys
import unittest
import Sketcher
import Part
import PartDesign
import PartDesignGui
import InvoluteGearFeature
import SprocketFeature
import tempfile

from PySide import QtGui, QtCore
from PySide.QtGui import QApplication

from PartDesignTests.TestMaterial import TestMaterial
from PartDesignTests.TestActiveObject import TestActiveObject
from PartDesignTests.TestSuppressed import TestSuppressedStrikethrough
from PartDesignTests.TestLoftSelectionGui import TestLoftSelectionGui
from PartDesignTests.TestLoftVisibilityGui import TestLoftVisibilityGui
from PartDesignTests.TestQuantityExpressionGui import (
    TestQuantityExpressionCommitGui,
    TestQuantityExpressionCompatibilityGui,
)
from PartDesignTests.TestRevolutionReferencesGui import TestRevolutionReferencesGui
from PartDesignTests.TestMoveFeatureSourceTipGui import TestMoveFeatureSourceTipGui
from PartDesignTests.TestDuplicateEmptySelectionGui import TestPartDesignDuplicateCancellationGui
from PartDesignTests.TestCopyPasteGui import TestCopyPasteGui
from PartDesignTests.TestShapeBinderHighlightGui import TestShapeBinderHighlightGui
from PartDesignTests.TestBooleanBoundingBoxGui import TestBooleanBoundingBoxGui
from PartDesignTests.TestBooleanDisplayGui import TestBooleanDisplayGui
from PartDesignTests.TestBooleanDisplayModesGui import TestBooleanDisplayModesGui
from PartDesignTests.TestSetTipOriginGui import TestSetTipOriginGui
from PartDesignTests.TestHolePitchGui import TestHolePitchGui
from PartDesignTests.TestHoleThreadClipGui import TestHoleThreadClipGui
from PartDesignTests.TestTransformedModeGui import TestTransformedModeGui
from PartDesignTests.TestBodyLineWidthGui import TestBodyLineWidthGui
from PartDesignTests.TestCloneColorGui import TestCloneColorGui
from PartDesignTests.TestDeleteFeatureGui import TestDeleteFeatureGui
from PartDesignTests.TestGroupCommandToolTipGui import TestGroupCommandToolTipGui
from PartDesignTests.TestThicknessToolTipsGui import TestThicknessToolTipsGui
from PartDesignTests.TestRememberLastLengthGui import TestRememberLastLengthGui


# timer runs this class in order to access modal dialog
class CallableCheckWorkflow:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNotNone(dialog, "Dialog box could not be found")
        if dialog is not None:
            dialogcheck = CallableCheckDialogWasClosed(self.test)
            QtCore.QTimer.singleShot(500, dialogcheck)
            QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


class CallableCheckDialogWasClosed:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNone(dialog, "Dialog box was not closed by accept()")


class CallableCheckWarning:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNotNone(dialog, "Input dialog box could not be found")
        if dialog is not None:
            QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


class CallableComboBox:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNotNone(dialog, "Warning dialog box could not be found")
        if dialog is not None:
            cbox = dialog.findChild(QtGui.QComboBox)
            self.test.assertIsNotNone(cbox, "ComboBox widget could not be found")
            if cbox is not None:
                QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


class CallableCheckExemptionDialog:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        if dialog is not None:
            dialogcheck = CallableCheckExemptionDialogWasClosed(self.test)
            QtCore.QTimer.singleShot(100, dialogcheck)
            QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


class CallableCheckExemptionDialogWasClosed:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNone(dialog, "Dialog box was not closed by accept()")


class CallableRecordDialog:
    def __init__(self):
        self.dialogs = []

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        if dialog is not None:
            self.dialogs.append(
                dialog.text() if isinstance(dialog, QtGui.QMessageBox) else dialog.windowTitle()
            )
            QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


App = FreeCAD
Gui = FreeCADGui


# ---------------------------------------------------------------------------
# define the test cases to test the FreeCAD PartDesign module
# ---------------------------------------------------------------------------
class PartDesignGuiTestCases(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("SketchGuiTest")

    def makeLcsPlaneExtrusion(self, feature_type):
        Gui.activateWorkbench("PartDesignWorkbench")
        body = self.Doc.addObject("PartDesign::Body", "Body")
        lcs = body.newObject("App::LocalCoordinateSystem", "LCS")
        lcs.Placement = App.Placement(App.Vector(0, 0, 10), App.Rotation())
        if feature_type == "Pocket":
            box = body.newObject("PartDesign::AdditiveBox", "Box")
            box.Length = 2
            box.Width = 3
            box.Height = 20
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        if feature_type == "Pocket":
            sketch.Placement = App.Placement(App.Vector(0, 0, 20), App.Rotation())
        points = [App.Vector(0, 0, 0), App.Vector(2, 0, 0),
                  App.Vector(2, 3, 0), App.Vector(0, 3, 0)]
        sketch.addGeometry([
            Part.LineSegment(points[i], points[(i + 1) % 4]) for i in range(4)
        ], False)
        self.Doc.recompute()
        feature = body.newObject("PartDesign::" + feature_type, feature_type)
        feature.Profile = sketch
        feature.Type = "UpToFace"
        feature.UpToFace = (lcs, ["XY_Plane"])
        self.Doc.recompute()
        self.assertFalse(feature.Shape.isNull())
        self.assertTrue(feature.Shape.isValid())
        self.assertAlmostEqual(feature.Shape.Volume, 60)
        return feature, lcs

    def checkUpToLcsPlaneReferenceSurvivesDialog(self, feature_type):
        feature, lcs = self.makeLcsPlaneExtrusion(feature_type)
        expected = feature.UpToFace
        try:
            self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
            Gui.updateGui()
            field = Gui.getMainWindow().findChild(QtGui.QLineEdit, "lineFaceName")
            self.assertIsNotNone(field)
            self.assertTrue(field.text(), "Existing LCS plane reference disappeared")
            self.assertEqual(bytes(field.property("FeatureName")), lcs.Name.encode())
            self.assertEqual(bytes(field.property("FaceName")), b"XY_Plane")
            Gui.Control.activeTaskDialog().accept()
            Gui.updateGui()
            self.assertIsNone(Gui.getDocument(self.Doc.Name).getInEdit())
            self.Doc.recompute()
            self.assertEqual(feature.UpToFace, expected)
            self.assertTrue(feature.Shape.isValid())
            self.assertAlmostEqual(feature.Shape.Volume, 60)
        finally:
            Gui.getDocument(self.Doc.Name).resetEdit()
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    def testPadUpToLcsPlaneReferenceSurvivesDialog(self):
        self.checkUpToLcsPlaneReferenceSurvivesDialog("Pad")

    def testPocketUpToLcsPlaneReferenceSurvivesDialog(self):
        self.checkUpToLcsPlaneReferenceSurvivesDialog("Pocket")

    def testPadLcsPlaneSelectionKeepsNormalizedReference(self):
        feature, lcs = self.makeLcsPlaneExtrusion("Pad")
        feature.Type = "Length"
        feature.UpToFace = None
        self.Doc.recompute()
        try:
            self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
            Gui.updateGui()
            mode = Gui.getMainWindow().findChild(QtGui.QComboBox, "changeMode")
            self.assertIsNotNone(mode)
            mode.setCurrentIndex(3)  # TaskExtrudeParameters::Mode::ToFace
            Gui.updateGui()
            plane = lcs.OriginFeatures[3]
            Gui.Selection.addSelection(self.Doc.Name, plane.Name)
            Gui.updateGui()
            expected = feature.UpToFace
            self.assertEqual(expected[0], lcs)
            self.assertTrue(expected[1][0].startswith("XY_Plane"))
            Gui.Control.activeTaskDialog().accept()
            Gui.updateGui()
            self.assertIsNone(Gui.getDocument(self.Doc.Name).getInEdit())
            self.Doc.recompute()
            self.assertEqual(feature.UpToFace, expected)
            self.assertTrue(feature.Shape.isValid())
            self.assertAlmostEqual(feature.Shape.Volume, 60)
        finally:
            Gui.Selection.clearSelection()
            Gui.getDocument(self.Doc.Name).resetEdit()
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    def checkFaceButtonKeepsReference(self, feature_type, presses):
        # With something selected, for example the face picked just before, starting to select a
        # face clears the selection. That must not drop the face which is already set.
        feature, _ = self.makeLcsPlaneExtrusion(feature_type)
        expected = feature.UpToFace
        try:
            self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
            Gui.updateGui()
            Gui.Selection.addSelection(self.Doc.Name, feature.Name)
            button = Gui.getMainWindow().findChild(QtGui.QToolButton, "buttonFace")
            field = Gui.getMainWindow().findChild(QtGui.QLineEdit, "lineFaceName")
            name = field.text()
            self.assertTrue(name)
            for _ in range(presses):
                button.click()
                Gui.updateGui()
            self.assertEqual(field.text(), name)
            Gui.Control.activeTaskDialog().accept()
            Gui.updateGui()
            self.assertIsNone(Gui.getDocument(self.Doc.Name).getInEdit())
            self.assertEqual(feature.UpToFace, expected)
            self.assertAlmostEqual(feature.Shape.Volume, 60)
        finally:
            Gui.Selection.clearSelection()
            Gui.getDocument(self.Doc.Name).resetEdit()
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    def testPadFaceButtonPressedOnceKeepsReference(self):
        self.checkFaceButtonKeepsReference("Pad", 1)

    def testPadFaceButtonPressedTwiceKeepsReference(self):
        self.checkFaceButtonKeepsReference("Pad", 2)

    def testPocketFaceButtonPressedTwiceKeepsReference(self):
        self.checkFaceButtonKeepsReference("Pocket", 2)

    def testPadEmptyUpToFaceKeepsPlaceholder(self):
        feature, _ = self.makeLcsPlaneExtrusion("Pad")
        feature.Type = "Length"
        feature.UpToFace = None
        self.Doc.recompute()
        try:
            self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
            Gui.updateGui()
            for name in ("lineFaceName", "lineFaceName2"):
                with self.subTest(field=name):
                    field = Gui.getMainWindow().findChild(QtGui.QLineEdit, name)
                    self.assertIsNotNone(field)
                    self.assertEqual(field.text(), "")
                    self.assertTrue(field.placeholderText(), "Empty face field lost its hint")
        finally:
            Gui.getDocument(self.Doc.Name).resetEdit()
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    def testPadShapeFaceButtonKeepsItsLabel(self):
        # https://github.com/FreeCAD/FreeCAD/issues/33888
        feature, _ = self.makeLcsPlaneExtrusion("Pad")
        try:
            self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
            Gui.updateGui()
            for name in ("buttonShapeFace", "buttonShapeFace2"):
                with self.subTest(button=name):
                    button = Gui.getMainWindow().findChild(QtGui.QToolButton, name)
                    self.assertIsNotNone(button)
                    self.assertFalse(button.isChecked())
                    label = button.text()
                    button.setChecked(True)
                    Gui.updateGui()
                    self.assertNotEqual(button.text(), label)
                    button.setChecked(False)
                    Gui.updateGui()
                    self.assertEqual(button.text(), label)
        finally:
            Gui.getDocument(self.Doc.Name).resetEdit()
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    def dressUpGizmoSwitches(self):
        from pivy import coin

        root = Gui.activeDocument().activeView().getViewer().getSoRenderManager().getSceneGraph()
        search = coin.SoSearchAction()
        search.setType(coin.SoType.fromName("SoToggleSwitch"))
        search.setInterest(coin.SoSearchAction.ALL)
        search.setSearchingAll(True)
        search.apply(root)
        found = []
        for path in search.getPaths():
            node = path.getTail()
            children = coin.SoSearchAction()
            children.setType(coin.SoType.fromName("SoLinearDraggerContainer"))
            children.setSearchingAll(True)
            children.apply(node)
            if children.getPath() is not None:
                found.append(node)
        return found

    def dressUpGizmoPositions(self, switch):
        from pivy import coin

        search = coin.SoSearchAction()
        search.setType(coin.SoType.fromName("SoLinearDraggerContainer"))
        search.setInterest(coin.SoSearchAction.ALL)
        search.setSearchingAll(True)
        search.apply(switch)
        return [tuple(path.getTail().getField("translation").getValue().getValue())
                for path in search.getPaths()]

    def visiblePanelWidget(self, kind, name):
        """The task panel can appear a moment after the edit has started (task overlay)."""
        found = []
        for _ in range(60):
            found = [widget for widget in Gui.getMainWindow().findChildren(kind, name)
                     if widget.isVisible()]
            if found:
                break
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(50, loop.quit)
            loop.exec_()
        self.assertEqual(len(found), 1, name)
        return found[0]

    def checkDressUpGizmoRecovery(self, initially_valid, enabled):
        Gui.activateWorkbench("PartDesignWorkbench")
        preferences = App.ParamGet("User parameter:BaseApp/Preferences/Gui/Gizmos")
        had_enabled = "EnableGizmos" in preferences.GetBools()
        old_enabled = preferences.GetBool("EnableGizmos", True)
        preferences.SetBool("EnableGizmos", enabled)
        try:
            for feature_type, size_property, editor_name in (
                ("Fillet", "Radius", "filletRadius"),
                ("Chamfer", "Size", "chamferSize"),
            ):
                with self.subTest(feature=feature_type, enabled=enabled,
                                  initially_valid=initially_valid):
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    box = body.newObject("PartDesign::AdditiveBox", "Box")
                    box.Length = box.Width = box.Height = 1
                    self.Doc.recompute()
                    feature = body.newObject("PartDesign::" + feature_type, feature_type)
                    feature.Base = (box, ["Edge1"])
                    setattr(feature, size_property, 0.2 if initially_valid else 1)
                    self.Doc.recompute()
                    self.assertEqual(feature.isValid(), initially_valid)
                    try:
                        self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
                        Gui.updateGui()
                        switches = self.dressUpGizmoSwitches()
                        self.assertEqual(len(switches), 1 if enabled else 0)
                        switch = switches[0] if enabled else None
                        if switch is not None:
                            self.assertEqual(bool(switch.getField("on").getValue()), initially_valid)
                        editor = self.visiblePanelWidget(QtGui.QAbstractSpinBox, editor_name)

                        def change_size(size):
                            self.assertTrue(editor.setProperty("rawValue", size))
                            Gui.updateGui()
                            self.assertAlmostEqual(getattr(feature, size_property).Value, size)

                        if initially_valid:
                            positions = self.dressUpGizmoPositions(switch)
                            self.assertTrue(positions)
                            change_size(0.3)
                            self.assertTrue(feature.isValid(), feature.State)
                            self.assertTrue(switch.getField("on").getValue())
                            self.assertEqual(self.dressUpGizmoPositions(switch), positions)
                            # Existing visible draggers remain available when a size is invalid.
                            change_size(1)
                            self.assertFalse(feature.isValid())
                            self.assertTrue(switch.getField("on").getValue())
                        else:
                            change_size(1.1)
                            self.assertFalse(feature.isValid())
                            if switch is not None:
                                self.assertFalse(switch.getField("on").getValue())

                        change_size(0.2)
                        self.assertTrue(feature.isValid(), feature.State)
                        self.assertFalse(feature.Shape.isNull())
                        self.assertTrue(feature.Shape.isValid())
                        if enabled:
                            self.assertTrue(switch.getField("on").getValue(),
                                            "Recovered valid feature retains hidden gizmos")
                            self.assertTrue(self.dressUpGizmoPositions(switch))
                            change_size(0.25)
                            self.assertTrue(feature.isValid(), feature.State)
                            self.assertTrue(switch.getField("on").getValue())
                        else:
                            self.assertEqual(self.dressUpGizmoSwitches(), [])
                    finally:
                        Gui.getDocument(self.Doc.Name).resetEdit()
                        if Gui.Control.activeDialog():
                            Gui.Control.closeDialog()
        finally:
            if had_enabled:
                preferences.SetBool("EnableGizmos", old_enabled)
            else:
                preferences.RemBool("EnableGizmos")

    def testDressUpGizmosRecoverFromInitiallyInvalidSize(self):
        # https://github.com/FreeCAD/FreeCAD/issues/33588
        self.checkDressUpGizmoRecovery(initially_valid=False, enabled=True)

    def testDressUpInitiallyVisibleGizmosRemainAvailable(self):
        self.checkDressUpGizmoRecovery(initially_valid=True, enabled=True)

    def testDressUpGizmoRecoveryRespectsDisabledPreference(self):
        self.checkDressUpGizmoRecovery(initially_valid=False, enabled=False)

    def testChamferGizmosRecoverWhenOtherParametersBecomeValid(self):
        Gui.activateWorkbench("PartDesignWorkbench")
        preferences = App.ParamGet("User parameter:BaseApp/Preferences/Gui/Gizmos")
        had_enabled = "EnableGizmos" in preferences.GetBools()
        old_enabled = preferences.GetBool("EnableGizmos", True)
        preferences.SetBool("EnableGizmos", True)
        try:
            for changed in ("second distance", "angle", "type"):
                with self.subTest(changed=changed):
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    box = body.newObject("PartDesign::AdditiveBox", "Box")
                    box.Length = box.Width = box.Height = 1
                    self.Doc.recompute()
                    feature = body.newObject("PartDesign::Chamfer", "Chamfer")
                    feature.Base = (box, ["Edge1"])
                    feature.Size = 0.2
                    feature.ChamferType = 2 if changed == "angle" else 1
                    feature.Size2 = 1
                    if changed == "angle":
                        # At either extreme one leg exceeds the unit cube. Pick
                        # a verified invalid input before opening the dialog.
                        for angle in (1, 89):
                            feature.Angle = angle
                            self.Doc.recompute()
                            if not feature.isValid():
                                break
                    self.Doc.recompute()
                    self.assertFalse(feature.isValid(), "Test requires initially invalid chamfer")
                    try:
                        self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
                        Gui.updateGui()
                        switches = self.dressUpGizmoSwitches()
                        self.assertEqual(len(switches), 1)
                        switch = switches[0]
                        self.assertFalse(switch.getField("on").getValue())
                        if changed == "type":
                            combo = self.visiblePanelWidget(QtGui.QComboBox, "chamferType")
                            combo.setCurrentIndex(0)  # Equal distance: Size2 is not used.
                        else:
                            name = "chamferAngle" if changed == "angle" else "chamferSize2"
                            editor = self.visiblePanelWidget(QtGui.QAbstractSpinBox, name)
                            value = 45 if changed == "angle" else 0.2
                            self.assertTrue(editor.setProperty("rawValue", value))
                        Gui.updateGui()
                        self.assertTrue(feature.isValid(), feature.State)
                        self.assertTrue(feature.Shape.isValid())
                        self.assertTrue(switch.getField("on").getValue(),
                                        "Recovered valid chamfer retains hidden gizmos")
                        self.assertTrue(self.dressUpGizmoPositions(switch))
                    finally:
                        Gui.getDocument(self.Doc.Name).resetEdit()
                        if Gui.Control.activeDialog():
                            Gui.Control.closeDialog()
        finally:
            if had_enabled:
                preferences.SetBool("EnableGizmos", old_enabled)
            else:
                preferences.RemBool("EnableGizmos")

    def testDressUpGizmosRecoverWhenUseAllEdgesIsUnticked(self):
        Gui.activateWorkbench("PartDesignWorkbench")
        preferences = App.ParamGet("User parameter:BaseApp/Preferences/Gui/Gizmos")
        had_enabled = "EnableGizmos" in preferences.GetBools()
        old_enabled = preferences.GetBool("EnableGizmos", True)
        preferences.SetBool("EnableGizmos", True)
        try:
            for feature_type, size_property in (("Fillet", "Radius"), ("Chamfer", "Size")):
                with self.subTest(feature=feature_type):
                    body = self.Doc.addObject("PartDesign::Body", "Body")
                    box = body.newObject("PartDesign::AdditiveBox", "Box")
                    box.Length = box.Width = box.Height = 1
                    self.Doc.recompute()
                    feature = body.newObject("PartDesign::" + feature_type, feature_type)
                    feature.Base = (box, ["Edge1"])
                    # Pick a size that is valid for the referenced edge alone but
                    # too large for all edges of the unit cube. A fillet above half the edge
                    # gives only a warning.
                    for size in (0.5, 0.6, 0.8, 0.9):
                        setattr(feature, size_property, size)
                        feature.UseAllEdges = False
                        self.Doc.recompute()
                        if not feature.isValid():
                            continue
                        feature.UseAllEdges = True
                        self.Doc.recompute()
                        if not feature.isValid():
                            break
                    self.assertTrue(feature.UseAllEdges)
                    self.assertFalse(feature.isValid(), "Test requires an invalid all-edges feature")
                    try:
                        self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
                        Gui.updateGui()
                        switches = self.dressUpGizmoSwitches()
                        self.assertEqual(len(switches), 1)
                        switch = switches[0]
                        self.assertFalse(switch.getField("on").getValue())
                        check_box = self.visiblePanelWidget(QtGui.QCheckBox, "checkBoxUseAllEdges")
                        check_box.setChecked(False)
                        Gui.updateGui()
                        self.assertFalse(feature.UseAllEdges)
                        self.assertTrue(feature.isValid(), feature.State)
                        self.assertTrue(switch.getField("on").getValue(),
                                        "All Edges toggle to valid keeps hidden gizmos")
                        self.assertTrue(self.dressUpGizmoPositions(switch))
                    finally:
                        Gui.getDocument(self.Doc.Name).resetEdit()
                        if Gui.Control.activeDialog():
                            Gui.Control.closeDialog()
        finally:
            if had_enabled:
                preferences.SetBool("EnableGizmos", old_enabled)
            else:
                preferences.RemBool("EnableGizmos")

    def testDressUpReferencesFollowUndo(self):
        """#35328: the list kept the undone references, removing one of them crashed"""
        Gui.activateWorkbench("PartDesignWorkbench")
        self.Doc.UndoMode = 1
        for feature_type, first, second in (
            ("Fillet", "Edge1", "Edge3"),
            ("Chamfer", "Edge1", "Edge3"),
            ("Draft", "Face1", "Face2"),
            ("Thickness", "Face1", "Face2"),
        ):
            with self.subTest(feature=feature_type):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                box = body.newObject("PartDesign::AdditiveBox", "Box")
                feature = body.newObject("PartDesign::" + feature_type, feature_type)
                feature.Base = (box, [first])
                if feature_type == "Draft":
                    feature.NeutralPlane = (box, ["Face5"])
                self.Doc.recompute()
                self.assertTrue(feature.isValid(), feature.State)
                try:
                    self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(feature.Name))
                    Gui.updateGui()
                    references = self.visiblePanelWidget(QtGui.QListWidget, "listWidgetReferences")

                    def shown():
                        return [references.item(i).text() for i in range(references.count())]

                    self.visiblePanelWidget(QtGui.QToolButton, "buttonRefSel").setChecked(True)
                    Gui.Selection.addSelection(self.Doc.Name, box.Name, second)
                    Gui.updateGui()
                    self.assertEqual(list(feature.Base[1]), [first, second])
                    self.assertEqual(shown(), [first, second])

                    self.Doc.undo()
                    Gui.updateGui()
                    self.assertEqual(list(feature.Base[1]), [first])
                    self.assertEqual(shown(), [first])

                    self.Doc.redo()
                    Gui.updateGui()
                    self.assertEqual(list(feature.Base[1]), [first, second])
                    self.assertEqual(shown(), [first, second])

                    # the rows match the references again, so the right one is removed
                    references.item(1).setSelected(True)
                    references.actions()[0].trigger()
                    Gui.updateGui()
                    self.assertEqual(list(feature.Base[1]), [first])
                    self.assertEqual(shown(), [first])
                finally:
                    Gui.getDocument(self.Doc.Name).resetEdit()
                    if Gui.Control.activeDialog():
                        Gui.Control.closeDialog()

    def testRefuseToMoveSingleFeature(self):
        FreeCAD.Console.PrintMessage(
            "Testing refuse to move the feature with dependencies from one body to another\n"
        )
        self.BodySource = self.Doc.addObject("PartDesign::Body", "Body")
        Gui.activateView("Gui::View3DInventor", True)
        Gui.activeView().setActiveObject("pdbody", self.BodySource)

        self.BoxObj = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.BoxObj.Length = 10.0
        self.BoxObj.Width = 10.0
        self.BoxObj.Height = 10.0
        self.BodySource.addObject(self.BoxObj)

        App.ActiveDocument.recompute()

        self.Sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        self.Sketch.AttachmentSupport = (self.BoxObj, ("Face3",))
        self.Sketch.MapMode = "FlatFace"
        self.BodySource.addObject(self.Sketch)

        geoList = []
        geoList.append(Part.LineSegment(App.Vector(2.0, 8.0, 0), App.Vector(8.0, 8.0, 0)))
        geoList.append(Part.LineSegment(App.Vector(8.0, 8.0, 0), App.Vector(8.0, 2.0, 0)))
        geoList.append(Part.LineSegment(App.Vector(8.0, 2.0, 0), App.Vector(2.0, 2.0, 0)))
        geoList.append(Part.LineSegment(App.Vector(2.0, 2.0, 0), App.Vector(2.0, 8.0, 0)))
        self.Sketch.addGeometry(geoList, False)
        conList = []
        conList.append(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        conList.append(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        conList.append(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
        conList.append(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
        conList.append(Sketcher.Constraint("Horizontal", 0))
        conList.append(Sketcher.Constraint("Horizontal", 2))
        conList.append(Sketcher.Constraint("Vertical", 1))
        conList.append(Sketcher.Constraint("Vertical", 3))
        self.Sketch.addConstraint(conList)

        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Pad.Profile = self.Sketch
        self.Pad.Length = 10.000000
        self.Pad.Length2 = 100.000000
        self.Pad.Type = 0
        self.Pad.UpToFace = None
        self.Pad.Reversed = 0
        self.Pad.SideType = "One side"
        self.Pad.Offset = 0.000000

        self.BodySource.addObject(self.Pad)

        self.Doc.recompute()
        Gui.ActiveDocument.ActiveView.sendMessage("ViewFit")

        self.BodyTarget = self.Doc.addObject("PartDesign::Body", "Body")

        Gui.Selection.addSelection(App.ActiveDocument.Pad)
        cobj = CallableCheckWarning(self)
        QtCore.QTimer.singleShot(500, cobj)
        Gui.runCommand("PartDesign_MoveFeature")
        # assert dependencies of the Sketch
        self.assertEqual(len(self.BodySource.Group), 3, "Source body feature count is wrong")
        self.assertEqual(len(self.BodyTarget.Group), 0, "Target body feature count is wrong")

    def testMoveSingleFeature(self):
        self.movePadToBody()
        self.assertFalse(
            self.Sketch.AttachmentSupport[0][0] in self.BodySource.Origin.OriginFeatures
        )
        self.assertTrue(
            self.Sketch.AttachmentSupport[0][0] in self.BodyTarget.Origin.OriginFeatures
        )
        self.assertEqual(len(self.BodySource.Group), 0, "Source body feature count is wrong")
        self.assertEqual(len(self.BodyTarget.Group), 2, "Target body feature count is wrong")

    def movePadToBody(self, selection_names=None):
        FreeCAD.Console.PrintMessage("Testing moving one feature from one body to another\n")
        self.BodySource = self.Doc.addObject("PartDesign::Body", "Body")
        Gui.activateView("Gui::View3DInventor", True)
        Gui.activeView().setActiveObject("pdbody", self.BodySource)

        self.Sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        self.BodySource.addObject(self.Sketch)
        self.Sketch.AttachmentSupport = (self.BodySource.Origin.OriginFeatures[3], [""])
        self.Sketch.MapMode = "FlatFace"

        geoList = []
        geoList.append(
            Part.LineSegment(
                App.Vector(-10.000000, 10.000000, 0), App.Vector(10.000000, 10.000000, 0)
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(10.000000, 10.000000, 0), App.Vector(10.000000, -10.000000, 0)
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(10.000000, -10.000000, 0), App.Vector(-10.000000, -10.000000, 0)
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(-10.000000, -10.000000, 0), App.Vector(-10.000000, 10.000000, 0)
            )
        )
        self.Sketch.addGeometry(geoList, False)
        conList = []
        conList.append(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        conList.append(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        conList.append(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
        conList.append(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
        conList.append(Sketcher.Constraint("Horizontal", 0))
        conList.append(Sketcher.Constraint("Horizontal", 2))
        conList.append(Sketcher.Constraint("Vertical", 1))
        conList.append(Sketcher.Constraint("Vertical", 3))
        self.Sketch.addConstraint(conList)

        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.BodySource.addObject(self.Pad)
        self.Pad.Profile = self.Sketch
        self.Pad.Length = 10.000000
        self.Pad.Length2 = 100.000000
        self.Pad.Type = 0
        self.Pad.UpToFace = None
        self.Pad.Reversed = 0
        self.Pad.SideType = "One side"
        self.Pad.Offset = 0.000000

        self.Doc.recompute()
        Gui.ActiveDocument.ActiveView.sendMessage("ViewFit")

        self.BodyTarget = self.Doc.addObject("PartDesign::Body", "Body")

        if selection_names is None:
            Gui.Selection.addSelection(App.ActiveDocument.Pad)
        else:
            for name in selection_names:
                Gui.Selection.addSelection(self.Doc.getObject(name))
            self.assertEqual(
                [
                    (entry.Object.Name, tuple(entry.SubElementNames))
                    for entry in Gui.Selection.getSelectionEx(self.Doc.Name, 1)
                ],
                [(name, ()) for name in selection_names],
            )
        cobj = CallableComboBox(self)
        QtCore.QTimer.singleShot(500, cobj)
        Gui.runCommand("PartDesign_MoveFeature")
        self.Doc.recompute()

    def tearDown(self):
        FreeCAD.closeDocument("SketchGuiTest")


class PartDesignTransformed(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("PartDesignTransformed")
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.BoxObj = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.BoxObj.Length = 10.0
        self.BoxObj.Width = 10.0
        self.BoxObj.Height = 10.0
        App.ActiveDocument.recompute()
        # not adding box to the body to imitate undertermined workflow
        tempDir = tempfile.gettempdir()
        self.TempDoc = os.path.join(tempDir, "PartDesignTransformed.FCStd")
        if os.path.exists(self.TempDoc):
            os.remove(self.TempDoc)
        App.ActiveDocument.saveAs(self.TempDoc)
        App.closeDocument("PartDesignTransformed")

    def tearDown(self):
        # closing doc
        if App.ActiveDocument is not None and App.ActiveDocument.Name == PartDesignTransformed:
            App.closeDocument("PartDesignTransformed")
        # print ("omit closing document for debugging")

    def testMultiTransformCase(self):
        App.Console.PrintMessage("Testing applying MultiTransform to the Box outside the body\n")
        App.open(self.TempDoc)
        App.setActiveDocument("PartDesignTransformed")
        Gui.Selection.addSelection(App.ActiveDocument.Box)

        workflowcheck = CallableCheckWorkflow(self)
        QtCore.QTimer.singleShot(500, workflowcheck)
        Gui.runCommand("PartDesign_MultiTransform")

        App.closeDocument("PartDesignTransformed")


class TestTransformOutsideBody(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("TestTransformOutsideBody")
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Inside = self.Body.newObject("PartDesign::AdditiveBox", "Inside")
        self.Outside = self.Doc.addObject("PartDesign::AdditiveBox", "Outside")
        self.Doc.recompute()

    def tearDown(self):
        Gui.getDocument(self.Doc.Name).resetEdit()
        App.closeDocument(self.Doc.Name)

    def testTransformFeatureOutsideBody(self):
        guiDoc = Gui.getDocument(self.Doc.Name)
        self.assertTrue(guiDoc.setEdit(self.Outside.Name, 1))
        self.assertEqual(guiDoc.getInEdit().Object, self.Outside)

    def testTransformFeatureInsideBodyMovesBody(self):
        guiDoc = Gui.getDocument(self.Doc.Name)
        self.assertTrue(guiDoc.setEdit(self.Inside.Name, 1))
        self.assertEqual(guiDoc.getInEdit().Object, self.Body)


class CreateSketch(unittest.TestCase):

    def testPDCreateSketch(self):
        App.Console.PrintMessage("Testing the creation of a sketch\n")
        param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        useAttachmentSaved = param.GetBool("NewSketchUseAttachmentDialog", False)
        param.SetBool("NewSketchUseAttachmentDialog", False)
        App.newDocument()
        App.activeDocument().addObject("PartDesign::Body", "Body")
        App.ActiveDocument.getObject("Body").Label = "Body"
        App.ActiveDocument.getObject("Body").AllowCompound = True
        FreeCADGui.activateView("Gui::View3DInventor", True)
        FreeCADGui.activeView().setActiveObject("pdbody", App.activeDocument().Body)
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.runCommand("Std_OrthographicCamera", 1)
        workflowcheck = CallableCheckExemptionDialog(self)
        QtCore.QTimer.singleShot(100, workflowcheck)
        FreeCADGui.runCommand("PartDesign_CompSketches", 0)
        activeDialog = FreeCADGui.Control.activeDialog()
        self.assertIsNotNone(activeDialog)
        if activeDialog is not None:
            FreeCADGui.Control.closeDialog()
        App.closeDocument(App.ActiveDocument.Name)
        param.SetBool("NewSketchUseAttachmentDialog", useAttachmentSaved)


class CreateBody(unittest.TestCase):
    def runCreateBody(self):
        recorder = CallableRecordDialog()
        timer = QtCore.QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(recorder)
        timer.start(500)
        Gui.runCommand("PartDesign_Body")
        timer.stop()
        return recorder.dialogs

    def testCreateBodyIgnoresSelectionInOtherDocument(self):
        docA = App.newDocument("CreateBodyDocA")
        box = docA.addObject("Part::Box", "Box")
        docA.recompute()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(box)
        docB = App.newDocument("CreateBodyDocB")
        try:
            self.assertEqual(self.runCreateBody(), [])
            bodies = [obj for obj in docB.Objects if obj.isDerivedFrom("PartDesign::Body")]
            self.assertEqual(len(bodies), 1)
            self.assertIsNone(bodies[0].BaseFeature)
        finally:
            App.closeDocument(docB.Name)
            App.closeDocument(docA.Name)

    def testCreateBodyUsesSelectionInActiveDocument(self):
        doc = App.newDocument("CreateBodyDoc")
        box = doc.addObject("Part::Box", "Box")
        doc.recompute()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(box)
        try:
            self.assertEqual(self.runCreateBody(), [])
            bodies = [obj for obj in doc.Objects if obj.isDerivedFrom("PartDesign::Body")]
            self.assertEqual(len(bodies), 1)
            self.assertEqual(bodies[0].BaseFeature, box)
        finally:
            App.closeDocument(doc.Name)


class SprocketPanel(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SprocketPanel")
        self.sprocket = SprocketFeature.makeSprocket("Sprocket")
        self.doc.recompute()

    def tearDown(self):
        if Gui.getDocument(self.doc.Name).getInEdit():
            Gui.getDocument(self.doc.Name).resetEdit()
        App.closeDocument(self.doc.Name)

    def setValues(self, pitch, roller, thickness):
        self.sprocket.Pitch = pitch
        self.sprocket.RollerDiameter = roller
        self.sprocket.Thickness = thickness

    def assertValues(self, pitch, roller, thickness):
        self.assertAlmostEqual(self.sprocket.Pitch.Value, pitch, delta=0.01)
        self.assertAlmostEqual(self.sprocket.RollerDiameter.Value, roller, delta=0.01)
        self.assertAlmostEqual(self.sprocket.Thickness.Value, thickness, delta=0.01)

    def testOpeningKeepsCustomValues(self):
        # https://github.com/FreeCAD/FreeCAD/issues/34780
        # The reference must not be the first one, which is the initial one of the combo box
        references = self.sprocket.getEnumerationsOfProperty("SprocketReference")
        self.sprocket.SprocketReference = references[3]  # ANSI 40
        self.setValues(13, 8, 6)
        Gui.getDocument(self.doc.Name).setEdit(self.sprocket.Name)
        Gui.updateGui()
        self.assertValues(13, 8, 6)

        # Choosing another reference still applies its table values
        combo = Gui.getMainWindow().findChild(QtGui.QComboBox, "comboBox_SprocketReference")
        self.assertEqual(combo.currentIndex(), 3)
        combo.setCurrentIndex(6)  # ANSI 80
        self.assertEqual(self.sprocket.SprocketReference, references[6])
        self.assertValues(25.4, 15.875, 14.605)

    def testValuesAreNotRounded(self):
        """Neither showing the values nor OK sets them to the digits that are displayed."""
        self.sprocket.SprocketReference = 3
        self.setValues(9.52512, 5.08123, 2.79412)
        gear = InvoluteGearFeature.makeInvoluteGear("Gear")
        gear.Modules = 1.23456
        gear.PressureAngle = 14.56789
        gear.AddendumCoefficient = 1.0123456
        gear.ProfileShiftCoefficient = 0.1234567
        self.doc.recompute()
        exact = {
            self.sprocket: ("Pitch", "RollerDiameter", "Thickness"),
            gear: ("Modules", "PressureAngle", "AddendumCoefficient", "ProfileShiftCoefficient"),
        }
        for obj, names in exact.items():
            values = [getattr(obj, name) for name in names]
            self.assertTrue(Gui.getDocument(self.doc.Name).setEdit(obj.Name))
            Gui.updateGui()
            self.assertEqual([getattr(obj, name) for name in names], values)
            Gui.Control.activeTaskDialog().accept()
            self.assertEqual([getattr(obj, name) for name in names], values)

        # a typed value is stored with all its digits, and a table value too
        Gui.updateGui()
        Gui.getDocument(self.doc.Name).setEdit(self.sprocket.Name)
        Gui.updateGui()
        form = Gui.getMainWindow().findChild(QtGui.QComboBox, "comboBox_SprocketReference").window()
        form.findChild(QtGui.QLineEdit, "Quantity_Pitch").setText("8.76543 mm")
        self.assertAlmostEqual(self.sprocket.Pitch.Value, 8.76543, places=9)
        form.findChild(QtGui.QComboBox, "comboBox_SprocketReference").setCurrentIndex(0)  # 0.25 in
        Gui.Control.activeTaskDialog().accept()
        self.assertEqual(
            self.sprocket.SprocketReference,
            self.sprocket.getEnumerationsOfProperty("SprocketReference")[0],
        )
        self.assertAlmostEqual(self.sprocket.Pitch.Value, 6.35, places=9)
        self.assertAlmostEqual(self.sprocket.RollerDiameter.Value, 0.13 * 25.4, places=9)

    def testLargeValuesAreKept(self):
        # https://github.com/FreeCAD/FreeCAD/issues/34779
        self.sprocket.NumberOfTeeth = 20
        self.setValues(2500, 1500, 70)
        Gui.getDocument(self.doc.Name).setEdit(self.sprocket.Name)
        Gui.updateGui()
        self.assertValues(2500, 1500, 70)
        fields = {"Quantity_Pitch": 2500, "Quantity_RollerDiameter": 1500, "Quantity_Thickness": 70}
        for name, value in fields.items():
            field = Gui.getMainWindow().findChild(QtGui.QLineEdit, name)
            self.assertAlmostEqual(field.property("rawValue"), value, delta=0.01, msg=name)


# class PartDesignGuiTestCases(unittest.TestCase):
#   def setUp(self):
#       self.Doc = FreeCAD.newDocument("SketchGuiTest")
#
#   def testBoxCase(self):
#       self.Box = self.Doc.addObject('PartDesign::SketchObject','SketchBox')
#       self.Box.addGeometry(Part.LineSegment(App.Vector(-99.230339,36.960674,0),App.Vector(69.432587,36.960674,0)))
#       self.Box.addGeometry(Part.LineSegment(App.Vector(69.432587,36.960674,0),App.Vector(69.432587,-53.196629,0)))
#       self.Box.addGeometry(Part.LineSegment(App.Vector(69.432587,-53.196629,0),App.Vector(-99.230339,-53.196629,0)))
#       self.Box.addGeometry(Part.LineSegment(App.Vector(-99.230339,-53.196629,0),App.Vector(-99.230339,36.960674,0)))
#
#   def tearDown(self):
#       #closing doc
#       FreeCAD.closeDocument("SketchGuiTest")


class TestShapeBinder(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestShapeBinder")

    def testDefaultColor(self):
        """
        A shape binder uses a different default color than a Part feature.
        This color must still be set after its creation.
        """
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Doc.recompute()
        binder = self.Doc.addObject("PartDesign::ShapeBinder", "ShapeBinder")
        binder.Support = [(self.Box, "Face1")]

        grp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        packed_color = grp.GetUnsigned("DefaultDatumColor", 0xFFD70099)
        r, g, b, a = binder.ViewObject.ShapeColor
        color = (
            int(r * 255.0 + 0.5) << 24
            | int(g * 255.0 + 0.5) << 16
            | int(b * 255.0 + 0.5) << 8
            | int(a * 255.0 + 0.5)
        )

        self.assertEqual(packed_color, color)

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)


class TestSubShapeBinder(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestSubShapeBinder")

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    def testDefaultColor(self):
        """
        A sub-shape binder uses a different default color than a Part feature.
        This color must still be set after its creation.
        """
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        body.addObject(box)

        self.Doc.recompute()
        binder = body.newObject("PartDesign::SubShapeBinder", "Binder")
        binder.Support = [(box, ("Face1"))]

        grp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        packed_color = grp.GetUnsigned("DefaultDatumColor", 0xFFD70099)
        r, g, b, a = binder.ViewObject.ShapeColor
        color = (
            int(r * 255.0 + 0.5) << 24
            | int(g * 255.0 + 0.5) << 16
            | int(b * 255.0 + 0.5) << 8
            | int(a * 255.0 + 0.5)
        )

        self.assertEqual(packed_color, color)


class TestDatumPlane(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestDatumPlane")

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    def testUpToDateAfterDialog(self):
        """OK in the dialog leaves neither the datum nor what is attached to it to recompute."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        datum = body.newObject("PartDesign::Plane", "DatumPlane")
        datum.AttachmentSupport = [(box, "Face6")]
        datum.MapMode = "FlatFace"
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = [(datum, "")]
        sketch.MapMode = "FlatFace"
        self.Doc.recompute()
        try:
            self.assertTrue(Gui.getDocument(self.Doc.Name).setEdit(datum.Name))
            Gui.updateGui()
            datum.AttachmentOffset = App.Placement(App.Vector(0, 0, 5), App.Rotation())
            Gui.Control.activeTaskDialog().accept()
            Gui.updateGui()
            self.assertEqual(datum.State, ["Up-to-date"])
            self.assertEqual(sketch.State, ["Up-to-date"])
            self.assertAlmostEqual(sketch.Placement.Base.z, box.Height.Value + 5)
        finally:
            Gui.getDocument(self.Doc.Name).resetEdit()
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    def testDefaultColor(self):
        """
        A datum object uses a different default color than a Part feature.
        This color must still be set after its creation.
        """
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        body.addObject(box)

        self.Doc.recompute()
        datum = body.newObject("PartDesign::Plane", "DatumPlane")
        datum.AttachmentSupport = [(box, "Face6")]
        datum.MapMode = "FlatFace"
        self.Doc.recompute()

        grp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        packed_color = grp.GetUnsigned("DefaultDatumColor", 0xFFD70099)
        r, g, b, a = datum.ViewObject.ShapeColor
        color = (
            int(r * 255.0 + 0.5) << 24
            | int(g * 255.0 + 0.5) << 16
            | int(b * 255.0 + 0.5) << 8
            | int(a * 255.0 + 0.5)
        )

        self.assertEqual(packed_color, color)

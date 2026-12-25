# SPDX-License-Identifier: LGPL-2.1-or-later

import unittest

import FreeCAD
import FreeCADGui
import Part
from PySide import QtWidgets


class AttachmentEditorGuiTestCases(unittest.TestCase):
    # https://github.com/FreeCAD/FreeCAD/issues/33389
    def setUp(self):
        self.Doc = FreeCAD.newDocument("AttachmentEditorGuiTest")
        self.feature = self.Doc.addObject("Part::Feature", "Feature")
        self.feature.Shape = Part.makeBox(1, 1, 1)
        self.Doc.recompute()
        self.assertFalse(self.feature.hasExtension("Part::AttachExtension"))

    def tearDown(self):
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        FreeCADGui.Selection.clearSelection()
        FreeCAD.closeDocument(self.Doc.Name)

    def openEditor(self):
        import AttachmentEditor.TaskAttachmentEditor as TaskAttachmentEditor

        panel = TaskAttachmentEditor.AttachmentEditorTaskPanel(self.feature)
        FreeCADGui.Control.showDialog(panel)
        QtWidgets.QApplication.processEvents()
        return panel

    def testCancelDoesNotAddAttachment(self):
        self.openEditor().reject()
        self.assertFalse(self.feature.hasExtension("Part::AttachExtension"))
        self.assertFalse(hasattr(self.feature, "AttachmentSupport"))

    def testOkWithoutReferencesDoesNotAddAttachment(self):
        self.openEditor().accept()
        self.assertFalse(self.feature.hasExtension("Part::AttachExtension"))

    def testOkWithReferenceAddsAttachment(self):
        support = self.Doc.addObject("Part::Box", "Support")
        support.Placement.Base = FreeCAD.Vector(0, 0, 20)
        self.Doc.recompute()
        panel = self.openEditor()
        panel.attacher.References = [(support, "Face6")]
        panel.attacher.Mode = "FlatFace"
        panel.accept()
        self.assertTrue(self.feature.hasExtension("Part::AttachExtension"))
        self.assertEqual(self.feature.MapMode, "FlatFace")
        self.Doc.recompute()
        self.assertAlmostEqual(self.feature.Placement.Base.z, 30.0)

    def testNumberWithoutUnitIsInTheUnitOfTheField(self):
        """With inches as the unit, 1 is one inch and not 1 mm."""
        self.feature.addExtension("Part::AttachExtensionPython")
        schema = FreeCAD.Units.getSchema()
        self.addCleanup(FreeCAD.Units.setSchema, schema)
        FreeCAD.Units.setSchema(FreeCAD.Units.listSchemas().index("ImperialDecimal"))
        panel = self.openEditor()
        panel.form.attachmentOffsetX.lineEdit().setText("1")
        QtWidgets.QApplication.processEvents()
        self.assertAlmostEqual(panel.attacher.AttachmentOffset.Base.x, 25.4)
        panel.reject()

    def testChangedAngleKeepsTheOthers(self):
        """The two other angles are not set to the digits that are displayed."""
        self.feature.addExtension("Part::AttachExtensionPython")
        support = self.Doc.addObject("Part::Box", "Support")
        self.feature.AttachmentSupport = [(support, "Face6")]
        self.feature.MapMode = "FlatFace"
        angles = (12.345678, 23.456789, 34.567891)
        self.feature.AttachmentOffset = FreeCAD.Placement(
            FreeCAD.Vector(), FreeCAD.Rotation(*angles)
        )
        self.Doc.recompute()
        panel = self.openEditor()
        panel.form.attachmentOffsetRoll.lineEdit().setText("45.678912 deg")
        panel.form.attachmentOffsetX.setProperty("rawValue", 9.876543)
        QtWidgets.QApplication.processEvents()
        panel.accept()
        self.assertAlmostEqual(self.feature.AttachmentOffset.Base.x, 9.876543, places=9)
        result = self.feature.AttachmentOffset.Rotation.toEuler()
        for value, expected in zip(result, angles[:2] + (45.678912,)):
            self.assertAlmostEqual(value, expected, places=5)

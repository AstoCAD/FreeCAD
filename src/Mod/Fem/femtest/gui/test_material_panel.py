# SPDX-License-Identifier: LGPL-2.1-or-later
"""The values typed in the material task panel are stored in the material."""

import unittest
from unittest import mock

import FreeCAD
import FreeCADGui
import ObjectsFem
from femtaskpanels import task_material_common


class TestMaterialTaskPanel(unittest.TestCase):
    def setUp(self):
        self.document = FreeCAD.newDocument("TestMaterialTaskPanel")
        analysis = ObjectsFem.makeAnalysis(self.document)
        self.material = ObjectsFem.makeMaterialSolid(self.document)
        analysis.addObject(self.material)
        self.document.recompute()

    def tearDown(self):
        FreeCADGui.getDocument(self.document.Name).resetEdit()
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        FreeCAD.closeDocument(self.document.Name)

    def test_thermal_expansion_values_are_stored(self):
        panels = []
        original = task_material_common._TaskPanel.__init__

        def remember(panel, obj):
            panels.append(panel)
            original(panel, obj)

        with mock.patch.object(task_material_common._TaskPanel, "__init__", remember):
            FreeCADGui.getDocument(self.document.Name).setEdit(self.material.Name)
        self.assertEqual(len(panels), 1)
        widget = panels[0].parameterWidget
        widget.chbu_allow_edit.setChecked(True)
        for field, value in (
            (widget.qsb_expansion_reference_temperature, "300 K"),
            (widget.qsb_expansion_coefficient, "17 um/m/K"),
        ):
            field.setProperty("value", FreeCAD.Units.Quantity(value))
            field.editingFinished.emit()
        FreeCADGui.Control.activeTaskDialog().accept()

        for key, value in (
            ("ThermalExpansionReferenceTemperature", "300 K"),
            ("ThermalExpansionCoefficient", "17 um/m/K"),
        ):
            with self.subTest(key=key):
                stored = FreeCAD.Units.Quantity(self.material.Material[key])
                expected = FreeCAD.Units.Quantity(value)
                self.assertEqual(stored.Unit, expected.Unit)
                self.assertAlmostEqual(stored.Value / expected.Value, 1)

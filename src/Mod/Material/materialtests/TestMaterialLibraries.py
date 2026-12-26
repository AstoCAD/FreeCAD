# SPDX-License-Identifier: LGPL-2.1-or-later

# **************************************************************************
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

"""
Test module for loading the model and material libraries

Models are only loaded once per process, so the model cases run in a separate
FreeCADCmd process with its own user configuration.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile

import yaml

import FreeCAD
import Materials

UUIDCard = "5b0f8c7e-1d2a-4c3b-9e4f-6a7b8c9d0e10"
UUIDInvalidCard = "5b0f8c7e-1d2a-4c3b-9e4f-6a7b8c9d0e11"
UUIDInvalidCard2 = "5b0f8c7e-1d2a-4c3b-9e4f-6a7b8c9d0e12"
UUIDTestModel = "34d0583d-f999-49ba-99e6-aa40bd5c3a6b"
UUIDDefaultMaterial = "7f9fd73b-50c9-41d8-b7b2-575a030c1eeb"
UUIDSteel = "92589471-a6cb-4bbc-b748-d425a17dea7d"  # CalculiX-Steel, a System card
UUIDModel = "5b0f8c7e-1d2a-4c3b-9e4f-6a7b8c9d0e01"
UUIDMissingModel = "5b0f8c7e-1d2a-4c3b-9e4f-6a7b8c9d0eff"

MODEL_MISSING_PARENT = """\
Model:
  Name: 'MissingParent'
  UUID: '{}'
  Description: 'A model inheriting from a model that is not installed'
  Inherits:
    - Missing:
      UUID: '{}'
  Colour:
    Type: 'String'
    Units: ''
    URL: ''
    Description: 'A colour'
""".format(
    UUIDModel, UUIDMissingModel
)

LOAD_MODELS = """\
import os
import FreeCAD
here = os.path.dirname(os.path.abspath(__file__))
param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material/Resources")
param.SetString("CustomMaterialsDir", os.path.join(here, "library"))
param.SetBool("UseMaterialsFromCustomDir", True)
param.SetBool("UseMaterialsFromConfigDir", False)
import Materials
models = Materials.ModelManager().Models
with open(os.path.join(here, "result.txt"), "w") as f:
    f.write("loaded {{}}".format("{}" in models))
""".format(
    UUIDModel
)


def _freecadcmd():
    bindir = os.path.join(FreeCAD.getHomePath(), "bin")
    for name in ("FreeCADCmd.exe", "FreeCADCmd", "freecadcmd"):
        path = os.path.join(bindir, name)
        if os.path.isfile(path):
            return path
    return None


class ModelLibraryTestCases(unittest.TestCase):
    """
    Loading model files from a library
    """

    def setUp(self):
        self.exe = _freecadcmd()
        if not self.exe:
            self.skipTest("FreeCADCmd executable not found")
        self.tmpdir = tempfile.mkdtemp(prefix="fc_material_models_")
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        os.mkdir(os.path.join(self.tmpdir, "library"))

    def loadModels(self, files):
        """Load the model files as the custom library of a new FreeCADCmd process"""
        for fileName, text in files.items():
            with open(os.path.join(self.tmpdir, "library", fileName), "w", encoding="utf-8") as f:
                f.write(text)
        script = os.path.join(self.tmpdir, "load_models.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(LOAD_MODELS)
        cmd = [self.exe, "--user-cfg", os.path.join(self.tmpdir, "user.cfg"), script]
        subprocess.run(cmd, cwd=self.tmpdir, capture_output=True, timeout=300)
        result = os.path.join(self.tmpdir, "result.txt")
        if not os.path.exists(result):
            return None
        with open(result, encoding="utf-8") as f:
            return f.read()

    def testModelWithMissingParent(self):
        """A model inheriting from a model that is not installed is loaded, without a crash"""
        self.assertEqual(self.loadModels({"MissingParent.yml": MODEL_MISSING_PARENT}), "loaded True")


class MaterialLibraryTestCases(unittest.TestCase):
    """
    Refreshing the material libraries after cards or libraries changed
    """

    ModuleLibrary = "MaterialLibraryTestModule"

    def setUp(self):
        self.MaterialManager = Materials.MaterialManager()

        param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material/Resources")
        self.customDir = param.GetString("CustomMaterialsDir", "")
        self.useBuiltInDir = param.GetBool("UseBuiltInMaterials", True)
        self.useWorkbenchDir = param.GetBool("UseMaterialsFromWorkbenches", True)
        self.useUserDir = param.GetBool("UseMaterialsFromConfigDir", True)
        self.useCustomDir = param.GetBool("UseMaterialsFromCustomDir", False)
        paramExternal = FreeCAD.ParamGet(
            "User parameter:BaseApp/Preferences/Mod/Material/ExternalInterface"
        )
        self.useExternal = paramExternal.GetBool("UseExternal", False)

        # The card lives in the custom library; a second (empty) library stays loaded
        self.testDir = tempfile.mkdtemp(prefix="fc_material_libraries_")
        customDir = os.path.join(self.testDir, "custom")
        moduleDir = os.path.join(self.testDir, "module")
        os.mkdir(customDir)
        os.mkdir(moduleDir)
        param.SetString("CustomMaterialsDir", customDir)
        param.SetBool("UseBuiltInMaterials", False)
        param.SetBool("UseMaterialsFromWorkbenches", True)
        param.SetBool("UseMaterialsFromConfigDir", False)
        param.SetBool("UseMaterialsFromCustomDir", True)
        paramExternal.SetBool("UseExternal", False)
        module = FreeCAD.ParamGet(
            "User parameter:BaseApp/Preferences/Mod/Material/Resources/Modules/"
            + self.ModuleLibrary
        )
        module.SetString("ModuleDir", moduleDir)

        self.cardPath = os.path.join(customDir, "Card.FCMat")
        with open(self.cardPath, "w", encoding="utf-8") as f:
            f.write('---\nGeneral:\n  UUID: "{}"\n  Name: "Card"\n'.format(UUIDCard))
        self.MaterialManager.refresh()

    def tearDown(self):
        param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material/Resources")
        param.SetString("CustomMaterialsDir", self.customDir)
        param.SetBool("UseBuiltInMaterials", self.useBuiltInDir)
        param.SetBool("UseMaterialsFromWorkbenches", self.useWorkbenchDir)
        param.SetBool("UseMaterialsFromConfigDir", self.useUserDir)
        param.SetBool("UseMaterialsFromCustomDir", self.useCustomDir)
        FreeCAD.ParamGet(
            "User parameter:BaseApp/Preferences/Mod/Material/Resources/Modules"
        ).RemGroup(self.ModuleLibrary)
        FreeCAD.ParamGet(
            "User parameter:BaseApp/Preferences/Mod/Material/ExternalInterface"
        ).SetBool("UseExternal", self.useExternal)

        self.MaterialManager.refresh()
        shutil.rmtree(self.testDir, ignore_errors=True)

    def testRefreshDropsDeletedCard(self):
        """A card deleted from the disk is gone after a refresh"""
        self.assertIn(UUIDCard, self.MaterialManager.Materials)
        os.remove(self.cardPath)
        self.MaterialManager.refresh()
        self.assertFalse(UUIDCard in self.MaterialManager.Materials)

    def testRefreshDropsCardsOfDisabledLibrary(self):
        """The cards of a library that is no longer used are gone after a refresh"""
        self.assertIn(UUIDCard, self.MaterialManager.Materials)
        param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material/Resources")
        param.SetBool("UseMaterialsFromCustomDir", False)
        self.MaterialManager.refresh()
        self.assertFalse(UUIDCard in self.MaterialManager.Materials)

    def testInvalidCardIsSkipped(self):
        """A card with invalid contents is skipped; the other cards are still loaded"""
        cards = {
            # A model without its UUID
            "NoModelUUID.FCMat": '---\nGeneral:\n  UUID: "{}"\n  Name: "NoModelUUID"\n'
            'Models:\n  Density:\n    Density: "1 kg/m^3"\n'.format(UUIDInvalidCard),
            # A boolean that is not one
            "BadBoolean.FCMat": '---\nGeneral:\n  UUID: "{}"\n  Name: "BadBoolean"\n'
            'Models:\n  Test:\n    UUID: "{}"\n    TestBoolean: "yes"\n'.format(
                UUIDInvalidCard2, UUIDTestModel
            ),
        }
        for fileName, text in cards.items():
            path = os.path.join(os.path.dirname(self.cardPath), fileName)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        self.MaterialManager.refresh()
        materials = self.MaterialManager.Materials
        self.assertIn(UUIDCard, materials)
        self.assertFalse(UUIDInvalidCard in materials)
        self.assertFalse(UUIDInvalidCard2 in materials)

    def testInvalidLegacyCardIsSkipped(self):
        """A legacy (ini style) card with invalid contents is skipped; the other cards still load"""
        path = os.path.join(os.path.dirname(self.cardPath), "BadUnits.FCMat")
        with open(path, "w", encoding="utf-8") as f:
            f.write("; BadUnits\n; Author\n\n[Mechanical]\nYoungsModulus = 210 kg\n")
        self.MaterialManager.refresh()
        materials = self.MaterialManager.Materials
        self.assertIn(UUIDCard, materials)
        self.assertFalse(any(m.Name == "BadUnits" for m in materials.values()))

    def testLegacyCardRenderingSection(self):
        """The section [Rendering] of a legacy (ini style) card is read"""
        path = os.path.join(os.path.dirname(self.cardPath), "LegacyRendering.FCMat")
        with open(path, "w", encoding="utf-8") as f:
            f.write(
                "; Legacy\n; Author\n\n[Rendering]\nDiffuseColor = (0.8, 0.1, 0.2, 1.0)\n"
                "Shininess = 0.7\n"
            )
        self.MaterialManager.refresh()
        material = self.MaterialManager.getMaterialByPath("LegacyRendering.FCMat", "Custom")
        self.assertTrue(material.hasAppearanceProperty("DiffuseColor"))
        self.assertEqual(material.getAppearanceValue("DiffuseColor"), "(0.8, 0.1, 0.2, 1.0)")

    def testLegacyCardWithoutSpacesAroundEquals(self):
        """Legacy (ini style) cards may omit the spaces around '='"""
        path = os.path.join(os.path.dirname(self.cardPath), "Legacy.FCMat")
        with open(path, "w", encoding="utf-8") as f:
            f.write(
                "; Legacy\n; Author\n\n[Mechanical]\nDensity=7900 kg/m^3\n"
                "YoungsModulus =210000 MPa\nPoissonRatio= 0.3\nShearModulus = 81000 MPa\n"
            )
        self.MaterialManager.refresh()
        material = self.MaterialManager.getMaterialByPath("Legacy.FCMat", "Custom")
        self.assertAlmostEqual(
            material.getPhysicalValue("Density").getValueAs("kg/m^3").Value, 7900.0
        )
        self.assertAlmostEqual(
            material.getPhysicalValue("YoungsModulus").getValueAs("MPa").Value, 210000.0
        )
        self.assertAlmostEqual(material.getPhysicalValue("PoissonRatio"), 0.3, places=6)
        self.assertAlmostEqual(
            material.getPhysicalValue("ShearModulus").getValueAs("MPa").Value, 81000.0
        )

    def testLegacyCardGeneralSection(self):
        """The [General] section of a legacy card fills the description and its models"""
        path = os.path.join(os.path.dirname(self.cardPath), "LegacyGeneral.FCMat")
        with open(path, "w", encoding="utf-8") as f:
            f.write(
                "; LegacyGeneral\n; Author\n\n[General]\nName = LegacyGeneral\n"
                "Description = A legacy card\nReferenceSource = A book\nFather = Metal\n"
                "KindOfMaterial = Solid\n\n[Mechanical]\nDensity = 7900 kg/m^3\n"
            )
        self.MaterialManager.refresh()
        material = self.MaterialManager.getMaterialByPath("LegacyGeneral.FCMat", "Custom")
        self.assertEqual(material.Description, "A legacy card")
        self.assertEqual(material.Reference, "A book")
        self.assertEqual(material.getPhysicalValue("Father"), "Metal")
        self.assertEqual(material.getPhysicalValue("KindOfMaterial"), "Solid")


@unittest.skipUnless("BUILD_PART" in FreeCAD.__cmake__, "requires the Part module")
class DefaultMaterialTestCases(unittest.TestCase):
    """
    Part features get the default material even when its card is not available
    """

    def setUp(self):
        self.MaterialManager = Materials.MaterialManager()
        self.param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material")
        self.defaultMaterial = self.param.GetString("DefaultMaterial", "")
        resources = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material/Resources")
        self.useBuiltInDir = resources.GetBool("UseBuiltInMaterials", True)
        self.doc = FreeCAD.newDocument()

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        if self.defaultMaterial:
            self.param.SetString("DefaultMaterial", self.defaultMaterial)
        else:
            self.param.RemString("DefaultMaterial")
        resources = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material/Resources")
        resources.SetBool("UseBuiltInMaterials", self.useBuiltInDir)
        self.MaterialManager.refresh()

    def testMissingPreferredDefaultMaterial(self):
        """A default material preference naming a missing card falls back to the built-in one"""
        self.param.SetString("DefaultMaterial", "5b0f8c7e-1d2a-4c3b-9e4f-6a7b8c9d0eee")
        box = self.doc.addObject("Part::Box", "Box")
        self.assertEqual(box.ShapeMaterial.UUID, UUIDDefaultMaterial)

    def testBuiltInMaterialsDisabled(self):
        """Without the built-in materials, Part features are still created"""
        resources = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material/Resources")
        resources.SetBool("UseBuiltInMaterials", False)
        self.MaterialManager.refresh()
        self.assertFalse(UUIDDefaultMaterial in self.MaterialManager.Materials)
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        self.assertEqual(box.ShapeMaterial.UUID, UUIDDefaultMaterial)
        self.assertEqual(box.ShapeMaterial.Name, "Default")

    def testDefaultShininessIsExact(self):
        """The shininess of the default appearance is not widened with float noise"""
        view = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/View")
        shininess = view.GetInt("DefaultShapeShininess", 90)
        view.SetInt("DefaultShapeShininess", 90)
        try:
            box = self.doc.addObject("Part::Box", "Box")
        finally:
            view.SetInt("DefaultShapeShininess", shininess)
        # 0.9f widened to double would be 0.8999999761581421
        self.assertEqual(box.ShapeMaterial.getAppearanceValue("Shininess"), 0.9)


@unittest.skipUnless("BUILD_PART" in FreeCAD.__cmake__, "requires the Part module")
class EmbeddedMaterialTestCases(unittest.TestCase):
    """
    A material that is not in a library is kept with the document
    """

    def setUp(self):
        self.MaterialManager = Materials.MaterialManager()
        self.uuids = Materials.UUIDs()
        self.tmpdir = tempfile.mkdtemp(prefix="fc_material_embedded_")
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self.documents = []

    def tearDown(self):
        for name in self.documents:
            if name in FreeCAD.listDocuments():
                FreeCAD.closeDocument(name)

    def saveAndReopen(self, doc):
        path = os.path.join(self.tmpdir, doc.Name + ".FCStd")
        doc.saveAs(path)
        FreeCAD.closeDocument(doc.Name)
        reopened = FreeCAD.openDocument(path)
        self.documents.append(reopened.Name)
        return reopened

    def newDocument(self):
        doc = FreeCAD.newDocument()
        self.documents.append(doc.Name)
        return doc

    def testScriptMaterialSurvivesSaveAndReopen(self):
        """A material built in a script comes back with its properties"""
        material = Materials.Material()
        material.Name = "Script steel"
        material.Description = 'A "custom" material'
        material.addPhysicalModel(self.uuids.LinearElastic)
        material.addAppearanceModel(self.uuids.BasicRendering)
        material.setPhysicalValue("Density", "7850 kg/m^3")
        material.setPhysicalValue("YoungsModulus", "210 GPa")
        material.setPhysicalValue("PoissonRatio", "0.3")
        material.setAppearanceValue("DiffuseColor", "(0.2, 0.4, 0.6, 1.0)")
        self.assertFalse(material.UUID in self.MaterialManager.Materials)

        doc = self.newDocument()
        box = doc.addObject("Part::Box", "Box")
        box.ShapeMaterial = material
        doc.recompute()

        doc = self.saveAndReopen(doc)
        restored = doc.getObject("Box").ShapeMaterial
        self.assertEqual(restored.UUID, material.UUID)
        self.assertEqual(restored.Name, "Script steel")
        self.assertEqual(restored.Description, 'A "custom" material')
        self.assertTrue(restored.hasPhysicalModel(self.uuids.LinearElastic))
        self.assertAlmostEqual(
            restored.getPhysicalValue("Density").getValueAs("kg/m^3").Value, 7850.0
        )
        self.assertAlmostEqual(
            restored.getPhysicalValue("YoungsModulus").getValueAs("GPa").Value, 210.0
        )
        self.assertAlmostEqual(restored.getPhysicalValue("PoissonRatio"), 0.3, places=6)
        self.assertEqual(restored.getAppearanceValue("DiffuseColor"), "(0.2, 0.4, 0.6, 1.0)")

    def testMaterialWithLineBreaksSurvivesSaveAndReopen(self):
        """A line such as "---" in a description does not lose the embedded material"""
        material = Materials.Material()
        material.Name = "Notes"
        material.Description = "Notes:\n---\nmore"
        material.addPhysicalModel(self.uuids.Density)
        material.setPhysicalValue("Density", "7850 kg/m^3")

        doc = self.newDocument()
        box = doc.addObject("Part::Box", "Box")
        box.ShapeMaterial = material
        doc.recompute()

        doc = self.saveAndReopen(doc)
        restored = doc.getObject("Box").ShapeMaterial
        self.assertEqual(restored.UUID, material.UUID)
        self.assertEqual(restored.Description, "Notes:\n---\nmore")
        self.assertAlmostEqual(
            restored.getPhysicalValue("Density").getValueAs("kg/m^3").Value, 7850.0
        )

    def testLibraryMaterialIsNotEmbedded(self):
        """A library material is still saved as its UUID only and comes from the library"""
        steel = self.MaterialManager.getMaterial(UUIDSteel)
        doc = self.newDocument()
        box = doc.addObject("Part::Box", "Box")
        box.ShapeMaterial = steel
        doc.recompute()

        doc = self.saveAndReopen(doc)
        restored = doc.getObject("Box").ShapeMaterial
        self.assertEqual(restored.UUID, UUIDSteel)
        self.assertEqual(restored.LibraryName, steel.LibraryName)

        with zipfile.ZipFile(doc.FileName) as archive:
            xml = archive.read("Document.xml").decode("utf-8")
        self.assertIn('<PropertyMaterial uuid="{}"/>'.format(UUIDSteel), xml)

    def testParentOfScriptMaterialSurvivesSaveAndReopen(self):
        """A material built in a script keeps its parent and all its values"""
        material = Materials.Material()
        material.Name = "Derived steel"
        material.Parent = UUIDSteel
        material.addPhysicalModel(self.uuids.Density)
        material.setPhysicalValue("Density", "7777 kg/m^3")

        doc = self.newDocument()
        box = doc.addObject("Part::Box", "Box")
        box.ShapeMaterial = material
        doc.recompute()

        doc = self.saveAndReopen(doc)
        restored = doc.getObject("Box").ShapeMaterial
        self.assertEqual(restored.UUID, material.UUID)
        self.assertEqual(restored.Parent, UUIDSteel)
        self.assertAlmostEqual(
            restored.getPhysicalValue("Density").getValueAs("kg/m^3").Value, 7777.0
        )


# A single number followed by its unit: "7900 kg/m^3", "0.000012 m/m/K", "3.43e-3 1/K".
# The quantity parser evaluates expressions, so "13.59-6 m^2/s" would load as 7.59 m^2/s.
NUMBER_WITH_UNIT = re.compile(
    r"\A[-+]?(\d+([.,]\d*)?|[.,]\d+)([eE][-+]?\d+)?(\s*[^-+*/^\d\s.,].*|\s+1/\S.*)?\Z"
)


class BuiltInLibraryTestCases(unittest.TestCase):
    """
    The cards of the built-in material library
    """

    def setUp(self):
        resources = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Material/Resources")
        if not resources.GetBool("UseBuiltInMaterials", True):
            self.skipTest("the built-in materials are disabled")
        self.directory = os.path.join(
            FreeCAD.getResourceDir(), "Mod", "Material", "Resources", "Materials"
        )
        if not os.path.isdir(self.directory):
            self.skipTest("the built-in materials are not installed")
        self.MaterialManager = Materials.MaterialManager()
        self.ModelManager = Materials.ModelManager()

    def cards(self):
        """The path and the contents of every card of the library"""
        for root, _, files in os.walk(self.directory):
            for name in sorted(files):
                if name.endswith(".FCMat"):
                    path = os.path.join(root, name)
                    with open(path, encoding="utf-8") as f:
                        yield os.path.relpath(path, self.directory), yaml.safe_load(f)

    def models(self, card):
        """The models of a card with their values"""
        for section in ("Models", "AppearanceModels"):
            for model in (card.get(section) or {}).values():
                yield model

    def testCardsLoad(self):
        """Every card is loaded, with its parent and models, and without unknown properties"""
        materials = self.MaterialManager.Materials
        models = self.ModelManager.Models
        for path, card in self.cards():
            with self.subTest(card=path):
                uuid = card["General"]["UUID"]
                self.assertIn(uuid, materials)
                for parent in (card.get("Inherits") or {}).values():
                    self.assertIn(parent["UUID"], materials)
                for model in self.models(card):
                    self.assertIn(model["UUID"], models)
                self.assertFalse(self.MaterialManager.getMaterial(uuid).hasLegacyProperties())

    def testValuesMatchTheirModel(self):
        """Every quantity is a number with a unit of the dimension its model declares"""
        parse = FreeCAD.Units.parseQuantity
        for path, card in self.cards():
            for model in self.models(card):
                properties = self.ModelManager.getModel(model["UUID"]).Properties
                for name, value in model.items():
                    if name == "UUID":
                        continue
                    with self.subTest(card=path, property=name, value=value):
                        self.assertIn(name, properties)
                        prop = properties[name]
                        if prop.Type == "Quantity":
                            self.assertRegex(str(value), NUMBER_WITH_UNIT)
                            self.assertEqual(parse(str(value)).Unit, parse("1 " + prop.Units).Unit)
                        elif prop.Type == "Float":
                            float(value)

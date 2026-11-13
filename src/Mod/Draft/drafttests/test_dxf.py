# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2013 Yorik van Havre <yorik@uncreated.net>              *
# *   Copyright (c) 2019 Eliud Cabrera Castillo <e.cabrera-castillo@tum.de> *
# *   Copyright (c) 2025 FreeCAD Project Association                        *
# *                                                                         *
# *   This file is part of the FreeCAD CAx development system.              *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful,            *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with FreeCAD; if not, write to the Free Software        *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

"""Unit tests for the Draft Workbench, DXF import and export tests."""

## @package test_dxf
# \ingroup drafttests
# \brief Unit tests for the Draft Workbench, DXF import and export tests.

## \addtogroup drafttests
# @{

import os
import tempfile

import FreeCAD as App
import Draft
from drafttests import auxiliary as aux
from drafttests import test_base
from draftutils.messages import _msg
import importDXF


class DraftDXF(test_base.DraftTestCaseDoc):
    """Test reading and writing of DXF files with Draft."""

    def test_read_dxf_Issue24314(self):
        """Verify that reading a DXF file does not leave pending Python error states"""

        file = "Mod/Draft/drafttests/Issue24314.dxf"
        in_file = os.path.join(App.getHomePath(), file)
        _msg("  file={}".format(in_file))
        _msg("  exists={}".format(os.path.exists(in_file)))

        hGrp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")

        # Set options, doing our best to restore them:
        wasShowDialog = hGrp.GetBool("dxfShowDialog", True)
        wasUseLegacyImporter = hGrp.GetBool("dxfUseLegacyImporter", False)
        wasUseLayers = hGrp.GetBool("dxfUseDraftVisGroups", True)
        wasImportMode = hGrp.GetInt("DxfImportMode", 2)
        wasCreateSketch = hGrp.GetBool("dxfCreateSketch", False)
        wasImportAnonymousBlocks = hGrp.GetBool("dxfstarblocks", False)

        doc = None
        try:
            # disable Preferences dialog in gui mode (avoids popup prompt to user)
            hGrp.SetBool("dxfShowDialog", False)
            # Use the new C++ importer -- that's where the bug was
            hGrp.SetBool("dxfUseLegacyImporter", False)
            # Preserve the DXF layers (makes the checking of document contents easier)
            hGrp.SetBool("dxfUseDraftVisGroups", True)
            # create simple part shapes (2 params)
            # This is required to display the bug because creation of Draft objects clears out the
            # pending exception this test is looking for, whereas creation of the simple shape object
            # actually throws on the pending exception so the entity is absent from the document.
            hGrp.SetInt("DxfImportMode", 2)
            hGrp.SetBool("dxfCreateSketch", False)
            hGrp.SetBool("dxfstarblocks", False)
            doc = importDXF.open(in_file)
            # This doc should have 3 objects: The Layers container, the DXF layer called 0, and one Line
            self.assertEqual(len(doc.Objects), 3)
        finally:
            hGrp.SetBool("dxfShowDialog", wasShowDialog)
            hGrp.SetBool("dxfUseLegacyImporter", wasUseLegacyImporter)
            hGrp.SetBool("dxfUseDraftVisGroups", wasUseLayers)
            hGrp.SetInt("DxfImportMode", wasImportMode)
            hGrp.SetBool("dxfCreateSketch", wasCreateSketch)
            hGrp.SetBool("dxfstarblocks", wasImportAnonymousBlocks)
            if doc:
                App.closeDocument(doc.Name)

    def test_read_dxf_recursive_blocks(self):
        """Blocks inserting themselves must not crash the C++ importer."""

        def block(name, inserted):
            return [
                "0", "BLOCK", "8", "0", "2", name, "70", "0",
                "10", "0", "20", "0", "30", "0", "3", name,
                "0", "LINE", "8", "0", "10", "0", "20", "0", "30", "0", "11", "10", "21", "0", "31", "0",
                "0", "INSERT", "8", "0", "2", inserted, "10", "20", "20", "0", "30", "0",
                "0", "ENDBLK", "8", "0",
            ]  # fmt: skip

        lines = ["0", "SECTION", "2", "BLOCKS"]
        lines += block("SELF", "SELF") + block("A", "B") + block("B", "A")
        lines += ["0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
        for name in ("SELF", "A"):
            lines += ["0", "INSERT", "8", "0", "2", name, "10", "0", "20", "0", "30", "0"]
        lines += ["0", "ENDSEC", "0", "EOF"]

        hGrp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
        wasShowDialog = hGrp.GetBool("dxfShowDialog", True)
        wasUseLegacyImporter = hGrp.GetBool("dxfUseLegacyImporter", False)
        wasImportMode = hGrp.GetInt("DxfImportMode", 2)
        with tempfile.TemporaryDirectory() as temp_dir:
            in_file = os.path.join(temp_dir, "recursive_blocks.dxf")
            with open(in_file, "w", encoding="utf-8") as dxf_file:
                dxf_file.write("\n".join(lines) + "\n")
            try:
                hGrp.SetBool("dxfShowDialog", False)
                hGrp.SetBool("dxfUseLegacyImporter", False)
                # 2: parametric blocks (Part::Compound + App::Link), 3: flattened blocks
                for mode in (2, 3):
                    with self.subTest(mode=mode):
                        hGrp.SetInt("DxfImportMode", mode)
                        doc = importDXF.open(in_file)
                        try:
                            self.assertTrue(doc.Objects)
                        finally:
                            App.closeDocument(doc.Name)
            finally:
                hGrp.SetBool("dxfShowDialog", wasShowDialog)
                hGrp.SetBool("dxfUseLegacyImporter", wasUseLegacyImporter)
                hGrp.SetInt("DxfImportMode", wasImportMode)

    def test_read_dxf_microinches(self):
        """$INSUNITS 8 (microinches) must scale by 25.4e-6 mm per unit."""

        class Header:
            data = [[9, "$INSUNITS"], [70, 8]]

        with self.subTest(importer="legacy"):
            self.assertAlmostEqual(importDXF.getScaleFromDXF(Header()), 25.4e-6, places=12)

        # C++ importer: a line of 1e6 microinches is 25.4 mm long
        lines = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "8", "0", "ENDSEC"]
        lines += ["0", "SECTION", "2", "ENTITIES"]
        lines += ["0", "LINE", "8", "0", "10", "0", "20", "0", "30", "0"]
        lines += ["11", "1000000", "21", "0", "31", "0"]
        lines += ["0", "ENDSEC", "0", "EOF"]

        hGrp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
        wasShowDialog = hGrp.GetBool("dxfShowDialog", True)
        wasUseLegacyImporter = hGrp.GetBool("dxfUseLegacyImporter", False)
        wasImportMode = hGrp.GetInt("DxfImportMode", 2)
        wasScaling = hGrp.GetFloat("dxfScaling", 1.0)
        with tempfile.TemporaryDirectory() as temp_dir:
            in_file = os.path.join(temp_dir, "microinches.dxf")
            with open(in_file, "w", encoding="utf-8") as dxf_file:
                dxf_file.write("\n".join(lines) + "\n")
            doc = None
            try:
                hGrp.SetBool("dxfShowDialog", False)
                hGrp.SetBool("dxfUseLegacyImporter", False)
                hGrp.SetInt("DxfImportMode", 2)
                hGrp.SetFloat("dxfScaling", 1.0)
                doc = importDXF.open(in_file)
                edges = [e for o in doc.Objects if hasattr(o, "Shape") for e in o.Shape.Edges]
                with self.subTest(importer="C++"):
                    self.assertEqual(len(edges), 1)
                    self.assertAlmostEqual(edges[0].Length, 25.4, places=6)
            finally:
                hGrp.SetBool("dxfShowDialog", wasShowDialog)
                hGrp.SetBool("dxfUseLegacyImporter", wasUseLegacyImporter)
                hGrp.SetInt("DxfImportMode", wasImportMode)
                hGrp.SetFloat("dxfScaling", wasScaling)
                if doc:
                    App.closeDocument(doc.Name)

    def test_read_dxf_point_as_draft(self):
        """A POINT imported as editable Draft objects becomes a Draft Point at its location."""

        lines = ["0", "SECTION", "2", "ENTITIES"]
        lines += ["0", "POINT", "8", "0", "10", "5", "20", "7", "30", "2"]
        lines += ["0", "LINE", "8", "0", "10", "0", "20", "0", "30", "0"]
        lines += ["11", "10", "21", "0", "31", "0"]
        lines += ["0", "ENDSEC", "0", "EOF"]

        hGrp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
        modes = (
            "dxfImportAsDraft",
            "dxfImportAsPrimitives",
            "dxfImportAsShapes",
            "dxfImportAsFused",
        )
        wasModes = [hGrp.GetBool(mode, False) for mode in modes]
        wasShowDialog = hGrp.GetBool("dxfShowDialog", True)
        wasUseLegacyImporter = hGrp.GetBool("dxfUseLegacyImporter", False)
        wasImportMode = hGrp.GetInt("DxfImportMode", 2)
        wasImportPoints = hGrp.GetBool("dxfImportPoints", True)
        with tempfile.TemporaryDirectory() as temp_dir:
            in_file = os.path.join(temp_dir, "point.dxf")
            with open(in_file, "w", encoding="utf-8") as dxf_file:
                dxf_file.write("\n".join(lines) + "\n")
            doc = None
            try:
                hGrp.SetBool("dxfShowDialog", False)
                hGrp.SetBool("dxfUseLegacyImporter", False)
                hGrp.SetBool("dxfImportPoints", True)
                for mode in modes:
                    hGrp.SetBool(mode, mode == "dxfImportAsDraft")
                doc = importDXF.open(in_file)
                points = [o for o in doc.Objects if Draft.get_type(o) == "Point"]
                self.assertEqual(len(points), 1)
                point = points[0]
                self.assertTrue(point.isDerivedFrom("Part::FeaturePython"))
                expected = App.Vector(5, 7, 2)
                self.assertTrue(App.Vector(point.X, point.Y, point.Z).isEqual(expected, 1e-9))
                self.assertTrue(point.Shape.Vertexes[0].Point.isEqual(expected, 1e-9))
                # the rest of the drawing is converted too
                wires = [o for o in doc.Objects if Draft.get_type(o) == "Wire"]
                self.assertEqual(len(wires), 1)
                self.assertFalse([o for o in doc.Objects if o.isDerivedFrom("Part::Vertex")])
                self.assertFalse([o for o in doc.Objects if o.isDerivedFrom("Part::Line")])
            finally:
                for mode, was in zip(modes, wasModes):
                    hGrp.SetBool(mode, was)
                hGrp.SetBool("dxfShowDialog", wasShowDialog)
                hGrp.SetBool("dxfUseLegacyImporter", wasUseLegacyImporter)
                hGrp.SetInt("DxfImportMode", wasImportMode)
                hGrp.SetBool("dxfImportPoints", wasImportPoints)
                if doc:
                    App.closeDocument(doc.Name)

    def test_read_dxf_legacy_without_libraries(self):
        """Without the DXF libraries the legacy importer imports nothing and creates no document."""
        from unittest import mock

        hGrp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
        wasUseLegacyImporter = hGrp.GetBool("dxfUseLegacyImporter", False)
        with tempfile.TemporaryDirectory() as temp_dir:
            in_file = os.path.join(temp_dir, "no_libraries.dxf")
            with open(in_file, "w", encoding="utf-8") as dxf_file:
                dxf_file.write("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n")
            docs_before = set(App.listDocuments())
            try:
                hGrp.SetBool("dxfUseLegacyImporter", True)
                with mock.patch.multiple(
                    importDXF,
                    getDXFlibs=mock.DEFAULT,
                    errorDXFLib=mock.DEFAULT,
                    dxfReader=None,
                ) as mocks:
                    self.assertIsNone(importDXF.open(in_file))
                    self.assertEqual(set(App.listDocuments()), docs_before)
                    importDXF.insert(in_file, self.doc.Name)
                    self.assertFalse(self.doc.Objects)
                    self.assertEqual(set(App.listDocuments()), docs_before)
                    self.assertTrue(mocks["errorDXFLib"].called)
            finally:
                hGrp.SetBool("dxfUseLegacyImporter", wasUseLegacyImporter)
                for name in set(App.listDocuments()) - docs_before:
                    App.closeDocument(name)

    def test_legacy_deformat_special_characters(self):
        """The legacy importer replaces \\U+XXXX and %% codes in texts by their characters."""
        cases = {
            "25\\U+00B0C": "25°C",
            "\\U+2205 10 caf\\U+00e9": "∅ 10 café",
            "%%c10 %%d %%C %%D": "Ø10 ° Ø °",
            "{Plain text}": "Plain text",
            "a\\U+ZZZZb": "a\\U+ZZZZb",
            "A\\U+D83D\\U+DE00B": "A\U0001F600B",
            "A\\U+D800B\\U+DC00": "A\\U+D800B\\U+DC00",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(importDXF.deformat(text), expected)

    def test_legacy_draw_invalid_ellipse(self):
        """The legacy importer reports an invalid ellipse instead of raising."""
        from unittest import mock

        class Ellipse:
            loc = (0, 0, 0)
            start_angle = 0.0
            end_angle = 1.0
            major = (1, 0, 0)
            ratio = 2.0  # minor radius larger than major radius: invalid
            extrusion = (0, 0, 1)

        bad = []
        with mock.patch.multiple(
            importDXF,
            create=True,
            resolvedScale=1,
            dxfCreateDraft=False,
            dxfCreateSketch=False,
            badobjects=bad,
        ):
            ellipse = Ellipse()
            self.assertIsNone(importDXF.drawEllipse(ellipse))
        self.assertEqual(bad, [ellipse])

    def test_export_dxf(self):
        """Create some figures and export them to a DXF file."""
        operation = "importDXF.export"
        _msg("  Test '{}'".format(operation))

        file = "Mod/Draft/drafttest/out_test.dxf"
        out_file = os.path.join(App.getResourceDir(), file)
        _msg("  file={}".format(out_file))
        _msg("  exists={}".format(os.path.exists(out_file)))

        obj = aux.fake_function(out_file)
        self.assertTrue(obj, "'{}' failed".format(operation))


## @}

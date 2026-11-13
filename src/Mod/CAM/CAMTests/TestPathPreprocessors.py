# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Library General Public License for more details.               #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

"""Tests for the gcode import preprocessors (Path/Post/scripts/*_pre.py)."""

import os
import shutil
import tempfile
import unittest

import FreeCAD
from Path.Post.scripts import gcode_pre
from Path.Post.scripts import opensbp_pre
from Path.Post.scripts import slic3r_pre

# UTF-8 "Á" (C3 81: 0x81 is not cp1252) and a lone cp1252 "é" (E9: not UTF-8),
# so that a file read in the locale encoding fails on any usual locale. Both
# preprocessors drop the text line, so the result does not depend on how the
# replaced bytes are parsed.
NOT_ASCII_GCODE = b"\xc3\x81vila \xe9\nG1 X1 Y1\n"


class TestPathPreprocessors(unittest.TestCase):
    def _write_file(self, content):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        filename = os.path.join(tmpdir, "import.nc")
        with open(filename, "wb") as f:
            f.write(content)
        return filename

    def test_gcode_pre_reads_utf8(self):
        """gcode_pre reads a UTF-8 file with non-ASCII text, invalid bytes are replaced"""
        filename = self._write_file(NOT_ASCII_GCODE)
        self.assertEqual(
            gcode_pre._identifygcodeByToolNumberList(filename),
            [(["G1 X1 Y1"], 0)],
        )

    def test_slic3r_pre_reads_utf8(self):
        """slic3r_pre reads a UTF-8 file with non-ASCII text, invalid bytes are replaced"""
        filename = self._write_file(NOT_ASCII_GCODE)
        doc = FreeCAD.newDocument("TestPathPreprocessors")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        slic3r_pre.insert(filename, doc.Name)
        moves = [c for c in doc.Objects[0].Path.Commands if c.Name == "G1"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].Parameters, {"X": 1.0, "Y": 1.0})

    def test_opensbp_pre_reads_utf8(self):
        """opensbp_pre reads a UTF-8 file with non-ASCII text, invalid bytes are replaced"""
        # The same bytes in an OpenSBP comment line, which opensbp_pre drops.
        filename = self._write_file(b"'\xc3\x81vila \xe9\nM2,1,1\n")
        doc = FreeCAD.newDocument("TestPathPreprocessors")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        opensbp_pre.insert(filename, doc.Name)
        moves = [c for c in doc.Objects[0].Path.Commands if c.Name == "G1"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].Parameters["X"], 1.0)
        self.assertEqual(moves[0].Parameters["Y"], 1.0)

    def test_gcode_pre_line_numbers(self):
        """gcode_pre strips line numbers, with or without a space after them."""
        gcode = "\n".join(
            [
                "N10 G0 X0 Y0",
                "N20",
                "N30G1 X3 F100",
                "N40 Y4",
                "n50 G1 Z-1",
                "G1 X6",
            ]
        )
        self.assertEqual(
            gcode_pre.parse(gcode),
            ["G0 X0 Y0", "G1 X3 F100", "G1 Y4", "G1 Z-1", "G1 X6"],
        )

    def test_slic3r_pre_line_numbers(self):
        """slic3r_pre strips line numbers, with or without a space after them."""
        gcode = "\n".join(["N10 G1 X1 Y1", "N20", "N30G1 X2", "N40 Y3"])
        self.assertEqual(slic3r_pre.parse(gcode), "G1 X1 Y1\nG1 X2\nG1 Y3\n")

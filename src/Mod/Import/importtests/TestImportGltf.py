# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 FreeCAD Project Association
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
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

"""glTF import tests: node transformations that go beyond TestGltfUniformScale."""

import math
import struct
from pathlib import Path

import FreeCAD
import Import
import Part
from importtests.TestImportBase import TestImportBase
from TestGltfUniformScale import _VERTICES, _write_gltf


class TestImportGltf(TestImportBase):
    """Tests for the scale of glTF nodes."""

    def import_nodes(self, nodes, roots):
        """Import nodes that use one tetrahedron as mesh 0, and return the resulting shape."""
        path = Path(self.temp_dir) / "nodes.gltf"
        _write_gltf(path, [_VERTICES], nodes, roots)
        Import.insert(
            name=str(path), docName=self.document.Name, merge=False, useLinkGroup=True, mode=0
        )
        self.document.recompute()
        shapes = [Part.getShape(obj, transform=True) for obj in self.document.RootObjects]
        return Part.makeCompound([shape for shape in shapes if not shape.isNull()])

    def check_tetrahedron(self, shape, transform):
        """Compare with the mesh transformed point by point; transform works in glTF coordinates."""
        # The importer turns the Y axis up into the Z axis up, and meters into millimeters.
        expected = [FreeCAD.Vector(x, -z, y) * 1000 for x, y, z in map(transform, _VERTICES)]
        self.assertEqual(len(shape.Faces), 4)
        self.assertEqual(len(shape.Vertexes), 4)
        for point in expected:
            distance = min(point.distanceToPoint(vertex.Point) for vertex in shape.Vertexes)
            self.assertLess(distance, 1e-3, f"No vertex at {point}")
        centre = sum(expected, FreeCAD.Vector()) / 4
        for face in shape.Faces:
            outwards = face.CenterOfMass - centre
            self.assertGreater(face.normalAt(0, 0).dot(outwards), 0, "Face turned inside out")

    def test_no_scale(self):
        """The reference: a mesh without any transformation."""
        self.check_tetrahedron(self.import_nodes([{"mesh": 0}], [0]), lambda p: p)

    def test_negative_scale(self):
        """A negative scale mirrors the mesh, its faces still point outwards."""
        node = {"mesh": 0, "scale": (-2.0, -2.0, -2.0), "translation": (0.1, 0.0, 0.0)}
        self.check_tetrahedron(
            self.import_nodes([node], [0]), lambda p: (0.1 - 2 * p[0], -2 * p[1], -2 * p[2])
        )

    def test_scale_in_matrix(self):
        """A matrix (column by column) with a rotation around X and a scale of 3."""
        matrix = (3, 0, 0, 0, 0, 0, 3, 0, 0, -3, 0, 0, 0.1, 0.2, 0.3, 1)
        self.check_tetrahedron(
            self.import_nodes([{"mesh": 0, "matrix": matrix}], [0]),
            lambda p: (3 * p[0] + 0.1, -3 * p[2] + 0.2, 3 * p[1] + 0.3),
        )

    def test_scale_of_parent_moves_rotated_child(self):
        """The scales of parent and child cancel out, the child's position is still scaled."""
        half = math.sqrt(0.5)
        nodes = [
            {"scale": (4.0, 4.0, 4.0), "rotation": (half, 0.0, 0.0, half), "children": [1]},
            {"mesh": 0, "scale": (0.25, 0.25, 0.25), "translation": (0.01, 0.02, 0.03)},
        ]
        self.check_tetrahedron(
            self.import_nodes(nodes, [0]),
            lambda p: (p[0] + 0.04, -p[2] - 0.12, p[1] + 0.08),
        )

    def test_same_scale_shares_the_mesh(self):
        """Nodes with the same scale are links to one part, another scale makes another part."""
        shape = self.import_nodes(
            [
                {"mesh": 0, "scale": (2.0, 2.0, 2.0)},
                {"mesh": 0, "scale": (2.0, 2.0, 2.0), "translation": (0.1, 0.0, 0.0)},
                {"mesh": 0, "scale": (0.5, 0.5, 0.5), "translation": (0.2, 0.0, 0.0)},
            ],
            [0, 1, 2],
        )
        self.assertAlmostEqual(shape.Area, 2500 * (4 + 4 + 0.25), delta=1e-2)
        self.assertEqual(len(self.document.findObjects("Part::Feature")), 2)

    def test_rounded_rotation_shares_the_mesh(self):
        """A rotation in single precision is no scale: the mesh stays shared."""

        def turned(angle):
            cos, sin = struct.unpack("<2f", struct.pack("<2f", math.cos(angle), math.sin(angle)))
            return (cos, sin, 0, 0, -sin, cos, 0, 0, 0, 0, 1, 0, angle, 0, 0, 1)

        nodes = [{"mesh": 0, "matrix": turned(0.1 * i)} for i in range(1, 9)]
        # One real scale, so that the transformations are looked at
        nodes.append({"mesh": 0, "scale": (2.0, 2.0, 2.0)})
        self.import_nodes(nodes, list(range(9)))
        self.assertEqual(len(self.document.findObjects("Part::Feature")), 2)

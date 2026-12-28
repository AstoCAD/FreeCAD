# SPDX-License-Identifier: LGPL-2.1-or-later
"""Regression tests for glTF node and instance uniform scale, issue #24930.

Each tiny valid glTF is compared with an independently baked-coordinate file.
The glTF 2.0 specification defines meter units, T*R*S order, and parent*child
composition: https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#transformations
No graphical application or preference changes are required.
"""

import base64
import json
from pathlib import Path
import struct
import tempfile
import unittest

import FreeCAD as App
import Import
import Part


_VERTICES = ((0.0, 0.0, 0.0), (0.02, 0.0, 0.0),
             (0.0, 0.03, 0.0), (0.0, 0.0, 0.05))
_TRIANGLES = (0, 2, 1, 0, 1, 3, 0, 3, 2, 1, 2, 3)


def _transformed_vertices(scale, translation):
    return tuple(tuple(scale * point[axis] + translation[axis]
                       for axis in range(3)) for point in _VERTICES)


def _write_gltf(path, meshes, nodes, roots):
    data = bytearray()
    views = []
    accessors = []
    gltf_meshes = []
    for index, vertices in enumerate(meshes):
        positions = struct.pack("<12f", *(value for point in vertices for value in point))
        stored = struct.unpack("<12f", positions)
        stored_vertices = [stored[offset:offset + 3] for offset in range(0, 12, 3)]
        triangles = struct.pack("<12H", *_TRIANGLES)
        position_view = len(views)
        views.append({"buffer": 0, "byteOffset": len(data),
                      "byteLength": len(positions), "target": 34962})
        data.extend(positions)
        index_view = len(views)
        views.append({"buffer": 0, "byteOffset": len(data),
                      "byteLength": len(triangles), "target": 34963})
        data.extend(triangles)
        position_accessor = len(accessors)
        accessors.append({"bufferView": position_view, "componentType": 5126,
                          "count": 4, "type": "VEC3",
                          "min": [min(point[axis] for point in stored_vertices) for axis in range(3)],
                          "max": [max(point[axis] for point in stored_vertices) for axis in range(3)]})
        index_accessor = len(accessors)
        accessors.append({"bufferView": index_view, "componentType": 5123,
                          "count": 12, "type": "SCALAR"})
        gltf_meshes.append({"name": "Tetrahedron{}".format(index),
                            "primitives": [{"attributes": {"POSITION": position_accessor},
                                            "indices": index_accessor, "mode": 4}]})
    payload = {"asset": {"version": "2.0", "generator": "FreeCAD issue24930 diagnostic"},
               "scene": 0, "scenes": [{"nodes": roots}], "nodes": nodes,
               "meshes": gltf_meshes, "accessors": accessors, "bufferViews": views,
               "buffers": [{"byteLength": len(data),
                            "uri": "data:application/octet-stream;base64,"
                                   + base64.b64encode(data).decode("ascii")}]}
    path.write_text(json.dumps(payload), encoding="utf-8")


class TestGltfUniformScale(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="freecad-24930-")
        self.directory = Path(self.temporary.name)
        self.documents = []

    def tearDown(self):
        for name in reversed(self.documents):
            if name in App.listDocuments():
                App.closeDocument(name)
        self.temporary.cleanup()

    def import_shape(self, path):
        doc = App.newDocument("GltfUniformScale24930")
        self.documents.append(doc.Name)
        # Existing public importer options make this independent of preferences.
        Import.insert(name=str(path), docName=doc.Name,
                      merge=False, useLinkGroup=True, mode=0)
        doc.recompute()
        for obj in doc.Objects:
            self.assertTrue(obj.isValid(),
                            "Invalid imported object {}: {}".format(obj.Name, obj.State))
        shapes = []
        for root in doc.RootObjects:
            shape = Part.getShape(root, transform=True)
            if not shape.isNull():
                shapes.append(shape)
        self.assertTrue(shapes, "The genuine importer must create geometry")
        shape = Part.makeCompound(shapes)
        self.assertFalse(shape.isNull())
        self.assertTrue(shape.isValid())
        return shape

    @staticmethod
    def distinct_points(shape):
        result = []
        for vertex in shape.Vertexes:
            point = vertex.Point
            if all(point.distanceToPoint(existing) > 1e-4 for existing in result):
                result.append(point)
        return result

    def assert_expected_points(self, shape, vertices):
        # ReaderGltf explicitly requests mm and right-handed Z-up coordinates.
        expected = [App.Vector(1000 * x, -1000 * z, 1000 * y)
                    for x, y, z in vertices]
        actual = self.distinct_points(shape)
        self.assertEqual(len(actual), len(expected),
                         "Unexpected native vertices: " + repr(actual))
        for point in expected:
            self.assertTrue(any(point.distanceToPoint(observed) < 1e-3
                                for observed in actual),
                            "Missing transformed vertex {} in {}".format(point, actual))

    def check_case(self, nodes, roots, expected_instances):
        transformed_path = self.directory / "transformed.gltf"
        _write_gltf(transformed_path, [_VERTICES], nodes, roots)
        baked_meshes = [_transformed_vertices(scale, translation)
                        for scale, translation in expected_instances]
        baked_path = self.directory / "baked.gltf"
        _write_gltf(baked_path, baked_meshes,
                    [{"mesh": index} for index in range(len(baked_meshes))],
                    list(range(len(baked_meshes))))
        baked = self.import_shape(baked_path)
        expected_vertices = [point for mesh in baked_meshes for point in mesh]
        expected_area = 2500.0 * sum(scale * scale for scale, _ in expected_instances)
        # Validate the reference import before using it as a comparison oracle.
        self.assert_expected_points(baked, expected_vertices)
        self.assertEqual(len(baked.Faces), 4 * len(baked_meshes))
        self.assertAlmostEqual(baked.Area, expected_area, delta=1e-2)
        transformed = self.import_shape(transformed_path)
        self.assert_expected_points(transformed, expected_vertices)
        self.assertEqual(len(transformed.Faces), len(baked.Faces))
        self.assertAlmostEqual(transformed.Area, expected_area, delta=1e-2)
        first = transformed.BoundBox
        second = baked.BoundBox
        for field in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
            self.assertAlmostEqual(getattr(first, field), getattr(second, field), delta=1e-3)

    def test_unscaled_tetrahedron_control(self):
        self.check_case([{"mesh": 0}], [0], [(1.0, (0.0, 0.0, 0.0))])

    def test_translation_control(self):
        translation = (0.07, 0.011, 0.013)
        self.check_case([{"mesh": 0, "translation": translation}], [0],
                        [(1.0, translation)])

    def test_uniform_scale_greater_than_one(self):
        self.check_case([{"mesh": 0, "scale": (2.0, 2.0, 2.0)}], [0],
                        [(2.0, (0.0, 0.0, 0.0))])

    def test_uniform_scale_less_than_one(self):
        self.check_case([{"mesh": 0, "scale": (0.25, 0.25, 0.25)}], [0],
                        [(0.25, (0.0, 0.0, 0.0))])

    def test_parent_and_child_uniform_scales(self):
        # Parent*child gives scale .75 and translation(.121,.233,.339)m.
        nodes = [{"scale": (3.0, 3.0, 3.0), "translation": (0.1, 0.2, 0.3),
                  "children": [1]},
                 {"mesh": 0, "scale": (0.25, 0.25, 0.25),
                  "translation": (0.007, 0.011, 0.013)}]
        self.check_case(nodes, [0], [(0.75, (0.121, 0.233, 0.339))])

    def test_shared_mesh_instances_keep_independent_scales(self):
        nodes = [{"mesh": 0, "scale": (2.0, 2.0, 2.0)},
                 {"mesh": 0, "scale": (0.25, 0.25, 0.25),
                  "translation": (0.1, 0.1, 0.1)}]
        self.check_case(nodes, [0, 1],
                        [(2.0, (0.0, 0.0, 0.0)), (0.25, (0.1, 0.1, 0.1))])

# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

"""Node values shown on a mesh, see ViewProviderFemMesh"""

import unittest

import FreeCAD
import Fem


@unittest.skipUnless(FreeCAD.GuiUp, "Requires the view provider of the mesh")
class TestMeshNodeValues(unittest.TestCase):
    # https://github.com/FreeCAD/FreeCAD/issues/26301

    def setUp(self):
        self.document = FreeCAD.newDocument(self.__class__.__name__)
        mesh = Fem.FemMesh()
        mesh.addNode(0, 0, 0, 2)
        mesh.addNode(10, 0, 0, 3)
        mesh.addNode(0, 10, 0, 4)
        mesh.addNode(0, 0, 10, 5000)
        mesh.addVolume([2, 3, 4, 5000], 1)
        self.mesh_obj = self.document.addObject("Fem::FemMeshObject", "Mesh")
        self.mesh_obj.FemMesh = mesh
        self.document.recompute()

    def tearDown(self):
        FreeCAD.closeDocument(self.document.Name)

    def find_values(self, node_type, field_name):
        # the only field of this type with a value for each of the four nodes
        from pivy import coin

        search = coin.SoSearchAction()
        search.setType(node_type)
        search.setInterest(coin.SoSearchAction.ALL)
        search.setSearchingAll(True)
        search.apply(self.mesh_obj.ViewObject.RootNode)
        paths = search.getPaths()
        for index in range(paths.getLength()):
            field = getattr(paths[index].getTail(), field_name)
            if field.getNum() == 4:
                return sorted(
                    tuple(round(x, 3) for x in value.getValue()) for value in field.getValues()
                )
        return None

    def test_colors_of_a_part_of_the_nodes(self):
        from pivy import coin

        self.mesh_obj.ViewObject.setNodeColorByScalars([2, 3, 4], [1.0, 1.0, 1.0])
        # a node without a value has the color of the value 0
        self.assertEqual(
            self.find_values(coin.SoMaterial.getClassTypeId(), "diffuseColor"),
            [(0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 0.0, 0.0)],
        )

    def test_displacements_of_a_part_of_the_nodes(self):
        from pivy import coin

        # the node 2 is before and the node 5000 after the nodes with a value
        self.mesh_obj.ViewObject.setNodeDisplacementByVectors(
            [3, 4], [FreeCAD.Vector(0, 0, 5), FreeCAD.Vector(0, 0, 5)]
        )
        self.assertEqual(
            self.find_values(coin.SoCoordinate3.getClassTypeId(), "point"),
            [(0.0, 0.0, 0.0), (0.0, 0.0, 10.0), (0.0, 10.0, 5.0), (10.0, 0.0, 5.0)],
        )

    def test_no_values(self):
        self.mesh_obj.ViewObject.setNodeColorByScalars([], [])
        self.mesh_obj.ViewObject.setNodeDisplacementByVectors([], [])

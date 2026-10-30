# SPDX-License-Identifier: LGPL-2.1-or-later

import unittest

import FreeCAD


class PartGuiViewProviderTestCases(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartGuiTest")

    def testCanDropObject(self):
        # https://github.com/FreeCAD/FreeCAD/pull/6850
        box = self.Doc.addObject("Part::Box", "Box")
        with self.assertRaises(TypeError):
            box.ViewObject.canDragObject(0)
        with self.assertRaises(TypeError):
            box.ViewObject.canDropObject(0)
        box.ViewObject.canDropObject()
        with self.assertRaises(TypeError):
            box.ViewObject.dropObject(box, 0)

    def testLineColorArrayShorterThanEdges(self):
        # https://github.com/FreeCAD/FreeCAD/issues/23346
        from pivy import coin

        box = self.Doc.addObject("Part::Box", "Box")
        self.Doc.recompute()
        vo = box.ViewObject
        vo.LineColor = (0.0, 0.0, 1.0)
        vo.LineColorArray = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]

        sa = coin.SoSearchAction()
        sa.setName(coin.SbName("LineMaterial"))
        sa.apply(vo.RootNode)
        material = sa.getPath().getTail()

        # Coin needs one color per line: the 12 edges must not read past the colors.
        self.assertEqual(material.diffuseColor.getNum(), len(box.Shape.Edges))
        expected = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0)] + [(0.0, 0.0, 1.0)] * 10
        for i, color in enumerate(expected):
            for actual, wanted in zip(material.diffuseColor[i].getValue(), color):
                self.assertAlmostEqual(actual, wanted, places=5)

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument("PartGuiTest")

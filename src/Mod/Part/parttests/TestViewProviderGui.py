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

    def testCompoundTakesLinksToShapes(self):
        # https://github.com/FreeCAD/FreeCAD/issues/35337
        box = self.Doc.addObject("Part::Box", "Box")
        link = self.Doc.addObject("App::Link", "Link")
        link.LinkedObject = box
        array = self.Doc.addObject("App::Link", "Array")
        array.LinkedObject = box
        array.ElementCount = 3
        nested = self.Doc.addObject("App::Link", "Nested")
        nested.LinkedObject = link
        part = self.Doc.addObject("App::Part", "Part")
        partLink = self.Doc.addObject("App::Link", "PartLink")
        partLink.LinkedObject = part
        unset = self.Doc.addObject("App::Link", "Unset")
        compound = self.Doc.addObject("Part::Compound", "Compound")
        self.Doc.recompute()

        vo = compound.ViewObject
        for obj in (box, link, array, nested):
            self.assertTrue(vo.canDropObject(obj), obj.Name)
            self.assertTrue(vo.canDragObject(obj), obj.Name)
        # Containers have no shape of their own
        for obj in (part, partLink, unset):
            self.assertFalse(vo.canDropObject(obj), obj.Name)

        vo.dropObject(link)
        vo.dropObject(array)
        self.Doc.recompute()
        self.assertEqual(compound.Links, [link, array])
        self.assertEqual(len(compound.Shape.Solids), 4)
        vo.dragObject(array)
        self.Doc.recompute()
        self.assertEqual(compound.Links, [link])
        self.assertEqual(len(compound.Shape.Solids), 1)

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

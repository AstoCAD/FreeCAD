# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI regression test for restoring camera settings with deeply nested nodes."""

import importlib
import math
import unittest

import FreeCAD as App

if App.GuiUp:
    import FreeCADGui as Gui


@unittest.skipIf(not App.GuiUp, "GUI tests require FreeCAD GUI mode")
class TestCameraSettingsNestingGui(unittest.TestCase):
    """Issue #34079: camera settings are parsed by Coin, which recurses for
    every nested node. A project file with deeply nested camera settings
    crashed FreeCAD instead of reporting invalid settings."""

    def setUp(self):
        self.doc = App.newDocument("CameraSettingsNesting")
        self.view = Gui.getDocument(self.doc.Name).activeView()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def testDeeplyNestedSettingsAreRejected(self):
        depth = 200000
        settings = "#Inventor V2.1 ascii\n" + "Separator {\n" * depth + "}\n" * depth
        with self.assertRaises(RuntimeError):
            self.view.setCamera(settings)

    def testCameraSettingsStillApply(self):
        settings = self.view.getCamera()
        orientation = self.view.getCameraOrientation()
        self.assertIn("{", settings)
        self.view.setCamera(settings)
        self.assertTrue(self.view.getCameraOrientation().isSame(orientation, 1e-7))

    def testZoomOutKeepsTheHeightFinite(self):
        # https://github.com/FreeCAD/FreeCAD/issues/29619
        # Returning the camera node needs the loaded module
        importlib.import_module("pivy.coin")
        self.view.setCameraType("Orthographic")
        camera = self.view.getCameraNode()

        camera.height = 100.0
        self.view.zoomOut()
        self.assertGreater(camera.height.getValue(), 100.0)

        camera.height = 1e18
        for _ in range(1000):
            self.view.zoomOut()
        height = camera.height.getValue()
        self.assertTrue(math.isfinite(height))
        self.assertGreater(height, 1e18)
        self.assertLess(height, 1e20)

        # it is still possible to go back
        self.view.zoomIn()
        self.assertLess(camera.height.getValue(), height)

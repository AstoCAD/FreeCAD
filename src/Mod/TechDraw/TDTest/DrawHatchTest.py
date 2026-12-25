# SPDX-License-Identifier: LGPL-2.1-or-later

import FreeCAD
import os
import unittest


class DrawHatchTest(unittest.TestCase):
    def setUp(self):
        """Creates a page and view"""
        self.path = os.path.dirname(os.path.abspath(__file__))
        print("TDHatch path: " + self.path)
        templateFileSpec = self.path + "/TestTemplate.svg"

        FreeCAD.newDocument("TDHatch")
        FreeCAD.setActiveDocument("TDHatch")
        FreeCAD.ActiveDocument = FreeCAD.getDocument("TDHatch")

        # make source feature
        box = FreeCAD.ActiveDocument.addObject("Part::Box", "Box")

        # make a page
        self.page = FreeCAD.ActiveDocument.addObject("TechDraw::DrawPage", "Page")
        FreeCAD.ActiveDocument.addObject("TechDraw::DrawSVGTemplate", "Template")
        FreeCAD.ActiveDocument.Template.Template = templateFileSpec
        FreeCAD.ActiveDocument.Page.Template = FreeCAD.ActiveDocument.Template
        self.page.Scale = 5.0
        # page.ViewObject.show()  #unit tests run in console mode

        # make Views
        self.view = FreeCAD.ActiveDocument.addObject("TechDraw::DrawViewPart", "View")
        FreeCAD.ActiveDocument.View.Source = [box]
        self.page.addView(self.view)
        FreeCAD.ActiveDocument.recompute()

    def tearDown(self):
        FreeCAD.closeDocument("TDHatch")

    def testRemoveViewWithHatchesLinkingTwice(self):
        """Removing a view removes each of its hatches once, even when a hatch links to it twice."""
        doc = FreeCAD.ActiveDocument
        names = []
        for kind in ("TechDraw::DrawHatch", "TechDraw::DrawGeomHatch"):
            hatch = doc.addObject(kind, "Hatch")
            hatch.Source = (self.view, ["Face0"])
            # a second link to the view: the view's InList holds the hatch twice
            hatch.addProperty("App::PropertyLink", "SecondLink")
            hatch.SecondLink = self.view
            names.append(hatch.Name)
        doc.recompute()
        for name in names:
            self.assertEqual([obj.Name for obj in self.view.InList].count(name), 2)

        doc.removeObject(self.view.Name)
        self.assertIsNone(doc.getObject("View"))
        for name in names:
            self.assertIsNone(doc.getObject(name), name)

    def testMakeHatchCase(self):
        """Tests if hatch area can be added to view"""
        # make hatch
        print("making hatch")
        hatch = FreeCAD.ActiveDocument.addObject("TechDraw::DrawHatch", "Hatch")
        hatch.Source = (self.view, ["Face0"])
        hatchFileSpec = self.path + "/TestHatch.svg"
        # comment out to use default from preferences
        hatch.HatchPattern = (
            hatchFileSpec
        )
        print("finished hatch")
        FreeCAD.ActiveDocument.recompute()

        self.assertTrue("Up-to-date" in hatch.State)

    def testLineEndingInsideFace(self):
        """A cosmetic line ending inside a face is not a boundary of it."""

        def wait():
            if FreeCAD.GuiUp:
                import time
                from PySide import QtCore

                deadline = time.monotonic() + 10
                while not view.isProjectionReady() and time.monotonic() < deadline:
                    QtCore.QCoreApplication.processEvents()
                self.assertTrue(view.isProjectionReady())

        view = FreeCAD.ActiveDocument.addObject("TechDraw::DrawViewPart", "Lined")
        view.Source = [FreeCAD.ActiveDocument.Box]
        view.Direction = FreeCAD.Vector(0, 0, 1)
        view.CoarseView = False
        self.page.addView(view)
        FreeCAD.ActiveDocument.recompute()
        wait()
        self.assertTrue(
            view.makeCosmeticLine(FreeCAD.Vector(-2, 0, 0), FreeCAD.Vector(2, 0, 0))
        )
        view.touch()
        FreeCAD.ActiveDocument.recompute()
        wait()

        faces = view.getFaces()
        self.assertEqual(len(faces), 1)
        self.assertEqual(len(faces[0].Wires), 1)
        self.assertAlmostEqual(faces[0].Area, 100 * view.getScale() ** 2, places=3)

    def testGeomHatchOptionalPatternArguments(self):
        """Omitted pattern arguments use the same geometry as explicit preferences."""
        import Part
        import TechDraw

        pattern_file = os.path.join(FreeCAD.getResourceDir(), "Mod", "TechDraw", "PAT", "FCPAT.pat")
        self.assertTrue(os.path.isfile(pattern_file), "Packaged hatch pattern file is missing")
        prefs = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/PAT")
        missing = "__missing_before_optional_hatch_test__"
        saved = {key: prefs.GetString(key, missing) for key in ("NamePattern", "FilePattern")}
        try:
            prefs.SetString("NamePattern", "Diamond")
            prefs.SetString("FilePattern", pattern_file)
            face = Part.makePlane(10, 10)

            def signature(shape):
                self.assertIsNotNone(shape)
                self.assertFalse(shape.isNull())
                self.assertEqual(shape.ShapeType, "Compound")
                self.assertTrue(shape.Edges)
                bounds = shape.BoundBox
                return (len(shape.Edges), sum(edge.Length for edge in shape.Edges),
                        bounds.XMin, bounds.YMin, bounds.XMax, bounds.YMax)

            controls = {scale: signature(TechDraw.makeGeomHatch(face, scale, "Diamond", pattern_file))
                        for scale in (1.0, 1.5)}
            for args, scale in (
                ((face,), 1.0),
                ((face, 1.5), 1.5),
                ((face, 1.5, "Diamond"), 1.5),
                ((face, 1.0, "", ""), 1.0),
            ):
                with self.subTest(arguments=args[1:]):
                    actual = signature(TechDraw.makeGeomHatch(*args))
                    self.assertEqual(actual[0], controls[scale][0])
                    for value, expected in zip(actual[1:], controls[scale][1:]):
                        self.assertAlmostEqual(value, expected, places=7)
        finally:
            for key, value in saved.items():
                if value == missing:
                    prefs.RemString(key)
                else:
                    prefs.SetString(key, value)

    def testBitmapHatchWithoutTextureWarnings(self):
        """A bitmap hatch exports its texture without invalid brush warnings."""
        if not FreeCAD.GuiUp:
            self.skipTest("Bitmap rendering requires the GUI")
        import base64
        import tempfile
        import time
        import xml.etree.ElementTree as ET
        from pathlib import Path
        import FreeCADGui
        import TechDrawGui
        from PySide import QtCore, QtGui

        def process_events(milliseconds=100):
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(milliseconds, loop.quit)
            loop.exec_()

        self.view.Direction = FreeCAD.Vector(0, 0, 1)
        self.view.ScaleType = "Custom"
        self.view.Scale = 2
        self.view.X = 50
        self.view.Y = 50
        FreeCAD.ActiveDocument.recompute()
        deadline = time.monotonic() + 10
        while not self.view.getVisibleEdges() and time.monotonic() < deadline:
            process_events()
        self.assertTrue(self.view.getVisibleEdges())
        FreeCADGui.activeDocument().getObject(self.page.Name).show()
        process_events()

        messages = []

        def handler(message_type, context, message):
            messages.append(str(message))

        with tempfile.TemporaryDirectory() as directory:
            tile_path = Path(directory) / "red_tile.png"
            tile = QtGui.QImage(16, 16, QtGui.QImage.Format_RGB32)
            tile.fill(QtGui.QColor("red"))
            self.assertTrue(tile.save(str(tile_path)))
            old_handler = QtCore.qInstallMessageHandler(handler)
            try:
                hatch = FreeCAD.ActiveDocument.addObject("TechDraw::DrawHatch", "BitmapHatch")
                hatch.Source = (self.view, ["Face0"])
                hatch.HatchPattern = str(tile_path)
                FreeCAD.ActiveDocument.recompute()
                self.view.requestPaint()
                process_events(300)
                svg_path = Path(directory) / "bitmap_hatch.svg"
                TechDrawGui.exportPageAsSvg(self.page, str(svg_path))
                process_events()
            finally:
                QtCore.qInstallMessageHandler(old_handler)

            red_textures = 0
            for element in ET.parse(svg_path).getroot().iter():
                if element.tag.rsplit("}", 1)[-1] != "image":
                    continue
                href = element.get("{http://www.w3.org/1999/xlink}href", element.get("href", ""))
                if ";base64," not in href:
                    continue
                texture = QtGui.QImage.fromData(base64.b64decode(href.split(",", 1)[1]))
                if not texture.isNull():
                    color = texture.pixelColor(texture.width() // 2, texture.height() // 2)
                    if color.red() > 240 and color.green() < 15 and color.blue() < 15:
                        red_textures += 1
            self.assertGreater(red_textures, 0, "Requested hatch texture missing from SVG")
            self.assertFalse([
                message for message in messages if "Incorrect use of TexturePattern" in message
            ])

    def testRotatedSvgHatchIsExportedRotated(self):
        """https://github.com/FreeCAD/FreeCAD/issues/29989"""
        if not FreeCAD.GuiUp:
            self.skipTest("Exporting a page requires the GUI")
        import base64
        import tempfile
        import time
        import xml.etree.ElementTree as ET
        from pathlib import Path
        import FreeCADGui
        import TechDrawGui
        from PySide import QtCore, QtGui

        def process_events(milliseconds=100):
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(milliseconds, loop.quit)
            loop.exec_()

        self.view.Direction = FreeCAD.Vector(0, 0, 1)
        self.view.ScaleType = "Custom"
        self.view.Scale = 2
        self.view.X = 50
        self.view.Y = 50
        FreeCAD.ActiveDocument.recompute()
        deadline = time.monotonic() + 10
        while not self.view.getVisibleEdges() and time.monotonic() < deadline:
            process_events()
        self.assertTrue(self.view.getVisibleEdges())
        FreeCADGui.activeDocument().getObject(self.page.Name).show()
        process_events()

        def line_direction(svg_path):
            """The direction in which the dark pixels of the hatch image follow each other"""
            images = []
            for element in ET.parse(svg_path).getroot().iter():
                href = element.get("{http://www.w3.org/1999/xlink}href", element.get("href", ""))
                if element.tag.rsplit("}", 1)[-1] == "image" and ";base64," in href:
                    images.append(QtGui.QImage.fromData(base64.b64decode(href.split(",", 1)[1])))
            self.assertEqual(len(images), 1)
            image = images[0]
            left, top = image.width() // 2 - 40, image.height() // 2 - 40
            dark = {
                (x, y)
                for x in range(80)
                for y in range(80)
                if image.pixelColor(left + x, top + y).alpha() > 200
                and image.pixelColor(left + x, top + y).lightness() < 100
            }
            self.assertTrue(dark)
            across = sum((x + 1, y) in dark for x, y in dark)
            down = sum((x, y + 1) in dark for x, y in dark)
            return "horizontal" if across > down else "vertical"

        with tempfile.TemporaryDirectory() as directory:
            pattern = Path(directory) / "lines.svg"
            lines = "".join(
                f'<path d="M 0,{y} L 64,{y}" stroke="#000000" stroke-width="2"/>'
                for y in range(8, 64, 16)
            )
            pattern.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" '
                f'viewBox="0 0 64 64">{lines}</svg>'
            )
            hatch = FreeCAD.ActiveDocument.addObject("TechDraw::DrawHatch", "SvgHatch")
            hatch.Source = (self.view, ["Face0"])
            hatch.HatchPattern = str(pattern)
            hatch.ViewObject.HatchScale = 1.0
            hatch.ViewObject.HatchColor = (0.0, 0.0, 0.0)
            FreeCAD.ActiveDocument.recompute()
            for rotation, expected in ((0.0, "horizontal"), (90.0, "vertical")):
                hatch.ViewObject.HatchRotation = rotation
                self.view.requestPaint()
                process_events(300)
                svg_path = Path(directory) / f"hatch_{int(rotation)}.svg"
                TechDrawGui.exportPageAsSvg(self.page, str(svg_path))
                process_events()
                self.assertEqual(line_direction(svg_path), expected, rotation)


if __name__ == "__main__":
    unittest.main()

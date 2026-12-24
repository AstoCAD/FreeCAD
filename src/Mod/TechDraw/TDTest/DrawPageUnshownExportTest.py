# SPDX-License-Identifier: LGPL-2.1-or-later
"""Exporting a page that was never opened in a window (#33798)."""

import tempfile
import unittest
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
import TechDraw  # noqa: F401
import TechDrawGui
from PySide import QtCore, QtWidgets

from .TechDrawTestUtilities import createPageWithSVGTemplate


_SYMBOL = """<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm"
viewBox="0 0 10 10"><path d="M1 1 L9 1 L5 9 Z" fill="black"/></svg>"""


class DrawPageUnshownExportTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="FreeCADUnshownExport-")
        self.root = Path(self.directory.name)
        self.doc = App.newDocument("DrawPageUnshownExportTest")
        self.addCleanup(self._cleanup)
        self.page = createPageWithSVGTemplate(self.doc)
        self.symbol = self.doc.addObject("TechDraw::DrawViewSymbol", "Symbol")
        self.symbol.Symbol = _SYMBOL
        self.symbol.X = 50
        self.symbol.Y = 50
        self.page.addView(self.symbol)
        self.doc.recompute()
        Gui.updateGui()
        # the page is deliberately never shown in a window

    def _cleanup(self):
        try:
            if self.doc.Name in App.listDocuments():
                App.closeDocument(self.doc.Name)
            Gui.updateGui()
        finally:
            self.directory.cleanup()

    def testPdfOfUnshownPage(self):
        """Exporting an unshown page as PDF writes a file instead of crashing."""
        path = self.root / "unshown.pdf"
        TechDrawGui.exportPageAsPdf(self.page, path.as_posix())
        self.assertTrue(path.is_file())
        data = path.read_bytes()
        self.assertEqual(data[:5], b"%PDF-")
        self.assertIn(b"%%EOF", data[-1024:])

    def testSvgOfUnshownPageIncludesTemplate(self):
        """An unshown page exports the same drawing (with its template) as a shown one."""
        unshown = self.root / "unshown.svg"
        TechDrawGui.exportPageAsSvg(self.page, unshown.as_posix())
        Gui.getDocument(self.doc.Name).getObject(self.page.Name).show()
        Gui.updateGui()
        shown = self.root / "shown.svg"
        TechDrawGui.exportPageAsSvg(self.page, shown.as_posix())

        unshownSize = len(unshown.read_bytes())
        shownSize = len(shown.read_bytes())
        self.assertGreater(shownSize, 0)
        # without the template, the export is only a small fraction of the full drawing
        self.assertGreater(unshownSize, 0.8 * shownSize, (unshownSize, shownSize))


class DrawPageWithoutTemplateTest(DrawPageUnshownExportTest):
    """A page whose template was deleted can still be opened and exported."""

    def setUp(self):
        super().setUp()
        self.page.Template = None
        self.doc.removeObject("Template")
        self.doc.recompute()

    def testSvgOfUnshownPageIncludesTemplate(self):
        path = self.root / "page.svg"
        TechDrawGui.exportPageAsSvg(self.page, path.as_posix())
        self.assertIn("<path", path.read_text(encoding="utf-8"))

    def testTemplateDeletedFromOpenPage(self):
        """The open page kept drawing the deleted template, and its SVG export crashed."""
        template = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        template.Template = Path(__file__).with_name("TestTemplate.svg").as_posix()
        self.page.Template = template
        self.doc.recompute()
        self.page.ViewObject.show()
        Gui.updateGui()
        name = Path(template.PageResult).name

        def export():
            path = self.root / "open.svg"
            TechDrawGui.exportPageAsSvg(self.page, path.as_posix())
            return path.read_text(encoding="utf-8")

        self.assertIn(name, export())
        self.doc.UndoMode = 1
        self.doc.openTransaction("Delete the template")
        self.doc.removeObject(template.Name)
        self.doc.commitTransaction()
        self.assertNotIn(name, export())
        self.doc.undo()
        self.assertIn(name, export())
        self.doc.redo()
        self.assertNotIn(name, export())

    def testTemplateOfAnotherKind(self):
        """The picture of an SVG template was kept for a parametric one, and the export failed."""
        svg = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        svg.Template = Path(__file__).with_name("TestTemplate.svg").as_posix()
        name = Path(svg.PageResult).name
        parametric = self.doc.addObject("TechDraw::DrawParametricTemplate", "Parametric")
        path = self.root / "kind.svg"
        for shown in (False, True):
            if shown:
                self.page.ViewObject.show()
            for template in (svg, parametric, svg):
                with self.subTest(shown=shown, template=template.Name):
                    self.page.Template = template
                    self.doc.recompute()
                    Gui.updateGui()
                    TechDrawGui.exportPageAsSvg(self.page, path.as_posix())
                    self.assertEqual(name in path.read_text(encoding="utf-8"), template == svg)

    def testFileNameProposedByExportCommand(self):
        """The command crashed when it made a file name of the texts of the template."""
        parameters = App.ParamGet("User parameter:BaseApp/Preferences/Dialog")
        native = parameters.GetBool("DontUseNativeDialog", False)
        parameters.SetBool("DontUseNativeDialog", True)
        self.addCleanup(parameters.SetBool, "DontUseNativeDialog", native)
        self.page.ViewObject.show()
        proposed = []

        def closeDialog():
            dialog = QtWidgets.QApplication.activeModalWidget()
            if isinstance(dialog, QtWidgets.QFileDialog):
                proposed.extend(Path(name).name for name in dialog.selectedFiles())
                dialog.reject()

        timer = QtCore.QTimer()
        timer.timeout.connect(closeDialog)
        timer.start(50)
        Gui.Selection.clearSelection()
        Gui.runCommand("TechDraw_ExportPageSVG")
        timer.stop()
        self.assertEqual(len(proposed), 1)
        self.assertIn(f"{self.doc.Label}_{self.page.Label}", proposed[0])

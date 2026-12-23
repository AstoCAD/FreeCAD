# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests for the question whether to update old-style link names after opening files."""

import os
import tempfile
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets


class TestLinkLabelUpdateGui(unittest.TestCase):
    def setUp(self):
        self.params = App.ParamGet("User parameter:BaseApp/Preferences/Document")
        self.choice = self.params.GetInt("UpdateLinkLabels", 0)
        self.params.SetInt("UpdateLinkLabels", 0)
        # load the other file completely, else it is not updated
        self.noPartial = self.params.GetBool("NoPartialLoading", False)
        self.params.SetBool("NoPartialLoading", True)
        # Nothing is asked in a test run
        self.runMode = App.ConfigGet("RunMode")
        App.ConfigSet("RunMode", "Gui")
        self.folder = tempfile.TemporaryDirectory()
        self.questions = []
        self.failures = []
        # Two files with old-style links, one of which needs the other
        docs = []
        for name in ("LabelPart", "LabelMain"):
            doc = App.newDocument(name)
            doc.saveAs(os.path.join(self.folder.name, name + ".FCStd"))
            docs.append(doc)
        part, main = docs
        wheel = part.addObject("App::VarSet", "Wheel")
        wheel.addProperty("App::PropertyFloat", "Val")
        wheel.Val = 7
        inner = part.addObject("App::Link", "Inner")
        inner.LinkedObject = wheel
        inner.Label = "Wheel001"
        outer = main.addObject("App::Link", "Outer")
        outer.LinkedObject = wheel
        outer.Label = "Wheel"
        named = main.addObject("App::Link", "Named")
        named.LinkedObject = wheel
        self.assertEqual(named.Label, "Wheel <1>")
        for doc in docs:
            doc.recompute()
            doc.save()
        self.closeAll()

    def tearDown(self):
        self.closeAll()
        App.ConfigSet("RunMode", self.runMode)
        self.params.SetInt("UpdateLinkLabels", self.choice)
        self.params.SetBool("NoPartialLoading", self.noPartial)
        self.folder.cleanup()

    def closeAll(self):
        for name in ("LabelTop", "LabelUser", "LabelMain", "LabelPart"):
            if name in App.listDocuments():
                App.closeDocument(name)

    def answer(self, button, remember):
        box = QtWidgets.QApplication.activeModalWidget()
        if box is not None and box.objectName() == "LinkLabelUpdateFailed":
            self.failures.append(box.text())
            box.reject()
            return
        if box is None or box.objectName() != "LinkLabelUpdate":
            return
        # Compared later: an exception here would leave the box open
        self.questions.append(
            (box.text(), box.defaultButton().text(), box.escapeButton().text())
        )
        box.checkBox().setChecked(remember)
        if button == "Escape":
            box.reject()
            return
        for candidate in box.buttons():
            if candidate.text() == button:
                candidate.click()
                return
        box.reject()

    def open(self, button="Keep", remember=False, name="LabelMain", **kwargs):
        """Open a file, by default the one that opens the other one, and answer each question."""
        timer = QtCore.QTimer()
        timer.timeout.connect(lambda: self.answer(button, remember))
        timer.start(20)
        App.openDocument(os.path.join(self.folder.name, name + ".FCStd"), **kwargs)
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(300, loop.quit)
        loop.exec_()
        timer.stop()

    def labels(self):
        main = App.getDocument("LabelMain")
        return main.Outer.Label, main.Named.Label, App.getDocument("LabelPart").Inner.Label

    OLD = ("Wheel", "Wheel <1>", "Wheel001")
    NEW = ("Wheel <2>", "Wheel <1>", "Wheel <1>")

    def testKeep(self):
        for button in ("Keep", "Escape"):
            with self.subTest(button=button):
                self.questions.clear()
                self.open(button)
                # one question for both files
                self.assertEqual(len(self.questions), 1)
                text, default, escape = self.questions[0]
                self.assertIn(": 2.", text)
                self.assertEqual((default, escape), ("Keep", "Keep"))
                self.assertEqual(self.labels(), self.OLD)
                self.assertFalse(Gui.getDocument("LabelMain").Modified)
                self.assertEqual(self.params.GetInt("UpdateLinkLabels", 0), 0)
                self.closeAll()

    def testUpdate(self):
        self.open("Update")
        self.assertEqual(len(self.questions), 1)
        self.assertEqual(self.labels(), self.NEW)
        for name in ("LabelMain", "LabelPart"):
            self.assertTrue(Gui.getDocument(name).Modified)
            self.assertEqual(App.getDocument(name).UndoCount, 1)
            App.getDocument(name).undo()
        self.assertEqual(self.labels(), self.OLD)
        for name in ("LabelMain", "LabelPart"):
            App.getDocument(name).redo()
            App.getDocument(name).save()
        self.closeAll()
        # nothing to rename any more
        self.questions.clear()
        self.open("Update")
        self.assertEqual(self.questions, [])

    def testDoNotAskAgain(self):
        for button, choice, labels in (("Keep", 2, self.OLD), ("Update", 1, self.NEW)):
            with self.subTest(button=button):
                self.params.SetInt("UpdateLinkLabels", 0)
                self.questions.clear()
                self.open(button, remember=True)
                self.assertEqual(self.params.GetInt("UpdateLinkLabels", 0), choice)
                self.closeAll()
                self.open("Escape")
                self.assertEqual(len(self.questions), 1)
                self.assertEqual(self.labels(), labels)
                self.closeAll()

    def testRefusedUpdateIsShown(self):
        """The names stay if a formula in a partially loaded file, which cannot be saved, uses
        them, and the user is told so."""
        self.open("Keep")
        user = App.newDocument("LabelUser")
        user.saveAs(os.path.join(self.folder.name, "LabelUser.FCStd"))
        values = user.addObject("App::VarSet", "Values")
        values.addProperty("App::PropertyFloat", "X")
        values.setExpression("X", "LabelPart#<<Wheel001>>.Val")
        user.addObject("App::VarSet", "NotNeeded")
        top = App.newDocument("LabelTop")
        top.saveAs(os.path.join(self.folder.name, "LabelTop.FCStd"))
        top.addObject("App::Link", "Link").LinkedObject = values
        for doc in (user, top):
            doc.recompute()
            doc.save()
        expressions = values.ExpressionEngine
        self.assertEqual(len(expressions), 1)
        self.closeAll()

        self.params.SetBool("NoPartialLoading", False)
        App.openDocument(os.path.join(self.folder.name, "LabelTop.FCStd"))
        self.questions.clear()
        self.open("Update", name="LabelPart")
        self.assertTrue(App.getDocument("LabelUser").Partial)
        self.assertEqual(len(self.questions), 1)
        # The file was loaded partially first, but its link counts once
        self.assertIn(": 1.", self.questions[0][0])
        self.assertEqual(len(self.failures), 1)
        self.assertIn("LabelUser", self.failures[0])
        self.assertEqual(App.getDocument("LabelPart").Inner.Label, "Wheel001")
        self.assertEqual(App.getDocument("LabelUser").Values.ExpressionEngine, expressions)
        self.assertFalse(Gui.getDocument("LabelPart").Modified)
        self.closeAll()

        # "Always" is refused, too, with a warning instead of a message box
        self.params.SetInt("UpdateLinkLabels", 1)
        App.openDocument(os.path.join(self.folder.name, "LabelTop.FCStd"))
        self.questions.clear()
        self.failures.clear()
        report = Gui.getMainWindow().findChild(QtWidgets.QTextEdit, "Report view")
        self.assertIsNotNone(report)
        report.clear()
        self.open("Update", name="LabelPart")
        self.assertEqual((self.questions, self.failures), ([], []))
        self.assertIn("LabelUser", report.toPlainText())
        self.assertEqual(App.getDocument("LabelPart").Inner.Label, "Wheel001")

    def testNoQuestion(self):
        """Nothing is asked for hidden or temporary documents or without a user."""
        self.open("Update", hidden=True)
        self.closeAll()
        self.open("Update", temporary=True)
        self.closeAll()
        App.ConfigSet("RunMode", "Internal")
        self.open("Update")
        self.assertEqual(self.questions, [])
        self.assertEqual(self.labels(), self.OLD)

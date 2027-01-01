# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests for the non-intrusive notifications of the notification area."""

import time
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets


class TestNotificationAreaGui(unittest.TestCase):
    """Issue #10018: a long error must not cover the 3D view with its whole text."""

    def setUp(self):
        group = App.ParamGet("User parameter:BaseApp/Preferences/NotificationArea")
        if not group.GetBool("NotificationAreaEnabled", True):
            self.skipTest("The notification area is disabled")
        # Also show the notifications while another program is active
        for name, value in (
            ("NonIntrusiveNotificationsEnabled", True),
            ("PreventNonIntrusiveNotificationsWhenWindowNotActive", False),
            ("HideNonIntrusiveNotificationsWhenWindowDeactivated", False),
        ):
            existed = name in group.GetBools()
            self.addCleanup(self.restore, group, name, group.GetBool(name, True), existed)
            group.SetBool(name, value)

    @staticmethod
    def restore(group, name, value, existed):
        group.SetBool(name, value)  # also when it was not set: this updates the notification area
        if not existed:
            group.RemBool(name)

    def shownText(self, start):
        """Return the text of the notifications as soon as it contains the given start"""
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(50, loop.quit)
            loop.exec_()
            for widget in QtWidgets.QApplication.topLevelWidgets():
                if widget.objectName() == "NotificationBox_label" and widget.isVisible():
                    document = QtGui.QTextDocument()
                    document.setHtml(widget.text())
                    text = document.toPlainText()
                    if start in text:
                        return text
        self.fail("The notification was not shown")

    def testShortErrorIsComplete(self):
        App.Console.PrintError("NotificationTest", "Short error, first row\nand second row\n")
        text = self.shownText("Short error, first row")
        # errors of other tests may still be shown next to it
        self.assertIn("and second row", text.splitlines())

    def testErrorWithManyLines(self):
        lines = ["Line %d of the long error" % number for number in range(1, 41)]
        App.Console.PrintError("NotificationTest", "\n".join(lines) + "\n")
        text = self.shownText(lines[0])
        self.assertIn(lines[1] + "\u2026", text)
        self.assertNotIn(lines[2], text)

    def testErrorWithLongLine(self):
        App.Console.PrintWarning("NotificationTest", "Long warning " + "word " * 1000 + "end\n")
        text = self.shownText("Long warning word")
        self.assertIn("\u2026", text)
        self.assertLess(text.count("word"), 200)

    def testRepeatedError(self):
        """The number of repetitions stays visible"""
        for _ in range(3):
            App.Console.PrintError("NotificationTest", "Repeated " + "word " * 1000 + "end\n")
        text = self.shownText("Repeated word")
        self.assertRegex(text, "\u2026.*3")

    def testUserNotificationIsComplete(self):
        """It is not shown in the report view, where the whole text could be read"""
        lines = ["Line %d of the user notification" % number for number in range(1, 11)]
        App.Console.PrintNotification("NotificationTest", "\n".join(lines) + "\n")
        text = self.shownText(lines[0])
        self.assertIn(lines[-1], text)

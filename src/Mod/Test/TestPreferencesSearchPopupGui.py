# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI regression test for the preferences search results popup position."""

import os
import tempfile
import time
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets


class TestPreferencesSearchPopupGui(unittest.TestCase):
    """Issue #22289: the search results popup must follow the preferences
    dialog when the dialog is moved."""

    def setUp(self):
        self.results = {}
        self.errors = []

    @staticmethod
    def processEvents(milliseconds=50):
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(milliseconds, loop.quit)
        loop.exec_()

    def waitFor(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate():
            if time.monotonic() >= deadline:
                return False
            self.processEvents()
        return True

    @staticmethod
    def visiblePopup(dialog):
        for widget in dialog.findChildren(QtWidgets.QListWidget):
            if widget.isWindow() and widget.isVisible():
                return widget
        return None

    def inspect(self):
        dialog = QtWidgets.QApplication.activeModalWidget()
        try:
            search = dialog.findChild(QtWidgets.QLineEdit, "searchBox")
            if search is None:
                self.errors.append("search box not found")
                return
            search.setFocus()
            search.setText("color")
            if not self.waitFor(lambda: self.visiblePopup(dialog) is not None):
                self.errors.append("search results popup not shown")
                return
            popup = self.visiblePopup(dialog)
            before = popup.pos() - search.mapToGlobal(QtCore.QPoint(0, 0))
            dialog.move(dialog.pos() + QtCore.QPoint(40, 30))
            self.waitFor(lambda: dialog.pos() != QtCore.QPoint(0, 0))
            self.processEvents(300)
            after = popup.pos() - search.mapToGlobal(QtCore.QPoint(0, 0))
            self.results["offsets"] = ((before.x(), before.y()), (after.x(), after.y()))
        except Exception as e:
            self.errors.append(repr(e))
        finally:
            if dialog is not None:
                dialog.reject()

    def inspectDuplicates(self):
        dialog = QtWidgets.QApplication.activeModalWidget()
        try:
            page = None
            for widget in dialog.findChildren(QtWidgets.QWidget):
                if widget.metaObject().className() == "Gui::Dialog::DlgSettingsWorkbenchesImp":
                    page = widget
                    break
            if page is None:
                self.errors.append("workbenches preference page not found")
                return
            # every workbench row has an "Auto-load" check box
            texts = [box.text() for box in page.findChildren(QtWidgets.QCheckBox) if box.text()]
            repeated = [text for text in set(texts) if texts.count(text) > 1]
            if not repeated:
                self.errors.append("no repeated check box text on the workbenches page")
                return
            text = max(repeated, key=texts.count)
            search = dialog.findChild(QtWidgets.QLineEdit, "searchBox")
            if search is None:
                self.errors.append("search box not found")
                return
            search.setFocus()
            search.setText(text)
            if not self.waitFor(lambda: self.visiblePopup(dialog) is not None):
                self.errors.append("search results popup not shown")
                return
            popup = self.visiblePopup(dialog)
            pathRole = int(QtCore.Qt.UserRole) + 10
            textRole = int(QtCore.Qt.UserRole) + 11
            entries = []
            for row in range(popup.count()):
                item = popup.item(row)
                entries.append((item.data(pathRole), item.data(textRole)))
            self.results["text"] = text
            self.results["entries"] = entries
        except Exception as e:
            self.errors.append(repr(e))
        finally:
            if dialog is not None:
                dialog.reject()

    def testNoDuplicateResults(self):
        """Issue #34133: widgets of one page that show the same text must be
        listed only once in the search results."""
        QtCore.QTimer.singleShot(500, self.inspectDuplicates)
        Gui.showPreferences()
        self.assertEqual(self.errors, [])
        entries = self.results["entries"]
        self.assertIn(self.results["text"], [entry[1] for entry in entries])
        self.assertEqual(len(entries), len(set(entries)), entries)

    def testPopupFollowsMovedDialog(self):
        QtCore.QTimer.singleShot(500, self.inspect)
        Gui.showPreferences()
        self.assertEqual(self.errors, [])
        before, after = self.results["offsets"]
        # allow for rounding of fractional display scaling
        self.assertLessEqual(abs(after[0] - before[0]), 2, (before, after))
        self.assertLessEqual(abs(after[1] - before[1]), 2, (before, after))


class TestPreferencesThemeGui(unittest.TestCase):
    """The General page must show the theme in use, also when its preference pack was renamed."""

    def setUp(self):
        self.group = App.ParamGet("User parameter:BaseApp/Preferences/MainWindow")
        self.stored = {name: self.group.GetString(name) for name in ("Theme", "StyleSheet")}

    def tearDown(self):
        for name, value in self.stored.items():
            if value:
                self.group.SetString(name, value)
            else:
                self.group.RemString(name)

    def shownTheme(self):
        """Open the preferences, and return the theme they show"""
        shown = []

        def inspect():
            dialog = QtWidgets.QApplication.activeModalWidget()
            try:
                shown.append(dialog.findChild(QtWidgets.QComboBox, "themesCombobox").currentText())
            finally:
                dialog.reject()

        QtCore.QTimer.singleShot(500, inspect)
        Gui.showPreferences()
        return shown[0]

    def testRenamedTheme(self):
        # Both, as the theme of the system must not decide
        for name in ("Dark", "Light"):
            for former in ("FreeCAD " + name, ""):
                with self.subTest(theme=name, former=former):
                    self.group.SetString("StyleSheet", "FreeCAD " + name + ".qss")
                    self.group.SetString("Theme", former)
                    self.assertEqual(self.shownTheme(), name)
                    self.assertEqual(self.group.GetString("Theme"), name)

    def testResetOfTheGeneralPage(self):
        """It must not name another theme than the one in use: that one could not be chosen"""
        errors = []
        chosen = []
        # The reset removes the other settings of the page, too
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        saved = os.path.join(directory.name, "preferences.cfg")
        preferences = App.ParamGet("User parameter:BaseApp/Preferences")
        preferences.Export(saved)
        self.addCleanup(preferences.Insert, saved)

        def reset():
            dialog = QtWidgets.QApplication.activeModalWidget()
            try:
                view = dialog.findChild(QtWidgets.QTreeView)
                model = view.model()
                view.clicked.emit(model.index(0, 0, model.index(0, 0)))

                chosen.clear()

                def choose():
                    # Offscreen the menu does not stay open: take it when it appears
                    menu = QtWidgets.QApplication.activePopupWidget()
                    if menu and not chosen:
                        action = menu.actions()[0]
                        chosen.append(action.text())
                        menu.close()
                        action.trigger()

                timer = QtCore.QTimer()
                timer.timeout.connect(choose)
                timer.start(0)
                dialog.findChild(QtWidgets.QPushButton, "buttonReset").click()
                timer.stop()
            except Exception as e:
                errors.append(repr(e))
            finally:
                dialog.reject()

        units = App.ParamGet("User parameter:BaseApp/Preferences/Units")
        # Both, as the theme of the system must not decide
        for name in ("Dark", "Light"):
            with self.subTest(theme=name):
                units.SetInt("Decimals", 5)
                self.group.SetString("StyleSheet", "FreeCAD " + name + ".qss")
                self.group.SetString("Theme", name)
                QtCore.QTimer.singleShot(500, reset)
                Gui.showPreferences()
                self.assertEqual(errors, [])
                self.assertEqual(len(chosen), 1)
                self.assertEqual(units.GetInt("Decimals", -1), -1)  # the page was reset
                self.assertEqual(self.group.GetString("Theme"), name)

    def testSuggestedThemeIsNotStored(self):
        """A theme that is only suggested was not applied: it can still be chosen"""
        self.group.SetString("StyleSheet", "")
        self.group.SetString("Theme", "FreeCAD Classic")
        self.assertIn(self.shownTheme(), ("Dark", "Light"))
        self.assertEqual(self.group.GetString("Theme"), "FreeCAD Classic")

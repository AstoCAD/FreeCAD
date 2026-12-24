# SPDX-License-Identifier: LGPL-2.1-or-later
"""The "External" filter of the Elements panel covers all external geometry."""

import FreeCAD
import Part
from PySide import QtCore, QtGui

try:
    from PySide6 import QtTest
except ImportError:
    from PySide2 import QtTest

from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase

GENERAL_PATH = "User parameter:BaseApp/Preferences/Mod/Sketcher/General"


class TestElementsExternalFilterGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        self.general = FreeCAD.ParamGet(GENERAL_PATH)
        self.hadState = "ElementFilterState" in self.general.GetInts()
        self.oldState = self.general.GetInt("ElementFilterState", 0)
        self.hadEnabled = "ElementFilterEnabled" in self.general.GetBools()
        self.oldEnabled = self.general.GetBool("ElementFilterEnabled", True)
        # Filtering enabled, every filter entry checked.
        self.general.RemInt("ElementFilterState")
        self.general.SetBool("ElementFilterEnabled", True)

        FreeCADGui.activateWorkbench("SketcherWorkbench")
        self.doc = FreeCAD.newDocument("ElementsExternalFilter")
        V = FreeCAD.Vector
        source = self.doc.addObject("Part::Feature", "Source")
        source.Shape = Part.Compound(
            [Part.makeLine(V(0, 20, 0), V(20, 20, 0)), Part.makeLine(V(0, 30, 0), V(20, 30, 0))]
        )
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(20, 0, 0)))
        self.doc.recompute()
        self.sketch.addExternal(source.Name, "Edge1", True)  # defining, GeoId -3
        self.sketch.addExternal(source.Name, "Edge2")  # non-defining (construction), GeoId -4
        self.doc.recompute()

    def tearDown(self):
        try:
            super().tearDown()
        finally:
            if self.hadState:
                self.general.SetInt("ElementFilterState", self.oldState)
            else:
                self.general.RemInt("ElementFilterState")
            if self.hadEnabled:
                self.general.SetBool("ElementFilterEnabled", self.oldEnabled)
            else:
                self.general.RemBool("ElementFilterEnabled")

    def hiddenByGeoId(self, elements):
        result = {}
        for row in range(elements.count()):
            item = elements.item(row)
            result[int(item.data(QtCore.Qt.UserRole))] = item.isHidden()
        return result

    def filterItem(self, name):
        # The filter list lives in the filter button's menu (a QWidgetAction), which has
        # no parent widget until the menu is shown for the first time.
        filters = [
            w
            for w in QtGui.QApplication.allWidgets()
            if w.metaObject().className().endswith("ElementFilterList")
        ]
        self.assertEqual(len(filters), 1)
        return next(
            filters[0].item(row)
            for row in range(filters[0].count())
            if filters[0].item(row).text() == name
        )

    def testExternalFilterHidesDefiningAndConstructionExternals(self):
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(100)
        mw = FreeCADGui.getMainWindow()
        elements = mw.findChild(QtGui.QListWidget, "listWidgetElements")
        self.assertIsNotNone(elements)
        external = self.filterItem("External")

        self.assertEqual(self.hiddenByGeoId(elements), {0: False, -3: False, -4: False})

        external.setCheckState(QtCore.Qt.Unchecked)
        self.flush_gui()
        self.assertEqual(self.hiddenByGeoId(elements), {0: False, -3: True, -4: True})

        external.setCheckState(QtCore.Qt.Checked)
        self.flush_gui()
        self.assertEqual(self.hiddenByGeoId(elements), {0: False, -3: False, -4: False})

    def testShiftClickSkipsFilteredElements(self):
        # https://github.com/FreeCAD/FreeCAD/issues/24934
        V = FreeCAD.Vector
        self.sketch.addGeometry(Part.LineSegment(V(0, 5, 0), V(20, 5, 0)), True)
        self.sketch.addGeometry(Part.LineSegment(V(0, 10, 0), V(20, 10, 0)))
        self.doc.recompute()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(100)
        elements = FreeCADGui.getMainWindow().findChild(QtGui.QListWidget, "listWidgetElements")
        self.assertIsNotNone(elements)

        def click(geoId, modifier, hover=True):
            item = next(
                elements.item(row)
                for row in range(elements.count())
                if int(elements.item(row).data(QtCore.Qt.UserRole)) == geoId
            )
            elements.scrollToItem(item)
            # right of the icons that select the end points of an element
            rect = elements.visualItemRect(item)
            pos = QtCore.QPoint(rect.right() - 5, rect.center().y())
            # QTest.mouseMove() moves the cursor, which not every platform has
            move = QtGui.QMouseEvent(
                QtCore.QEvent.MouseMove,
                QtCore.QPointF(pos),
                QtCore.QPointF(elements.viewport().mapToGlobal(pos)),
                QtCore.Qt.NoButton,
                QtCore.Qt.NoButton,
                modifier,
            )
            if hover:
                QtGui.QApplication.sendEvent(elements.viewport(), move)
            QtTest.QTest.mouseClick(elements.viewport(), QtCore.Qt.LeftButton, modifier, pos)
            self.flush_gui(300)

        def selectedEdges():
            selection = FreeCADGui.Selection.getSelectionEx()
            names = selection[0].SubElementNames if selection else ()
            return {name.split(".")[-1] for name in names}

        # The range goes from click to click, also when the list gets no mouse move before them
        click(0, QtCore.Qt.NoModifier, hover=False)
        click(2, QtCore.Qt.ShiftModifier, hover=False)
        self.assertEqual(selectedEdges(), {"Edge1", "Edge2", "Edge3"})

        # all rows are visible: the range has every element between the two clicks
        click(0, QtCore.Qt.NoModifier)
        click(2, QtCore.Qt.ShiftModifier)
        self.assertEqual(selectedEdges(), {"Edge1", "Edge2", "Edge3"})

        # the construction line is hidden: it is not part of the range
        self.filterItem("Construction").setCheckState(QtCore.Qt.Unchecked)
        self.flush_gui()
        self.assertTrue(self.hiddenByGeoId(elements)[1])
        click(0, QtCore.Qt.NoModifier)
        click(2, QtCore.Qt.ShiftModifier)
        self.assertEqual(selectedEdges(), {"Edge1", "Edge3"})

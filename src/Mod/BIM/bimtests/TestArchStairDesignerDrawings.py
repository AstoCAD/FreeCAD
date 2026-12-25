# SPDX-License-Identifier: LGPL-2.1-or-later

"""Tests for the Stair Designer's stock, drawings and panel texts."""

import unittest
from unittest.mock import patch

import FreeCAD
import Part

from bimtests import TestArchBase
from stairdesigner import stair_bom, stair_drawing, stair_dxf
from stairdesigner.object_factory import make_stair, resize_flights
from stairdesigner.object_utils import get_flights


def _rectangle(length, width):
    return [(0.0, 0.0), (length, 0.0), (length, width), (0.0, width)]


class TestArchStairDesignerDrawings(TestArchBase.TestArchBase):

    def _stair(self, stringers=None, flight=None, flights=1, length=3500.0, **options):
        """Return a stair, with ``stringers`` on both sides if given, and the
        ``flight`` properties given on its first flight."""

        stair = make_stair(
            floor_height=2800.0, flight_length=length, width=900.0, steps=15, stair_type="Wood"
        )
        stair.Proxy._updating = True
        if flights > 1:
            resize_flights(
                stair, flights, length=length, width=900.0, rotations=["Left"] * (flights - 1)
            )
        for found in get_flights(stair) if stringers else ():
            found.LeftStringerType = found.RightStringerType = stringers
        for name, value in (flight or {}).items():
            setattr(get_flights(stair)[0], name, value)
        for name, value in options.items():
            setattr(stair, name, value)
        stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        return stair

    def _curved_stair(self):
        return self._stair(
            "Housed stringer",
            {
                "FlightType": "Circular",
                "Width": 1000.0,
                "InnerRadius": 400.0,
                "OuterRadius": 1400.0,
                "Angle": 270.0,
            },
        )

    # Stock

    def test_treads_get_no_narrow_strips(self):
        def widths(total, plank, nosing_low=True):
            tread = stair_bom.FlatPiece("Tread", "Step 1", 40.0, _rectangle(900.0, total))
            tread.nosing_low = nosing_low
            strips = stair_bom.tread_strips(tread, plank)
            self.assertAlmostEqual(sum(strip.width for strip in strips), total, places=6)
            return [round(strip.width, 3) for strip in strips]

        for nosing_low in (True, False):
            with self.subTest(nosing_low=nosing_low):
                # The last strip is made up from the one before it.
                self.assertEqual(widths(305.0, 300.0, nosing_low), [265.0, 40.0])
                self.assertEqual(widths(245.0, 120.0, nosing_low), [120.0, 85.0, 40.0])
                # That one from the one before it in turn.
                self.assertEqual(widths(155.0, 50.0, nosing_low), [38.75] * 4)
                self.assertEqual(widths(165.0, 50.0, nosing_low), [45.0, 40.0, 40.0, 40.0])
                # Wide enough strips stay as they were.
                self.assertEqual(widths(280.0, 120.0, nosing_low), [120.0, 120.0, 40.0])
                self.assertEqual(widths(240.0, 120.0, nosing_low), [120.0, 120.0])
        self.assertEqual(widths(55.0, 50.0), [27.5, 27.5])
        self.assertEqual(widths(300.0, 300.0), [300.0])

    def test_flipped_parts_are_named_in_the_users_language(self):
        part = stair_bom.FlatPiece("Tread", "Schod 1", 40.0, _rectangle(900.0, 250.0))

        class Placed:
            outline = part.outline
            flipped = True

            def map(self, outline):
                return outline

        class Stock:
            length = 1000.0
            width = 300.0

        Placed.part = part
        Stock.placed = [Placed()]

        def translated(_context, text, *_args):
            return text.replace("flipped", "p\u0159evr\u00e1ceno")

        with patch.object(stair_dxf, "translate", translated, create=True):
            text = stair_dxf.stock_dxf([Stock])
        # Letters the drawing's code page lacks are written by their number.
        self.assertIn("\nSchod 1 (p\\U+0159evr\u00e1ceno)\n", text)
        self.assertEqual(text.encode("cp1252").count(b"?"), 0)
        self.assertIn("\nSchod 1 (flipped)\n", stair_dxf.stock_dxf([Stock]))

    # Drawings

    def test_curved_parts_without_a_drawing_are_told(self):
        stair = self._curved_stair()
        pieces = stair_bom.flat_pieces(stair)
        labels = [board.Label for board in stair.StringersGroup.Group]
        self.assertEqual(len(labels), 2)
        self.assertEqual(stair_drawing.curved_parts(pieces), labels)
        self.assertEqual(stair_drawing.curved_parts(pieces, ("Tread", "Riser")), [])
        # Every piece of the kinds drawn is on a page or told.
        drawn = [name for _piece, names in stair_drawing.distinct_parts(pieces) for name in names]
        self.assertEqual(
            sorted(drawn + labels),
            sorted(piece.label for piece in pieces if piece.kind in stair_drawing.DRAWN_KINDS),
        )

    def _pages(self, stair, kinds=stair_drawing.DRAWN_KINDS):
        """Yield the view, the notes, the dimensions and the pieces of each page."""

        pieces = stair_bom.flat_pieces(stair)
        settings = stair_drawing.DrawingSettings(kinds=kinds)
        parts = stair_drawing.distinct_parts(pieces, kinds)
        for page, (piece, labels) in zip(
            stair_drawing.make_stair_drawings(stair, pieces, settings), parts, strict=True
        ):
            view = next(found for found in page.Views if found.TypeId == "TechDraw::DrawViewPart")
            notes = next(
                found for found in page.Views if found.TypeId == "TechDraw::DrawViewAnnotation"
            )
            dimensions = [
                found for found in page.Views if found.isDerivedFrom("TechDraw::DrawViewDimension")
            ]
            yield view, list(notes.Text), dimensions, piece, labels

    def test_parts_are_drawn_the_right_way_up_and_name_their_side(self):
        sides = set()
        for stringers, flights, length in (
            ("Housed stringer", 2, 1930.0),
            ("Notched stringer", 2, 1930.0),
            ("Housed stringer", 1, 3500.0),
        ):
            stair = self._stair(stringers, flights=flights, length=length)
            treads = {
                part.Index: part
                for part in stair.StepsGroup.Group
                if part.StairDesignerRole == "Tread"
            }
            for view, notes, _dimensions, piece, labels in self._pages(stair):
                with self.subTest(stringers=stringers, flights=flights, part=piece.label):
                    up = view.Direction.cross(view.XDirection)
                    towards = view.Direction
                    if piece.kind == "Tread":
                        # Its nosing, at the bottom, faces who walks up.
                        going = piece.source.Placement.Rotation.multVec(
                            piece.source.GoingDirection
                        )
                        self.assertGreater(up.dot(going), 0.99)
                        side = "above" if towards.z > 0.0 else "below"
                        self.assertEqual(notes[2:], [f"Seen from {side}, nosing at the bottom"])
                    else:
                        self.assertGreater(up.z, 0.3)
                    if piece.kind == "Riser" and len(notes) > 2:
                        tread = treads.get(piece.source.Index)
                        if tread is None:
                            continue
                        going = tread.Placement.Rotation.multVec(tread.GoingDirection)
                        side = "front" if going.dot(towards) < 0.0 else "back"
                        self.assertEqual(notes[2:], [f"Seen from the {side}, top edge up"])
                    if len(labels) == 1:
                        self.assertEqual(len(notes), 3)
                    if stringers == "Housed stringer" and piece.kind == "Stringer":
                        # Its housings, for the steps, are what it shows.
                        self.assertEqual(
                            notes[2:], ["Seen from the side of the steps, top edge up"]
                        )
                    sides.update(notes[2:])
        self.assertGreaterEqual(len(sides), 3)

    def test_the_side_is_told_from_the_way_up_and_not_from_the_centres(self):
        """The centre of a pointed winder can lie in front of its own riser."""

        def board(shape, index):
            made = self.document.addObject("Part::FeaturePython", "Board")
            made.addProperty("App::PropertyInteger", "Index")
            made.addProperty("App::PropertyVector", "GoingDirection")
            made.Shape = shape
            made.Index = index
            return made

        x, y, z = (FreeCAD.Vector(*axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        riser = board(Part.makeBox(800.0, 20.0, 150.0), 1)
        # Walked up along Y, but its centre is in front of the riser.
        tread = board(Part.makeBox(800.0, 100.0, 30.0, FreeCAD.Vector(0, -95, 150)), 1)
        tread.GoingDirection = y
        for along, side in ((x, "front"), (-x, "back")):
            piece = stair_bom.FlatPiece(
                "Riser",
                "Riser 1",
                20.0,
                _rectangle(800.0, 150.0),
                source=riser,
                frame=(FreeCAD.Vector(), along, z),
            )
            self.assertEqual(
                stair_drawing._shown_side(piece, [tread]), f"Seen from the {side}, top edge up"
            )
        # A board that stands on its end is drawn lying: its top edge is not up.
        piece = stair_bom.FlatPiece(
            "Riser",
            "Riser 1",
            20.0,
            _rectangle(150.0, 800.0),
            source=riser,
            frame=(FreeCAD.Vector(), z, x),
        )
        self.assertEqual(stair_drawing._shown_side(piece, [tread]), "Seen from the back")

    def test_a_part_turned_half_round_stays_the_same(self):
        box = self.document.addObject("Part::Feature", "Board")
        box.Shape = Part.makeBox(800.0, 30.0, 150.0)
        x, y, z = (FreeCAD.Vector(*axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        pocket = [(10.0, 20.0), (60.0, 20.0), (60.0, 40.0), (10.0, 40.0)]
        # Upside down: Z runs down its outline.
        piece = stair_bom.FlatPiece(
            "Riser",
            "Riser 1",
            30.0,
            _rectangle(800.0, 150.0),
            [(5.0, pocket)],
            source=box,
            frame=(x * 800.0 + z * 150.0, -x, -z),
        )
        found = stair_drawing.distinct_parts([piece])[0][0]
        origin, along, across = found.frame
        self.assertEqual((along, across), (x, z))
        self.assertLess(origin.Length, 1e-9)
        # The same side of the board, its housing at the same place on it.
        self.assertGreater(along.cross(across).dot(-y), 0.99)
        placed = [piece.frame[0] - x * px - z * py for px, py in pocket]
        again = [origin + along * px + across * py for px, py in found.pockets[0][1]]
        for one, other in zip(placed, again):
            self.assertLess(one.distanceToPoint(other), 1e-9)
        # One the right way up is left alone.
        self.assertIs(stair_drawing.distinct_parts([found])[0][0], found)

    def test_dimension_texts_keep_clear_of_the_part(self):
        half = (stair_drawing.TEXT_LENGTH / 2.0, stair_drawing.TEXT_HEIGHT / 2.0)
        slanted = 0
        kinds = set()
        pages = (
            page
            for stair in (
                self._stair("Notched stringer", flights=2, length=1930.0),
                # Its treads have arcs.
                self._curved_stair(),
            )
            for page in self._pages(stair)
        )
        for view, _notes, dimensions, piece, _labels in pages:
            edges = stair_drawing._numbered(view.getEdgeByIndex)
            scale = view.Scale
            drawn = [
                Part.makePolygon([point * scale for point in edge.discretize(Deflection=0.01)])
                for edge in edges
                if edge.Length > 1e-6
            ]
            texts = []
            for dimension in dimensions:
                kinds.add(dimension.Type)
                ends = [
                    edges[int(name[4:])]
                    for _view, names in dimension.References2D
                    for name in names
                    if name.startswith("Edge")
                ]
                place = FreeCAD.Vector(dimension.X.Value, dimension.Y.Value, 0.0)
                if dimension.Type == "Distance":
                    along = ends[0].Vertexes[-1].Point - ends[0].Vertexes[0].Point
                elif dimension.Type == "Radius":
                    along = ends[0].Curve.Center * scale - place
                elif dimension.Type == "Angle":
                    # Its text runs along its arc.
                    first, second = (
                        [vertex.Point for vertex in edge.Vertexes] for edge in ends
                    )
                    apex = min(
                        first, key=lambda point: min(point.distanceToPoint(p) for p in second)
                    )
                    out = place - apex * scale
                    along = FreeCAD.Vector(-out.y, out.x, 0.0)
                else:
                    continue
                along.normalize()
                slanted += min(abs(along.x), abs(along.y)) > 0.1
                across = FreeCAD.Vector(-along.y, along.x, 0.0)
                corners = [
                    place + along * (a * half[0]) + across * (b * half[1])
                    for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))
                ]
                texts.append((dimension, Part.Face(Part.makePolygon(corners))))
            for index, (dimension, box) in enumerate(texts):
                with self.subTest(part=piece.label, kind=dimension.Type, at=index):
                    crossed = [line for line in drawn if box.common(line).Length > 0.05]
                    self.assertEqual(len(crossed), 0)
                    for _other, second in texts[index + 1 :]:
                        self.assertLess(box.common(second).Area, 0.05)
        self.assertGreater(slanted, 3)
        self.assertLessEqual({"Distance", "Angle"}, kinds)

        # A text stands off a dimension's leader where there is other room.
        texts = stair_drawing._Texts()
        texts.leaders.append([(0.0, 0.0), (0.0, 20.0)])
        self.assertEqual(texts.place([(0.0, 5.0), (20.0, 5.0)]), (20.0, 5.0))
        self.assertEqual(texts.place([(0.0, 5.0)]), (0.0, 5.0))
        self.assertIsNone(texts.place([(0.0, 5.0)]))

    # Panel

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_the_panel_names_the_going_and_tells_the_stair_rule(self):
        from PySide import QtGui

        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = self._stair(length=2500.0)
        self.assertFalse(stair.BlondelCompliant)
        panel = StairDesignerTaskPanel(stair)
        try:
            label = panel.form.findChild(QtGui.QLabel, "treadWidthLabel")
            self.assertEqual(label.text(), "Going")
            self.assertEqual(
                panel.blondel_value.toolTip(),
                "Two risers and one going should add up to 620 to 640 mm",
            )
        finally:
            panel.reject()

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_curved_parts_are_told_when_drawings_are_exported(self):
        from PySide import QtGui

        from stairdesigner import taskpanel_bom
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = self._curved_stair()
        labels = ", ".join(board.Label for board in stair.StringersGroup.Group)
        panel = StairDesignerTaskPanel(stair, active_section="bom")
        told = []

        class Asked:
            kinds = ()

            def __init__(self, *_args):
                pass

            def exec_(self):
                return True

            def settings(self):
                return stair_drawing.DrawingSettings(kinds=self.kinds)

        try:
            with patch.object(taskpanel_bom, "_DrawingSettingsDialog", Asked), patch.object(
                taskpanel_bom, "_store_drawing_settings"
            ), patch.object(
                QtGui.QMessageBox, "information", lambda *args: told.append(args[2])
            ), patch.object(
                QtGui.QFileDialog, "getSaveFileName", lambda *args: ("", "")
            ):
                for kinds in (("Stringer",), ("Riser", "Stringer"), ("Riser",)):
                    Asked.kinds = kinds
                    panel._export_bom_drawings()
        finally:
            panel.reject()
        self.assertEqual(told, [f"Curved parts are not drawn: {labels}"] * 2)

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_scrolling_passes_over_a_number_with_the_focus(self):
        from PySide import QtCore, QtGui

        import FreeCADGui
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        def turn(widget):
            """Turn the wheel over ``widget`` and tell whether it took it."""

            centre = QtCore.QPointF(widget.rect().center())
            event = QtGui.QWheelEvent(
                centre,
                QtCore.QPointF(widget.mapToGlobal(widget.rect().center())),
                QtCore.QPoint(),
                QtCore.QPoint(0, 120),
                QtCore.Qt.NoButton,
                QtCore.Qt.NoModifier,
                QtCore.Qt.NoScrollPhase,
                False,
            )
            QtGui.QApplication.sendEvent(widget, event)
            return event.isAccepted()

        def rest():
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(700, loop.quit)
            loop.exec_()

        # The panel remembers the switch for the next one
        settings = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/BIM")
        switch = "StairDesignerAutoUpdate"
        if switch in settings.GetBools():
            self.addCleanup(settings.SetBool, switch, settings.GetBool(switch))
        else:
            self.addCleanup(settings.RemBool, switch)

        stair = self._stair("Housed stringer")
        for section, name in (
            ("stairs", "floor_height"),
            ("steps", "nosing_top_fillet"),
            ("steps", "step_thickness"),
        ):
            with self.subTest(spin=name):
                panel = StairDesignerTaskPanel(stair, active_section=section)
                panel.auto_update.setChecked(False)
                try:
                    spin = getattr(panel, name)
                    FreeCADGui.getMainWindow().show()
                    panel.form.show()
                    panel.form.activateWindow()
                    rest()
                    spin.setFocus()
                    self.assertTrue(spin.hasFocus())
                    before = spin.value()
                    # The panel is scrolled, which brings the number under the pointer.
                    self.assertFalse(turn(panel.form))
                    self.assertFalse(turn(spin))
                    self.assertEqual(spin.value(), before)
                    # Turned over it on purpose, as in the rest of the program.
                    rest()
                    self.assertTrue(turn(spin))
                    self.assertGreater(spin.value(), before)
                finally:
                    panel.reject()

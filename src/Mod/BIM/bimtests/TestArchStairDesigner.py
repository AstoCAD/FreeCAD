# SPDX-License-Identifier: LGPL-2.1-or-later

"""Tests for the BIM Stair Designer object model."""

from importlib import import_module
import itertools
import math
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import FreeCAD
import Part

from bimtests import TestArchBase
from stairdesigner.geometry_core import (
    BalancedSection,
    distribute_treads,
    straight_stair_metrics,
)
from stairdesigner.geometry_plan import (
    balanced_partition_is_valid,
    balanced_tread_faces,
    corner_post_sections,
    even_walking_line_goings,
    fit_balanced_sections_to_footprint,
    fit_tangent_sections_to_footprint,
    inner_corner_newel_sections,
    make_stair_footprint,
    make_tangent_stair_footprint,
    newel_fan_plan,
    newel_post_plan,
    newel_post_square,
    shift_section_ends,
    tangent_tread_faces,
    walking_line_points,
    walking_line_treads,
)
from stairdesigner.geometry_steps import (
    _section_band_faces,
    make_balanced_concrete_shape,
    make_balanced_riser_shape,
    make_balanced_tread_shape,
)
from stairdesigner.geometry_stringer_path import (
    _circular_stringer_data,
    _stringer_elevations,
    stringer_flight_runs,
)
from stairdesigner.geometry_stringer_shapes import make_housed_stringer_shape
from stairdesigner.geometry_tangent import tangent_flight_sections
from stairdesigner.geometry_winders import balanced_winder_sections
from stairdesigner.object_factory import make_stair, resize_flights
from stairdesigner.object_proxies import ViewProviderComponentGroup
from stairdesigner.object_stair import StairProxy
from stairdesigner.object_utils import (
    _flight_path_specs,
    flight_side_length_difference,
    get_flights,
    sync_all_flight_side_lengths,
)
from stairdesigner.taskpanel_position import (
    _selected_vertices,
    _translated_stair_placement,
)


class TestArchStairDesigner(TestArchBase.TestArchBase):

    def test_inner_winder_stringer_and_newel_joints(self):
        stair = make_stair()
        flight = get_flights(stair)[0]
        stair.Proxy._updating = True
        # Check the plain boards against the steps they would be housing.
        stair.StringerJoinery = False
        stair.FloorHeight = 2800
        stair.NumberOfSteps = 15
        stair.Nosing = 30
        stair.StepRiserOverlap = 10
        stair.RiserThickness = 18
        stair.Proxy._updating = False
        for side in ("Left", "Right"):
            for end_with_riser in (False, True):
                with self.subTest(side=side, end_with_riser=end_with_riser):
                    flight.Proxy._updating = True
                    flight.LeftLength = 3500
                    flight.Width = 1000
                    flight.EntryDirection = "From " + side.lower()
                    flight.ExitDirection = "To " + side.lower()
                    flight.LeftHandrailEnabled = True
                    flight.RightHandrailEnabled = True
                    flight.LeftStringerType = "Housed stringer"
                    flight.RightStringerType = "Housed stringer"
                    flight.Proxy._updating = False
                    stair.Proxy._updating = True
                    stair.EndWithRiser = end_with_riser
                    stair.Proxy._updating = False
                    stair.Proxy.rebuild(stair)
                    self.assertEqual(stair.GeometryStatus, "Balanced entry/exit stair")
                    board = next(p for p in stair.StringersGroup.Group if p.Side == side)
                    board.Shape.check(True)
                    self.assertEqual(len(board.Shape.Solids), 1)
                    # The steps' ends and the board's centre line, within the
                    # stair's width by half a post.
                    y = 965.0 if side == "Left" else 35.0
                    spans = []
                    for x in (1050.0, 1400.0, 1750.0, 2100.0, 2450.0):
                        probe = Part.makeLine(FreeCAD.Vector(x, y, 0), FreeCAD.Vector(x, y, 4000))
                        section = board.Shape.common(probe)
                        self.assertTrue(section.Edges)
                        spans.append((section.BoundBox.ZMin, section.BoundBox.ZMax))
                    # The risers between the newels are balanced too, so the
                    # board follows their varying pitch: it climbs steadily,
                    # never back down.
                    for edge in (0, 1):
                        increments = [b[edge] - a[edge] for a, b in zip(spans, spans[1:])]
                        for increment in increments:
                            self.assertGreater(increment, 0.0)

                    posts = sorted(
                        (
                            p
                            for p in stair.HandrailsGroup.Group
                            if p.Side == side and p.StairDesignerRole == "HandrailPost"
                        ),
                        key=lambda p: p.Shape.BoundBox.XMin,
                    )
                    self.assertEqual(len(posts), 2)
                    self.assertGreaterEqual(
                        posts[-1].Shape.BoundBox.ZMax,
                        stair.FloorHeight.Value + stair.HandrailHeightAboveNosing.Value,
                    )
                    rail = next(
                        p
                        for p in stair.HandrailsGroup.Group
                        if p.Side == side and p.StairDesignerRole == "HandrailTopRail"
                    )
                    rail_tops = []
                    for x in (1250.0, 1750.0, 2250.0):
                        probe = Part.makeLine(FreeCAD.Vector(x, y, 0), FreeCAD.Vector(x, y, 5000))
                        rail_tops.append(rail.Shape.common(probe).BoundBox.ZMax)
                    board_rise = (spans[-1][1] - spans[0][1]) / 1400.0
                    # The straight rail between the newels follows the board's
                    # mean pitch; the board's own pitch varies with the balance.
                    self.assertAlmostEqual(
                        (rail_tops[-1] - rail_tops[0]) / 1000.0, board_rise, delta=0.05
                    )
                    picket_lengths = [
                        p.Shape.BoundBox.ZLength
                        for p in stair.HandrailsGroup.Group
                        if p.Side == side and p.StairDesignerRole == "HandrailPicket"
                    ]
                    self.assertGreater(len(picket_lengths), 2)
                    # So the pickets standing on the board vary a little.
                    self.assertLess(max(picket_lengths) - min(picket_lengths), 75.0)
                    self.assertGreater(
                        posts[-1].Shape.BoundBox.ZMax - rail.Shape.BoundBox.ZMax, 200.0
                    )
                    strip = Part.makeBox(3500, 0.002, 4000, FreeCAD.Vector(0, y - 0.001, 0))
                    treads = sorted(
                        (p for p in stair.StepsGroup.Group if p.StairDesignerRole == "Tread"),
                        key=lambda p: p.Index,
                    )
                    clearances = []
                    for tread in treads[5:10]:
                        # Where the tread meets the board: balanced treads
                        # start earlier on their outer side.
                        x = tread.Shape.common(strip).BoundBox.XMin
                        top = self._top_at(board.Shape, x, y)
                        # Square to the board's edge, at its local pitch.
                        pitch = (self._top_at(board.Shape, x + 10.0, y) - self._top_at(board.Shape, x - 10.0, y)) / 20.0
                        clearance = (top - tread.Shape.BoundBox.ZMax) / math.sqrt(1 + pitch**2)
                        clearances.append(clearance)
                        self.assertGreaterEqual(clearance, board.NosingOffset.Value - 1e-5)
                        self.assertLessEqual(clearance, board.NosingOffset.Value + 20.0)
                    # The board's pitches are fitted over the nosings: the
                    # closest one is within a couple of millimetres.
                    self.assertAlmostEqual(min(clearances), board.NosingOffset.Value, delta=2.0)
                    housing = Part.makeBox(
                        1500, 20, 4000, FreeCAD.Vector(1000, 980 if side == "Left" else 0, 0)
                    )
                    support = board.Shape.multiFuse([p.Shape for p in posts])
                    for tread in treads:
                        exposed = tread.Shape.common(housing).cut(support)
                        self.assertLess(exposed.Volume, 1e-4, f"Exposed tread {tread.Index}")
                    # The first/last winders meet the actual posts. The fans,
                    # wholly at a post on this side, must not emerge beyond
                    # its flight face; a winder leaving the post is housed in
                    # the board, as checked above.
                    def is_fan(tread, post):
                        inner = tread.Shape.common(strip).BoundBox
                        return inner.XLength <= post.Shape.BoundBox.XLength + 0.01

                    for tread in treads[:4]:
                        self.assertGreater(tread.Shape.common(posts[0].Shape).Volume, 1e-5)
                        if is_fan(tread, posts[0]):
                            self.assertLessEqual(
                                tread.Shape.common(strip).BoundBox.XMax,
                                posts[0].Shape.BoundBox.XMax + 0.01,
                            )
                    for tread in treads[-4:]:
                        self.assertGreater(tread.Shape.common(posts[-1].Shape).Volume, 1e-5)
                        if is_fan(tread, posts[-1]):
                            self.assertGreaterEqual(
                                tread.Shape.common(strip).BoundBox.XMin,
                                posts[-1].Shape.BoundBox.XMin - 0.01,
                            )

    def test_newel_stringer_custom_width_is_preserved(self):
        stair = make_stair()
        flight = get_flights(stair)[0]
        flight.Proxy._updating = True
        flight.EntryDirection = "From left"
        flight.ExitDirection = "To left"
        flight.LeftStringerType = "Housed stringer"
        flight.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        board = next(p for p in stair.StringersGroup.Group if p.Side == "Left")
        stair.StringerCustomWidth = True
        stair.StringerWidth = 270
        stair.Proxy.rebuild(stair)
        self.assertAlmostEqual(board.Width.Value, 270)
        board.OverrideWidth = True
        board.Width = 310
        stair.StringerCustomWidth = False
        stair.Proxy.rebuild(stair)
        self.assertAlmostEqual(board.Width.Value, 310)

    def test_fair_curve_bridges_short_hollows_and_clears_every_pin(self):
        from stairdesigner.geometry_fairing import FairCurve, Pin, fair_curve

        # Pins on one pitch: the batten lies straight on them.
        straight = fair_curve([Pin(u, 0.5 * u) for u in (0.0, 250.0, 500.0, 750.0)], 400.0)
        self.assertTrue(straight.is_straight())
        self.assertAlmostEqual(straight.value(600.0), 300.0, places=6)
        self.assertAlmostEqual(straight.value(-100.0), -50.0, places=6)

        # One pin 30 mm low between its neighbours: the batten bridges the
        # hollow instead of dipping into it, and never passes under a pin.
        pins = [Pin(u, 0.5 * u - (30.0 if u == 500.0 else 0.0)) for u in range(0, 1001, 250)]
        bridged = fair_curve(pins, 400.0)
        for pin in pins:
            self.assertGreaterEqual(bridged.value(pin.u), pin.value - 1e-6)
        self.assertGreater(bridged.value(500.0), 0.5 * 500.0 - 10.0)
        # A hollow several stiffness lengths long is followed.
        long_pins = [
            Pin(u, 0.5 * u - 30.0 * max(0.0, 1.0 - abs(u - 2500.0) / 1500.0))
            for u in range(0, 5001, 250)
        ]
        followed = fair_curve(long_pins, 400.0)
        self.assertLess(followed.value(2500.0), 0.5 * 2500.0 - 25.0)

        # A clamped end arrives at its level with no pitch, and runs on level.
        clamped = fair_curve(pins, 400.0, end_slope=0.0, end_value=520.0)
        self.assertAlmostEqual(clamped.value(1000.0), 520.0, places=6)
        self.assertAlmostEqual(clamped.slope(1000.0), 0.0, places=9)
        self.assertAlmostEqual(clamped.value(1040.0), 520.0, places=6)
        for pin in pins[:-1]:
            self.assertGreaterEqual(clamped.value(pin.u), pin.value - 1e-6)

        # The curve has no kink: its pitch is continuous across every knot.
        for knot in bridged.knots[1:-1]:
            self.assertAlmostEqual(
                bridged.slope(knot - 1e-6), bridged.slope(knot + 1e-6), places=5
            )
        spline = FairCurve.through([(0.0, 0.0), (100.0, 10.0), (200.0, 40.0)], 0.0, 0.5)
        self.assertAlmostEqual(spline.slope(0.0), 0.0, places=9)
        self.assertAlmostEqual(spline.slope(200.0), 0.5, places=9)
        self.assertAlmostEqual(spline.value(100.0), 10.0, places=9)
        # One pin alone does not place a batten.
        with self.assertRaises(ValueError):
            fair_curve([Pin(0.0, 10.0), Pin(500.0, 0.0, False, 0.0)], 400.0)

    def test_winder_board_profile_is_one_fair_curve_per_edge(self):
        from stairdesigner.geometry_stringer_path import EdgeBlock, make_stringer_profile_face

        # Nosings as winders space them along a wall board: flat around the
        # corners, steep between them.
        parameters = [0.0, 420.0, 740.0, 1000.0, 1225.0, 1455.0, 1885.0, 2180.0]
        tops = [697.0, 867.0, 1082.0, 1295.0, 1505.0, 1701.0, 1900.0, 2001.0]
        supports = [
            (453.0, 582.0),
            (762.0, 789.0),
            (1018.0, 996.0),
            (1244.0, 1204.0),
            (1474.0, 1411.0),
            (1909.0, 1618.0),
        ]

        def edges_at(face, u):
            probe = Part.makeLine(FreeCAD.Vector(u, 0.0, -1000.0), FreeCAD.Vector(u, 0.0, 5000.0))
            crossing = face.common(probe).BoundBox
            return crossing.ZMin, crossing.ZMax

        def check(face, levelled):
            self.assertTrue(face.isValid())
            kinds = [edge.Curve.TypeId for edge in face.OuterWire.Edges]
            # One spline for the upper edge and one for the lower edge; the
            # rest are the plumb ends and the level runs into the blocks.
            self.assertEqual(kinds.count("Part::GeomBSplineCurve"), 2, kinds)
            self.assertNotIn("Part::GeomCircle", kinds)
            for u, top in zip(parameters, tops):
                self.assertGreaterEqual(edges_at(face, min(max(u, 0.5), 2179.5))[1], top - 0.5, u)
            for u, z in supports:
                # 50 mm square to the board is more than that plumb.
                self.assertLessEqual(edges_at(face, u)[0], z - 50.0 + 1e-3, u)
            stations = [5.0 + 10.0 * index for index in range(218)]
            for edge in (0, 1):
                heights = [edges_at(face, u)[edge] for u in stations]
                bends = [
                    abs(a - 2.0 * b + c) for a, b, c in zip(heights, heights[1:], heights[2:])
                ]
                # No kink anywhere: over 10 mm the edge never turns as
                # sharply as a 100 mm radius would.
                self.assertLess(max(bends), 1.0, edge)
                # The stair only climbs, and so do both edges.
                self.assertTrue(
                    all(b >= a - 1e-6 for a, b in zip(heights, heights[1:])), edge
                )
                if levelled:
                    self.assertAlmostEqual(heights[0], heights[1], places=3)

        check(make_stringer_profile_face((0.0, 0.0), (1.0, 0.0), parameters, tops, 235.0, supports=supports), False)
        blocked = make_stringer_profile_face(
            (0.0, 0.0),
            (1.0, 0.0),
            parameters,
            tops,
            235.0,
            supports=supports,
            start_block=EdgeBlock(27.0, 705.0, 360.0),
            end_block=EdgeBlock(2140.0, 2010.0, 1660.0),
        )
        check(blocked, True)
        # The edges reach the blocks' levels and run level through them.
        for u, (bottom, top) in ((10.0, (360.0, 705.0)), (2160.0, (1660.0, 2010.0))):
            found = edges_at(blocked, u)
            self.assertAlmostEqual(found[0], bottom, places=3)
            self.assertAlmostEqual(found[1], top, places=3)

        # Along a straight flight the edges stay straight lines.
        regular = make_stringer_profile_face(
            (0.0, 0.0), (1.0, 0.0), [250.0 * index for index in range(8)],
            [300.0 + 180.0 * index for index in range(8)], 280.0,
        )
        self.assertTrue(
            all(edge.Curve.TypeId == "Part::GeomLine" for edge in regular.OuterWire.Edges)
        )

    def test_corner_blocks_keep_the_housings_inside_the_wall_boards(self):
        # Winders spanning a corner house a tread low beside the block. The
        # block's underside may not stand above that housing, nor a ramp up
        # to it cut the tread's end out of the board.
        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        # A first flight wider than the second, with little timber asked
        # under the steps: the third tread then reaches far along the first
        # wall board, 100 mm below where a block halfway between the two
        # boards' undersides would put its lower edge.
        stair.Proxy._updating = True
        stair.StringerJoinery = False
        stair.WalkingLineOffset = 500.0
        stair.StringerUndersideOffset = 15.0
        stair.StringerNosingOffset = 20.0
        stair.Proxy._updating = False
        for flight, width, (left, right) in zip(
            flights, (850.0, 700.0), ((855.0, 155.0), (2240.0, 1390.0))
        ):
            flight.Proxy._updating = True
            flight.Width = width
            flight.LeftLength = left
            flight.RightLength = right
            flight.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
        timber = stair.StringerUndersideOffset.Value
        treads = [
            part.Shape for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"
        ]
        checked = 0
        for board in stair.StringersGroup.Group:
            if board.Side != "Left":
                continue
            bounds = board.Shape.BoundBox
            slab = Part.makeBox(
                bounds.XLength,
                bounds.YLength,
                stair.FloorHeight.Value + 1000.0,
                FreeCAD.Vector(bounds.XMin, bounds.YMin, 0.0),
            )
            for tread in treads:
                housed = tread.common(slab)
                if housed.Volume < 1.0:
                    continue
                lowest = min(vertex.Point.z for vertex in housed.Vertexes)
                if lowest < 1.0:
                    continue
                centre = housed.BoundBox.Center
                for vertex in housed.Vertexes:
                    point = vertex.Point
                    if point.z > lowest + 1e-6:
                        continue
                    # Just inside the housing, off its faces.
                    inside = point + (FreeCAD.Vector(centre.x, centre.y, point.z) - point).normalize()
                    bottom = self._bottom_at(board.Shape, inside.x, inside.y)
                    if bottom is None:
                        continue
                    self.assertLessEqual(bottom, point.z - timber + 0.5, (board.Label, point))
                    checked += 1
        self.assertGreater(checked, 8)

    def test_deferred_rebuilds_wait_for_regenerate(self):
        # The task panel's manual mode: changes only mark the stair until it
        # is regenerated.
        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)

        def top():
            return max(part.Shape.BoundBox.ZMax for part in stair.StepsGroup.Group)

        before = top()
        stair.Proxy.defer_rebuilds(stair, True)
        stair.FloorHeight = stair.FloorHeight.Value + 220.0
        self.document.recompute()
        self.assertAlmostEqual(top(), before, places=6)
        self.assertTrue(stair.Proxy.rebuild_pending())
        stair.Proxy.regenerate(stair)
        self.assertFalse(stair.Proxy.rebuild_pending())
        raised = top()
        self.assertGreater(raised, before + 100.0)
        # Still deferred after a regeneration; ending it rebuilds what waits.
        stair.FloorHeight = stair.FloorHeight.Value - 220.0
        self.assertAlmostEqual(top(), raised, places=6)
        stair.Proxy.defer_rebuilds(stair, False)
        self.assertFalse(stair.Proxy.rebuild_pending())
        self.assertAlmostEqual(top(), before, places=6)

    def test_aborted_deferred_changes_leave_no_pending_rebuild(self):
        # Cancelling the task panel in manual mode aborts its transaction,
        # which restores the inputs: no rebuild waits for the next session.
        stair = make_stair(floor_height=600.0, flight_length=800.0, width=700.0, steps=3)
        self.document.recompute()
        height = stair.FloorHeight.Value
        self.document.UndoMode = 1
        self.document.openTransaction("Edit Stair")
        stair.Proxy.defer_rebuilds(stair, True)
        stair.FloorHeight = height + 220.0
        self.assertTrue(stair.Proxy.rebuild_pending())
        stair.Proxy.end_deferral(discard=True)
        self.document.abortTransaction()
        self.document.recompute()
        self.assertAlmostEqual(stair.FloorHeight.Value, height, places=6)
        self.assertFalse(stair.Proxy.rebuild_pending())
        # Closing without aborting keeps the pending rebuild.
        stair.Proxy.defer_rebuilds(stair, True)
        stair.FloorHeight = height + 220.0
        stair.Proxy.end_deferral()
        self.assertTrue(stair.Proxy.rebuild_pending())

    def test_exit_width_sets_where_a_turned_exit_opens(self):
        # The second flight exits to the right, onto its inner side, x = 110,
        # which ends at y = -1540. The last riser runs along that side from
        # the exit newel, the flight width before its end by default. The
        # last tread reaches the floor there, beyond the board.
        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        last = flights[-1]
        self.assertIn("ExitWidth", last.PropertiesList)
        self.assertEqual(last.ExitWidth.Value, 0.0)

        def newel_y():
            tread = max(
                (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
                key=lambda part: part.Shape.BoundBox.ZMax,
            )
            return max(
                vertex.Point.y
                for vertex in tread.Shape.Vertexes
                if vertex.Point.x < 110.0 + 1e-6
            )

        self.assertAlmostEqual(newel_y(), -1540.0 + last.Width.Value, places=3)
        last.ExitWidth = 500.0
        self.document.recompute()
        self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
        self.assertAlmostEqual(newel_y(), -1540.0 + 500.0, places=3)
        for part in stair.StepsGroup.Group + stair.StringersGroup.Group:
            self.assertTrue(part.Shape.isValid(), part.Label)

    def test_steps_are_housed_into_the_newel_posts(self):
        # The treads around a newel end in it at the housing depth, as in a
        # board: none passes through the post, and its fan treads meet it.
        stair, _flights = self._short_inner_side_stair("Housed stringer")
        depth = stair.StringerStepOverlap.Value
        posts = [
            part
            for part in stair.HandrailsGroup.Group
            # The newels on the inner side of the turns: at the corner between
            # the flights and at the exit turning to the right.
            if part.StairDesignerRole == "HandrailPost"
            and part.Side == "Right"
            and part.Shape.BoundBox.ZMin < stair.FloorHeight.Value - 1.0
        ]
        treads = [part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"]
        self.assertTrue(posts)
        newels = 0
        for post in posts:
            box = post.Shape.BoundBox
            core = Part.makeBox(
                box.XLength - 2.0 * depth,
                box.YLength - 2.0 * depth,
                box.ZLength,
                FreeCAD.Vector(box.XMin + depth, box.YMin + depth, box.ZMin),
            )
            meeting = 0
            for tread in treads:
                # The joinery has housed the tread into the post: no part of
                # the tread is left in its core.
                self.assertLess(tread.Shape.common(core).Volume, 1.0, f"{tread.Label} in {post.Label}")
                outline = Part.makeBox(
                    box.XLength + 0.2,
                    box.YLength + 0.2,
                    box.ZLength,
                    FreeCAD.Vector(box.XMin - 0.1, box.YMin - 0.1, box.ZMin),
                )
                meeting += tread.Shape.common(outline).Volume > 1e-3
            newels += meeting >= 2
        self.assertEqual(newels, len(posts))

    def test_winders_end_at_the_newel_or_clear_of_it(self):
        # A wide short first flight turning into a narrower one that exits to
        # the side. Around the inner corner's newel and the exit's, centred
        # on their corners, a riser ends at the corner (inside the post),
        # against the post's face just past it, or a post's size away.
        from stairdesigner.geometry_plan import _boundary_data

        specs = [(505.0, 800.0, 0.0), (1800.0, 650.0, -90.0)]
        sections, _going = balanced_winder_sections(
            specs,
            11,
            1.0,
            ["Herse balancing"],
            exit_direction="To right",
            winding_parameters=[(50.0, 50.0)],
            nosing=30.0,
            walking_line_offset=300.0,
            exit_width=800.0,
        )
        footprint = make_stair_footprint(specs)
        fitted = fit_balanced_sections_to_footprint(sections, footprint)
        fans = corner_post_sections(fitted, "Straight", "To right", sections, 70.0)
        fans = inner_corner_newel_sections(fans, footprint, 70.0)
        self.assertTrue(
            balanced_partition_is_valid(balanced_tread_faces(fans, footprint), footprint, 11)
        )
        boundary = _boundary_data(footprint)
        vertices = boundary["vertices"]
        orientation = 1.0 if boundary["signed_area"] > 0.0 else -1.0
        newels = [fans[-1].right]
        for index, corner in enumerate(vertices):
            previous, following = vertices[index - 1], vertices[(index + 1) % len(vertices)]
            turn = (corner[0] - previous[0]) * (following[1] - corner[1]) - (
                corner[1] - previous[1]
            ) * (following[0] - corner[0])
            if turn * orientation < -1e-7:
                newels.append(corner)
        self.assertGreaterEqual(len(newels), 2)
        at_faces = 0
        for newel in newels:
            for section in fans[1:-1]:
                for end in (section.left, section.right):
                    distance = math.dist(end, newel)
                    if distance < 70.0 - 1e-6:
                        self.assertTrue(
                            distance < 1e-6 or abs(distance - 35.0) < 1e-6,
                            f"riser ends {distance:.1f} mm from the newel at {newel}",
                        )
                        at_faces += abs(distance - 35.0) < 1e-6
        # Here a riser balanced to meet the second flight's side 52 mm past
        # the inner corner, clear of the post, ends against its face rather
        # than being pulled through the post to its centre.
        self.assertGreater(at_faces, 0)

    def test_treads_turning_about_a_newel_keep_their_walking_line_going(self):
        # The same stair: an 800 mm exit opening beside a 650 mm flight.
        # Pulled onto the newel, the risers no longer cross the walking line
        # at their stations; about the newel, they keep their end on the post
        # and cross the walking line, round the newel, at equal goings.
        specs = [(505.0, 800.0, 0.0), (1800.0, 650.0, -90.0)]
        sections, _going = balanced_winder_sections(
            specs,
            11,
            1.0,
            ["Herse balancing"],
            exit_direction="To right",
            winding_parameters=[(50.0, 50.0)],
            nosing=30.0,
            walking_line_offset=300.0,
            exit_width=800.0,
        )
        footprint = make_stair_footprint(specs)
        fitted = fit_balanced_sections_to_footprint(sections, footprint)
        pinned = corner_post_sections(fitted, "Straight", "To right", sections, 70.0)
        pinned = inner_corner_newel_sections(pinned, footprint, 70.0)
        fans, steps, _notched = newel_fan_plan(
            pinned,
            footprint,
            "Straight",
            "To right",
            70.0,
            walking_line=([800.0, 650.0], 300.0),
        )
        self.assertIsNone(steps)
        faces = balanced_tread_faces(fans, footprint)
        self.assertTrue(balanced_partition_is_valid(faces, footprint, 11))
        newel = pinned[-1].right
        moved = [
            index
            for index, (before, after) in enumerate(zip(pinned, fans))
            if before is not after
        ]
        self.assertTrue(moved)
        for index in moved:
            # The newel end stays; only the outer end moves.
            self.assertEqual(fans[index].right, pinned[index].right)
        around_exit = [
            index
            for index in range(1, len(fans) - 1)
            if math.dist(fans[index].right, newel) < 35.0 + 1e-6
        ]
        self.assertGreaterEqual(len(around_exit), 2)
        # The treads wholly about the newel, to the exit; the one from the
        # last riser housed in the board keeps the walking line's place.
        self.assertEqual(fans[around_exit[0]].left, pinned[around_exit[0]].left)
        # The walking line runs round the newel 300 mm from the outer side.
        radius = 650.0 - 300.0

        def crossing(section):
            fixed, outer = section.right, section.left
            dx, dy = outer[0] - fixed[0], outer[1] - fixed[1]
            length = math.hypot(dx, dy)
            dx, dy = dx / length, dy / length
            px, py = fixed[0] - newel[0], fixed[1] - newel[1]
            b = px * dx + py * dy
            t = -b + math.sqrt(b * b - (px * px + py * py - radius * radius))
            return (fixed[0] + dx * t, fixed[1] + dy * t)

        def goings(sections):
            points = [crossing(sections[index]) for index in range(around_exit[0], len(sections))]
            return [math.dist(a, b) for a, b in zip(points, points[1:])]

        before = goings(pinned)
        after = goings(fans)
        self.assertGreater(max(before) / min(before), 1.2)
        self.assertLess(max(after) / min(after), 1.001)

    def test_risers_spread_along_the_newel_post(self):
        # About the exit newel, the risers end apart along the post's faces
        # in the stair, in order; the last tread opens beside the post onto
        # the floor and takes no share of it, so the riser before it ends
        # where the post meets the exit, with the exit line.
        specs = [(505.0, 800.0, 0.0), (1800.0, 650.0, -90.0)]
        sections, _going = balanced_winder_sections(
            specs,
            11,
            1.0,
            ["Herse balancing"],
            exit_direction="To right",
            winding_parameters=[(50.0, 50.0)],
            nosing=30.0,
            walking_line_offset=300.0,
            exit_width=800.0,
        )
        footprint = make_stair_footprint(specs)
        fitted = fit_balanced_sections_to_footprint(sections, footprint)
        pinned = corner_post_sections(fitted, "Straight", "To right", sections, 70.0)
        pinned = inner_corner_newel_sections(pinned, footprint, 70.0)
        corner = pinned[-1].right
        square = newel_post_square(corner, (1.0, 0.0), 30.0)
        post = newel_post_square(corner, (1.0, 0.0), 70.0)
        steps, notched = newel_post_plan(pinned, footprint, [square], [post])
        self.assertIsNot(steps, pinned)
        on_post = [index for index, section in enumerate(steps) if "right" in section.post_ends]
        inner = [index for index in on_post if 0 < index < len(steps) - 1]
        self.assertGreaterEqual(len(inner), 2)
        ends = [steps[index].right for index in inner]
        self.assertEqual(len({(round(x, 6), round(y, 6)) for x, y in ends}), len(ends))
        self.assertLess(math.dist(steps[inner[-1]].right, steps[-1].right), 1e-6)
        self.assertTrue(
            balanced_partition_is_valid(
                balanced_tread_faces(steps, notched), notched, len(steps) - 1
            )
        )

    def test_side_offset_moves_one_step_front_along_its_side(self):
        specs = [(505.0, 800.0, 0.0), (1800.0, 650.0, -90.0)]
        sections, _going = balanced_winder_sections(
            specs, 11, 1.0, ["Herse balancing"], walking_line_offset=300.0
        )
        footprint = make_stair_footprint(specs)
        fitted = fit_balanced_sections_to_footprint(sections, footprint)
        offsets = [(0.0, 0.0)] * len(fitted)
        offsets[7] = (-10.0, 0.0)
        shifted = shift_section_ends(fitted, footprint, offsets)
        self.assertIsNotNone(shifted)
        for index, (before, after) in enumerate(zip(fitted, shifted)):
            if index == 7:
                self.assertAlmostEqual(math.dist(before.left, after.left), 10.0, places=6)
                self.assertEqual(after.right, before.right)
                # Down the stair: toward the previous front on that side.
                self.assertLess(
                    math.dist(after.left, fitted[6].left), math.dist(before.left, fitted[6].left)
                )
            else:
                self.assertIs(after, before)
        # A shift past the next front would cross it.
        offsets[7] = (1000.0, 0.0)
        self.assertIsNone(shift_section_ends(fitted, footprint, offsets))

        # Through the stair: a step's own offset moves only the steps beside
        # that front.
        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        treads = {
            part.Index: part
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == "Tread"
        }
        self.assertIn("LeftOffset", treads[6].PropertiesList)
        before = {index: part.Shape.copy() for index, part in treads.items()}
        treads[6].LeftOffset = -10.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        changed = {
            index
            for index, part in treads.items()
            if abs(part.Shape.Volume - before[index].Volume) > 1e-3
            or part.Shape.BoundBox.Center.distanceToPoint(before[index].BoundBox.Center) > 1e-6
        }
        self.assertTrue(changed)
        self.assertTrue(changed <= {5, 6}, changed)

        # At a turned exit the last step runs on beyond the board to the
        # floor: the riser before it, ending on the newel, can move along
        # the newel out past the board.
        stair, _flights = self._short_inner_side_stair("Housed stringer")
        treads = {
            part.Index: part
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == "Tread"
        }
        last = max(treads)
        before = {index: part.Shape.copy() for index, part in treads.items()}
        treads[last].RightOffset = 15.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        changed = {
            index
            for index, part in treads.items()
            if abs(part.Shape.Volume - before[index].Volume) > 1e-3
        }
        self.assertTrue(changed)
        self.assertTrue(changed <= {last - 1, last}, changed)
        self.assertLess(treads[last].Shape.Volume, before[last].Volume)
        self.assertTrue(treads[last].Shape.isValid())

    def test_walking_line_gives_each_step_its_going(self):
        # The stair keeps, step by step, its stretch of the walking line at
        # the step's top and the step's going along it, for the view.
        stair, _flights = self._short_inner_side_stair("Housed stringer")
        treads = sorted(
            (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
            key=lambda part: part.Index,
        )
        counts = list(stair.WalkingLineCounts)
        goings = list(stair.WalkingLineGoings)
        points = list(stair.WalkingLinePoints)
        self.assertEqual(len(counts), len(treads))
        self.assertEqual(len(goings), len(treads))
        self.assertEqual(sum(counts), len(points))
        inverse = stair.getGlobalPlacement().inverse().toMatrix()
        start = 0
        for tread, count, going in zip(treads, counts, goings):
            stretch = points[start : start + count]
            start += count
            self.assertGreaterEqual(count, 2, tread.Label)
            length = sum((b - a).Length for a, b in zip(stretch, stretch[1:]))
            self.assertAlmostEqual(length, going, delta=1e-6)
            self.assertGreater(going, 100.0)
            top = tread.Shape.copy()
            top.transformShape(inverse)
            for point in stretch:
                self.assertAlmostEqual(point.z, top.BoundBox.ZMax, places=3)
        # The treads sharing the turn about the inner corner's newel share
        # its walking line evenly.
        self.assertAlmostEqual(goings[0], goings[1], delta=0.1)

    def test_even_walking_line_centres_a_wide_exit_and_opens_treads_outward(self):
        # A turn about two newels into a second flight whose last steps turn
        # on to an exit wider than the flight: the plan the balancing gives
        # the even pass on a 795 then 645 wide stair.
        newels = [
            [(175.0, -525.0), (175.0, -555.0), (205.0, -555.0), (205.0, -525.0)],
            [(205.0, 50.0), (175.0, 50.0), (175.0, 20.0), (205.0, 20.0)],
        ]
        plan = [
            ((0.0, 830.0), (0.0, 35.0), 0, 0.0),
            ((285.6, 830.0), (96.3, 35.0), 0, 184.4),
            ((746.8, 830.0), (118.5, 35.0), 0, 368.9),
            ((835.0, 389.4), (205.0, 50.0), 1, 553.3),
            ((835.0, 70.6), (190.0, -66.5), 1, 737.7),
            ((835.0, -179.7), (190.0, -196.3), 1, 922.1),
            ((835.0, -395.2), (190.0, -357.3), 1, 1106.6),
            ((835.0, -627.2), (205.0, -530.0), 1, 1291.0),
            ((835.0, -1036.8), (205.0, -550.0), 1, 1475.4),
            ((594.5, -1370.0), (190.0, -555.0), 1, 1659.8),
            ((155.0, -1370.0), (155.0, -555.0), 1, 1844.3),
        ]
        sections = []
        for left, right, flight, station in plan:
            width = math.dist(left, right)
            sections.append(
                BalancedSection(
                    center=((left[0] + right[0]) / 2.0, (left[1] + right[1]) / 2.0),
                    tangent=((left[1] - right[1]) / width, (right[0] - left[0]) / width),
                    left=left,
                    right=right,
                    station=station,
                    width=width,
                    flight_index=flight,
                )
            )

        def face(points):
            return Part.Face(
                Part.makePolygon([FreeCAD.Vector(x, y, 0.0) for x, y in points + points[:1]])
            )

        footprint = face(
            [
                (175.0, 35.0), (0.0, 35.0), (0.0, 830.0), (835.0, 830.0), (835.0, -1370.0),
                (155.0, -1370.0), (155.0, -555.0), (205.0, -555.0), (205.0, -525.0),
                (190.0, -525.0), (190.0, 20.0), (205.0, 20.0), (205.0, 50.0), (175.0, 50.0),
            ]
        )
        outline = face(
            [(0.0, 830.0), (835.0, 830.0), (835.0, -1370.0), (190.0, -1370.0), (190.0, 35.0), (0.0, 35.0)]
        )
        widths = [795.0, 645.0]
        line = walking_line_points(sections, newels, widths, 500.0)
        # In the middle of the steps: of the entry's 795, and of the exit's
        # 815 from the newel's face to the wall, not of the flight's 645.
        self.assertAlmostEqual(line[0][1], (35.0 + 830.0) / 2.0, delta=0.5)
        self.assertAlmostEqual(line[-1][1], (-555.0 - 1370.0) / 2.0, delta=0.5)

        for offset in (300.0, 500.0):
            even = even_walking_line_goings(
                sections, footprint, newels, widths, offset, 70.0, outline
            )
            self.assertIsNotNone(even, offset)
            goings = [going for _points, going in walking_line_treads(even, newels, widths, offset)]
            for going in goings:
                self.assertAlmostEqual(going, goings[0], delta=0.5)
            # No tread is wider on the inner side, the right, than on the
            # outer: the risers next to one turned about a newel turn with it.
            for index, (a, b) in enumerate(zip(even, even[1:])):
                self.assertGreaterEqual(
                    math.dist(a.left, b.left), math.dist(a.right, b.right) - 1e-6, (offset, index)
                )

    def test_even_walking_line_leaves_a_landing_its_risers(self):
        # A turn's landing takes its corner whole, between two risers square
        # to their flights: it has no going to share along the walking line.
        # Moved as the other risers are, its two made winders of it.
        specs = [(1600.0, 800.0, 0.0), (1600.0, 800.0, 90.0)]
        sections, _going = balanced_winder_sections(
            specs, 9, 1.0, ["Landing"], walking_line_offset=500.0
        )
        footprint = make_stair_footprint(specs)
        sections = fit_balanced_sections_to_footprint(sections, footprint)
        landing = next(index for index, section in enumerate(sections) if section.landing_to_next)
        # A newel's size about the turn's inner corner, as a wooden stair has.
        newel = newel_post_square((1200.0, 800.0), (1.0, 0.0), 70.0)
        even = even_walking_line_goings(sections, footprint, [newel], [800.0, 800.0], 500.0, 70.0)
        # Without an even plan, the stair keeps the one it had.
        kept = sections if even is None else even
        for index in (landing, landing + 1):
            for side in ("left", "right"):
                moved = math.dist(getattr(kept[index], side), getattr(sections[index], side))
                self.assertAlmostEqual(moved, 0.0, places=6, msg=(index, side))

    def test_landing_turn_keeps_its_landing_with_an_angled_start(self):
        # A flight 1400 long turned on a landing off one 3000 long, both 800
        # wide: the landing is one tread over the corner's whole square.
        # Angling the first flight's start by 30 degrees moves it along with
        # the turn and leaves it whole, with boards beside the steps or not.
        def treads(stair):
            return [part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"]

        def landing_tread(stair):
            return max(treads(stair), key=lambda part: part.Shape.Volume)

        for stringers in ("None", "Housed stringer"):
            with self.subTest(stringers=stringers):
                stair = make_stair(flight_length=3000.0, width=800.0, stair_type="Wood")
                stair.Proxy._updating = True
                try:
                    flights = resize_flights(stair, 2, length=3000.0, width=800.0)
                    for flight in flights:
                        flight.LeftStringerType = stringers
                        flight.RightStringerType = stringers
                    flights[1].TurnType = "Landing"
                    flights[0].LeftLength = 3000.0
                    flights[1].LeftLength = 1400.0
                finally:
                    stair.Proxy._updating = False
                stair.Proxy.rebuild(stair, allow_structure_changes=True)
                self.document.recompute()

                # The steps' width, as the second flight's treads span it.
                width = min(
                    part.Shape.BoundBox.XLength for part in treads(stair) if part.FlightIndex == 2
                )
                square = width * width * stair.StepThickness.Value
                before = landing_tread(stair).Shape.copy()
                self.assertGreaterEqual(before.Volume, square)

                flights[0].StartAngle = 30.0
                self.document.recompute()

                self.assertEqual(str(flights[1].TurnType), "Landing")
                self.assertEqual(stair.GeometryStatus, "Multi-flight stair with landing")
                after = landing_tread(stair).Shape
                self.assertTrue(after.isValid())
                self.assertAlmostEqual(after.Volume, before.Volume, delta=1.0)
                for name in ("XLength", "YLength", "YMin"):
                    self.assertAlmostEqual(
                        getattr(after.BoundBox, name),
                        getattr(before.BoundBox, name),
                        places=3,
                        msg=name,
                    )
                # The angled start keeps the flight's left side and lengthens
                # its right: the turn moves along by half of that, as the
                # flight's middle does.
                self.assertAlmostEqual(
                    after.BoundBox.XMin - before.BoundBox.XMin,
                    400.0 * math.tan(math.radians(30.0)),
                    places=3,
                )

    def _plan_points(self, shape):
        return [
            vertex.Point
            for face in shape.Faces
            if abs(face.normalAt(0, 0).z) > 1e-3
            for vertex in face.Vertexes
        ]

    def test_stair_width_holds_its_stringers_and_posts(self):
        # A flight's width is the opening the stair stands in: its housed
        # boards and handrail posts stand within it, and its steps are
        # narrower by the room they take on each side.
        stair = make_stair(
            floor_height=2800.0,
            flight_length=3000.0,
            width=900.0,
            steps=15,
            stair_type="Wood",
        )
        flight = get_flights(stair)[0]
        flight.Proxy._updating = True
        for side in ("Left", "Right"):
            setattr(flight, f"{side}StringerType", "Housed stringer")
        flight.LeftHandrailEnabled = False
        flight.RightHandrailEnabled = True
        flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        self.assertEqual(stair.GeometryStatus, "Straight flight")
        inverse = stair.getGlobalPlacement().inverse()

        def local(shape):
            shape = shape.copy()
            shape.transformShape(inverse.toMatrix())
            return shape.BoundBox

        # A housed board stands out its thickness less its housing (20), a
        # post half its size from the board's centre line (35).
        for part in stair.StepsGroup.Group:
            if part.StairDesignerRole == "Tread":
                box = local(part.Shape)
                self.assertAlmostEqual(box.YMin, 35.0, places=3)
                self.assertAlmostEqual(box.YMax, 880.0, places=3)
        parts = list(stair.StringersGroup.Group) + [
            part for part in stair.HandrailsGroup.Group if part.StairDesignerRole == "HandrailPost"
        ]
        self.assertTrue(any(part.StairDesignerRole == "HandrailPost" for part in parts))
        for part in parts:
            box = local(part.Shape)
            self.assertGreaterEqual(box.YMin, -1e-6, part.Label)
            self.assertLessEqual(box.YMax, 900.0 + 1e-6, part.Label)

        # Turning flights, with a newel at the inner corner and at the turned
        # exit: the boards and posts stay within the stair's outline.
        stair, flights = self._short_inner_side_stair("Housed stringer")
        # The boards run on below the first step, before the entry, and the
        # one across the top under the floor, past the exit.
        outline = make_stair_footprint(
            [(460.0, 700.0, 0.0), (1890.0, 700.0, -90.0)]
        ).fuse(
            [
                Part.makePlane(500.0, 700.0, FreeCAD.Vector(-500.0, 0.0, 0.0)),
                Part.makePlane(310.0, 700.0, FreeCAD.Vector(-200.0, -1540.0, 0.0)),
            ]
        )
        outline.Placement = stair.getGlobalPlacement()
        parts = list(stair.StringersGroup.Group) + [
            part for part in stair.HandrailsGroup.Group if part.StairDesignerRole == "HandrailPost"
        ]
        self.assertTrue(any(part.StairDesignerRole == "HandrailPost" for part in parts))
        for part in parts:
            for point in self._plan_points(part.Shape):
                point = FreeCAD.Vector(point.x, point.y, outline.BoundBox.ZMin)
                self.assertTrue(outline.isInside(point, 1e-3, True), (part.Label, point))
        # The last step still reaches the floor along the turned exit.
        exit_line = max(
            (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
            key=lambda part: part.Index,
        )
        local_box = exit_line.Shape.copy()
        local_box.transformShape(stair.getGlobalPlacement().inverse().toMatrix())
        self.assertLessEqual(local_box.BoundBox.XMin, 110.0 + 1e-3)

    def test_turned_exit_balances_like_a_turn_between_flights(self):
        # A short first flight turning into a second one that exits to the
        # side, as in a quarter-turn stair arriving beside a landing newel.
        specs = [(460.0, 700.0, 0.0), (1850.0, 700.0, -90.0)]
        sections, _going = balanced_winder_sections(
            specs,
            10,
            1.0,
            ["Herse balancing"],
            exit_direction="To right",
            winding_parameters=[(50.0, 50.0)],
            nosing=30.0,
            walking_line_offset=300.0,
        )
        footprint = make_stair_footprint(specs)
        fitted = fit_balanced_sections_to_footprint(sections, footprint)
        fans = corner_post_sections(fitted, "Straight", "To right", sections, 70.0)
        fans = inner_corner_newel_sections(fans, footprint, 70.0)
        faces = balanced_tread_faces(fans, footprint)
        self.assertTrue(balanced_partition_is_valid(faces, footprint, 10))
        # The exit's turn spreads over the second flight as the corner's does:
        # at most one of its risers stays square to it.
        second = [section for section in fans[1:-1] if section.flight_index == 1]
        square = [section for section in second if abs(section.tangent[0]) < math.sin(math.radians(1.0))]
        self.assertLessEqual(len(square), 1)
        # Its inner side, x = 110 here, narrows towards the exit newel.
        newel = fans[-1].right
        landings = sorted(
            {round(section.right[1], 6) for section in second if abs(section.right[0] - newel[0]) < 1e-6}
            - {round(newel[1], 6)},
            reverse=True,
        )
        goings = [first - second for first, second in zip(landings, landings[1:] + [newel[1]])]
        self.assertGreaterEqual(len(goings), 3)
        for nearer, farther in zip(goings[-3:][1:], goings[-3:]):
            self.assertLess(nearer, farther)
        # Riser ends closer to the newel than its size die into it.
        self.assertGreaterEqual(goings[-1], 70.0)

    def test_corner_post_winders_preserve_partition_and_outer_nosings(self):
        for length in (1800.0, 3500.0):
            for entry in ("Straight", "From left", "From right"):
                for exit_direction in ("Straight", "To left", "To right"):
                    with self.subTest(length=length, entry=entry, exit=exit_direction):
                        specs = [(length, 1000.0, 0.0)]
                        sections, _ = balanced_winder_sections(
                            specs,
                            15,
                            entry_direction=entry,
                            exit_direction=exit_direction,
                            nosing=30.0,
                            walking_line_offset=300.0,
                        )
                        footprint = make_stair_footprint(specs)
                        sections = fit_balanced_sections_to_footprint(sections, footprint)
                        fans = corner_post_sections(sections, entry, exit_direction)
                        faces = balanced_tread_faces(fans, footprint)
                        self.assertTrue(balanced_partition_is_valid(faces, footprint, 15))
                        for before, after in zip(sections, fans):
                            self.assertEqual(before.station, after.station)
                            if before.locked_to_flight:
                                self.assertEqual(before, after)
                            self.assertTrue(
                                before.left == after.left or before.right == after.right
                            )
                        for side in ("left", "right"):
                            if length != 3500.0 or side not in entry or side not in exit_direction:
                                continue
                            outer_side = "right" if side == "left" else "left"
                            first_x = getattr(fans[0], side)[0]
                            last_x = getattr(fans[-1], side)[0]
                            for section in fans:
                                outer = getattr(section, outer_side)
                                if first_x < outer[0] < last_x:
                                    # Past the newel, the riser must be square
                                    # to the flight, never a reverse fan.
                                    self.assertAlmostEqual(
                                        section.left[0], section.right[0], places=6
                                    )

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_closed_panel_does_not_install_deferred_dragger(self):
        from PySide import QtCore, QtGui
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = make_stair()
        panel = StairDesignerTaskPanel(stair)
        panel.accept()
        QtGui.QApplication.processEvents()
        self.assertIsNone(panel._position_dragger)
        panel.form.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)

        panel = StairDesignerTaskPanel(stair)
        panel.form.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        QtGui.QApplication.processEvents()
        self.assertTrue(panel._closed)
        self.assertIsNone(panel._position_dragger)
        self.assertFalse(panel._selection_observer_registered)

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_flight_tabs_show_add_and_delete_flights(self):
        from PySide import QtGui

        from stairdesigner.taskpanel import StairDesignerTaskPanel

        def closable(tabs):
            return [
                index
                for index in range(tabs.count())
                if any(
                    tabs.tabButton(index, side) is not None
                    for side in (QtGui.QTabBar.LeftSide, QtGui.QTabBar.RightSide)
                )
            ]

        stair = make_stair(flight_length=1800.0, width=800.0, stair_type="Wood")
        resize_flights(stair, 3, length=1800.0, width=800.0)
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        panel = StairDesignerTaskPanel(stair)
        try:
            bars = {
                "flights": panel.flight_tabs,
                "stringers": panel.stringer_tabs,
                "handrails": panel.handrail_tabs,
            }
            # Each deletion asks first: the answers given, and the flights
            # asked about.
            answers, asked = [], []

            def confirm(flight):
                asked.append(flight.Name)
                return answers.pop(0)

            panel._confirm_flight_removal = confirm

            def added(name):
                # Only the flights' own page adds flights, with a last tab.
                return 1 if name == "flights" else 0

            # A tab for each flight, after a "General" one on the flights'
            # own page and an "All" one on the others. Only the flights' own
            # page deletes them, with close buttons.
            for name, tabs in bars.items():
                self.assertEqual(tabs.fixed_groups, 1, name)
                self.assertEqual(tabs.count(), 1 + 3 + added(name), name)
                self.assertEqual(closable(tabs), [1, 2, 3] if name == "flights" else [], name)
            self.assertEqual(panel.flight_tabs.tabText(0), "General")
            self.assertEqual(panel.flight_tabs.currentIndex(), 0)
            self.assertEqual(panel.stringer_tabs.tabText(0), panel.stringer_tree.topLevelItem(0).text(0))

            # A tab shows its own group of the tree.
            panel.stringer_tabs.setCurrentIndex(2)
            self.assertEqual(panel.stringer_tree.rootIndex().row(), 2)
            # The add tab is a button, never the tab shown.
            panel.flight_tabs.setCurrentIndex(2)
            panel.flight_tabs.setCurrentIndex(panel.flight_tabs.count() - 1)
            self.assertEqual(panel.flight_tabs.currentIndex(), 2)
            self.assertEqual(panel.flight_tree.rootIndex().row(), 2)

            # A turn's winding rows start folded, and stay as they were left
            # when the tree is made again.
            turn = panel.flight_editors[1]["turn_type_item"]
            self.assertGreater(turn.childCount(), 0)
            self.assertFalse(turn.isExpanded())
            turn.setExpanded(True)
            panel._populate_flight_trees()
            self.assertTrue(panel.flight_editors[1]["turn_type_item"].isExpanded())
            self.assertFalse(panel.flight_editors[2]["turn_type_item"].isExpanded())

            # Closing a flight's tab asks first: refused, nothing changes.
            removed = get_flights(stair)[1].Name
            kept = get_flights(stair)[2].Name
            answers.append(False)
            panel.flight_tabs.tabCloseRequested.emit(2)
            self.assertEqual(asked, [removed])
            self.assertEqual(len(get_flights(stair)), 3)
            self.assertEqual(panel.flight_tabs.count(), 1 + 3 + 1)

            # Confirmed, the flight is deleted, and a tab that showed it
            # shows the flight that took its place.
            answers.append(True)
            panel.flight_tabs.tabCloseRequested.emit(2)
            self.assertEqual(asked, [removed, removed])
            self.assertEqual([flight.Name for flight in get_flights(stair)][1], kept)
            self.assertIsNone(stair.Document.getObject(removed))
            self.assertEqual(panel.stringer_tabs.currentIndex(), 2)
            self.assertIs(panel.stringer_flight_editors[1]["flight"], get_flights(stair)[1])
            for name, tabs in bars.items():
                self.assertEqual(tabs.count(), tabs.fixed_groups + 2 + added(name), name)

            # Adding a flight shows it.
            general_editor = panel.stair_type
            panel.flight_tabs.addRequested.emit()
            self.assertEqual(len(get_flights(stair)), 3)
            self.assertEqual(panel.flight_tabs.currentIndex(), 3)
            # The General group is not made again: its editors stay.
            self.assertIs(panel.flight_tree.itemWidget(panel.general_item.child(0), 1), general_editor)
            self.assertEqual(panel.handrail_tabs.currentIndex(), 3)

            # Deleting a flight before the one a tab shows keeps it shown.
            panel.stringer_tabs.setCurrentIndex(2)
            shown = get_flights(stair)[1].Name
            answers.append(True)
            panel.flight_tabs.tabCloseRequested.emit(1)
            self.assertEqual(panel.stringer_tabs.currentIndex(), 1)
            self.assertEqual(panel.stringer_flight_editors[0]["flight"].Name, shown)

            # The Delete key deletes the flight shown, also once confirmed;
            # on the General group it deletes nothing.
            count = len(asked)
            panel.flight_tabs.setCurrentIndex(0)
            panel._remove_flight()
            self.assertEqual(len(asked), count)
            self.assertEqual(len(get_flights(stair)), 2)
            panel.flight_tabs.setCurrentIndex(2)
            shown = get_flights(stair)[1].Name
            answers.append(True)
            panel._remove_flight()
            self.assertEqual(asked[-1], shown)

            # The last flight cannot be deleted, and needs no "All" tab.
            self.assertEqual(len(get_flights(stair)), 1)
            for name, tabs in bars.items():
                fixed = 1 if name == "flights" else 0
                self.assertEqual(tabs.fixed_groups, fixed, name)
                self.assertEqual(tabs.count(), fixed + 1 + added(name), name)
                self.assertEqual(closable(tabs), [], name)
            # Nor is it asked about.
            count = len(asked)
            panel.flight_tabs.tabCloseRequested.emit(1)
            panel._remove_flight()
            self.assertEqual(len(get_flights(stair)), 1)
            self.assertEqual(len(asked), count)
        finally:
            panel.reject()

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_stair_page_general_group_and_resulting_dimensions(self):
        from PySide import QtGui

        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = make_stair(stair_type="Wood")
        panel = StairDesignerTaskPanel(stair)
        try:
            tree = panel.flight_tree

            def shown_rows():
                general = panel.general_item
                return [
                    general.child(row).text(0)
                    for row in range(general.childCount())
                    if not general.child(row).isHidden()
                ]

            # The stair's own settings are the General group of the flight
            # tree, shown when the panel opens.
            self.assertIs(tree.topLevelItem(0), panel.general_item)
            self.assertEqual(tree.rootIndex().row(), 0)
            self.assertEqual(
                shown_rows(),
                ["Stair type", "Floor height", "Number of steps", "Walking line offset"],
            )
            self.assertIs(
                tree.itemWidget(panel.walking_line_offset_item, 1), panel.walking_line_offset
            )
            # Ends with riser shares the number of steps' row.
            steps_row = tree.itemWidget(panel.general_item.child(2), 1)
            self.assertIs(panel.step_count.parentWidget(), steps_row)
            self.assertIs(panel.end_with_riser.parentWidget(), steps_row)
            self.assertIs(tree.itemWidget(panel.general_item.child(1), 1), panel.floor_height)
            # The offset's caption explains it as its editor does.
            self.assertTrue(panel.walking_line_offset_item.toolTip(0))
            self.assertEqual(
                panel.walking_line_offset_item.toolTip(0), panel.walking_line_offset.toolTip()
            )
            # A concrete stair's own settings show for it only.
            panel._select_data(panel.stair_type, "Concrete")
            self.assertIn("Stair thickness", shown_rows())
            self.assertIn("Cut distance", shown_rows())

            # Riser height, tread width and stair rule: labels over values.
            group = panel.form.findChild(QtGui.QGroupBox, "resulting_dimensions")
            self.assertIsNotNone(group)
            grid = group.layout()
            self.assertEqual((grid.rowCount(), grid.columnCount()), (2, 3))
            for column, (label, value) in enumerate(
                (
                    (None, panel.riser_height),
                    (None, panel.tread_width),
                    (panel.blondel_label, panel.blondel_value),
                )
            ):
                self.assertIs(grid.itemAtPosition(1, column).widget(), value)
                if label is not None:
                    self.assertIs(grid.itemAtPosition(0, column).widget(), label)

            # Show walking line is beside Show dragger.
            self.assertIs(panel.show_walking_line.parentWidget(), panel.show_dragger.parentWidget())
            layout = panel.show_dragger.parentWidget().layout()
            self.assertIsNotNone(layout)
        finally:
            panel.reject()

    def test_walking_line_stretches_wait_for_consistent_properties(self):
        # Issue 185: a rebuild shortening the walking line from 96 points to
        # 88 sets the points first, while the counts still add up to 96: the
        # view drew empty stretches and failed. It waits for the counts.
        from stairdesigner.object_proxies import walking_line_stretches

        def line(counts):
            points = [FreeCAD.Vector(index, 0.0, 0.0) for index in range(sum(counts))]
            return points, counts, [250.0] * len(counts)

        old_points, old_counts, old_goings = line([20, 6] + [2] * 35)
        new_points, new_counts, new_goings = line([14, 6] + [2] * 34)
        self.assertEqual((len(old_points), len(new_points)), (96, 88))
        # Set one after the other, as the stair sets them.
        self.assertEqual(walking_line_stretches(new_points, old_counts, old_goings), [])
        self.assertEqual(walking_line_stretches(new_points, new_counts, old_goings), [])
        stretches = walking_line_stretches(new_points, new_counts, new_goings)
        self.assertEqual([len(stretch) for stretch, _going in stretches], new_counts)
        self.assertEqual(stretches[1][0][0], new_points[14])
        # A step with less than two points has no stretch to draw.
        points, counts, goings = line([3, 1, 0, 2])
        stretches = walking_line_stretches(points, counts, [100.0, 200.0, 300.0, 400.0])
        self.assertEqual([going for _stretch, going in stretches], [100.0, 400.0])
        self.assertEqual(stretches[1][0], points[4:6])

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_enter_in_a_field_does_not_reach_the_task_view(self):
        # Issue 185: Enter validating a field went on to the task view, which
        # took it for OK: the panel closed and rebuilt the stair. It stops in
        # the panel; with Ctrl, it goes on.
        from PySide import QtCore, QtGui
        from PySide6.QtTest import QTest

        from stairdesigner.taskpanel import StairDesignerTaskPanel

        class KeyRecorder(QtCore.QObject):
            def __init__(self):
                super().__init__()
                self.keys = []

            def eventFilter(self, watched, event):
                if event.type() == QtCore.QEvent.KeyPress:
                    self.keys.append((event.key(), event.modifiers()))
                return False

        stair = make_stair()
        panel = StairDesignerTaskPanel(stair)
        # What holds the panel, as the task view does.
        holder = QtGui.QWidget()
        layout = QtGui.QVBoxLayout(holder)
        layout.addWidget(panel.form)
        recorder = KeyRecorder()
        holder.installEventFilter(recorder)
        holder.show()
        try:
            editor = panel.step_count
            editor.setFocus()
            QtGui.QApplication.processEvents()
            editor.selectAll()
            QTest.keyClicks(editor, "16")
            QTest.keyClick(editor, QtCore.Qt.Key_Return)
            self.assertEqual(stair.NumberOfSteps, 16)
            QTest.keyClick(editor, QtCore.Qt.Key_Enter, QtCore.Qt.KeypadModifier)
            self.assertEqual(recorder.keys, [])
            QTest.keyClick(editor, QtCore.Qt.Key_Return, QtCore.Qt.ControlModifier)
            # Ctrl's own key press goes on too.
            entered = [
                key
                for key, _modifiers in recorder.keys
                if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter)
            ]
            self.assertEqual(entered, [QtCore.Qt.Key_Return])
        finally:
            holder.hide()
            panel.reject()

    def _stair_with_left_handrail(self):
        stair = make_stair(flight_length=1800.0, width=800.0, stair_type="Wood")
        stair.Proxy._updating = True
        try:
            flights = resize_flights(stair, 2, length=1800.0, width=800.0)
            for flight in flights:
                flight.LeftStringerType = "Housed stringer"
                flight.RightStringerType = "Housed stringer"
                flight.LeftHandrailEnabled = True
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        return stair

    @staticmethod
    def _handrail_posts(stair):
        return sorted(
            (
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailPost"
            ),
            key=lambda part: part.Index,
        )

    def test_each_post_has_its_own_length(self):
        # Issue 186: a post reaches the floor, or is longer below, or has
        # its own height above the top rail; the others are left as they are.
        stair = self._stair_with_left_handrail()

        def ends():
            return {
                part.Name: (part.Shape.BoundBox.ZMin, part.Shape.BoundBox.ZMax)
                for part in self._handrail_posts(stair)
            }

        before = ends()
        post = self._handrail_posts(stair)[-1]
        bottom, top = before[post.Name]
        self.assertGreater(bottom, 1000.0)
        above = stair.HandrailPostAboveTopRail.Value
        for setting, expected in (
            ({"ExtendToFloor": True}, (0.0, top)),
            ({"ExtendToFloor": False, "ExtraLengthBelow": 100.0}, (bottom - 100.0, top)),
            (
                {"ExtraLengthBelow": 0.0, "OverrideHeightAboveTopRail": True, "HeightAboveTopRail": above + 230.0},
                (bottom, top + 230.0),
            ),
        ):
            with self.subTest(setting=setting):
                for name, value in setting.items():
                    setattr(post, name, value)
                stair.Proxy.rebuild(stair, allow_structure_changes=True)
                self.document.recompute()
                after = ends()
                self.assertTrue(post.Shape.isValid())
                for name, value in zip(("ZMin", "ZMax"), expected):
                    self.assertAlmostEqual(getattr(post.Shape.BoundBox, name), value, places=3, msg=name)
                # The other posts keep their ends.
                for name in after:
                    if name != post.Name:
                        self.assertEqual(after[name], before[name], name)

        # Not overridden, a post's height follows the stair's.
        post.OverrideHeightAboveTopRail = False
        stair.HandrailPostAboveTopRail = above + 40.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.assertAlmostEqual(post.HeightAboveTopRail.Value, above + 40.0)
        self.assertIn("ReadOnly", post.getEditorMode("HeightAboveTopRail"))

    def test_rails_enter_a_corner_newel_alike_from_both_flights(self):
        # The newel at a turn stands where the two boards cross. The rail
        # arriving and the rail leaving are both set out to enter it by the
        # set depth: neither stops short of it, nor runs on past its middle.
        from stairdesigner.geometry_joinery import MORTISE_WALL

        stair = self._winding_quarter_turn(inner_handrails=(True, True))
        corner = self._inner_corner(stair)

        def entries():
            post = min(
                self._handrail_posts(stair),
                key=lambda part: math.dist(
                    (part.Shape.BoundBox.Center.x, part.Shape.BoundBox.Center.y), corner
                ),
            ).Shape.optimalBoundingBox(False, False)
            self.assertAlmostEqual(post.Center.x, corner[0], delta=0.5)
            self.assertAlmostEqual(post.Center.y, corner[1], delta=0.5)
            rails = [
                part.Shape
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailTopRail"
            ]
            self.assertEqual(len(rails), 2)
            # The first flight runs along X up to the newel, the second
            # leaves it along Y.
            arriving = next(rail for rail in rails if rail.BoundBox.XLength > rail.BoundBox.YLength)
            leaving = next(rail for rail in rails if rail.BoundBox.YLength > rail.BoundBox.XLength)
            column = Part.makeBox(
                post.XLength,
                post.YLength,
                post.ZLength,
                FreeCAD.Vector(post.XMin, post.YMin, post.ZMin),
            )
            tenons = [rail.common(column) for rail in (arriving, leaving)]
            return (
                arriving.optimalBoundingBox(False, False).XMax - post.XMin,
                post.YMax - leaving.optimalBoundingBox(False, False).YMin,
                tenons[0].distToShape(tenons[1])[0],
            )

        # Short tenons stay clear of each other: each is as long as set.
        stair.HandrailTopRailPostPenetration = 20.0
        stair.Proxy.rebuild(stair)
        arriving, leaving, _apart = entries()
        self.assertAlmostEqual(arriving, 20.0, delta=0.5)
        self.assertAlmostEqual(leaving, 20.0, delta=0.5)
        # Reaching the newel's middle, the first keeps its length and the
        # second stops a mortise wall short of it.
        stair.HandrailTopRailPostPenetration = 35.0
        stair.Proxy.rebuild(stair)
        arriving, leaving, apart = entries()
        self.assertAlmostEqual(arriving, 35.0, delta=0.5)
        self.assertGreater(leaving, 20.0)
        self.assertLess(leaving, 35.0)
        self.assertAlmostEqual(apart, MORTISE_WALL, delta=0.1)

    def _straight_housed_stair(self, **settings):
        # One straight flight, housed boards and a rail on both sides.
        stair = make_stair(stair_type="Wood")
        stair.Proxy._updating = True
        try:
            for flight in get_flights(stair):
                for side in ("Left", "Right"):
                    setattr(flight, f"{side}StringerType", "Housed stringer")
                    setattr(flight, f"{side}HandrailEnabled", True)
            stair.StringerJoinery = False
            for name, value in settings.items():
                setattr(stair, name, value)
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.assertEqual(stair.GeometryStatus, "Straight flight")
        return stair

    @staticmethod
    def _treads(stair):
        return sorted(
            (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
            key=lambda part: part.Index,
        )

    def test_rail_stands_its_height_above_the_nosings(self):
        # The rail's height is promised plumb above the nosings, which stand
        # in front of the riser lines the stair is set out on: a rail set
        # out from the risers comes that much of the pitch too low.
        for nosing in (30.0, 50.0):
            with self.subTest(nosing=nosing):
                stair = self._straight_housed_stair(Nosing=nosing)
                height = stair.HandrailHeightAboveNosing.Value
                rails = [
                    part
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailTopRail"
                ]
                self.assertEqual(len(rails), 2)
                for rail in rails:
                    y = rail.Shape.BoundBox.Center.y
                    # Between the posts: the rail ends in them.
                    for tread in self._treads(stair)[1:-1]:
                        step = tread.Shape.optimalBoundingBox(False, False)
                        # The nosing is the tread's upper front edge.
                        top = self._top_at(rail.Shape, step.XMin, y)
                        self.assertAlmostEqual(top - step.ZMax, height, delta=0.5, msg=tread.Label)

    def test_boards_of_a_straight_flight_are_alike_and_keep_their_timber(self):
        # Both boards of a straight flight house the same treads: one is the
        # other mirrored. A tread runs on behind the riser above it, and its
        # housing with it: the automatic width leaves the set timber under
        # that corner too, measured square to the board.
        stair = self._straight_housed_stair()
        boards = {
            part.StairDesignerRole: part
            for part in stair.StringersGroup.Group
            if not part.Shape.isNull()
        }
        left, right = boards["LeftStringer"], boards["RightStringer"]
        self.assertAlmostEqual(
            left.Shape.Volume, right.Shape.Volume, delta=left.Shape.Volume * 1e-6
        )
        below = stair.StringerUndersideOffset.Value
        pitch = math.atan2(stair.RiserHeight.Value, stair.TreadWidth.Value)
        for board in (left, right):
            y = board.Shape.BoundBox.Center.y
            # The last tread runs out through the board's end.
            for tread in self._treads(stair)[:-1]:
                step = tread.Shape.optimalBoundingBox(False, False)
                # The housing's lowest corner: the tread's underside at its
                # back edge.
                bottom = self._bottom_at(board.Shape, step.XMax - 0.01, y)
                timber = (step.ZMin - bottom) * math.cos(pitch)
                self.assertGreater(timber, below - 0.5, msg=f"{board.Label}, {tread.Label}")
                self.assertLess(timber, below + 0.5, msg=f"{board.Label}, {tread.Label}")

    def test_board_of_a_straight_flight_has_parallel_edges(self):
        # A straight flight's board is a plank: its lower edge runs parallel
        # to the upper one. The last tread runs out through the board's end,
        # where its housing is cut wherever the board stops: that is no
        # housing corner, and the lower edge is not sprung to it. Without a
        # last riser the upper edge turns level past the last nosing, so the
        # board gets narrower from there on.
        for settings in (
            {},
            {"RiserThickness": 30.0},
            {"NumberOfSteps": 13},
            {"EndWithRiser": False},
        ):
            with self.subTest(**settings):
                stair = self._straight_housed_stair(**settings)
                boards = [part for part in stair.StringersGroup.Group if not part.Shape.isNull()]
                self.assertEqual(len(boards), 2)
                end = math.inf
                if not stair.EndWithRiser:
                    end = self._treads(stair)[-1].Shape.BoundBox.XMin
                for board in boards:
                    box = board.Shape.optimalBoundingBox(False, False)
                    depths = []
                    past = []
                    for index in range(1, 40):
                        x = box.XMin + box.XLength * index / 40.0
                        bottom = self._bottom_at(board.Shape, x, box.Center.y)
                        # Clear of the level cut on the floor.
                        if bottom > 20.0:
                            depth = self._top_at(board.Shape, x, box.Center.y) - bottom
                            (depths if x < end else past).append(depth)
                    self.assertGreater(len(depths), 30, msg=board.Label)
                    self.assertLess(max(depths) - min(depths), 0.01, msg=board.Label)
                    self.assertEqual(bool(past), not stair.EndWithRiser, msg=board.Label)
                    self.assertTrue(all(a >= b for a, b in zip(depths[-1:] + past, past)), past)

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_selected_post_shows_its_own_settings(self):
        import FreeCADGui
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = self._stair_with_left_handrail()
        post = self._handrail_posts(stair)[-1]
        panel = StairDesignerTaskPanel(stair)
        try:
            # Shown or not on its page, which need not be the current one.
            self.assertTrue(panel.selected_post_widget.isHidden())
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(post)
            panel._update_post_selection()
            self.assertIs(panel.selected_post, post)
            self.assertFalse(panel.selected_post_widget.isHidden())
            self.assertFalse(panel.selected_post_to_floor.isChecked())
            # Its height follows the stair's until it is given its own.
            self.assertFalse(panel.selected_post_above.isEnabled())
            self.assertAlmostEqual(
                panel.selected_post_above.value(), stair.HandrailPostAboveTopRail.Value
            )

            panel.selected_post_to_floor.setChecked(True)
            self.assertTrue(post.ExtendToFloor)
            self.assertFalse(panel.selected_post_extra_below.isEnabled())
            # Rebuilt now, or by Regenerate when Auto update is off.
            panel._regenerate()
            self.assertAlmostEqual(post.Shape.BoundBox.ZMin, 0.0, places=3)
            self.assertIs(panel.selected_post, post)

            FreeCADGui.Selection.clearSelection()
            panel._update_post_selection()
            self.assertIsNone(panel.selected_post)
            self.assertTrue(panel.selected_post_widget.isHidden())
        finally:
            FreeCADGui.Selection.clearSelection()
            panel.reject()

    def test_angled_ends_fan_their_winders_with_equal_divisions(self):
        # Issue 187: before a landing, the risers after an angled start were
        # left square, crossing it. The winders taking up an angled start or
        # end divide each side equally up to the first square riser, by
        # their nosings, and the walking line with them.
        nosing = 30.0

        def nose(section, side):
            # The flights run along x: a nosing meets a side further in
            # front of its riser's end as the riser turns from square.
            x, y = getattr(section, side)
            return (x - nosing / section.tangent[0], y)

        for label, specs, turns, start, end in (
            ("landing", [(2558.12, 740.0, 0.0), (1310.0, 740.0, 90.0)], ["Landing"], 45.0, 0.0),
            ("straight start", [(3500.0, 800.0, 0.0)], [], 30.0, 0.0),
            ("straight end", [(3500.0, 800.0, 0.0)], [], 0.0, -30.0),
        ):
            with self.subTest(label=label):
                sections, _going = balanced_winder_sections(
                    specs, 14, 1.0, turns, start, end, nosing=nosing, walking_line_offset=0.0
                )
                if end:
                    sections = sections[::-1]
                square = next(
                    index for index, section in enumerate(sections) if section.locked_to_flight
                )
                self.assertGreater(square, 1)
                fan = sections[: square + 1]
                self.assertTrue(all(section.endpoint_fan for section in fan[:-1]))
                for side in ("left", "right"):
                    shares = [
                        math.dist(nose(a, side), nose(b, side)) for a, b in zip(fan, fan[1:])
                    ]
                    self.assertGreater(min(shares), 1.0, side)
                    for share in shares:
                        self.assertAlmostEqual(share, shares[0], places=6, msg=side)
                    # No riser of the fan crosses the next one.
                    step = 1.0 if not end else -1.0
                    for a, b in zip(fan, fan[1:]):
                        self.assertGreater(
                            step * (getattr(b, side)[0] - getattr(a, side)[0]), 1e-6, side
                        )
                    # A nosing is parallel to its riser, the nosing in front.
                    for section in fan:
                        x, y = getattr(section, side)
                        nx, ny = nose(section, side)
                        self.assertAlmostEqual(
                            (x - nx) * section.tangent[0] + (y - ny) * section.tangent[1],
                            nosing,
                            places=6,
                        )

    def test_angled_start_before_a_landing_keeps_even_goings(self):
        # Issue 187: the treads of a first flight with a 45 degree start
        # and a landing turn had erratic goings along the walking line.
        stair = make_stair(flight_length=2600.0, width=800.0, stair_type="Wood", steps=15)
        stair.WalkingLineOffset = 0.0
        stair.Proxy._updating = True
        try:
            flights = resize_flights(stair, 2, length=1800.0, width=800.0)
            flights[1].TurnType = "Landing"
            flights[0].StartAngle = 45.0
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        treads = sorted(
            (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
            key=lambda part: part.Index,
        )
        first_flight = [part.Index for part in treads if part.FlightIndex == 1]
        goings = list(stair.WalkingLineGoings)
        first = [goings[index - 1] for index in first_flight[:-1]]
        self.assertGreater(len(first), 4)
        for going in first:
            self.assertAlmostEqual(going, first[-1], delta=0.5)

        # Issue 189: a going runs from nosing to nosing; a step's depth, to
        # the riser at its back, is the nosing longer between square risers.
        nosing = stair.Nosing.Value
        self.assertGreater(nosing, 1.0)
        depths = list(stair.WalkingLineDepths)
        self.assertEqual(len(depths), len(goings))
        square = first_flight[-3] - 1
        self.assertAlmostEqual(depths[square], goings[square] + nosing, places=3)
        # Both start at the step's nosing, in front of its riser.
        going_start = stair.WalkingLinePoints[0]
        depth_start = stair.WalkingLineDepthPoints[0]
        self.assertAlmostEqual(going_start.distanceToPoint(depth_start), 0.0, places=6)
        self.assertEqual(sum(stair.WalkingLineDepthCounts), len(stair.WalkingLineDepthPoints))

    def test_walking_line_dimensions_are_straight_or_round_a_turn(self):
        # Issue 189: a step's stretch of the walking line is drawn by its
        # dimension alone: a distance where it runs straight, an arc length
        # where it turns, counter-clockwise from its start as it is drawn.
        from stairdesigner.object_proxies import walking_line_dimension

        def stretch(points):
            return [FreeCAD.Vector(x, y, 150.0) for x, y in points]

        kind, start, end = walking_line_dimension(stretch([(0.0, 0.0), (120.0, 0.0), (250.0, 0.0)]))
        self.assertEqual((kind, start, end), ("Distance", (0.0, 0.0), (250.0, 0.0)))

        def quarter(clockwise):
            angles = [math.radians(90.0 * index / 16.0) for index in range(17)]
            points = [(100.0 + 400.0 * math.cos(a), 50.0 + 400.0 * math.sin(a)) for a in angles]
            return points[::-1] if clockwise else points

        for clockwise in (False, True):
            with self.subTest(clockwise=clockwise):
                points = quarter(clockwise)
                kind, centre, start, end = walking_line_dimension(stretch(points))
                self.assertEqual(kind, "Arc")
                self.assertAlmostEqual(centre[0], 100.0, places=6)
                self.assertAlmostEqual(centre[1], 50.0, places=6)
                # From (500, 50) round to (100, 450), whichever way the
                # stretch itself runs.
                self.assertAlmostEqual(math.dist(start, (500.0, 50.0)), 0.0, places=6)
                self.assertAlmostEqual(math.dist(end, (100.0, 450.0)), 0.0, places=6)

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_walking_line_measure_is_chosen_beside_its_checkbox(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = make_stair()
        view = stair.ViewObject
        view.ShowWalkingLine = False
        panel = StairDesignerTaskPanel(stair)
        try:
            row = panel.section_widgets["stairs"].ui.walkingLineLayout
            for index, widget in enumerate(
                (panel.show_walking_line, panel.walking_line_going, panel.walking_line_depth)
            ):
                self.assertIs(row.itemAt(index).widget(), widget)
            # What the line measures only matters while it shows.
            self.assertTrue(panel.walking_line_going.isChecked())
            self.assertFalse(panel.walking_line_going.isEnabled())
            self.assertFalse(panel.walking_line_depth.isEnabled())
            panel.show_walking_line.setChecked(True)
            self.assertTrue(view.ShowWalkingLine)
            self.assertTrue(panel.walking_line_going.isEnabled())
            self.assertTrue(panel.walking_line_depth.isEnabled())

            panel.walking_line_depth.setChecked(True)
            self.assertEqual(str(view.WalkingLineMeasure), "Tread depth")
            panel.walking_line_going.setChecked(True)
            self.assertEqual(str(view.WalkingLineMeasure), "Going")
        finally:
            panel.reject()

    def _quarter_turn_about_a_newel(self):
        # A short first flight turning right about a newel post, with a
        # turned exit: its first riser lands beside the newel.
        stair = make_stair(flight_length=870.0, width=850.0, stair_type="Wood", steps=11)
        stair.Proxy._updating = True
        try:
            flights = resize_flights(stair, 2, length=2240.0, width=700.0, rotations=["Right"])
            flights[0].Width = 850.0
            flights[0].LeftLength = 870.0
            flights[0].RightLength = 170.0
            flights[1].Width = 700.0
            flights[1].LeftLength = 2240.0
            flights[1].RightLength = 1390.0
            flights[1].ExitDirection = "To right"
            for flight in flights:
                flight.LeftStringerType = "Housed stringer"
                flight.RightStringerType = "Housed stringer"
                flight.RightHandrailEnabled = True
        finally:
            stair.Proxy._updating = False
        return stair

    def test_stringer_thickness_and_overlap_leave_the_layout(self):
        # A millimetre off the stringer thickness, or a smaller step
        # overlap, threw the first risers back or scattered the goings:
        # the plan had the corner post on the wrong side of the steps'
        # corner, the walking line took the next flight's width before the
        # newel, and a first tread a hair wider at the newel made the
        # evening give its whole plan up.
        stair = self._quarter_turn_about_a_newel()

        def layout(thickness, overlap):
            stair.StringerThickness = thickness
            stair.StringerStepOverlap = overlap
            stair.Proxy.regenerate(stair)
            self.document.recompute()
            treads = sorted(
                (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
                key=lambda part: part.Index,
            )
            # How far up the first flight its first two treads reach.
            return list(stair.WalkingLineGoings), [tread.Shape.BoundBox.XMax for tread in treads[:2]]

        goings, reach = layout(40.0, 20.0)
        for thickness, overlap in ((39.0, 20.0), (40.0, 15.0), (40.0, 10.0), (45.0, 20.0), (35.0, 20.0)):
            with self.subTest(thickness=thickness, overlap=overlap):
                varied, varied_reach = layout(thickness, overlap)
                self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
                # The goings stay even: all but that of a first tread whose
                # riser is stopped at the newel, and that one within reach.
                for going in varied[1:]:
                    self.assertAlmostEqual(going, varied[1], delta=0.1)
                self.assertAlmostEqual(varied[0], varied[1], delta=5.0)
                self.assertAlmostEqual(varied[1], goings[1], delta=5.0)
                # The first treads stay where they were, to the few
                # millimetres the boards moved.
                for before, after in zip(reach, varied_reach):
                    self.assertAlmostEqual(after, before, delta=20.0)

    def test_corner_post_stands_outside_the_steps_corner(self):
        # The plan's post at an inner corner stands where the boards'
        # centre lines meet: out of the steps' corner, whichever way round
        # their outline runs. Off one edge of the corner, a point lies on
        # the other, and was taken for inside the stair.
        from stairdesigner.object_stair_base import _newel_post_squares

        stair = self._quarter_turn_about_a_newel()
        stair.StringerThickness = 40.0
        stair.StringerStepOverlap = 15.0
        flights = get_flights(stair)
        corner = (210.0, 40.0)
        outline = [
            (0.0, 40.0), corner, (210.0, -1365.0), (845.0, -1365.0), (845.0, 825.0), (0.0, 825.0)
        ]
        sections = []
        for index, (left, right, flight) in enumerate(
            (
                ((0.0, 825.0), (0.0, 40.0), 0),
                ((300.0, 825.0), corner, 0),
                ((845.0, 300.0), corner, 1),
                ((845.0, -1365.0), (210.0, -1365.0), 1),
            )
        ):
            width = math.dist(left, right)
            sections.append(
                BalancedSection(
                    center=((left[0] + right[0]) / 2.0, (left[1] + right[1]) / 2.0),
                    tangent=((left[1] - right[1]) / width, (right[0] - left[0]) / width),
                    left=left,
                    right=right,
                    station=float(index),
                    width=width,
                    flight_index=flight,
                )
            )
        for points in (outline, outline[::-1]):
            with self.subTest(clockwise=points is not outline):
                footprint = Part.Face(
                    Part.makePolygon([FreeCAD.Vector(x, y, 0.0) for x, y in points + points[:1]])
                )
                squares = _newel_post_squares(
                    stair, flights, sections, footprint, "Straight", "Straight"
                )
                self.assertEqual(len(squares), 1)
                _square, post = squares[0]
                centre = (
                    sum(point[0] for point in post) / len(post),
                    sum(point[1] for point in post) / len(post),
                )
                # Thickness / 2 - overlap = 5 out of the steps' corner, into
                # the well, on each side.
                self.assertAlmostEqual(centre[0], corner[0] - 5.0, places=6)
                self.assertAlmostEqual(centre[1], corner[1] - 5.0, places=6)

    def test_nosing_fillet_radii_fit_the_step_thickness(self):
        from stairdesigner.geometry_steps import nosing_fillet_radii

        self.assertEqual(nosing_fillet_radii(40.0, 10.0, 5.0), (10.0, 5.0))
        self.assertEqual(nosing_fillet_radii(40.0, 0.0, 0.0), (0.0, 0.0))
        # Too large together, both give way by the same share, and leave the
        # nosing a hair of face between them.
        top, bottom = nosing_fillet_radii(40.0, 30.0, 30.0)
        self.assertAlmostEqual(top, bottom)
        self.assertAlmostEqual(top + bottom, 39.98)
        top, bottom = nosing_fillet_radii(40.0, 45.0, 15.0)
        self.assertAlmostEqual(top / bottom, 3.0)
        self.assertLessEqual(top + bottom, 40.0)
        # A full round is as near as the hair.
        top, bottom = nosing_fillet_radii(40.0, 20.0, 20.0)
        self.assertAlmostEqual(top, 19.99)

    def test_nosing_fillets_round_the_treads(self):
        # The top and bottom edges of each tread's nosing are rounded, a
        # winder's along its own front, and the boards' housings follow.
        from stairdesigner.stair_bom import flat_pieces

        def treads(stair):
            return sorted(
                (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
                key=lambda part: part.Index,
            )

        def stringers(stair):
            return sum(
                part.Shape.Volume
                for part in stair.StringersGroup.Group
                if "Stringer" in str(part.StairDesignerRole)
            )

        def tread_sizes(stair):
            return sorted(
                (round(piece.length, 3), round(piece.width, 3))
                for piece in flat_pieces(stair)
                if piece.kind == "Tread"
            )

        straight = make_stair(flight_length=2500.0, width=800.0, stair_type="Wood", steps=11)
        flight = get_flights(straight)[0]
        flight.LeftStringerType = "Housed stringer"
        flight.RightStringerType = "Housed stringer"
        for label, stair in (("straight", straight), ("turn", self._quarter_turn_about_a_newel())):
            with self.subTest(stair=label):
                stair.Proxy.regenerate(stair)
                self.document.recompute()
                # The treads' exact boxes: a shape's own is loose about
                # curved faces.
                square = {
                    part.Name: (part.Shape.Volume, part.Shape.optimalBoundingBox(False, False))
                    for part in treads(stair)
                }
                boards = stringers(stair)
                sizes = tread_sizes(stair)

                stair.NosingTopFillet = 10.0
                stair.NosingBottomFillet = 5.0
                stair.Proxy.regenerate(stair)
                self.document.recompute()
                rounds = (10.0**2 + 5.0**2) * (1.0 - math.pi / 4.0)
                for part in treads(stair):
                    volume, box = square[part.Name]
                    shape = part.Shape
                    self.assertTrue(shape.isValid(), part.Label)
                    self.assertEqual(len(shape.Solids), 1, part.Label)
                    # The rounds take their two slivers along the nosing:
                    # some of the tread's width at least, never more than
                    # its longest side.
                    lost = volume - shape.Volume
                    self.assertGreater(lost, rounds * 300.0, part.Label)
                    self.assertLess(lost, rounds * box.DiagonalLength, part.Label)
                    # They do not move its faces.
                    rounded_box = shape.optimalBoundingBox(False, False)
                    for name in ("XLength", "YLength", "ZLength"):
                        self.assertAlmostEqual(
                            getattr(rounded_box, name), getattr(box, name), places=3, msg=name
                        )
                # The housings are routed to the rounded nosings: less of
                # the boards is cut away.
                self.assertGreater(stringers(stair), boards + 1.0)
                # The boards the treads are cut from are the same.
                self.assertEqual(tread_sizes(stair), sizes)

        # A straight tread loses exactly the two rounds along its nosing.
        straight.NosingTopFillet = 0.0
        straight.NosingBottomFillet = 0.0
        straight.Proxy.regenerate(straight)
        before = treads(straight)[2].Shape
        straight.NosingTopFillet = 12.0
        straight.NosingBottomFillet = 8.0
        straight.Proxy.regenerate(straight)
        after = treads(straight)[2].Shape
        self.assertAlmostEqual(
            before.Volume - after.Volume,
            before.BoundBox.YLength * (12.0**2 + 8.0**2) * (1.0 - math.pi / 4.0),
            delta=1.0,
        )

    def test_nosing_fillets_go_round_a_rounded_first_step(self):
        # The first step ending free and rounded has its nosing rounded
        # round its end, and fillets too large together still build.
        stair = make_stair(flight_length=2500.0, width=800.0, stair_type="Wood", steps=11)
        flight = get_flights(stair)[0]
        flight.LeftStringerType = "Housed stringer"
        flight.RightStringerType = "Housed stringer"
        stair.RoundedFirstStep = "Left"
        stair.Proxy.regenerate(stair)
        self.document.recompute()

        def first(stair):
            return min(
                (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
                key=lambda part: part.Index,
            )

        square = first(stair).Shape.copy()
        curved = [face for face in square.Faces if face.Surface.TypeId == "Part::GeomCylinder"]
        self.assertTrue(curved)
        stair.NosingTopFillet = 30.0
        stair.NosingBottomFillet = 30.0
        stair.Proxy.regenerate(stair)
        self.document.recompute()
        rounded = first(stair).Shape
        self.assertTrue(rounded.isValid())
        self.assertEqual(len(rounded.Solids), 1)
        self.assertLess(rounded.Volume, square.Volume - 1.0)
        # The arris round the curved end is gone: a point just inside it, on
        # the top, is no longer in the tread.
        face = max(curved, key=lambda item: item.Area)
        u, v = face.Surface.parameter(face.CenterOfMass)
        point = face.valueAt(u, v) - face.normalAt(u, v) * 0.5
        point.z = square.BoundBox.ZMax - 0.5
        self.assertTrue(square.isInside(point, 1e-6, True))
        self.assertFalse(rounded.isInside(point, 1e-6, True))

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_nosing_fillets_are_limited_by_the_step_thickness(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = make_stair()
        stair.StepThickness = 40.0
        panel = StairDesignerTaskPanel(stair)
        try:
            top, bottom = panel.nosing_top_fillet, panel.nosing_bottom_fillet
            form = panel.section_widgets["steps"].ui.stepForm
            self.assertIs(form.labelForField(top.parentWidget()), panel.nosing_fillets_label)
            self.assertIs(bottom.parentWidget(), top.parentWidget())
            self.assertAlmostEqual(top.maximum(), 40.0)
            top.setValue(30.0)
            self.assertAlmostEqual(stair.NosingTopFillet.Value, 30.0)
            # Each has the room the other leaves of the thickness.
            self.assertAlmostEqual(bottom.maximum(), 10.0)
            bottom.setValue(25.0)
            self.assertAlmostEqual(bottom.value(), 10.0)
            self.assertAlmostEqual(stair.NosingBottomFillet.Value, 10.0)
            # A thinner step holds them in.
            panel.step_thickness.setValue(30.0)
            self.assertLessEqual(top.value() + bottom.value(), 30.0 + 1e-6)
            self.assertLessEqual(
                stair.NosingTopFillet.Value + stair.NosingBottomFillet.Value, 30.0 + 1e-6
            )
        finally:
            panel.reject()

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_riser_offsets_are_limited_by_the_step_thickness(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = make_stair()
        stair.StepThickness = 40.0
        panel = StairDesignerTaskPanel(stair)
        try:
            upper, lower = panel.riser_upper_offset, panel.riser_lower_offset
            upper.setValue(-45.0)
            self.assertAlmostEqual(stair.RiserUpperOffset.Value, -35.0)
            lower.setValue(-45.0)
            self.assertAlmostEqual(stair.RiserLowerOffset.Value, -35.0)
            # A thinner step holds them in.
            panel.step_thickness.setValue(30.0)
            self.assertAlmostEqual(stair.RiserUpperOffset.Value, -25.0)
            self.assertAlmostEqual(stair.RiserLowerOffset.Value, -25.0)
            # A riser with priority passes in front of the tread before it.
            panel.priority_to_riser.setChecked(True)
            lower.setValue(-45.0)
            self.assertAlmostEqual(stair.RiserLowerOffset.Value, -45.0)
        finally:
            panel.reject()

    def test_side_entry_stringers_follow_turns_and_pass_bop_check(self):
        stair = make_stair()
        flight = get_flights(stair)[0]
        for entry, exit_direction in (
            ("From left", "To left"),
            ("From left", "To right"),
            ("From right", "To left"),
            ("From right", "To right"),
            ("Straight", "To left"),
            ("From left", "Straight"),
        ):
            for kind in ("Housed stringer", "Notched stringer"):
                with self.subTest(entry=entry, exit=exit_direction, kind=kind):
                    flight.Proxy._updating = True
                    flight.EntryDirection = entry
                    flight.ExitDirection = exit_direction
                    flight.LeftStringerType = kind
                    flight.RightStringerType = kind
                    flight.Proxy._updating = False
                    stair.Proxy.rebuild(stair)
                    self.assertEqual(stair.GeometryStatus, "Balanced entry/exit stair")
                    roles = [part.StairDesignerRole for part in stair.StringersGroup.Group]
                    self.assertEqual(roles.count("LeftStringer"), 1)
                    self.assertEqual(roles.count("RightStringer"), 1)
                    # Each board turning the corner is a part of its own, and
                    # boards meeting there do not share timber.
                    self.assertGreater(len(roles), 2)
                    for side in ("Left", "Right"):
                        boards = [p for p in stair.StringersGroup.Group if p.Side == side]
                        for index, first in enumerate(boards):
                            for second in boards[index + 1 :]:
                                self.assertLess(first.Shape.common(second.Shape).Volume, 1.0)
                    for part in stair.StringersGroup.Group:
                        self.assertTrue(part.Shape.isValid())
                        self.assertTrue(part.Shape.Solids)
                        # isValid() alone misses C0 edges rejected by Check Geometry.
                        part.Shape.check(True)
                    if entry == "From left" and exit_direction == "To left":
                        outer = Part.makeCompound(
                            [p.Shape for p in stair.StringersGroup.Group if p.Side == "Right"]
                        )
                        for x in (0.0, flight.LeftLength.Value):
                            if kind == "Notched stringer":
                                # Notched boards sit inside the tread edge.
                                x += 40.0 if x == 0.0 else -40.0
                            probe = Part.makeLine(
                                FreeCAD.Vector(x, 500.0, -100.0), FreeCAD.Vector(x, 500.0, 4000.0)
                            )
                            self.assertTrue(outer.common(probe).Edges)

    def test_winder_rail_clears_intermediate_nosings(self):
        from stairdesigner.geometry_handrails import (
            fit_handrail_to_nosings,
            make_handrail_path,
            sample_handrail_path,
        )
        from stairdesigner.geometry_stringer_path import boundary_stringer_runs
        from stairdesigner.geometry_core import assign_section_elevations

        specs = [(3500.0, 1000.0, 0.0)]
        sections, _ = balanced_winder_sections(
            specs,
            15,
            entry_direction="From left",
            exit_direction="To left",
            walking_line_offset=300.0,
        )
        footprint = make_stair_footprint(specs)
        sections = fit_balanced_sections_to_footprint(sections, footprint)
        sections = assign_section_elevations(sections, [i * 2800.0 / 15 for i in range(16)])
        for side in ("Left", "Right"):
            for run in boundary_stringer_runs(sections, side, footprint):
                path = make_handrail_path(run, 2800.0 / 15, side, 0.0, 900.0)
                fit_handrail_to_nosings(path, run, side)
                for section in run:
                    point = section.left if side == "Left" else section.right
                    distance = sum(
                        (point[i] - path["start"][i]) * path["tangent"][i] for i in (0, 1)
                    )
                    sample = sample_handrail_path(path, distance / path["length"])
                    self.assertGreaterEqual(sample["top"] + 1e-7, section.top_elevation + 900.0)

    def test_side_entry_rails_meet_at_corner_posts(self):
        stair = make_stair()
        flight = get_flights(stair)[0]
        flight.Proxy._updating = True
        flight.EntryDirection = "From left"
        flight.ExitDirection = "To right"
        flight.LeftStringerType = "Housed stringer"
        flight.RightStringerType = "Housed stringer"
        flight.LeftHandrailEnabled = True
        flight.RightHandrailEnabled = True
        flight.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        for side in ("Left", "Right"):
            rails = sorted(
                (
                    part
                    for part in stair.HandrailsGroup.Group
                    if part.Side == side and part.StairDesignerRole == "HandrailTopRail"
                ),
                key=lambda part: part.ElementIndex,
            )
            self.assertEqual(len(rails), 2)
            post = next(
                part
                for part in stair.HandrailsGroup.Group
                if part.Side == side
                and part.StairDesignerRole == "HandrailPost"
                and part.ElementIndex == 1
            )
            for rail in rails:
                rail.Shape.check(True)
                self.assertLess(rail.Shape.distToShape(post.Shape)[0], 1e-7)

    def _short_inner_side_stair(self, stringer_type, handrails=True, mirror=False):
        # The first flight's inner side (110) is shorter than the first going.
        # Its ``mirror`` turns left at the same places.
        stair = make_stair(
            floor_height=2280.0,
            flight_length=460.0,
            width=700.0,
            steps=11,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            stair.Nosing = 30.0
            stair.WalkingLineOffset = 300.0
            flights = resize_flights(
                stair, 2, width=700.0, rotations=["Left" if mirror else "Right"]
            )
            for flight, (left, right) in zip(flights, ((810.0, 110.0), (2240.0, 1540.0))):
                flight.Proxy._updating = True
                flight.LeftLength = right if mirror else left
                flight.RightLength = left if mirror else right
                for side in ("Left", "Right"):
                    setattr(flight, f"{side}StringerType", stringer_type)
                    setattr(flight, f"{side}HandrailEnabled", handrails)
                flight.Proxy._updating = False
            flights[1].Proxy._updating = True
            flights[1].ExitDirection = "To left" if mirror else "To right"
            flights[1].Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
        return stair, flights

    def test_short_inner_side_winders_and_exit_turn_rails(self):
        # The first winder nosing crosses the whole second flight. It must
        # not drag the following winders onto one point of the inner side,
        # and the second flight, which turns at its exit, must butt the first
        # one's rails and stringers at the corners.
        stair, flights = self._short_inner_side_stair("Housed stringer")

        treads = [
            part.Shape
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == "Tread"
        ]
        # The first tread winds around the inner corner of the first flight;
        # it must not run down the second flight's inner side. Its riser may
        # end at the corner newel, the tread running on under it into the
        # post, not past it.
        self.assertGreater(
            treads[0].BoundBox.YMin,
            -max(stair.HandrailPostWidth.Value, stair.HandrailPostThickness.Value) / 2.0,
        )
        for first in range(len(treads)):
            for second in range(first + 4, len(treads)):
                with self.subTest(first=first, second=second):
                    level = treads[second].copy()
                    level.translate(
                        FreeCAD.Vector(
                            0.0,
                            0.0,
                            treads[first].BoundBox.ZMin - level.BoundBox.ZMin,
                        )
                    )
                    self.assertLess(treads[first].common(level).Volume, 1.0)

        def parts(role, side, flight):
            return [
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == role
                and part.Side == side
                and part.SourceFlight == flight
            ]

        for side, corner in (("Left", (810.0, 700.0)), ("Right", (110.0, 0.0))):
            with self.subTest(side=side):
                posts = [
                    part
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPost"
                    and math.dist(
                        (
                            part.Shape.BoundBox.Center.x,
                            part.Shape.BoundBox.Center.y,
                        ),
                        corner,
                    )
                    < 100.0
                ]
                self.assertEqual(len(posts), 1)
                incoming = parts("HandrailTopRail", side, flights[0])
                outgoing = min(
                    parts("HandrailTopRail", side, flights[1]),
                    key=lambda part: part.Shape.distToShape(posts[0].Shape)[0],
                )
                for rail in incoming + [outgoing]:
                    self.assertLess(rail.Shape.distToShape(posts[0].Shape)[0], 1e-6)
                stringer = next(
                    part
                    for part in stair.StringersGroup.Group
                    if part.SourceFlight == flights[1] and part.Side == side
                )
                self.assertLess(stringer.Shape.distToShape(posts[0].Shape)[0], 1e-6)

    def test_notched_stringer_newels_stay_whole_through_the_steps(self):
        # Notched boards run under the tread ends, so the newels stand in the
        # steps. The steps are notched around them; housing them would cut
        # the posts in two and drop their lower part.
        stair, flights = self._short_inner_side_stair("Notched stringer")
        self.assertTrue(stair.StringerJoinery)
        posts = [
            part
            for part in stair.HandrailsGroup.Group
            if part.StairDesignerRole == "HandrailPost"
        ]
        steps = [
            part
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole in ("Tread", "Riser")
        ]
        for post in posts:
            with self.subTest(post=post.Label):
                self.assertEqual(len(post.Shape.Solids), 1)
                # The post stops at the floor, not below it.
                self.assertGreater(post.Shape.BoundBox.ZMin, -1e-6)
                for step in steps:
                    self.assertLess(post.Shape.common(step.Shape).Volume, 1e-3, step.Label)
        corner = next(
            post
            for post in posts
            if math.dist(
                (post.Shape.BoundBox.Center.x, post.Shape.BoundBox.Center.y), (110.0, 0.0)
            )
            < 100.0
        )
        board = next(
            part
            for part in stair.StringersGroup.Group
            if part.SourceFlight == flights[0] and part.Side == "Right"
        )
        # The first flight's inner side is too short for a rail: the corner
        # newel is the first post of that side and stands on the floor.
        self.assertFalse(
            [
                post
                for post in posts
                if math.dist(
                    (post.Shape.BoundBox.Center.x, post.Shape.BoundBox.Center.y), (0.0, 0.0)
                )
                < 100.0
            ]
        )
        self.assertAlmostEqual(corner.Shape.BoundBox.ZMin, 0.0, places=6)
        # The inner newel carries the first flight's board down to the floor.
        self.assertLess(corner.Shape.BoundBox.ZMin, board.Shape.BoundBox.ZMin + 1e-6)
        self.assertLess(corner.Shape.distToShape(board.Shape)[0], 1e-6)

        def step_volume(x_min, x_max, y_min, y_max):
            box = Part.makeBox(
                x_max - x_min,
                y_max - y_min,
                stair.FloorHeight.Value + 1000.0,
                FreeCAD.Vector(x_min, y_min, -500.0),
            )
            return sum(step.Shape.common(box).Volume for step in steps)

        # The step overhang dies into the newels instead of passing their
        # outer faces: beside the outer floor post, and at the inner corner.
        first = next(post for post in posts if post.Shape.BoundBox.XMin < 0.0)
        bounds = first.Shape.BoundBox
        self.assertLess(bounds.YMax, 699.0)
        self.assertLess(step_volume(bounds.XMin, bounds.XMax, bounds.YMax, 800.0), 1e-3)
        bounds = corner.Shape.BoundBox
        self.assertGreater(bounds.XMin, 111.0)
        self.assertLess(step_volume(110.0, bounds.XMin, 0.0, bounds.YMin), 1e-3)
        # The first flight's treads beside the corner newel are not overhang.
        self.assertGreater(
            step_volume(110.0, bounds.XMin, bounds.YMin, bounds.YMax), 1000.0
        )

    def _corner_newel_turn(self, turn_type=None):
        # Two flights turning left, housed boards and handrails on both
        # sides, with their joinery: a newel stands at the inner corner and
        # carries both inner boards.
        stair = make_stair(
            floor_height=2800.0,
            flight_length=1800.0,
            width=900.0,
            steps=15,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            stair.Nosing = 30.0
            stair.RisersEnabled = True
            flights = resize_flights(stair, 2, width=900.0, rotations=["Left"])
            for flight in flights:
                flight.Proxy._updating = True
                for side in ("Left", "Right"):
                    setattr(flight, f"{side}StringerType", "Housed stringer")
                    setattr(flight, f"{side}HandrailEnabled", True)
                flight.Proxy._updating = False
            if turn_type:
                flights[1].TurnType = turn_type
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        self.assertTrue(stair.StringerJoinery)
        return stair

    @staticmethod
    def _post_envelope(post, low=-1.0e6, high=1.0e6):
        """Return the plan square of a square post as a box from ``low`` to
        ``high``: the post before any joint was cut into it."""

        bounds = post.Shape.optimalBoundingBox(False, False)
        low = max(low, bounds.ZMin)
        high = min(high, bounds.ZMax)
        return Part.makeBox(
            bounds.XLength, bounds.YLength, high - low, FreeCAD.Vector(bounds.XMin, bounds.YMin, low)
        )

    def test_corner_newel_tenons_stay_clear_of_each_other(self):
        # Both inner boards are tenoned into the corner newel at heights
        # that overlap. Each tenon is a plain one a joiner can cut, measured
        # into the whole post: the lower flight's board keeps its full
        # tenon, the upper one's stops a mortise wall short of it. Each
        # board can be withdrawn along its own axis, and the boards, which
        # meet only inside the post, get no joint into each other.
        from stairdesigner.geometry_joinery import MORTISE_WALL, TENON_DEPTH_RATIO

        for turn_type in ("Winders", "Landing"):
            with self.subTest(turn=turn_type):
                stair = self._corner_newel_turn(None if turn_type == "Winders" else turn_type)
                lower = self._stringer_part(stair, "Flight 1: Left housed stringer")
                upper = self._stringer_part(stair, "Flight 2: Left housed stringer")
                posts = [
                    part
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPost"
                    and part.Shape.distToShape(lower.Shape)[0] < 1e-6
                    and part.Shape.distToShape(upper.Shape)[0] < 1e-6
                ]
                self.assertEqual(len(posts), 1)
                envelope = self._post_envelope(posts[0])
                bounds = envelope.BoundBox
                steps = [
                    part
                    for part in stair.StepsGroup.Group
                    if part.StairDesignerRole in ("Tread", "Riser")
                    and part.Shape.BoundBox.intersect(bounds)
                ]
                tenons = {}
                for board in (lower, upper):
                    tenon = board.Shape.common(envelope)
                    self.assertEqual(len(tenon.Solids), 1, board.Label)
                    box = tenon.BoundBox
                    # The post face the board enters, and its axis into the post.
                    sides = [
                        (FreeCAD.Vector(1, 0, 0), bounds.XMin, box.XMin, box.XMax),
                        (FreeCAD.Vector(-1, 0, 0), -bounds.XMax, -box.XMax, -box.XMin),
                        (FreeCAD.Vector(0, 1, 0), bounds.YMin, box.YMin, box.YMax),
                        (FreeCAD.Vector(0, -1, 0), -bounds.YMax, -box.YMax, -box.YMin),
                    ]
                    entered = [side for side in sides if abs(side[2] - side[1]) < 1e-3]
                    self.assertEqual(len(entered), 1, board.Label)
                    axis, face, _start, end = entered[0]
                    tenons[board.Name] = (tenon, axis, face, end - face)
                first, axis, _face, length = tenons[lower.Name]
                second, upper_axis, upper_face, upper_length = tenons[upper.Name]
                depth = (bounds.XLength if abs(axis.x) > 0.5 else bounds.YLength)
                self.assertAlmostEqual(length, TENON_DEPTH_RATIO * depth, delta=0.05)
                # The lower tenon lies in the upper one's path, which stops a
                # wall short of it instead of running into its mortise.
                self.assertLess(max(first.BoundBox.ZMin, second.BoundBox.ZMin),
                                min(first.BoundBox.ZMax, second.BoundBox.ZMax))
                near = min(vertex.Point.dot(upper_axis) for vertex in first.Vertexes)
                self.assertAlmostEqual(upper_length, near - upper_face - MORTISE_WALL, delta=0.1)
                self.assertGreater(first.distToShape(second)[0], MORTISE_WALL - 1e-3)
                for board, other in ((lower, upper), (upper, lower)):
                    tenon, board_axis, _face, tenon_length = tenons[board.Name]
                    withdrawn = tenon.translated(board_axis * -(tenon_length + 1.0))
                    self.assertLess(withdrawn.common(other.Shape).Volume, 1e-3, board.Label)
                    # Whole over its own cross-section: a plain block, less
                    # only where a step's housing crosses it.
                    box = tenon.BoundBox
                    block = Part.makeBox(
                        box.XLength, box.YLength, box.ZLength, FreeCAD.Vector(box.XMin, box.YMin, box.ZMin)
                    )
                    missing = block.cut([board.Shape] + [step.Shape for step in steps])
                    self.assertLess(missing.Volume if missing.Solids else 0.0, 1.0, board.Label)
                self.assertLess(lower.Shape.common(upper.Shape).Volume, 1e-3)
                self.assertGreater(lower.Shape.distToShape(upper.Shape)[0], 1e-3)

    def test_steps_enter_newels_no_deeper_than_their_housings(self):
        # A step is housed into a newel as into a board: no deeper than the
        # housing depth from the post face it meets, and notched around the
        # rest of the post. The post stays one solid, of its full height.
        # A notched stair's newels stand in the steps; the winders of a
        # turn converge on the inner newel.
        stair = make_stair(stair_type="Wood")
        stair.Proxy._updating = True
        try:
            stair.Nosing = 30.0
            stair.RisersEnabled = True
            flight = get_flights(stair)[0]
            flight.Proxy._updating = True
            for side in ("Left", "Right"):
                setattr(flight, f"{side}StringerType", "Notched stringer")
                setattr(flight, f"{side}HandrailEnabled", True)
            flight.Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        self.assertTrue(stair.StringerJoinery)
        for name, stair in (("notched", stair), ("winders", self._corner_newel_turn())):
            depth = stair.StringerStepOverlap.Value
            posts = [
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailPost"
            ]
            steps = [
                part
                for part in stair.StepsGroup.Group
                if part.StairDesignerRole in ("Tread", "Riser")
            ]
            entered = 0
            for post in posts:
                bounds = post.Shape.optimalBoundingBox(False, False)
                with self.subTest(stair=name, post=post.Label):
                    self.assertEqual(len(post.Shape.Solids), 1)
                    self.assertTrue(post.Shape.isValid())
                for step in steps:
                    if not step.Shape.BoundBox.intersect(post.Shape.BoundBox):
                        continue
                    step_bounds = step.Shape.BoundBox
                    envelope = self._post_envelope(
                        post, step_bounds.ZMin - 1.0, step_bounds.ZMax + 1.0
                    )
                    inside = step.Shape.common(envelope)
                    if inside.Volume < 1e-3:
                        continue
                    entered += 1
                    # The faces the step meets: it has timber just outside
                    # them. It may lie within the housing depth of those.
                    def side_box(side, start, end):
                        # Over the post face on ``side``, from ``start`` to
                        # ``end`` outwards from it.
                        x0, x1, y0, y1 = bounds.XMin, bounds.XMax, bounds.YMin, bounds.YMax
                        if side == "+x":
                            x0, x1 = bounds.XMax + start, bounds.XMax + end
                        elif side == "-x":
                            x0, x1 = bounds.XMin - end, bounds.XMin - start
                        elif side == "+y":
                            y0, y1 = bounds.YMax + start, bounds.YMax + end
                        else:
                            y0, y1 = bounds.YMin - end, bounds.YMin - start
                        return Part.makeBox(
                            x1 - x0,
                            y1 - y0,
                            step_bounds.ZLength + 2.0,
                            FreeCAD.Vector(x0, y0, step_bounds.ZMin - 1.0),
                        )

                    allowed = [
                        side_box(side, -depth, 0.0)
                        for side in ("+x", "-x", "+y", "-y")
                        if side_box(side, 0.0, 1.0).common(step.Shape).Volume > 1e-3
                    ]
                    with self.subTest(stair=name, post=post.Label, step=step.Label):
                        self.assertTrue(allowed)
                        deep = inside.cut(allowed)
                        self.assertLess(deep.Volume if deep.Solids else 0.0, 1.0)
            self.assertGreater(entered, 0, name)

    def test_housed_newel_board_follows_winder_nosings(self):
        # The second flight's inner board ends at the exit newel and carries
        # the steep winders of the corner. A straight board would have to be
        # far wider than the stair's board to house them all.
        stair, flights = self._short_inner_side_stair("Housed stringer")
        board = next(
            part
            for part in stair.StringersGroup.Group
            if part.SourceFlight == flights[1] and part.Side == "Right"
        )
        self.assertAlmostEqual(board.Width.Value, stair.StringerWidth.Value, places=6)
        self.assertEqual(len(board.Shape.Solids), 1)
        self.assertTrue(board.Shape.isValid())

    @staticmethod
    def _top_at(shape, x, y):
        probe = Part.makeLine(FreeCAD.Vector(x, y, -1000.0), FreeCAD.Vector(x, y, 10000.0))
        crossing = shape.common(probe)
        return crossing.BoundBox.ZMax if crossing.Edges else None

    @staticmethod
    def _bottom_at(shape, x, y):
        probe = Part.makeLine(FreeCAD.Vector(x, y, -1000.0), FreeCAD.Vector(x, y, 10000.0))
        crossing = shape.common(probe)
        return crossing.BoundBox.ZMin if crossing.Edges else None

    def test_housed_boards_keep_timber_under_every_housing(self):
        # Winders turning the corners and converging on the inner newel sink
        # some step corners far below a regular board's lower edge.
        stair, flights = self._short_inner_side_stair("Housed stringer")
        self.assertAlmostEqual(stair.StringerUndersideOffset.Value, 50.0)
        closest = self._closest_housing_margins(stair, flights, 50.0)
        # The lower edge follows the treads rather than one deep pitch: half
        # of them keep the 50 mm square to the board under their closest
        # corner, some 80 mm measured plumb at this pitch. It is one fair
        # curve, which stands a few centimetres further off the others
        # rather than bend at each of them.
        self.assertLess(closest[(len(closest) - 1) // 2], 90.0)
        self.assertLess(closest[len(closest) // 2], 120.0)

    def test_housed_board_underside_position_is_adjustable(self):
        stair, flights = self._short_inner_side_stair("Housed stringer")
        regular = self._closest_housing_margins(stair, flights, 50.0)
        width = stair.StringerWidth.Value
        stair.StringerUndersideOffset = 80.0
        stair.Proxy.rebuild(stair)
        self.assertAlmostEqual(stair.StringerWidth.Value, width + 30.0, places=6)
        deeper = self._closest_housing_margins(stair, flights, 80.0)
        self.assertGreater(deeper[len(deeper) // 2], regular[len(regular) // 2] + 25.0)
        # Measured plumb, the same distance leaves less timber square to the
        # sloping board, and a narrower automatic board.
        self.assertEqual(stair.StringerUndersideOffsetDirection, "Perpendicular")
        stair.StringerUndersideOffsetDirection = "Vertical"
        stair.Proxy.rebuild(stair)
        self.assertLess(stair.StringerWidth.Value, width + 30.0 - 5.0)
        plumb = self._closest_housing_margins(stair, flights, 80.0)
        self.assertLess(plumb[len(plumb) // 2], deeper[len(deeper) // 2] - 10.0)

    def test_open_wedged_housings_let_the_steps_slide_in(self):
        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        self.assertFalse(stair.StringerOpenHousings)
        self.assertFalse(stair.StringerWedgedHousings)

        def board():
            return next(
                part
                for part in stair.StringersGroup.Group
                if part.SourceFlight == flights[1] and part.Side == "Left"
            ).Shape

        # A straight tread of the second flight, which climbs towards -y, its
        # end housed in the left board at x = 790: the board, its outer face
        # on the stair's side at x = 810, stands 20 beyond the steps.
        treads = [
            part.Shape
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == "Tread"
            and part.FlightIndex == 2
            and abs(part.Shape.BoundBox.XMax - 790.0) < 1.0
            and abs(part.Shape.BoundBox.XLength - 660.0) < 1.0
        ]
        self.assertGreater(len(treads), 2)
        bounds = treads[len(treads) // 2].BoundBox
        x = bounds.XMax - 3.0
        # Behind the tread at its top, and under its back end.
        behind = FreeCAD.Vector(x, bounds.YMin - 5.0, bounds.ZMax - 3.0)
        under = FreeCAD.Vector(x, bounds.YMin + 30.0, bounds.ZMin - 4.0)

        def solid_at(point):
            return board().isInside(point, 1e-6, True)

        self.assertTrue(solid_at(behind))
        self.assertTrue(solid_at(under))
        volume = board().Volume
        stair.StringerOpenHousings = True
        stair.Proxy.rebuild(stair)
        self.assertTrue(board().isValid())
        self.assertEqual(len(board().Solids), 1)
        self.assertFalse(solid_at(behind))
        self.assertTrue(solid_at(under))
        # The housings stay within the board: its outer face is whole.
        self.assertTrue(board().isInside(FreeCAD.Vector(805.0, behind.y, behind.z), 1e-6, True))
        opened = board().Volume
        self.assertLess(opened, volume)
        stair.StringerWedgedHousings = True
        stair.Proxy.rebuild(stair)
        self.assertTrue(board().isValid())
        self.assertEqual(len(board().Solids), 1)
        self.assertFalse(solid_at(behind))
        self.assertFalse(solid_at(under))
        self.assertLess(board().Volume, opened)

    def test_open_housings_let_the_risers_slide_up(self):
        from stairdesigner.geometry_joinery import WEDGE_TAPER, _plan_section

        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        # The short board standing on the floor keeps its housings closed:
        # nothing slides into it from below.
        short = next(
            part.Name
            for part in stair.StringersGroup.Group
            if part.SourceFlight == flights[0] and part.Side == "Right"
        )
        closed = stair.Document.getObject(short).Shape.Volume
        # Where each riser, trimmed by the joinery, is housed in the boards
        # as they are before it.
        stair.StringerJoinery = False
        stair.Proxy.rebuild(stair)
        uncut = {board.Name: board.Shape.copy() for board in stair.StringersGroup.Group}
        stair.StringerJoinery = True
        stair.Proxy.rebuild(stair)
        risers = [
            part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Riser"
        ]
        housed = []
        for riser in risers:
            for board in stair.StringersGroup.Group:
                if board.Name == short:
                    continue
                housing = riser.Shape.common(uncut[board.Name])
                if housing.Volume > 1.0:
                    bounds = housing.BoundBox
                    footprint = _plan_section(housing, bounds.Center.z)
                    housed.append((board.Name, footprint.CenterOfMass, bounds))
        self.assertGreater(len(housed), 4)

        def wood(name, x, y, z0, z1):
            line = Part.makeLine(FreeCAD.Vector(x, y, z0), FreeCAD.Vector(x, y, z1))
            return sum(edge.Length for edge in stair.Document.getObject(name).Shape.common(line).Edges)

        stair.StringerJoinery = True
        stair.StringerOpenHousings = True
        for wedged in (False, True):
            stair.StringerWedgedHousings = wedged
            stair.Proxy.rebuild(stair)
            self.assertAlmostEqual(
                stair.Document.getObject(short).Shape.Volume, closed, delta=1.0
            )
            for name, centre, bounds in housed:
                board = stair.Document.getObject(name)
                self.assertTrue(board.Shape.isValid())
                self.assertEqual(len(board.Shape.Solids), 1)
                # Nothing under the housing down to the lower edge.
                self.assertLess(
                    wood(name, centre.x, centre.y, board.Shape.BoundBox.ZMin - 5.0, bounds.ZMax - 0.5),
                    0.5,
                    name,
                )
        # Wedged, the gap behind each riser follows it, angled ones too:
        # open at its foot, closing towards its top.
        stair.Proxy.rebuild(stair)
        angled = 0
        for riser in risers:
            bounds = riser.Shape.BoundBox
            section = _plan_section(riser.Shape, bounds.Center.z)
            edge = max(section.OuterWire.Edges, key=lambda edge: edge.Length)
            direction = edge.Vertexes[-1].Point - edge.Vertexes[0].Point
            direction.z = 0.0
            direction.normalize()
            normal = FreeCAD.Vector(-direction.y, direction.x, 0.0)
            for name, centre, housing_bounds in housed:
                if abs(housing_bounds.ZMin - bounds.ZMin) > 1.0 or not section.isInside(
                    FreeCAD.Vector(centre.x, centre.y, section.CenterOfMass.z), 1e-3, True
                ):
                    continue
                height =housing_bounds.ZMax - housing_bounds.ZMin
                gaps = []
                checked = False
                for side in (normal, -normal):
                    back = max(vertex.Point.dot(side) for vertex in section.Vertexes)
                    point = centre + side * (back - centre.dot(side) + 0.5 * WEDGE_TAPER * height)
                    line = Part.makeLine(
                        FreeCAD.Vector(point.x, point.y, housing_bounds.ZMin + 1.0),
                        FreeCAD.Vector(point.x, point.y, housing_bounds.ZMax - 1.0),
                    )
                    # Only where the board stands behind the riser, not past
                    # its end.
                    if uncut[name].common(line).Length < height - 3.0:
                        gaps.append(False)
                        continue
                    checked = True
                    gaps.append(
                        wood(name, point.x, point.y, housing_bounds.ZMin + 1.0, housing_bounds.ZMin + 0.2 * height)
                        < 0.5
                        and wood(name, point.x, point.y, housing_bounds.ZMax - 0.2 * height, housing_bounds.ZMax - 1.0)
                        > 0.5
                    )
                if checked:
                    self.assertEqual(sum(gaps), 1, name)
                    if abs(direction.x) > 1e-3 and abs(direction.y) > 1e-3:
                        angled += 1
        self.assertGreater(angled, 0)

    def test_no_wedge_is_too_small_to_be_made(self):
        from stairdesigner.stair_bom import flat_pieces

        boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), "Housed stringer")
        stair = self._turning_stair(
            boards,
            boards,
            FlightLength=2300.0,
            StringerOpenHousings=True,
            StringerWedgedHousings=True,
        )
        widths = sorted(
            size.z
            for board in stair.StringersGroup.Group
            for size in [*board.TreadWedges, *board.RiserWedges]
        )
        # A tread ends in its housing 3 mm short of the board's edge.
        self.assertLess(widths[0], 1.0)
        self.assertGreater(widths[1], 5.0)
        wedges = [piece for piece in flat_pieces(stair) if piece.kind == "Wedge"]
        self.assertEqual(len(wedges), len(widths) - 1)

    def test_wedges_fill_the_room_left_on_the_stock(self):
        from stairdesigner.geometry_joinery import WEDGE_TAPER
        from stairdesigner.stair_bom import (
            MINIMUM_WEDGE_WIDTH,
            default_materials,
            flat_pieces,
            stair_layout,
        )

        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        stair.StringerOpenHousings = True
        stair.StringerWedgedHousings = True
        stair.Proxy.rebuild(stair)
        pieces = flat_pieces(stair)
        wedges = [piece for piece in pieces if piece.kind == "Wedge"]
        recorded = sum(
            size.z >= MINIMUM_WEDGE_WIDTH
            for part in stair.StringersGroup.Group
            for name in ("TreadWedges", "RiserWedges")
            for size in getattr(part, name, [])
        )
        self.assertGreater(recorded, 4)
        self.assertEqual(len(wedges), recorded)
        for wedge in wedges:
            # As thick as its housing is deep.
            self.assertAlmostEqual(wedge.thickness, stair.StringerStepOverlap.Value)
            # Tapering 1 in 10 from its tip.
            xs = [x for x, _y in wedge.outline]
            ys = [y for _x, y in wedge.outline]
            self.assertLessEqual(max(ys), WEDGE_TAPER * max(xs) + 1e-6)

        materials, assignment = default_materials(stair, pieces)
        self.assertEqual(assignment["Wedge"], assignment["Stringer"])
        others = [piece for piece in pieces if piece.kind != "Wedge"]
        without, _unassigned = stair_layout(materials, assignment, others)
        layouts, unassigned = stair_layout(materials, assignment, pieces)
        self.assertEqual(unassigned, [])
        # The wedges take no stock of their own.
        self.assertEqual(
            [len(found.stocks) for found in layouts], [len(found.stocks) for found in without]
        )
        placed = [
            item
            for found in layouts
            for stock in found.stocks
            for item in stock.placed
            if item.part.kind == "Wedge"
        ]
        offcuts = [piece for found in layouts for piece in found.unplaced if piece.kind == "Wedge"]
        self.assertEqual(len(placed) + len(offcuts), len(wedges))
        self.assertTrue(placed)
        for found in layouts:
            for stock in found.stocks:
                faces = [
                    Part.Face(
                        Part.makePolygon(
                            [FreeCAD.Vector(x, y, 0) for x, y in item.outline + item.outline[:1]]
                        )
                    )
                    for item in stock.placed
                ]
                for index, face in enumerate(faces):
                    for other in faces[index + 1 :]:
                        self.assertLess(face.common(other).Area, 1.0)

    def test_stringers_end_level_on_a_last_tread_with_no_riser(self):
        # Without a final riser the last tread is the floor: the board over it
        # runs on level instead of climbing a riser that is not there.
        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        floor = stair.FloorHeight.Value
        for end_with_riser in (True, False):
            stair.EndWithRiser = end_with_riser
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            self.document.recompute()
            riser = stair.RiserHeight.Value
            parts = [part for part in stair.StringersGroup.Group if not part.Shape.isNull()]
            self.assertTrue(parts)
            top = max(part.Shape.BoundBox.ZMax for part in parts)
            # Still above the floor-level tread it houses, nowhere near a
            # riser above it.
            self.assertGreater(top, floor, end_with_riser)
            self.assertLess(top, floor + 0.5 * riser, end_with_riser)
            for part in parts:
                self.assertTrue(part.Shape.isValid(), part.Label)

    def test_board_over_a_single_step_comes_down_to_the_floor(self):
        # Two risers and a side exit: the last board starts at the corner,
        # which is higher than its only step. Level from there on it would end
        # 336 mm above the upper floor.
        stair = make_stair(
            floor_height=540.0, flight_length=900.0, width=900.0, steps=2, stair_type="Wood"
        )
        stair.Proxy._updating = True
        try:
            flight = get_flights(stair)[0]
            flight.ExitDirection = "To right"
            flight.LeftStringerType = flight.RightStringerType = "Housed stringer"
            stair.StringerJoinery = False
            stair.EndWithRiser = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        boards = [part for part in stair.StringersGroup.Group if "end board" in part.Label]
        self.assertEqual(len(boards), 1)
        shape = boards[0].Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        box = shape.optimalBoundingBox(False, False)
        ends = (
            FreeCAD.Vector(box.Center.x, box.YMin + 20.0),
            FreeCAD.Vector(box.Center.x, box.YMax - 20.0),
        )
        above = [self._top_at(shape, end.x, end.y) - 540.0 for end in ends]
        self.assertLess(min(above), 80.0)

    def _boards_over_the_last_tread(self, *flights, **settings):
        """Build a stair of ``_turning_stair`` whose housed boards end over its
        last tread, and measure them before any joinery.

        Returns for each side the nosing tips as ``(place, tread top)`` and
        the board's edges as ``(place, upper, lower)``, along its middle.
        """

        stringers = import_module("stairdesigner.object_stringers")
        make_board = stringers.make_housed_stringer_shape
        made = {}

        def recorded(sections, riser_height, side, thickness, width, overlap, *args, **kwargs):
            shape = make_board(
                sections, riser_height, side, thickness, width, overlap, *args, **kwargs
            )
            if not kwargs["final_riser"]:
                # The board is built again under its housings: the last counts.
                made[side] = sections, riser_height, overlap - thickness / 2.0, shape
            return shape

        housed = {"LeftStringerType": "Housed stringer", "RightStringerType": "Housed stringer"}
        with patch.object(stringers, "make_housed_stringer_shape", recorded):
            stair = self._turning_stair(
                *({**housed, **flight} for flight in flights),
                **{"EndWithRiser": False, "StringerJoinery": False, **settings},
            )
        self.assertEqual(set(made), {"Left", "Right"})
        measured = {}
        for side, (sections, riser_height, inside, shape) in made.items():
            self.assertTrue(shape.isValid(), side)
            self.assertEqual(len(shape.Solids), 1, side)
            places = []
            for section in sections:
                near, far = section.left, section.right
                if side == "Right":
                    near, far = far, near
                part = inside / math.dist(near, far)
                places.append([a + (b - a) * part for a, b in zip(near, far)])
            elevations = _stringer_elevations(sections, riser_height)
            runs = [math.dist(first, second) for first, second in zip(places, places[1:])]
            stations = [0.0, *itertools.accumulate(runs)]
            tips = [
                # Most stations stand at the tips already, some at the risers.
                (station - (0.0 if section.profile_nosing_aligned else stair.Nosing.Value), top)
                for station, section, top in zip(stations, sections[:-1], elevations)
            ]
            # Its nosings, and close together over its last metre.
            probes = {max(place, 0.0) for place, _top in tips}
            count = int(min(stations[-1], 1000.0) / 20.0)
            probes.update(stations[-1] - 0.01 - 20.0 * step for step in range(count))
            edges = []
            for place in sorted(probes):
                index = max(i for i, station in enumerate(stations[:-1]) if station <= place)
                part = (place - stations[index]) / runs[index]
                x, y = (a + (b - a) * part for a, b in zip(places[index], places[index + 1]))
                probe = Part.makeLine(
                    FreeCAD.Vector(x, y, -1000.0), FreeCAD.Vector(x, y, 10000.0)
                )
                crossing = shape.common(probe)
                if crossing.Edges:
                    bounds = crossing.BoundBox
                    edges.append((place, bounds.ZMax, bounds.ZMin))
            measured[side] = tips, edges
        return stair, measured

    @staticmethod
    def _upper_edge_at(edges, place):
        after = next(index for index, edge in enumerate(edges) if edge[0] >= place)
        first, second = edges[max(after, 1) - 1], edges[max(after, 1)]
        part = (place - first[0]) / (second[0] - first[0])
        return first[1] + (second[1] - first[1]) * part

    @staticmethod
    def _flights_turning_left(*lengths, **last):
        """The flights of a stair turning left, 900 wide, by their lengths
        along the middle."""

        flights = []
        for index, length in enumerate(lengths):
            inner = 450.0 * ((index > 0) + (index + 1 < len(lengths)))
            flights.append({"LeftLength": length - inner, "RightLength": length + inner})
        flights[-1].update(last)
        return flights

    def test_no_board_widens_before_a_last_tread_without_a_riser(self):
        # The boards used to be level from the last nosing on, and their upper
        # edge, a stiff curve, climbed towards that level over the steps
        # before: 72 wider than the pitch on the quarter turn, more beside
        # winders at the exit. Those of a straight flight ran on uphill.
        turning = self._flights_turning_left
        circular = {"FlightType": "Circular", "InnerRadius": 300.0, "Angle": 270.0}
        stairs = (
            # Whether the last flight's nosings fit one pitch on both sides.
            ("straight", [{}], {"FlightLength": 3500.0}, True),
            ("circular", [circular], {}, True),
            ("landing", turning(2180.0, 1930.0, TurnType="Landing"), {}, False),
            ("quarter turn", turning(1930.0, 1930.0), {}, False),
            ("winders at the exit", turning(2600.0, 1000.0), {}, False),
        )
        for name, flights, settings, one_pitch in stairs:
            stair, boards = self._boards_over_the_last_tread(*flights, **settings)
            offset = stair.StringerNosingOffset.Value
            for side, (tips, edges) in boards.items():
                with self.subTest(stair=name, side=side):
                    self._assert_edge_keeps_to_the_last_nosing(
                        tips, edges, one_pitch, name == "circular"
                    )
                    # It covers every nosing. The curved board's offset is
                    # square to the pitch of the path its steps are measured on.
                    least = 25.0 if name == "circular" else offset
                    for place, top in tips:
                        if place > edges[0][0]:
                            over = self._upper_edge_at(edges, place) - top
                            self.assertGreater(over, least - 0.5, place)

    def _assert_edge_keeps_to_the_last_nosing(self, tips, edges, one_pitch, circular):
        third, second, last = tips[-3:]

        def over(tip):
            return self._upper_edge_at(edges, tip[0]) - tip[1]

        # Along one pitch the edge is a line. Beside winders it is a fair curve
        # standing off uneven nosings by up to 25; drawn towards the level it
        # stood 80 to 170 higher.
        for tip in (second, third):
            if tip is second or one_pitch or tip[0] > last[0] - 250.0:
                self.assertLess(over(tip), over(last) + (1.0 if one_pitch else 30.0))
        at_last = self._upper_edge_at(edges, last[0])
        if one_pitch:
            slope = (at_last - self._upper_edge_at(edges, second[0])) / (last[0] - second[0])
            for place, upper, _lower in edges:
                if second[0] < place < last[0]:
                    # Round a curve the places are measured along chords.
                    line = at_last - slope * (last[0] - place)
                    self.assertAlmostEqual(upper, line, delta=2.0 if circular else 1.0)
        # Behind the last nosing it turns level, no more than 45 higher.
        behind = [edge for edge in edges if edge[0] >= last[0]]
        level = behind[-1][1]
        self.assertGreater(level, at_last)
        self.assertLess(level, at_last + 46.0)
        for place, upper, _lower in behind:
            if place > last[0] + 130.0:
                self.assertAlmostEqual(upper, level, delta=0.1)
        for first, second in zip(edges, edges[1:]):
            self.assertGreater(second[1], first[1] - 0.01, second[0] - last[0])
        if one_pitch and not circular:
            # The lower edge keeps its line to the end.
            first, second = (
                [edge for edge in edges if edge[0] <= last[0] - back][-1] for back in (900.0, 300.0)
            )
            slope = (second[2] - first[2]) / (second[0] - first[0])
            for place, _upper, lower in edges:
                if place > second[0]:
                    self.assertAlmostEqual(lower, second[2] + slope * (place - second[0]), delta=1.0)

    def test_level_end_of_a_board_covers_its_tread_behind_a_corner_and_round_a_curve(self):
        # Steps right behind a corner or a landing, whose board leaves it level
        # and has no room to climb and turn, and curves whose inner board is far
        # steeper than the walking line.
        def behind_a_landing(going):
            flights = self._flights_turning_left(1500.0, 900.0, going)
            flights[1].update({"FlightType": "Straight landing", "ExitDirection": "To left"})
            return flights, {"FloorHeight": 1500.0, "NumberOfSteps": 8}

        def curve(radius, angle):
            return [{"FlightType": "Circular", "InnerRadius": radius, "Angle": angle}], {}

        stairs = {
            "two steps behind a landing": behind_a_landing(800.0),
            "one step behind a landing": behind_a_landing(300.0),
            "a shallow curve": curve(1500.0, 120.0),
            "a tight curve": curve(150.0, 360.0),
        }
        for name, (flights, settings) in stairs.items():
            _stair, boards = self._boards_over_the_last_tread(*flights, **settings)
            for side, (tips, edges) in boards.items():
                with self.subTest(stair=name, side=side):
                    place, top = tips[-1]
                    self.assertGreater(edges[-1][1] - top, 49.5)
                    self.assertLess(edges[-1][1] - top, 160.0)
                    for first, second in zip(edges, edges[1:]):
                        if first[0] > place - 300.0:
                            self.assertGreater(second[1], first[1] - 0.01, second[0] - place)

    def test_an_edge_falling_from_a_corner_ends_level_over_the_last_tread(self):
        paths = import_module("stairdesigner.geometry_stringer_path")
        # Two boards that leave a corner level and whose edge arrives at the
        # last nosing falling: from a corner higher than the only nosing, and
        # over a short step followed by a deep one.
        for parameters, tops, corner in (
            ([0.0, 200.0, 450.0], [1030.0, 1000.0, 1000.0], 1030.0),
            ([0.0, 150.0, 550.0, 800.0], [1000.0, 1180.0, 1190.0, 1190.0], 1000.0),
        ):
            least = tops[-1]
            face = paths.make_stringer_profile_face(
                (0.0, 0.0),
                (1.0, 0.0),
                parameters,
                tops,
                250.0,
                start_block=paths.EdgeBlock(0.0, corner),
                last_tread=paths.LastTread(1, 0.0, least),
            )
            nosing, end = parameters[-2:]
            for place in (nosing, nosing + 60.0, nosing + 150.0, end - 0.01):
                with self.subTest(nosings=parameters, behind=place - nosing):
                    over = self._top_at(face, place, 0.0) - least
                    self.assertGreater(over, -0.1)
                    self.assertLess(over, 45.0)

    def test_an_edge_is_rounded_into_its_level_without_a_kink(self):
        paths = import_module("stairdesigner.geometry_stringer_path")
        straight = paths.FairCurve.line(0.0, 1000.0, 0.8, 0.0)
        curved = paths.FairCurve.through([(0.0, 0.0), (400.0, 380.0), (1000.0, 800.0)])
        # A steep edge turns over a shorter length: it rises by 45 at most.
        steep = paths.FairCurve.line(0.0, 1000.0, 1.5, 0.0)
        for name, edge, length in (
            ("straight", straight, 112.5),
            ("curved", curved, None),
            ("steep", steep, 60.0),
        ):
            # The level may be asked for higher than the turn reaches at once.
            for higher in (0.0, 120.0):
                with self.subTest(edge=name, higher=higher):
                    least = edge.value(700.0) + higher
                    turned = paths.levelled_off(edge, 700.0, 1000.0, least)
                    tip, _half, end = turned.knots[-3:]
                    if length and not higher:
                        self.assertAlmostEqual(tip, 700.0)
                        self.assertAlmostEqual(end - tip, length)
                        self.assertAlmostEqual(turned.value(end) - turned.value(tip), 45.0)
                    self.assertGreater(turned.value(1000.0), least - 0.05)
                    self.assertAlmostEqual(turned.value(end), turned.value(1000.0))
                    for place in range(0, int(tip), 50):
                        self.assertAlmostEqual(turned.value(place), edge.value(place))
                    for knot in turned.knots[-3:]:
                        for read in (turned.value, turned.slope, turned.bend):
                            self.assertAlmostEqual(read(knot - 1e-7), read(knot + 1e-7), places=5)

    def test_bill_of_materials_lists_the_stock_of_every_member(self):
        import csv
        import io

        from stairdesigner.stair_bom import stair_stock, stock_csv, stock_totals

        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        self.assertNotIn("BomStockLayout", stair.PropertiesList)
        treads = {
            part.Label: part.Shape
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == "Tread"
        }
        rows = stair_stock(stair)
        stringers = [row for row in rows if row["kind"] == "Stringer"]
        self.assertTrue(stringers)
        for row in stringers:
            self.assertAlmostEqual(row["thickness"], stair.StringerThickness.Value, delta=1.0)
            self.assertGreater(row["length"], row["width"])
        # Every tread once, its stock as thick as the step.
        tread_rows = [row for row in rows if row["kind"] == "Tread"]
        self.assertEqual(
            sorted(label for row in tread_rows for label in row["parts"]), sorted(treads)
        )
        for row in tread_rows:
            self.assertAlmostEqual(row["thickness"], stair.StepThickness.Value, delta=1.0)
        widest = max(row["width"] for row in tread_rows)

        # Glued up from narrower planks: every tread is covered by its strips.
        plank = 200.0
        self.assertLess(plank, widest)
        rows = stair_stock(stair, plank)
        covered = {}
        for row in rows:
            if row["kind"] not in ("Tread", "Tread strip"):
                continue
            self.assertLessEqual(row["width"], plank + 1.0)
            self.assertAlmostEqual(row["stock_width"], plank)
            for label in row["parts"]:
                if row["kind"] == "Tread strip":
                    # Strips are numbered after their tread.
                    label = label.rsplit(" (", 1)[0]
                covered[label] = covered.get(label, 0.0) + row["length"] * row["width"]
        self.assertEqual(sorted(covered), sorted(treads))
        for label, shape in treads.items():
            top = max(shape.Faces, key=lambda face: face.Area).Area
            self.assertGreaterEqual(covered[label], top - 1.0, label)
        self.assertIn(
            plank, [width for _thickness, width, _length in stock_totals(rows)]
        )
        table = list(csv.reader(io.StringIO(stock_csv(rows))))
        self.assertEqual(table[0][0], "Part")
        self.assertEqual(len(table), len(rows) + 3 + len(stock_totals(rows)))

    def test_stock_list_tells_materials_and_shapes(self):
        # The pieces of a row share their size, not always their shape: the
        # list gives how many shapes, as many as the drawings, and the
        # materials chosen for the kind.
        import csv
        import io

        from stairdesigner.stair_bom import flat_pieces, stair_stock, stock_csv
        from stairdesigner.stair_drawing import distinct_parts

        stair, _flights = self._short_inner_side_stair("Notched stringer", handrails=False)
        pieces = flat_pieces(stair)
        rows = stair_stock(stair, pieces=pieces)

        def table(*args):
            found = list(csv.reader(io.StringIO(stock_csv(*args))))
            return [dict(zip(found[0], line)) for line in found[1 : len(rows) + 1]]

        plain = table(rows)
        self.assertEqual({line["Material"] for line in plain}, {""})
        listed = table(rows, {"Tread": ["Oak", "Beech"], "Stringer": "Pine"})
        materials = {line["Part"]: line["Material"] for line in listed}
        self.assertEqual(materials["Tread"], "Oak, Beech")
        self.assertEqual(materials["Stringer"], "Pine")
        shapes = {}
        for line in listed:
            self.assertLessEqual(1, int(line["Shapes"]))
            self.assertLessEqual(int(line["Shapes"]), int(line["Quantity"]))
            shapes[line["Part"]] = shapes.get(line["Part"], 0) + int(line["Shapes"])
        self.assertEqual(shapes["Tread"], len(distinct_parts(pieces, ("Tread",))))
        # Strips are cut from their tread's material.
        strips = stair_stock(stair, 200.0, pieces)
        text = stock_csv(strips, {"Tread": ["Oak"]})
        self.assertTrue(
            any(line.startswith("Tread strip,") and ",Oak," in line for line in text.splitlines())
        )

    def test_board_depth_is_probed_under_its_face(self):
        # A board's thickness is the depth of material under its face,
        # probed at several points, all in one section of the board.
        from stairdesigner.stair_bom import _depth_under, _probe_depths

        up = FreeCAD.Vector(0.0, 0.0, 1.0)

        def at(x, y, z=40.0):
            return FreeCAD.Vector(x, y, z)

        def top(shape):
            return next(
                face
                for face in shape.Faces
                if abs(face.BoundBox.ZMin - 40.0) < 1e-6 and face.BoundBox.ZLength < 1e-6
            )

        def depths(shape, points):
            return [
                None if depth is None else round(depth, 6)
                for depth in _probe_depths(shape, points, up)
            ]

        board = Part.makeBox(600.0, 600.0, 40.0)
        self.assertEqual(depths(board, [at(100.0, 100.0), at(450.0, 300.0)]), [40.0, 40.0])
        self.assertEqual(depths(board, []), [])
        self.assertEqual(_depth_under(board, top(board), up), 40.0)

        # Over a housing cut from underneath there is less of it: the
        # thickness is the depth most of the points find.
        housed = board.cut(Part.makeBox(130.0, 600.0, 15.0, FreeCAD.Vector(220.0, 0.0, 0.0)))
        self.assertEqual(depths(housed, [at(100.0, 100.0), at(300.0, 300.0)]), [40.0, 25.0])
        self.assertEqual(_depth_under(housed, top(housed), up), 40.0)

        # At the foot of a block standing on the board, the probe starts
        # along the block's side: a stretch of its own, of no depth.
        block = Part.makeBox(300.0, 300.0, 100.0, FreeCAD.Vector(300.0, 300.0, 40.0))
        stepped = board.fuse(block).removeSplitter()
        self.assertEqual(depths(stepped, [at(300.0, 450.0), at(150.0, 150.0)]), [0.01, 40.0])
        self.assertEqual(_depth_under(stepped, top(stepped), up), 40.0)

        # So it does under another solid set on the board without being
        # fused with it; that one is as deep as itself.
        lying = Part.makeBox(300.0, 600.0, 25.0, FreeCAD.Vector(0.0, 0.0, 40.0))
        pair = Part.makeCompound([board, lying])
        self.assertEqual(depths(pair, [at(150.0, 300.0), at(450.0, 300.0)]), [0.01, 40.0])
        self.assertEqual(depths(pair, [at(150.0, 300.0, 65.0)]), [25.0])

        # Faces alone hold no material.
        self.assertEqual(depths(Part.Shell(board.Faces), [at(100.0, 100.0)]), [None])

    def test_outlines_are_measured_only_where_they_are_near(self):
        from stairdesigner.stair_nesting import _distance, _x_at

        first = [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)]
        second = [(130.0, 10.0), (200.0, 10.0), (200.0, 80.0), (110.0, 80.0)]
        # From the corner of the first to the slanted edge of the second.
        apart = 1300.0 / math.hypot(20.0, 70.0)
        self.assertAlmostEqual(_distance(first, second), apart)
        self.assertEqual(_distance(second, first), _distance(first, second))
        # Told how far apart they are at most, the edges further than that
        # are passed over; told too little, they are all measured after all.
        for within in (50.0, 18.0, 5.0):
            with self.subTest(within=within):
                self.assertEqual(_distance(first, second, within), _distance(first, second))

        # Where an outline crosses levels given from the lowest up: its
        # edges are dropped as the levels pass them.
        outline = [(0.0, 0.0), (100.0, 0.0), (60.0, 80.0), (0.0, 80.0)]
        levels = [0.0, 40.0, 80.0, 90.0]
        self.assertEqual(_x_at(outline, levels, True), [100.0, 80.0, 60.0, None])
        self.assertEqual(_x_at(outline, levels, False), [0.0, 0.0, 0.0, None])
        self.assertEqual(_x_at(outline, [], True), [])

    def test_points_beyond_an_outline_are_told_in_the_plane(self):
        # Flattening a board asks which corners of its faces reach past its
        # largest one: told from the outline, as the face itself tells it.
        from stairdesigner.stair_nesting import point_in_outline, points_beyond

        outline = [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (40.0, 50.0), (40.0, 80.0), (0.0, 80.0)]
        self.assertTrue(point_in_outline((20.0, 60.0), outline))
        self.assertFalse(point_in_outline((70.0, 65.0), outline))
        within = [
            (20.0, 60.0),
            (50.0, 0.0),
            (100.3, 25.0),
            (70.0, 50.4),
            # Off a corner, by less than half a millimetre.
            (-0.3, -0.3),
        ]
        beyond = [(100.6, 25.0), (70.0, 65.0), (-0.4, -0.4), (40.6, 79.0)]
        self.assertEqual(points_beyond(within + beyond, outline, 0.5), beyond)
        self.assertEqual(points_beyond([], outline, 0.5), [])
        face = Part.Face(
            Part.makePolygon([FreeCAD.Vector(x, y, 0.0) for x, y in outline + outline[:1]])
        )
        for point in within + beyond:
            with self.subTest(point=point):
                self.assertEqual(
                    face.isInside(FreeCAD.Vector(point[0], point[1], 0.0), 0.5, True),
                    point in within,
                )

    def test_tapered_parts_pair_head_to_tail_on_the_stock(self):
        from stairdesigner.stair_nesting import lay_out, polygon_area

        # Two winder-like treads, nosing along X, tapering across it: turned
        # half a turn, one fits along the other's back on a narrow plank.
        tread = [(0.0, 0.0), (900.0, 0.0), (900.0, 400.0), (0.0, 120.0)]
        other = [(0.0, 0.0), (900.0, 0.0), (900.0, 400.0), (0.0, 120.0)]
        stocks, unplaced = lay_out([("a", tread), ("b", other)], 3000.0, 530.0, 5.0)
        self.assertEqual(unplaced, [])
        self.assertEqual(len(stocks), 1)
        placed = stocks[0].placed
        self.assertEqual(sorted(item.turned for item in placed), [False, True])
        for item in placed:
            self.assertAlmostEqual(polygon_area(item.outline), polygon_area(tread))
            for x, y in item.outline:
                self.assertTrue(-1e-6 <= x <= 3000.0 + 1e-6 and -1e-6 <= y <= 530.0 + 1e-6)
            # Half a turn keeps the grain along the plank.
            xs = [x for x, _y in item.outline]
            self.assertAlmostEqual(max(xs) - min(xs), 900.0)
        faces = [
            Part.Face(Part.makePolygon([FreeCAD.Vector(x, y, 0) for x, y in item.outline + item.outline[:1]]))
            for item in placed
        ]
        self.assertLess(faces[0].common(faces[1]).Area, 1e-6)
        self.assertGreaterEqual(faces[0].distToShape(faces[1])[0], 5.0 - 1e-6)
        # A part larger than the stock is reported, not lost.
        stocks, unplaced = lay_out([("big", [(0, 0), (4000, 0), (4000, 100), (0, 100)])], 3000.0, 300.0)
        self.assertEqual((stocks, unplaced), ([], ["big"]))

    def test_stock_layout_counts_planks_and_exports_dxf(self):
        from stairdesigner.stair_bom import (
            Material,
            default_materials,
            flat_pieces,
            set_stair_materials,
            stair_layout,
            stair_materials,
        )
        from stairdesigner.stair_dxf import stock_dxf

        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        pieces = flat_pieces(stair)
        boards = [piece for piece in pieces if piece.kind == "Stringer"]
        self.assertEqual(
            len(boards),
            len([part for part in stair.StringersGroup.Group if not part.Shape.isNull()]),
        )
        # Housed boards lie with their housings up, to the overlap's depth;
        # mortises for the next board's tenon go deeper, never through.
        overlap = stair.StringerStepOverlap.Value
        for board in boards:
            depths = [depth for depth, _outline in board.pockets + board.back_pockets]
            self.assertIn(round(overlap, 2), [depth for depth, _outline in board.pockets], board.label)
            self.assertLess(max(depths), board.thickness - 1.0, board.label)

        materials, assignment = default_materials(stair, pieces)
        # Each material keeps its own cut spacing.
        materials[1].spacing = 3.2
        set_stair_materials(stair, materials, assignment)
        self.assertEqual([material.spacing for material in stair_materials(stair)[0]], [5.0, 3.2, 5.0])
        longest = max(board.length for board in boards)
        self.assertGreater(materials[0].length, longest)
        # A board longer than the planks is reported, not dropped.
        length = materials[0].length
        materials[0].length = longest - 10.0
        layouts, _unassigned = stair_layout(materials, assignment, pieces)
        self.assertIn(max(boards, key=lambda board: board.length), layouts[0].unplaced)
        materials[0].length = length
        layouts, unassigned = stair_layout(materials, assignment, pieces)
        self.assertEqual(unassigned, [])
        self.assertEqual(len(layouts), 3)
        for found in layouts:
            self.assertEqual(found.unplaced, [])
            material = found.material
            for stock in found.stocks:
                faces = []
                for item in stock.placed:
                    for x, y in item.outline:
                        self.assertGreaterEqual(x, -1e-6)
                        self.assertGreaterEqual(y, -1e-6)
                        self.assertLessEqual(x, material.length + 1e-6)
                        self.assertLessEqual(y, material.width + 1e-6)
                    faces.append(
                        Part.Face(
                            Part.makePolygon(
                                [FreeCAD.Vector(x, y, 0) for x, y in item.outline + item.outline[:1]]
                            )
                        )
                    )
                for index, face in enumerate(faces):
                    for other in faces[index + 1 :]:
                        self.assertLess(face.common(other).Area, 1.0)
        # Treads wider than their planks come as strips, all laid out.
        treads = [found for found in layouts if found.material.name in assignment["Tread"]][0]
        kinds = {item.part.kind for stock in treads.stocks for item in stock.placed}
        self.assertIn("Tread strip", kinds)

        # One panel for everything: the thinner risers get panels of their own.
        panel = Material("Panel", 2500.0, 1250.0)
        layouts, unassigned = stair_layout(
            [panel], {"Stringer": "Panel", "Tread": "Panel", "Riser": "Panel"}, pieces
        )
        self.assertEqual(unassigned, [])
        self.assertEqual(
            [found.thickness for found in layouts],
            [stair.StepThickness.Value, stair.RiserThickness.Value],
        )
        kinds = [{item.part.kind for stock in found.stocks for item in stock.placed} for found in layouts]
        self.assertNotIn("Tread strip", kinds[0])
        self.assertEqual(kinds[1], {"Riser"})

        text = stock_dxf(treads.stocks)
        self.assertTrue(text.endswith("0\nEOF\n"))
        self.assertEqual(
            text.count("\nPOLYLINE\n"),
            len(treads.stocks) + sum(len(stock.placed) for stock in treads.stocks),
        )
        stringers = [found for found in layouts if found.material.name == "Panel"][0]
        self.assertIn("\nPOCKET_", stock_dxf(stringers.stocks))

    def _listed_boards(self, stair):
        """Return ``(piece, board)`` for each stringer board ``stair`` lists:
        the flat piece and the solid it was taken from."""

        from stairdesigner import stair_bom

        flatten = stair_bom._flatten
        boards = []

        def kept(kind, label, board, *more):
            piece = flatten(kind, label, board, *more)
            if kind == "Stringer":
                boards.append((piece, board))
            return piece

        with patch.object(stair_bom, "_flatten", kept):
            stair_bom.flat_pieces(stair)
        self.assertGreater(len(boards), 1)
        return boards

    @staticmethod
    def _listed_cuts(piece):
        """Return ``(near, far, outline)`` of all ``piece`` lists to cut out,
        its depths from the upper face."""

        return (
            [(0.0, depth, outline) for depth, outline in piece.pockets]
            + [
                (piece.thickness - depth, piece.thickness, outline)
                for depth, outline in piece.back_pockets
            ]
            + piece.edge_slots
        )

    @staticmethod
    def _board_space(piece, board, near, far, outline):
        """Return the space over ``outline`` in ``board``, between two depths
        from its upper face."""

        origin, along, across = piece.frame
        up = along.cross(across)
        surface = max(vertex.Point.dot(up) for vertex in board.Vertexes)
        points = [
            origin + along * x + across * y + up * (surface - far - origin.dot(up))
            for x, y in outline
        ]
        return Part.Face(Part.makePolygon(points + points[:1])).extrude(up * (far - near))

    def _assert_board_as_listed(self, piece, board, outline, cuts):
        """A blank cut to ``outline``, with the ``cuts`` taken out, is ``board``."""

        blank = self._board_space(piece, board, 0.0, piece.thickness, outline)
        if cuts:
            blank = blank.cut([self._board_space(piece, board, *cut) for cut in cuts], 0.01)
        # Faces all but in one plane count as in one: a file rounds its points.
        common = blank.common([board], 0.01).Volume
        # Of some 30 dm3: 0.5 cm3.
        self.assertLess(board.Volume - common, 500.0, f"{piece.label}: timber cut away")
        self.assertLess(blank.Volume - common, 500.0, f"{piece.label}: timber left over")

    def test_what_is_cut_from_a_face_has_no_timber_over_it(self):
        rails = {"LeftHandrailEnabled": True, "RightHandrailEnabled": True}
        for stringer_type, handrails, corner in itertools.product(
            ("Housed stringer", "Notched stringer"), (False, True), ("none", "landing", "winders")
        ):
            sides = {**self._both_stringers(stringer_type), **(rails if handrails else {})}
            flights = {
                "none": [sides],
                "landing": [
                    sides,
                    {**self._landing_flight("Straight", "Straight", stringer_type, 900.0), **sides},
                    sides,
                ],
                "winders": [sides, {**sides, "Angle": 90.0}],
            }[corner]
            # A winder meets its board at a slant and its housing's walls lean
            # with it, one of them out over the floor, by up to 20.5 mm here. The
            # list gives the outline of the floor, that lip included. Unlike
            # what lies over a slot, a lip has no flat side towards the floor.
            leaning = corner == "winders" and stringer_type == "Housed stringer"
            with self.subTest(stringer_type=stringer_type, handrails=handrails, corner=corner):
                boards = self._listed_boards(self._turning_stair(*flights))
                for piece, board in boards:
                    for near, far, outline in self._listed_cuts(piece):
                        space = self._board_space(piece, board, near, far, outline)
                        timber = space.common(board)
                        if leaning and (near, far, outline) not in piece.edge_slots:
                            up = piece.frame[1].cross(piece.frame[2])
                            walls = Part.Compound(
                                [
                                    face
                                    for face in space.Faces
                                    if abs(face.normalAt(0.0, 0.0).dot(up)) < 0.5
                                ]
                            )
                            inward = up * (1.0 if near else -1.0)
                            # Depths are listed to 0.01 mm: so far a cut may
                            # reach past its floor.
                            floor = max(v.Point.dot(inward) for v in space.Vertexes) - 0.01
                            for face in timber.Faces:
                                if face.Area > 1.0 and face.CenterOfMass.dot(inward) < floor:
                                    self.assertLess(
                                        face.normalAt(0.0, 0.0).dot(inward),
                                        0.999,
                                        (piece.label, near, far),
                                    )
                            for vertex in timber.Vertexes:
                                self.assertLess(
                                    vertex.distToShape(walls)[0], 21.0, (piece.label, near, far)
                                )
                        else:
                            self.assertLess(
                                timber.Volume, 1e-3 * space.Volume, (piece.label, near, far)
                            )
                    for near, far, outline in piece.edge_slots:
                        # Any nearer to a face it would be cut from there.
                        for level in (near - 1.0, far):
                            self.assertGreaterEqual(level, 0.0)
                            self.assertLessEqual(level + 1.0, piece.thickness)
                            beside = self._board_space(piece, board, level, level + 1.0, outline)
                            self.assertGreater(
                                beside.common(board).Volume, 0.99 * beside.Volume, piece.label
                            )
                if handrails and stringer_type == "Housed stringer":
                    # Its balusters stand in the top edge.
                    self.assertGreater(max(len(piece.edge_slots) for piece, _board in boards), 5)

    def test_a_board_is_its_outline_less_what_is_cut_out(self):
        sides = {
            **self._both_stringers("Housed stringer"),
            "LeftHandrailEnabled": True,
            "RightHandrailEnabled": True,
        }
        landing = {
            **self._landing_flight("Straight", "Straight", "Housed stringer", 900.0),
            **sides,
        }
        for piece, board in self._listed_boards(self._turning_stair(sides, landing, sides)):
            with self.subTest(piece=piece.label):
                self._assert_board_as_listed(piece, board, piece.outline, self._listed_cuts(piece))

    def test_a_dxf_file_tells_what_to_cut_from_each_board(self):
        import re

        from stairdesigner.stair_dxf import DXF_ENCODING, stock_dxf
        from stairdesigner.stair_nesting import lay_out

        sides = {
            **self._both_stringers("Housed stringer"),
            "LeftHandrailEnabled": True,
            "RightHandrailEnabled": True,
        }
        boards = self._listed_boards(self._turning_stair(sides))
        stocks, unplaced = lay_out(
            [(piece, piece.outline) for piece, _board in boards], 5000.0, 1250.0, 10.0
        )[:2]
        self.assertFalse(unplaced)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "boards.dxf")
            with open(path, "w", encoding=DXF_ENCODING) as file:
                file.write(stock_dxf(stocks))
            with open(path, encoding=DXF_ENCODING) as file:
                lines = file.read().split("\n")
        drawn = []
        entity = None
        for code, value in zip(lines[0::2], lines[1::2]):
            if code == "0":
                entity = value
                if entity == "POLYLINE":
                    drawn.append([None, []])
            elif code == "8" and entity == "POLYLINE":
                drawn[-1][0] = value
            elif code in ("10", "20") and entity == "VERTEX":
                if code == "10":
                    drawn[-1][1].append([])
                drawn[-1][1][-1].append(float(value))

        def depth(text):
            return float(text.replace("_", "."))

        layers = set()
        base = 0.0
        for stock in stocks:
            for placed in stock.placed:
                board = next(board for piece, board in boards if piece is placed.part)
                # How it lies on its stock, undone.
                (x0, y0), (x1, y1), (x2, y2) = placed.map([(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)])
                left, right = (pick(x for x, _y in placed.outline) for pick in (min, max))
                low, high = (pick(y for _x, y in placed.outline) for pick in (min, max))
                outline, cuts = None, []
                for layer, points in drawn:
                    points = [(x, y - base) for x, y in points]
                    if layer == "STOCK" or not all(
                        left - 0.01 < x < right + 0.01 and low - 0.01 < y < high + 0.01
                        for x, y in points
                    ):
                        continue
                    points = [
                        (
                            (x - x0) * (x1 - x0) + (y - y0) * (y1 - y0),
                            (x - x0) * (x2 - x0) + (y - y0) * (y2 - y0),
                        )
                        for x, y in points
                    ]
                    layers.add(layer)
                    pocket = re.fullmatch(r"(BACK_)?POCKET_(\d+(?:_\d+)?)", layer)
                    slot = re.fullmatch(r"EDGE_SLOT_(\d+(?:_\d+)?)_TO_(\d+(?:_\d+)?)", layer)
                    if layer == "CUT":
                        outline = points
                    elif slot:
                        cuts.append((depth(slot[1]), depth(slot[2]), points))
                    elif pocket[1]:
                        far = placed.part.thickness
                        cuts.append((far - depth(pocket[2]), far, points))
                    else:
                        cuts.append((0.0, depth(pocket[2]), points))
                with self.subTest(piece=placed.part.label):
                    self.assertEqual(len(cuts), len(self._listed_cuts(placed.part)))
                    self._assert_board_as_listed(placed.part, board, outline, cuts)
            base += stock.width + 100.0
        self.assertIn("EDGE_SLOT_10_TO_30", layers)

    def test_a_slot_partly_open_to_a_face_is_a_pocket_there(self):
        from stairdesigner.stair_bom import _flatten, tread_strips
        from stairdesigner.stair_drawing import distinct_parts
        from stairdesigner.stair_nesting import polygon_area

        # Cut 60 mm deep in the end of the board, 10 mm under its face, and
        # a pocket 10 mm deep over the half of it.
        def board(slot=60.0):
            return Part.makeBox(400.0, 100.0, 40.0).cut(
                [
                    Part.makeBox(slot, 40.0, 20.0, FreeCAD.Vector(0.0, 20.0, 10.0)),
                    Part.makeBox(30.0, 100.0, 10.0, FreeCAD.Vector(0.0, 0.0, 30.0)),
                ]
            )

        up = FreeCAD.Vector(0.0, 0.0, 1.0)

        piece = _flatten("Stringer", "Board", board(), up)

        def box(outline):
            origin, along, across = piece.frame
            points = [origin + along * x + across * y for x, y in outline]
            xs, ys = [point.x for point in points], [point.y for point in points]
            return tuple(round(value) for value in (min(xs), min(ys), max(xs), max(ys)))

        self.assertEqual(
            sorted((depth, box(outline)) for depth, outline in piece.pockets),
            [(10.0, (0, 0, 30, 20)), (10.0, (0, 60, 30, 100)), (30.0, (0, 20, 30, 60))],
        )
        self.assertEqual(piece.back_pockets, [])
        self.assertEqual(
            [(near, far, box(outline)) for near, far, outline in piece.edge_slots],
            [(10.0, 30.0, (30, 20, 60, 60))],
        )
        self._assert_board_as_listed(piece, board(), piece.outline, self._listed_cuts(piece))
        # A board with a deeper slot is another part. Strips are cut with theirs.
        pieces = [piece, _flatten("Stringer", "Deeper", board(70.0), up)]
        for each in pieces:
            each.source = self
        self.assertEqual(len(distinct_parts(pieces, ("Stringer",))), 2)
        slots = [slot for strip in tread_strips(piece, 50.0) for slot in strip.edge_slots]
        self.assertEqual([slot[:2] for slot in slots], [(10.0, 30.0)] * 2)
        self.assertAlmostEqual(sum(polygon_area(slot[2]) for slot in slots), 1200.0, places=3)

    def test_tread_grain_follows_the_nosing(self):
        from stairdesigner.stair_bom import default_materials, flat_pieces, stair_layout

        # Winders taper: the back edge of many is longer than their nosing,
        # and must not be taken for it.
        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        pieces = flat_pieces(stair)
        risers = {
            part.Index: part.Shape
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == "Riser"
        }
        treads = [piece for piece in pieces if piece.kind == "Tread"]
        self.assertEqual(len(treads), 10)
        longer_back = 0
        for piece in treads:
            with self.subTest(tread=piece.label):
                origin, along, across = piece.frame
                # The riser under a tread's nosing runs along it.
                riser = risers[piece.source.Index]
                face = max(riser.Faces, key=lambda found: found.Area)
                normal = face.normalAt(*face.Surface.parameter(face.CenterOfMass))
                self.assertAlmostEqual(abs(normal.dot(across)), 1.0, places=6)
                # The nosing is the low side of the outline, along X, and
                # the riser stands under that side.
                self.assertTrue(piece.nosing_low)
                low = [x for x, y in piece.outline if y < 1e-6]
                self.assertGreater(max(low) - min(low), 100.0)
                self.assertLess((riser.CenterOfMass - origin).dot(across), piece.width / 2.0)
                # Whatever its longest edge is.
                edges = [
                    edge
                    for edge in piece.source.Shape.Edges
                    if edge.Curve.TypeId == "Part::GeomLine"
                    and abs(edge.Vertexes[0].Point.z - edge.Vertexes[-1].Point.z) < 1e-6
                ]
                longest = max(edges, key=lambda edge: edge.Length)
                direction = longest.Vertexes[-1].Point - longest.Vertexes[0].Point
                if direction.normalize().cross(along).Length > 1e-3:
                    longer_back += 1
        self.assertGreater(longer_back, 0)

        # On the stock the parts are only ever turned half a turn: the
        # nosing stays along the planks.
        materials, assignment = default_materials(stair, pieces)
        layouts, _unassigned = stair_layout(materials, assignment, pieces)
        placed = [
            item
            for found in layouts
            for stock in found.stocks
            for item in stock.placed
            if item.part.kind in ("Tread", "Tread strip")
        ]
        self.assertGreaterEqual(len(placed), len(treads))
        for item in placed:
            (x0, y0), (x1, y1) = item.map([(0.0, 0.0), (1.0, 0.0)])
            self.assertAlmostEqual(y0, y1, places=9)
            self.assertAlmostEqual(abs(x1 - x0), 1.0, places=9)

    def test_tread_made_before_going_was_recorded_keeps_its_longest_edge(self):
        from stairdesigner.stair_bom import flat_pieces

        stair = make_stair()
        tread = next(
            part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"
        )
        told = next(piece for piece in flat_pieces(stair) if piece.source is tread)
        tread.GoingDirection = FreeCAD.Vector()
        guessed = next(piece for piece in flat_pieces(stair) if piece.source is tread)
        # A straight tread's nosing is its longest edge: both ways agree.
        self.assertAlmostEqual(
            told.length, max(edge.Length for edge in tread.Shape.Edges), places=6
        )
        self.assertAlmostEqual(guessed.length, told.length, places=6)
        self.assertAlmostEqual(guessed.width, told.width, places=6)
        self.assertAlmostEqual(abs(guessed.frame[1].dot(told.frame[1])), 1.0, places=9)

    def test_bevelled_risers_are_listed_at_their_full_length(self):
        from stairdesigner.stair_bom import flat_pieces

        # A winder's riser crosses the stair on the skew: its ends are cut
        # on the bevel and neither of its faces is as long as the board.
        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        risers = [piece for piece in flat_pieces(stair) if piece.kind == "Riser"]
        self.assertGreater(len(risers), 8)
        bevelled = 0
        for piece in risers:
            with self.subTest(riser=piece.label):
                shape = piece.source.Shape
                origin, along, _across = piece.frame
                reach = [vertex.Point.dot(along) for vertex in shape.Vertexes]
                self.assertAlmostEqual(piece.length, max(reach) - min(reach), delta=0.5)
                self.assertAlmostEqual(origin.dot(along), min(reach), delta=0.5)
                face = max(shape.Faces, key=lambda found: found.Area)
                span = [vertex.Point.dot(along) for vertex in face.Vertexes]
                if max(reach) - min(reach) > max(span) - min(span) + 1.0:
                    bevelled += 1
        self.assertGreater(bevelled, 0)

    def _boards(self, kind, sizes):
        from stairdesigner.stair_bom import FlatPiece

        return [
            FlatPiece(
                kind,
                f"{kind} {index}",
                40.0,
                [(0.0, 0.0), (length, 0.0), (length, width), (0.0, width)],
            )
            for index, (length, width) in enumerate(sizes, start=1)
        ]

    def _stocks(self, layouts):
        """Return the kinds and lengths of the parts on each material's stocks."""

        return {
            found.material.name: [
                sorted((item.part.kind, item.part.length) for item in stock.placed)
                for stock in found.stocks
            ]
            for found in layouts
        }

    def test_parts_go_to_another_of_their_materials_where_it_saves_stock(self):
        from stairdesigner.stair_bom import Material, stair_layout

        beech = Material("Beech", 3000.0, 650.0)
        oak = Material("Oak", 2600.0, 650.0)
        # The long stringer only fits the beech, and leaves no room beside
        # it for the short ones; the treads leave a strip of oak free.
        stringers = self._boards("Stringer", [(2800.0, 400.0), (1000.0, 340.0), (1000.0, 340.0)])
        treads = self._boards("Tread", [(800.0, 300.0)] * 3)
        pieces = stringers + treads
        long_one = [("Stringer", 2800.0)]
        short_ones = [("Stringer", 1000.0)] * 2

        # One material each: a second beech panel for the short stringers.
        layouts, unassigned = stair_layout(
            [beech, oak], {"Stringer": "Beech", "Tread": "Oak"}, pieces
        )
        self.assertEqual(unassigned, [])
        self.assertEqual(
            self._stocks(layouts),
            {"Beech": [long_one, short_ones], "Oak": [[("Tread", 800.0)] * 3]},
        )

        # Stringers of beech or oak: the short ones fill the oak, saving
        # the second beech panel. Treads stay on their only material.
        for names in (["Beech", "Oak"], ["Oak", "Beech"]):
            with self.subTest(stringers=names):
                layouts, unassigned = stair_layout(
                    [beech, oak], {"Stringer": names, "Tread": ["Oak"]}, pieces
                )
                self.assertEqual(unassigned, [])
                self.assertEqual([found.unplaced for found in layouts], [[], []])
                self.assertEqual(
                    self._stocks(layouts),
                    {
                        "Beech": [long_one],
                        "Oak": [sorted(short_ones + [("Tread", 800.0)] * 3)],
                    },
                )

        # More treads fill the oak: the stringers would take another oak
        # panel for the beech one they free, so they keep to the first of
        # their materials.
        more = stringers + self._boards("Tread", [(800.0, 300.0)] * 6)
        layouts, _unassigned = stair_layout(
            [beech, oak], {"Stringer": ["Beech", "Oak"], "Tread": ["Oak"]}, more
        )
        self.assertEqual(
            self._stocks(layouts),
            {"Beech": [long_one, short_ones], "Oak": [[("Tread", 800.0)] * 6]},
        )
        # Listed the other way round they start on the oak, where they
        # fit, and stay as long as the beech saves nothing.
        layouts, _unassigned = stair_layout(
            [beech, oak], {"Stringer": ["Oak", "Beech"], "Tread": ["Oak"]}, more
        )
        found = self._stocks(layouts)
        self.assertEqual(found["Beech"], [long_one])
        self.assertEqual(len(found["Oak"]), 2)
        self.assertEqual(
            sorted(part for stock in found["Oak"] for part in stock),
            sorted(short_ones + [("Tread", 800.0)] * 6),
        )

        # A material that is not in the table, or has no size, is no choice.
        layouts, unassigned = stair_layout(
            [beech, Material("Oak", 0.0, 650.0)],
            {"Stringer": ["Pine", "Oak", "Beech"], "Tread": ["Oak"]},
            pieces,
        )
        self.assertEqual(unassigned, treads)
        self.assertEqual(self._stocks(layouts), {"Beech": [long_one, short_ones]})

    def test_wedges_fill_each_of_their_materials_in_turn(self):
        from stairdesigner.stair_bom import FlatPiece, Material, stair_layout

        full = Material("Full", 1000.0, 300.0)
        roomy = Material("Roomy", 1000.0, 300.0)
        stringers = self._boards("Stringer", [(1000.0, 300.0)])
        treads = self._boards("Tread", [(500.0, 300.0)])
        wedges = [
            FlatPiece("Wedge", f"wedge {index}", 0.0, [(0.0, 0.0), (120.0, 0.0), (120.0, 12.0)])
            for index in range(3)
        ]
        pieces = stringers + treads + wedges
        assignment = {"Stringer": "Full", "Tread": "Roomy", "Wedge": ["Full", "Roomy"]}
        layouts, unassigned = stair_layout([full, roomy], assignment, pieces)
        self.assertEqual(unassigned, [])
        self.assertEqual([found.unplaced for found in layouts], [[], []])
        self.assertEqual(
            {
                found.material.name: sorted(
                    item.part.kind for stock in found.stocks for item in stock.placed
                )
                for found in layouts
            },
            {"Full": ["Stringer"], "Roomy": ["Tread"] + ["Wedge"] * 3},
        )
        # Nor are they cut from stock thinner than they are.
        thick = FlatPiece("Wedge", "thick", 41.0, wedges[0].outline)
        layouts, _unassigned = stair_layout([full, roomy], assignment, pieces + [thick])
        self.assertEqual([found.unplaced for found in layouts], [[], [thick]])
        # On the full one alone they are left to the offcuts.
        assignment["Wedge"] = "Full"
        layouts, _unassigned = stair_layout([full, roomy], assignment, pieces)
        self.assertEqual([len(found.unplaced) for found in layouts], [3, 0])

    def test_kinds_keep_several_materials(self):
        from stairdesigner.stair_bom import Material, set_stair_materials, stair_materials

        stair = make_stair()
        materials = [Material("Beech", 3000.0, 650.0), Material("Oak", 2600.0, 650.0, 3.2)]
        set_stair_materials(
            stair, materials, {"Stringer": ["Beech", "Oak", "Beech", ""], "Tread": "Oak"}
        )
        found, assignment = stair_materials(stair)
        self.assertEqual(found, materials)
        self.assertEqual(
            assignment, {"Stringer": ["Beech", "Oak"], "Tread": ["Oak"], "Riser": [], "Wedge": []}
        )
        self.assertEqual(stair.BomStringerMaterials, ["Beech", "Oak"])
        # Parts may be turned over on their stock unless told otherwise.
        self.assertTrue(stair.BomFlipParts)

        # A stair saved when each kind had one material keeps it.
        for kind, name in (("Stringer", "Beech"), ("Tread", "Oak"), ("Riser", "")):
            stair.setPropertyStatus(f"Bom{kind}Materials", "-LockDynamic")
            stair.removeProperty(f"Bom{kind}Materials")
            stair.addProperty("App::PropertyString", f"Bom{kind}Material", "Bill of materials", "")
            setattr(stair, f"Bom{kind}Material", name)
        stair.Proxy.onDocumentRestored(stair)
        self.assertEqual(
            [name for name in stair.PropertiesList if name.startswith("Bom") and "Material" in name],
            sorted(
                [
                    "BomMaterialLengths",
                    "BomMaterialNames",
                    "BomMaterialSpacings",
                    "BomMaterialWidths",
                    "BomRiserMaterials",
                    "BomStringerMaterials",
                    "BomTreadMaterials",
                    "BomWedgeMaterials",
                ]
            ),
        )
        self.assertEqual(
            stair_materials(stair)[1],
            {"Stringer": ["Beech"], "Tread": ["Oak"], "Riser": [], "Wedge": []},
        )

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_checkable_combo_box_keeps_several_items_ticked(self):
        from stairdesigner.taskpanel_widgets import _CheckableComboBox

        combo = _CheckableComboBox("None")
        changes = []
        combo.checkedChanged.connect(lambda: changes.append(combo.checked_data()))
        combo.set_items([("Beech", 1), ("Oak", 2), ("Pine", 3)], [2])
        self.assertEqual((combo.checked_data(), combo.checked_text()), ([2], "Oak"))
        # Filling it is not a change of the user's.
        self.assertEqual(changes, [])
        combo.toggle(0)
        combo.toggle(2)
        combo.toggle(1)
        self.assertEqual(changes, [[1, 2], [1, 2, 3], [1, 3]])
        self.assertEqual(combo.checked_text(), "Beech, Pine")
        combo.toggle(0)
        combo.toggle(2)
        self.assertEqual((combo.checked_data(), combo.checked_text()), ([], "None"))
        # Renamed items keep their ticks; other items are ticked as told.
        combo.toggle(1)
        combo.set_items([("Hêtre", 1), ("Chêne", 2), ("Pine", 3)], combo.checked_data())
        self.assertEqual(combo.checked_text(), "Chêne")
        combo.set_items([("Chêne", 2), ("Sapin", 4)], [4, 9])
        self.assertEqual((combo.checked_data(), combo.checked_text()), ([4], "Sapin"))

    def _check_stock(self, stock, sources, spacing):
        """Check the parts of a stock lie on it, apart, as their outlines tell."""

        faces = []
        for item in stock.placed:
            for x, y in item.outline:
                self.assertTrue(-1e-6 <= x <= stock.length + 1e-6, item.part)
                self.assertTrue(-1e-6 <= y <= stock.width + 1e-6, item.part)
            # Where the part's own outline goes on the stock, turned or not.
            for (x, y), (mapped_x, mapped_y) in zip(item.outline, item.map(sources[item.part])):
                self.assertAlmostEqual(x, mapped_x, places=6)
                self.assertAlmostEqual(y, mapped_y, places=6)
            faces.append(
                Part.Face(
                    Part.makePolygon(
                        [FreeCAD.Vector(x, y, 0) for x, y in item.outline + item.outline[:1]]
                    )
                )
            )
        for index, face in enumerate(faces):
            for other in faces[index + 1 :]:
                self.assertLess(face.common(other).Area, 1e-6)
                self.assertGreaterEqual(face.distToShape(other)[0], spacing - 1e-6)

    def test_parts_nest_by_their_shapes_where_rectangles_waste_stock(self):
        from stairdesigner.stair_nesting import lay_out

        def boxes_overlap(stock):
            boxes = [
                (
                    min(x for x, _y in item.outline),
                    min(y for _x, y in item.outline),
                    max(x for x, _y in item.outline),
                    max(y for _x, y in item.outline),
                )
                for item in stock.placed
            ]
            return any(
                a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
                for index, a in enumerate(boxes)
                for b in boxes[index + 1 :]
            )

        # An angle as large as its stock, and a board that only fits in its
        # hollow: their rectangles take a stock each.
        angle = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 150.0), (150.0, 150.0), (150.0, 600.0), (0.0, 600.0)]
        board = [(0.0, 0.0), (700.0, 0.0), (700.0, 400.0), (0.0, 400.0)]
        sources = {"angle": angle, "board": board}
        stocks, unplaced = lay_out(list(sources.items()), 1000.0, 600.0, 5.0)
        self.assertEqual(unplaced, [])
        self.assertEqual(len(stocks), 1)
        self.assertEqual(sorted(item.part for item in stocks[0].placed), ["angle", "board"])
        self.assertTrue(boxes_overlap(stocks[0]))
        self._check_stock(stocks[0], sources, 5.0)
        # Too close to the angle for the cut spacing, they keep a stock each.
        wide = [(0.0, 0.0), (700.0, 0.0), (700.0, 448.0), (0.0, 448.0)]
        stocks, _unplaced = lay_out([("angle", angle), ("board", wide)], 1000.0, 600.0, 5.0)
        self.assertEqual(len(stocks), 2)
        stocks, _unplaced = lay_out([("angle", angle), ("board", wide)], 1000.0, 600.0, 0.0)
        self.assertEqual(len(stocks), 1)
        self._check_stock(stocks[0], {"angle": angle, "board": wide}, 0.0)

        # Two angles and a board. Paired by their rectangles the angles
        # leave the board no room: all three are nested anew, the angles
        # one inside the other around the board.
        sources = {"first": angle, "second": list(angle), "board": [(0.0, 0.0), (680.0, 0.0), (680.0, 440.0), (0.0, 440.0)]}
        stocks, unplaced = lay_out(list(sources.items()), 1200.0, 800.0, 5.0)
        self.assertEqual(unplaced, [])
        self.assertEqual(len(stocks), 1)
        self.assertEqual(len(stocks[0].placed), 3)
        self.assertTrue(boxes_overlap(stocks[0]))
        self._check_stock(stocks[0], sources, 5.0)

        # Fillers go in the room the shapes leave, without stock of their own.
        wedge = [(0.0, 0.0), (120.0, 0.0), (120.0, 12.0)]
        sources.update({"wedge": wedge, "plank": [(0.0, 0.0), (900.0, 0.0), (900.0, 300.0), (0.0, 300.0)]})
        stocks, unplaced = lay_out(
            [(name, sources[name]) for name in ("first", "second", "board")],
            1200.0,
            800.0,
            5.0,
            [("wedge", wedge), ("plank", sources["plank"])],
        )
        self.assertEqual(unplaced, ["plank"])
        self.assertEqual(len(stocks), 1)
        self.assertEqual(
            sorted(item.part for item in stocks[0].placed), ["board", "first", "second", "wedge"]
        )
        self._check_stock(stocks[0], sources, 5.0)

        # Rectangles that already fill their stock as well as can be stay
        # where their rectangles put them: in rows, none turned.
        planks = {index: [(0.0, 0.0), (800.0, 0.0), (800.0, 290.0), (0.0, 290.0)] for index in range(6)}
        stocks, _unplaced = lay_out(list(planks.items()), 2500.0, 600.0, 5.0)
        self.assertEqual(len(stocks), 1)
        self.assertFalse(boxes_overlap(stocks[0]))
        self.assertEqual({item.turned for item in stocks[0].placed}, {False})
        self.assertEqual(
            sorted({min(y for _x, y in item.outline) for item in stocks[0].placed}), [0.0, 295.0]
        )

    def test_stair_parts_nest_between_each_other(self):
        from stairdesigner.stair_bom import flat_pieces
        from stairdesigner.stair_nesting import lay_out, polygon_area

        # Curved stringers and tapered winders leave room around them that
        # their rectangles hide: on these panels they take four by their
        # rectangles, three by their shapes. The end board keeps the block
        # at the exit's corner, as the boards were when this was measured:
        # with the flight's board keeping it, the heuristic takes four.
        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        keeper = next(
            part
            for part in stair.StringersGroup.Group
            if part.StairDesignerRole == "LeftStringer" and part.FlightIndex == 2
        )
        keeper.OverrideEndCornerBlock = True
        keeper.EndCornerBlock = "Upper board"
        stair.Proxy.rebuild(stair)
        sources = {
            piece.label: piece.outline
            for piece in flat_pieces(stair)
            if piece.kind in ("Stringer", "Tread")
        }
        self.assertEqual(len(sources), 15)
        # Laid 4 mm apart: 5 mm, the inner board carrying the last steps of
        # the exit takes a fourth panel.
        stocks, unplaced = lay_out(list(sources.items()), 3000.0, 700.0, 4.0)
        self.assertEqual(unplaced, [])
        self.assertEqual(len(stocks), 3)
        self.assertEqual(
            sorted(item.part for stock in stocks for item in stock.placed), sorted(sources)
        )
        for stock in stocks:
            self._check_stock(stock, sources, 4.0)
        boxes = {}
        for part, outline in sources.items():
            length = max(x for x, _y in outline) - min(x for x, _y in outline)
            height = max(y for _x, y in outline) - min(y for _x, y in outline)
            boxes[part] = [(0.0, 0.0), (length, 0.0), (length, height), (0.0, height)]
        stocks, _unplaced = lay_out(list(boxes.items()), 3000.0, 700.0, 4.0)
        self.assertEqual(len(stocks), 4)
        # Their rectangles cover most of the three panels, their wood
        # some two thirds.
        rectangles = sum(
            (max(x for x, _y in outline) - min(x for x, _y in outline))
            * (max(y for _x, y in outline) - min(y for _x, y in outline))
            for outline in sources.values()
        )
        wood = sum(polygon_area(outline) for outline in sources.values())
        self.assertGreater(rectangles, 0.8 * 3 * 3000.0 * 700.0)
        self.assertLess(wood, 0.7 * 3 * 3000.0 * 700.0)

    def test_parts_are_turned_over_where_it_saves_stock(self):
        from stairdesigner.stair_bom import FlatPiece, Material, stair_layout
        from stairdesigner.stair_dxf import FLIPPED_MARK, stock_dxf
        from stairdesigner.stair_nesting import lay_out

        # Two tapered boards, one the mirror image of the other: turned
        # half a turn their slopes cross; one laid on its other face, they
        # lie along each other on one plank.
        left = [(0.0, 0.0), (900.0, 0.0), (0.0, 400.0)]
        right = [(0.0, 0.0), (900.0, 0.0), (900.0, 400.0)]
        sources = {"left": left, "right": right}

        def way_round(points):
            return 0.0 < sum(
                x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1])
            )

        stocks, unplaced = lay_out(list(sources.items()), 1000.0, 400.0, 5.0)
        self.assertEqual((len(stocks), unplaced), (2, []))
        self.assertEqual([item.flipped for stock in stocks for item in stock.placed], [False, False])
        for allowed in (("left", "right"), ("left",), ("right",)):
            with self.subTest(allowed=allowed):
                stocks, unplaced = lay_out(
                    list(sources.items()), 1000.0, 400.0, 5.0, flip=lambda part: part in allowed
                )
                self.assertEqual((len(stocks), unplaced), (1, []))
                over = [item.part for item in stocks[0].placed if item.flipped]
                self.assertEqual(len(over), 1)
                self.assertIn(over[0], allowed)
                self._check_stock(stocks[0], sources, 5.0)
                # Laid on its other face a part is its mirror image:
                # its outline runs the other way round.
                for item in stocks[0].placed:
                    self.assertEqual(
                        way_round(item.outline) != way_round(sources[item.part]), item.flipped
                    )

        # In a stair's layout, parts with housings keep the face they are
        # cut from up; so do all with stock of one finished face.
        oak = Material("Oak", 1000.0, 400.0)
        pocket = [(10.0, [(100.0, 50.0), (200.0, 50.0), (200.0, 100.0), (100.0, 100.0)])]

        def stocks_of(housed, flip=True):
            pieces = [
                FlatPiece("Riser", "left", 18.0, left, list(pocket) if "left" in housed else []),
                FlatPiece("Riser", "right", 18.0, right, list(pocket) if "right" in housed else []),
            ]
            layouts, unassigned = stair_layout([oak], {"Riser": "Oak"}, pieces, flip)
            self.assertEqual(unassigned, [])
            return layouts[0].stocks

        for housed in ((), ("left",), ("right",)):
            with self.subTest(housed=housed):
                stocks = stocks_of(housed)
                self.assertEqual(len(stocks), 1)
                over = [item.part.label for item in stocks[0].placed if item.flipped]
                self.assertEqual(len(over), 1)
                self.assertNotIn(over[0], housed)
                # The drawing tells which part lies on its other face.
                self.assertEqual(stock_dxf(stocks).count(FLIPPED_MARK), 1)
                self.assertIn(f"{over[0]}{FLIPPED_MARK}\n", stock_dxf(stocks))
        self.assertEqual(len(stocks_of(("left", "right"))), 2)
        stocks = stocks_of((), flip=False)
        self.assertEqual(len(stocks), 2)
        self.assertNotIn(FLIPPED_MARK, stock_dxf(stocks))

    def test_stock_rows_know_the_parts_they_list(self):
        from stairdesigner.stair_bom import flat_pieces, stair_stock

        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        stair.StringerOpenHousings = True
        stair.StringerWedgedHousings = True
        stair.Proxy.rebuild(stair)
        pieces = flat_pieces(stair)
        rows = stair_stock(stair, 0.0, pieces)
        self.assertEqual({row["kind"] for row in rows}, {"Stringer", "Tread", "Riser", "Wedge"})
        members = [
            part
            for group in (stair.StringersGroup, stair.StepsGroup)
            for part in group.Group
            if not part.Shape.isNull()
        ]
        listed = []
        for row in rows:
            with self.subTest(row=row["parts"]):
                if row["kind"] == "Wedge":
                    # Cut from offcuts: no parts of the document.
                    self.assertEqual(row["sources"], [])
                    continue
                # A stringer part of several boards is listed board by
                # board, each with its rank after the part's name.
                self.assertEqual(
                    sorted({label.rsplit(" (", 1)[0] for label in row["parts"]}),
                    sorted(part.Label for part in row["sources"]),
                )
                for part in row["sources"]:
                    self.assertIn(part.Name, [member.Name for member in members])
                listed.extend(part.Name for part in row["sources"])
        self.assertEqual(sorted(set(listed)), sorted(member.Name for member in members))
        # Strips are listed with the tread they are glued up into.
        strips = [row for row in stair_stock(stair, 100.0, pieces) if row["kind"] == "Tread strip"]
        self.assertTrue(strips)
        for row in strips:
            self.assertTrue(row["sources"])
            self.assertEqual({part.StairDesignerRole for part in row["sources"]}, {"Tread"})
            self.assertEqual(
                sorted({label.rsplit(" (", 1)[0] for label in row["parts"]}),
                sorted(part.Label for part in row["sources"]),
            )

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_selecting_a_stock_row_selects_its_parts(self):
        import FreeCADGui
        from PySide import QtCore
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = make_stair()
        panel = StairDesignerTaskPanel(stair)
        try:
            panel.section_tabs.setCurrentWidget(panel.section_widgets["bom"])
            panel.bom_tabs.setCurrentIndex(0)
            panel._refresh_bom_pieces()
            tree = panel.bom_tree
            self.assertEqual(tree.topLevelItemCount(), len(panel.bom_rows))
            rows = {row["kind"]: index for index, row in enumerate(panel.bom_rows)}
            self.assertIn("Tread", rows)
            self.assertIn("Riser", rows)

            def selected():
                return sorted(part.Name for part in FreeCADGui.Selection.getSelection())

            def choose(kind):
                # As a click without a key, whatever keys an earlier test left pressed.
                flags = QtCore.QItemSelectionModel
                tree.setCurrentItem(
                    tree.topLevelItem(rows[kind]), 0, flags.ClearAndSelect | flags.Rows
                )

            def parts(kind):
                return sorted(part.Name for part in panel.bom_rows[rows[kind]]["sources"])

            other = stair.StepsGroup
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(other)
            # Measuring again fills the list anew: the selection stays.
            panel._refresh_bom()
            self.assertEqual(selected(), [other.Name])
            choose("Tread")
            self.assertGreater(len(parts("Tread")), 1)
            self.assertEqual(selected(), parts("Tread"))
            # The stair shows its parts within itself: they are selected
            # by their path from it, as a click in the view selects them,
            # or the view does not highlight them.
            paths = [
                (found.Object.Name, name)
                for found in FreeCADGui.Selection.getSelectionEx("", 0)
                for name in found.SubElementNames
            ]
            self.assertEqual(
                sorted(paths), sorted((stair.Name, f"{name}.") for name in parts("Tread"))
            )
            # Another row replaces them; several rows add up.
            choose("Riser")
            self.assertEqual(selected(), parts("Riser"))
            tree.topLevelItem(rows["Tread"]).setSelected(True)
            self.assertEqual(selected(), sorted(parts("Tread") + parts("Riser")))
        finally:
            FreeCADGui.Selection.clearSelection()
            panel.reject()

    def test_stock_layout_sketch_moves_each_part_as_a_whole(self):
        import re

        from stairdesigner.stair_bom import default_materials, flat_pieces, stair_layout
        from stairdesigner.stair_sketch import (
            HANDLE_LENGTH,
            STOCK_GAP,
            make_stock_sketch,
            remove_stock_sketch,
            stock_sketch,
        )

        stair = make_stair()
        document = stair.Document
        pieces = flat_pieces(stair)
        materials, assignment = default_materials(stair, pieces)
        layouts, _unassigned = stair_layout(materials, assignment, pieces)
        stocks = [stock for found in layouts for stock in found.stocks]
        placed = [item for stock in stocks for item in stock.placed]
        self.assertGreater(len(stocks), 1)
        self.assertGreater(len(placed), 4)
        self.assertIsNone(stock_sketch(stair))

        sketch = make_stock_sketch(stair, layouts)
        self.assertIs(stock_sketch(stair), sketch)
        self.assertEqual(sketch.TypeId, "Sketcher::SketchObject")
        self.assertIn(stair.Label, sketch.Label)
        self.assertEqual(sketch.solve(), 0)
        self.assertEqual(
            (sketch.ConflictingConstraints, sketch.RedundantConstraints, sketch.MalformedConstraints),
            ([], [], []),
        )
        geometry = sketch.Geometry
        constraints = sketch.Constraints

        # The stocks: construction lines that stay put, one above the other.
        blocked = [found.First for found in constraints if found.Type == "Block"]
        self.assertEqual(len(blocked), 4 * len(stocks))
        base = 0.0
        for index, stock in enumerate(stocks):
            edges = [geometry[edge] for edge in blocked[4 * index : 4 * index + 4]]
            for edge in blocked[4 * index : 4 * index + 4]:
                self.assertTrue(sketch.getConstruction(edge))
            xs = [point.x for edge in edges for point in (edge.StartPoint, edge.EndPoint)]
            ys = [point.y for edge in edges for point in (edge.StartPoint, edge.EndPoint)]
            self.assertAlmostEqual(min(xs), 0.0)
            self.assertAlmostEqual(max(xs), stock.length)
            self.assertAlmostEqual(min(ys), base)
            self.assertAlmostEqual(max(ys), base + stock.width)
            base += stock.width + STOCK_GAP

        # The parts: each a group named after it, its outline as it lies
        # on its stock, with a level handle inside it.
        groups = [found for found in constraints if found.Type == "Group"]
        self.assertEqual(len(groups), len(placed))
        self.assertEqual(len({group.Name for group in groups}), len(groups))
        handles = {}
        sizes = {}
        for found, item in zip(groups, placed):
            # A name a constraint may have: "Step 1 (1/2)" is "Step_1_1_2".
            self.assertEqual(found.Name, re.sub(r"\W+", "_", item.part.label).strip("_"))
            sizes[found.Name] = len(item.outline)
            handle = found.First
            self.assertTrue(sketch.getConstruction(handle))
            line = geometry[handle]
            self.assertAlmostEqual(line.StartPoint.y, line.EndPoint.y)
            self.assertLessEqual(line.length(), HANDLE_LENGTH + 1e-6)
            handles[found.Name] = handle
        # Every other geometry is the outline of a part, drawn for cutting.
        outline = [
            index for index in range(sketch.GeometryCount) if not sketch.getConstruction(index)
        ]
        self.assertEqual(len(outline), sum(sizes.values()))
        # The handles only slide: kept level and as long as they are by
        # constraints out of sight.
        hidden = [found for found in constraints if found.InVirtualSpace]
        self.assertEqual(
            sorted(found.Type for found in hidden),
            ["Distance"] * len(groups) + ["Horizontal"] * len(groups),
        )
        self.assertEqual(sorted(found.First for found in hidden), sorted(2 * list(handles.values())))

        def positions():
            return [
                (line.StartPoint.x, line.StartPoint.y, line.EndPoint.x, line.EndPoint.y)
                for line in sketch.Geometry
            ]

        # Dragged by its outline, which drags its handle, by one end of
        # the handle or by the other, a part moves as a whole and alone.
        name, handle = sorted(handles.items())[len(handles) // 2]
        size = sizes[name]
        for position, move in ((0, (37.0, -12.0)), (1, (-20.0, 55.0)), (2, (5.0, 5.0))):
            with self.subTest(dragged=position):
                before = positions()
                sketch.moveGeometries([(handle, position)], FreeCAD.Vector(*move, 0.0), True)
                self.assertEqual(sketch.solve(), 0)
                moved = [
                    index
                    for index, (old, new) in enumerate(zip(before, positions()))
                    if max(abs(a - b) for a, b in zip(old, new)) > 1e-7
                ]
                # Its outline and its handle.
                self.assertEqual(len(moved), size + 1)
                self.assertIn(handle, moved)
                for index in moved:
                    old, new = before[index], positions()[index]
                    for a, b, by in zip(old, new, move + move):
                        self.assertAlmostEqual(b - a, by, places=6)

        # Made again it replaces the one before; it lies in front of the
        # stair, clear of it.
        count = len(document.Objects)
        again = make_stock_sketch(stair, layouts)
        self.assertEqual(len(document.Objects), count)
        self.assertEqual(again.Name, f"{stair.Name}_StockLayout")
        bounds = FreeCAD.BoundBox()
        for group in (stair.StringersGroup, stair.StepsGroup):
            for part in group.Group if group else ():
                bounds.add(part.Shape.BoundBox)
        self.assertLess(again.Placement.Base.y + base - STOCK_GAP, bounds.YMin)
        self.assertEqual(again.solve(), 0)
        # Nothing laid out: no sketch.
        self.assertIsNone(make_stock_sketch(stair, []))
        self.assertIsNone(stock_sketch(stair))
        make_stock_sketch(stair, layouts)
        remove_stock_sketch(stair)
        self.assertIsNone(stock_sketch(stair))

    @staticmethod
    def _cut_board(*cuts):
        """A board 1000 by 300, 40 thick, less the boxes between the corners given."""

        board = Part.makeBox(1000.0, 300.0, 40.0)
        for low, high in cuts:
            size = [end - start for start, end in zip(low, high)]
            board = board.cut(Part.makeBox(*size, FreeCAD.Vector(*low)))
        return board

    def test_groove_open_at_the_edge_does_not_slit_the_outline(self):
        from stairdesigner.stair_bom import _flatten

        # Neither face is whole: each has a groove running out through the edge.
        board = self._cut_board(
            ((400.0, -10.0, 20.0), (430.0, 200.0, 50.0)),
            ((600.0, -10.0, -10.0), (640.0, 200.0, 15.0)),
        )
        piece = _flatten("Stringer", "Board", board, FreeCAD.Vector(0.0, 0.0, 1.0))
        # The grooves are cut to their depth, the board is cut out past them.
        self.assertEqual(
            sorted((round(x, 3), round(y, 3)) for x, y in piece.outline),
            [(0.0, 0.0), (0.0, 300.0), (1000.0, 0.0), (1000.0, 300.0)],
        )
        # The larger one opens upwards.
        self.assertEqual([depth for depth, _outline in piece.pockets], [15.0])
        self.assertEqual([depth for depth, _outline in piece.back_pockets], [20.0])

    def test_board_cut_alike_on_both_faces_does_not_turn_over(self):
        from stairdesigner.stair_bom import _flatten

        # A tenon with a cheek on each face, one a hair longer or shorter,
        # whichever way the board's normal is told.
        for hair in (-0.01, 0.0, 0.01):
            for lying, direction in ((True, (0.0, 0.0, 1.0)), (False, (0.0, 1.0, 0.0))):
                board = self._cut_board(
                    ((900.0, -10.0, 30.0), (1010.0, 310.0, 50.0)),
                    ((900.0 + hair, -10.0, -10.0), (1010.0, 310.0, 10.0)),
                )
                if not lying:
                    board.rotate(FreeCAD.Vector(), FreeCAD.Vector(1.0, 0.0, 0.0), -90.0)
                normal = FreeCAD.Vector(*direction)
                for told in (normal, -normal):
                    with self.subTest(hair=hair, lying=lying, told=tuple(told)):
                        _origin, along, across = _flatten("Stringer", "Board", board, told).frame
                        self.assertAlmostEqual(along.cross(across).dot(normal), 1.0, places=6)

    def test_tread_strips_keep_the_mortises(self):
        from stairdesigner.stair_bom import FlatPiece, tread_strips

        def rectangle(x0, y0, x1, y1):
            return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

        # The second mortise lies across the first glue line.
        mortises = [
            (20.0, rectangle(20.0, 30.0, 40.0, 50.0)),
            (20.0, rectangle(20.0, 110.0, 40.0, 130.0)),
        ]
        first = [(20.0, 30.0, 40.0, 50.0), (20.0, 110.0, 40.0, 120.0)]
        second = [(20.0, 0.0, 40.0, 10.0)]
        for attribute in ("pockets", "back_pockets"):
            with self.subTest(side=attribute):
                tread = FlatPiece("Tread", "Step 1", 40.0, rectangle(0.0, 0.0, 900.0, 280.0))
                setattr(tread, attribute, mortises)
                strips = tread_strips(tread, 120.0)
                self.assertEqual([round(strip.width) for strip in strips], [120, 120, 40])
                found = []
                for strip in strips:
                    pockets = getattr(strip, attribute)
                    self.assertEqual({depth for depth, _outline in pockets} - {20.0}, set())
                    self.assertEqual(len(strip.pockets + strip.back_pockets), len(pockets))
                    found.append(
                        [
                            tuple(
                                round(pick(point[axis] for point in outline), 3)
                                for pick in (min, max)
                                for axis in (0, 1)
                            )
                            for _depth, outline in pockets
                        ]
                    )
                self.assertEqual(found, [first, second, []])

    def test_curved_stringers_are_listed_unrolled(self):
        from stairdesigner.stair_bom import (
            default_materials,
            flat_pieces,
            kind_label,
            stair_layout,
            stair_stock,
            stock_csv,
        )
        from stairdesigner.stair_drawing import distinct_parts

        housed = {
            "LeftStringerType": "Housed stringer",
            "RightStringerType": "Housed stringer",
        }
        stair = self._turning_stair({**self._CIRCULAR_FLIGHT, **housed})
        pieces = [piece for piece in flat_pieces(stair) if piece.kind == "Stringer"]
        boards = stair.StringersGroup.Group
        self.assertEqual([piece.label for piece in pieces], [board.Label for board in boards])
        self.assertEqual(len(pieces), 2)
        for piece, board in zip(pieces, boards):
            with self.subTest(board=board.Label):
                self.assertAlmostEqual(piece.thickness, board.Thickness.Value, places=3)
                # The housings are cut from one side: the other one, whole,
                # tells the outline, as it is at the outer radius.
                sides = {}
                for face in board.Shape.Faces:
                    if face.Surface.TypeId == "Part::GeomCylinder":
                        radius = face.Surface.Radius
                        sides[radius] = sides.get(radius, 0.0) + face.Area
                outer = max(sides)
                area = max(sides[radius] * outer / radius for radius in (min(sides), outer))
                self.assertAlmostEqual(
                    Part.Face(
                        Part.makePolygon(
                            [
                                FreeCAD.Vector(*point)
                                for point in piece.outline + piece.outline[:1]
                            ]
                        )
                    ).Area,
                    area,
                    delta=area * 1e-3,
                )
                # As long as its slope over the 270 degrees it turns.
                arc = math.radians(270.0) * outer
                self.assertGreater(piece.length, arc)
                self.assertLess(piece.length, 1.1 * math.hypot(arc, 2800.0))
                self.assertEqual((piece.pockets, piece.back_pockets), ([], []))
                self.assertIs(piece.source, board)
                self.assertIsNone(piece.frame)

        # The list tells them from boards sawn from a plank.
        self.assertEqual([piece.bent for piece in flat_pieces(stair)], [True] * 2 + [False] * 29)
        rows = stair_stock(stair)
        for row in rows:
            self.assertEqual(row["bent"], row["kind"] == "Stringer", row["parts"])
        self.assertEqual(stock_csv(rows).count("\nStringer (curved),"), 2)
        self.assertNotEqual(kind_label("Stringer", True), kind_label("Stringer"))

        # Stock is found for them; no view of the part shows them unrolled.
        layouts, unassigned = stair_layout(*default_materials(stair, pieces), pieces)
        self.assertEqual(unassigned, [])
        self.assertEqual([found.unplaced for found in layouts], [[]])
        self.assertEqual(sum(len(stock.placed) for stock in layouts[0].stocks), 2)
        self.assertEqual(distinct_parts(pieces), [])

    def test_curved_stringers_are_listed_with_their_tenons(self):
        # Between newels a tenon on either end reaches past the board's sides,
        # of which one alone was unrolled: up to 62 mm of its length.
        from stairdesigner.stair_bom import _minimum_rectangle, flat_pieces

        for kind in ("Housed stringer", "Notched stringer"):
            boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), kind)
            stair = self._turning_stair({**self._CIRCULAR_FLIGHT, **self._RAILS, **boards})
            pieces = [piece for piece in flat_pieces(stair) if piece.bent]
            self.assertEqual(len(pieces), 2)
            for piece in pieces:
                with self.subTest(board=piece.label):
                    shape = piece.source.Shape
                    side = max(
                        (f for f in shape.Faces if f.Surface.TypeId == "Part::GeomCylinder"),
                        key=lambda face: face.Surface.Radius,
                    ).Surface
                    points = [
                        point - side.Center
                        for edge in shape.Edges
                        for point in edge.discretize(Number=50)
                    ]
                    # Turned for the quarter the board leaves open to lie
                    # where the angles jump.
                    middle = sum(points, FreeCAD.Vector())
                    start = math.atan2(middle.y, middle.x)
                    unrolled = []
                    for point in points:
                        angle = math.atan2(point.y, point.x) - start
                        angle = (angle + math.pi) % (2.0 * math.pi) - math.pi
                        unrolled.append((angle * side.Radius, point.z))
                    _angle, length, width = _minimum_rectangle(unrolled)
                    self.assertAlmostEqual(piece.length, length, delta=0.2)
                    self.assertAlmostEqual(piece.width, width, delta=0.2)
                    # Its tenons show in the outline, which is no rectangle.
                    self.assertGreater(len(piece.outline), 8)

    def test_curved_stringers_of_any_sweep_are_one_board(self):
        # Most of the way round, a housed board was taken for one too short to
        # build, and a notched one was built of ruled patches.
        from stairdesigner.stair_bom import flat_pieces

        for kind, sweeps in (
            ("Housed stringer", (330.0, 345.0, -345.0)),
            ("Notched stringer", (90.0, 270.0, -345.0)),
        ):
            for sweep in sweeps:
                with self.subTest(kind=kind, sweep=sweep):
                    stair = self._turning_stair(
                        {
                            **self._CIRCULAR_FLIGHT,
                            "Angle": sweep,
                            "LeftStringerType": kind,
                            "RightStringerType": kind,
                        }
                    )
                    boards = stair.StringersGroup.Group
                    self.assertEqual(len(boards), 2)
                    for board in boards:
                        self.assertTrue(board.Shape.isValid())
                        self.assertEqual(len(board.Shape.Solids), 1)
                    self.assertEqual(
                        [
                            round(piece.thickness, 3)
                            for piece in flat_pieces(stair)
                            if piece.kind == "Stringer"
                        ],
                        [board.Thickness.Value for board in boards],
                    )

    def test_curved_stringers_near_a_full_turn_are_unrolled_whole(self):
        # A board that covers a whole turn in plan was unrolled as two strips,
        # one at the height of its foot and one at that of its head.
        from stairdesigner.stair_bom import flat_pieces

        for kind, sweeps, least in (
            ("Housed stringer", (345.0, 358.0, 360.0), 0.85),
            ("Notched stringer", (330.0, 360.0), 0.985),
        ):
            for sweep in sweeps:
                stair = self._turning_stair(
                    {
                        **self._CIRCULAR_FLIGHT,
                        "Angle": sweep,
                        "LeftStringerType": kind,
                        "RightStringerType": kind,
                    }
                )
                boards = stair.StringersGroup.Group
                pieces = [piece for piece in flat_pieces(stair) if piece.kind == "Stringer"]
                self.assertEqual(len(pieces), len(boards))
                for piece, board in zip(pieces, boards):
                    with self.subTest(kind=kind, sweep=sweep, board=board.Label):
                        self.assertLess(piece.width, 700.0)
                        outer = max(
                            face.Surface.Radius
                            for face in board.Shape.Faces
                            if face.Surface.TypeId == "Part::GeomCylinder"
                        )
                        self.assertGreater(piece.length, math.radians(sweep) * outer)
                        points = [FreeCAD.Vector(*point) for point in piece.outline]
                        area = abs(Part.Face(Part.makePolygon(points + points[:1])).Area)
                        # The outline is as large as the board's middle layer
                        # tells, but for what its housings take away.
                        middle = 1.0 - piece.thickness / 2.0 / outer
                        share = board.Shape.Volume / (area * piece.thickness * middle)
                        self.assertGreater(share, least)
                        self.assertLess(share, 1.01)

    def test_boards_beside_inset_newels_are_cut_out_whole(self):
        # The faces reaching past the largest one, the board's ends, do not
        # all fuse with it at once. One by one only those still needed are
        # taken, not every small face of the housings, which never ended.
        from stairdesigner.stair_bom import flat_pieces
        from stairdesigner.stair_nesting import points_beyond

        for post_shape in ("Square", "Circular"):
            stair = self._railed_quarter_turn(
                "Housed stringer", HandrailOffset=-20.0, HandrailPostShape=post_shape
            )
            pieces = [piece for piece in flat_pieces(stair) if piece.kind == "Stringer"]
            self.assertEqual(len(pieces), 4)
            for piece in pieces:
                with self.subTest(posts=post_shape, board=piece.label):
                    origin, along, across = piece.frame
                    points = {
                        ((point - origin).dot(along), (point - origin).dot(across))
                        for edge in piece.source.Shape.Edges
                        for point in edge.discretize(Number=max(2, math.ceil(edge.Length / 5.0)))
                    }
                    self.assertEqual(points_beyond(points, piece.outline, 1.0), [])

    def test_faces_of_a_bent_side_are_unrolled_side_by_side(self):
        from stairdesigner.stair_bom import _unrolled_faces

        # Two neighbours, the second one across where the angle a point is
        # seen at jumps back by a whole turn.
        up = FreeCAD.Vector(0, 0, 1)
        sides = []
        for turned in (20.0, 140.0):
            solid = Part.makeCylinder(400.0, 100.0, FreeCAD.Vector(), up, 120.0)
            solid.rotate(FreeCAD.Vector(), up, turned)
            sides.extend(
                face for face in solid.Faces if face.Surface.TypeId == "Part::GeomCylinder"
            )
        self.assertEqual(len(sides), 2)
        outlines = _unrolled_faces(sides, lambda x, y: math.atan2(y, x))
        angles = [angle for outline in outlines for angle, _height in outline]
        self.assertAlmostEqual(max(angles) - min(angles), math.radians(240.0), places=6)
        for outline in outlines:
            across = [angle for angle, _height in outline]
            self.assertAlmostEqual(max(across) - min(across), math.radians(120.0), places=6)

    def test_narrow_housings_opposite_each_other_leave_the_outline_whole(self):
        """Each seen face of the board has a notch there, only the floor of the housing spans it:
        with a narrow one all its corners lie on the outline, which kept the notch."""
        from stairdesigner.stair_bom import _flatten
        from stairdesigner.stair_nesting import polygon_area

        for width in (3.0, 5.0, 5.5, 18.0):
            with self.subTest(width=width):
                board = Part.makeBox(1000.0, 200.0, 30.0)
                for level in (-1.0, 21.0):
                    corner = FreeCAD.Vector(400.0, -1.0, level)
                    board = board.cut(Part.makeBox(width, 121.0, 10.0, corner))
                piece = _flatten("Stringer", "Board", board, FreeCAD.Vector(0.0, 0.0, 1.0))
                self.assertAlmostEqual(abs(polygon_area(piece.outline)), 200000.0, delta=1.0)

    def test_outline_takes_a_face_that_only_another_one_joins_to_it(self):
        """Where the kernel fuses the faces one by one only, the largest come first: the end of
        the board, which touches nothing before the narrow strip has joined it."""
        from unittest.mock import patch

        from stairdesigner import stair_bom
        from stairdesigner.stair_nesting import polygon_area

        board = Part.makeBox(1000.0, 200.0, 30.0)
        strip = Part.makeBox(50.0, 200.0, 20.0, FreeCAD.Vector(1000.0, 0.0, 5.0))
        end = Part.makeBox(200.0, 200.0, 30.0, FreeCAD.Vector(1050.0, 0.0, 0.0))
        board = board.fuse([strip, end])
        joined = stair_bom._joined
        with patch.object(
            stair_bom,
            "_joined",
            lambda face, others: face if len(others) > 1 else joined(face, others),
        ):
            piece = stair_bom._flatten("Stringer", "Board", board, FreeCAD.Vector(0.0, 0.0, 1.0))
        self.assertAlmostEqual(abs(polygon_area(piece.outline)), 250000.0, delta=1.0)

    def test_flat_pieces_know_how_they_lie_in_their_part(self):
        from stairdesigner.stair_bom import flat_pieces

        stair, _flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        pieces = [piece for piece in flat_pieces(stair) if piece.kind != "Wedge"]
        self.assertGreater(len(pieces), 10)
        sources = [piece.source.Name for piece in pieces]
        checked = 0
        for piece in pieces:
            if sources.count(piece.source.Name) > 1:
                # One of the boards of a part: the part reaches further.
                continue
            checked += 1
            with self.subTest(piece=piece.label):
                shape = piece.source.Shape
                origin, along, across = piece.frame
                self.assertAlmostEqual(along.Length, 1.0, places=9)
                self.assertAlmostEqual(across.Length, 1.0, places=9)
                self.assertAlmostEqual(along.dot(across), 0.0, places=9)
                # The outline is measured from the frame's origin, along
                # its axes: the part reaches as far as the outline does.
                points = [
                    point for edge in shape.Edges for point in edge.discretize(Deflection=0.01)
                ]
                for axis, size in ((along, piece.length), (across, piece.width)):
                    reach = [point.dot(axis) for point in points]
                    self.assertAlmostEqual(min(reach), origin.dot(axis), delta=0.1)
                    self.assertAlmostEqual(max(reach) - min(reach), size, delta=0.1)
        self.assertGreater(checked, 10)

    def test_a_sliver_of_a_riser_is_listed_as_thick_as_risers_are(self):
        # The cut that left it is larger than either of its faces.
        from stairdesigner import stair_bom

        stair = self._turning_stair({})
        riser = next(
            part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Riser"
        )
        thickness = stair.RiserThickness.Value
        corners = ((0.0, 0.0), (thickness, 0.0), (thickness, 30.0), (0.0, 0.0))
        plan = Part.makePolygon([FreeCAD.Vector(x, y, 0.0) for x, y in corners])
        riser.Shape = Part.Face(plan).extrude(FreeCAD.Vector(0.0, 0.0, 130.0))
        (piece,) = [piece for piece in stair_bom.flat_pieces(stair) if piece.source is riser]
        self.assertAlmostEqual(piece.thickness, thickness, places=3)
        self.assertAlmostEqual(piece.length, 130.0, places=3)
        self.assertAlmostEqual(piece.width, 30.0, places=3)

    def _check_board_sizes(self, stair, count):
        """Hold each straight board's listed size against the exact box of
        its part along the same axes."""

        from stairdesigner.stair_bom import flat_pieces

        pieces = [piece for piece in flat_pieces(stair) if piece.kind == "Stringer"]
        self.assertEqual(len(pieces), count)
        for piece in pieces:
            with self.subTest(board=piece.label):
                self.assertAlmostEqual(piece.thickness, piece.source.Thickness.Value, places=3)
                origin, along, across = piece.frame
                turned = FreeCAD.Matrix(
                    *along, -origin.dot(along),
                    *across, -origin.dot(across),
                    *along.cross(across), 0.0,
                )  # fmt: skip
                box = piece.source.Shape.transformGeometry(turned).optimalBoundingBox(False, False)
                self.assertAlmostEqual(box.XMin, 0.0, delta=0.1)
                self.assertAlmostEqual(box.XMax, piece.length, delta=0.1)
                self.assertAlmostEqual(box.YMin, 0.0, delta=0.1)
                self.assertAlmostEqual(box.YMax, piece.width, delta=0.1)

    def test_boards_are_listed_with_their_tenons(self):
        # At 89 degrees a bevel 0.34 mm long links two tenons to their boards:
        # left out as too small, it left out the tenons, 12 mm of the length.
        boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), "Housed stringer")
        turned = {**boards, "Angle": 89.0}
        stair = self._turning_stair(
            boards, turned, turned, FlightLength=2300.0, StringerCornerBlock="Lower board"
        )
        self._check_board_sizes(stair, 6)

    def test_boards_are_listed_with_the_belly_of_an_s_shaped_edge(self):
        from stairdesigner.stair_bom import flat_pieces
        from stairdesigner.stair_nesting import polygon_area

        # Such an edge crosses its chord in the middle, where the kernel
        # measures how far it leaves it, and was taken for a straight one.
        boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), "Notched stringer")
        stair = self._turning_stair(boards, boards, boards, FlightLength=1500.0)
        self._check_board_sizes(stair, 6)
        # Their outlines still show the notches: a hull round them does not.
        for piece in flat_pieces(stair):
            if piece.kind == "Stringer":
                drawn = abs(polygon_area(piece.outline)) * piece.thickness
                self.assertLess(drawn, piece.source.Shape.Volume * 1.1, piece.label)

    def test_a_board_with_spline_sides_is_not_listed_on_its_edge(self):
        # Both flat sides of the short board beside this landing are splines:
        # its top edge, 40 mm wide, was taken for its side.
        stair = make_stair(floor_height=2720.0, flight_length=1890.0, width=900.0, steps=16)
        stair.Proxy._updating = True
        try:
            resize_flights(stair, 3, length=1890.0, width=900.0, rotations=["Left", "Left"])
            flights = get_flights(stair)
            landing = flights[1]
            landing.FlightType = "Straight landing"
            landing.Angle = 120.0
            landing.EntryDirection = "From left"
            landing.ExitDirection = "To left"
            landing.LeftLength = landing.RightLength = 2000.0
            for flight in flights:
                flight.LeftStringerType = flight.RightStringerType = "Housed stringer"
            stair.StringerCornerBlock = "Upper board"
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        boards = stair.StringersGroup.Group
        self.assertTrue(
            any(
                sum(face.Area for face in board.Shape.Faces if "BSpline" in face.Surface.TypeId)
                > board.Shape.Area / 2.0
                for board in boards
            )
        )
        self._check_board_sizes(stair, 6)

    def _list_with_board(self, shape):
        """Return a housed stair's first board as listed when it has ``shape``,
        and the warnings given when the list is made twice."""

        from stairdesigner import stair_bom

        boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), "Housed stringer")
        stair = self._turning_stair(boards)
        with patch.object(stair_bom, "FreeCAD", wraps=FreeCAD) as console:
            stair_bom.flat_pieces(stair)
            console.Console.PrintWarning.assert_not_called()
            board = stair.StringersGroup.Group[0]
            self.assertAlmostEqual(board.Thickness.Value, 40.0)
            board.Shape = shape
            stair_bom.flat_pieces(stair)
            pieces = [piece for piece in stair_bom.flat_pieces(stair) if piece.source is board]
        messages = [call.args[0] for call in console.Console.PrintWarning.call_args_list]
        for message in messages:
            self.assertIn(board.Label, message)
        self.assertEqual(len(pieces), 1)
        return pieces[0], messages

    def test_a_board_not_listed_as_thick_as_it_is_made_is_told(self):
        from stairdesigner import stair_bom

        piece, messages = self._list_with_board(Part.makeBox(900.0, 300.0, 370.0))
        self.assertAlmostEqual(piece.thickness, 300.0)
        self.assertEqual(len(messages), 1)
        self.assertNotIn("tenon", messages[0])

        # The board is as thick as made, only its tenon stands out.
        tenon = Part.makeBox(30.0, 12.0, 80.0, FreeCAD.Vector(800.0, 40.0, 100.0))
        piece, messages = self._list_with_board(Part.makeBox(900.0, 40.0, 300.0).fuse(tenon))
        self.assertAlmostEqual(piece.thickness, 52.0)
        self.assertEqual(len(messages), 1)
        self.assertIn("tenon", messages[0])
        self.assertIn("Check its size before cutting it", messages[0])

        # No tenon is as long as these, out of the board or along it.
        for length, height in ((30.0, 70.0), (200.0, 12.0)):
            with self.subTest(length=length):
                block = Part.makeBox(length, height, 80.0, FreeCAD.Vector(600.0, 40.0, 100.0))
                board = Part.makeBox(900.0, 40.0, 300.0).fuse(block)
                _piece, messages = self._list_with_board(board)
                self.assertEqual(len(messages), 1)
                self.assertNotIn("tenon", messages[0])

        # Nor do any stand out of both sides at once, or lie apart from the board.
        board = Part.makeBox(900.0, 40.0, 300.0)
        blocks = [
            Part.makeBox(50.0, 60.0, 300.0, FreeCAD.Vector(400.0, y, 0.0)) for y in (-60.0, 40.0)
        ]
        scrap = Part.makeBox(30.0, 12.0, 80.0, FreeCAD.Vector(800.0, 55.0, 100.0))
        for shape, thickness in (
            (board.fuse(blocks), 160.0),
            (Part.makeCompound([board, scrap]), 67.0),
        ):
            with self.subTest(thickness=thickness):
                piece, messages = self._list_with_board(shape)
                self.assertAlmostEqual(piece.thickness, thickness)
                self.assertEqual(len(messages), 1)
                self.assertNotIn("tenon", messages[0])
        self.assertFalse(stair_bom._tenon_stands_out(board, FreeCAD.Vector(0.0, 1.0, 0.0), 40.0))

    def test_a_curved_board_not_listed_as_thick_as_it_is_made_is_told(self):
        from stairdesigner import stair_bom

        boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), "Housed stringer")
        stair = self._turning_stair({**self._CIRCULAR_FLIGHT, **boards})
        board = stair.StringersGroup.Group[0]
        board.Thickness = board.Thickness.Value + 10.0
        with patch.object(stair_bom, "FreeCAD", wraps=FreeCAD) as console:
            pieces = [piece for piece in stair_bom.flat_pieces(stair) if piece.source is board]
        self.assertEqual([piece.bent for piece in pieces], [True])
        messages = [call.args[0] for call in console.Console.PrintWarning.call_args_list]
        self.assertEqual(len(messages), 1)
        self.assertIn(board.Label, messages[0])
        self.assertIn("Check its size before cutting it", messages[0])
        self.assertNotIn("tenon", messages[0])

    def test_a_curved_board_whose_side_crosses_itself_is_told(self):
        from stairdesigner import stair_bom

        boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), "Housed stringer")
        stair = self._turning_stair({**self._CIRCULAR_FLIGHT, **boards})
        crossing = [(0.0, 0.0), (3.0, 2000.0), (3.0, 0.0), (0.0, 500.0)]
        for sides, warned in (([crossing], True), ([[crossing[i] for i in (0, 2, 1, 3)]], False)):
            with (
                self.subTest(warned=warned),
                patch.object(stair_bom, "_unrolled_faces", return_value=sides),
                patch.object(stair_bom, "_unrolled_past", return_value=[]),
                patch.object(stair_bom, "FreeCAD", wraps=FreeCAD) as console,
            ):
                pieces = [piece for piece in stair_bom.flat_pieces(stair) if piece.bent]
                self.assertEqual([piece.hulled for piece in pieces], [warned] * 2)
                self.assertEqual(console.Console.PrintWarning.call_count, 2 * warned)

    def test_a_warning_about_a_board_comes_again_once_it_has_gone(self):
        from stairdesigner import stair_bom

        boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), "Housed stringer")
        stair = self._turning_stair(boards)
        board = stair.StringersGroup.Group[0]
        right, wrong = board.Shape.copy(), Part.makeBox(900.0, 300.0, 370.0)
        counts = []
        for shape in (wrong, wrong, right, wrong):
            board.Shape = shape
            with patch.object(stair_bom, "FreeCAD", wraps=FreeCAD) as console:
                stair_bom.flat_pieces(stair)
            counts.append(console.Console.PrintWarning.call_count)
        self.assertEqual(counts, [1, 0, 0, 1])

    def test_boards_are_cut_whole_and_with_their_notches(self):
        from stairdesigner import stair_bom
        from stairdesigner.stair_nesting import points_beyond, polygon_area

        notched = Part.makeBox(900.0, 300.0, 40.0).cut(
            Part.makeBox(200.0, 100.0, 40.0, FreeCAD.Vector(300.0, 200.0, 0.0))
        )
        piece, messages = self._list_with_board(notched)
        self.assertEqual(messages, [])
        self.assertAlmostEqual(abs(polygon_area(piece.outline)), 250000.0, delta=1.0)

        # So does one with bits standing out, too small to add a square
        # millimetre together, in neither of its two large faces.
        board = notched
        for x, wide, out in ((50.0, 4.0, 0.2), (100.0, 1.5, 0.5), (150.0, 0.1, 0.3)):
            corners = ((x, 300.0), (x + wide, 300.0), (x + wide / 2.0, 300.0 + out), (x, 300.0))
            plan = Part.makePolygon([FreeCAD.Vector(*corner, 10.0) for corner in corners])
            board = board.fuse(Part.Face(plan).extrude(FreeCAD.Vector(0.0, 0.0, 20.0)))
        self.assertEqual(len(board.Solids), 1)
        piece, messages = self._list_with_board(board)
        self.assertEqual(messages, [])
        self.assertAlmostEqual(abs(polygon_area(piece.outline)), 250000.8, delta=0.1)
        self.assertAlmostEqual(piece.width, 300.5, places=3)

        # And one with a bit on top of a smaller one, where the kernel makes
        # nothing of them all at once.
        board = notched
        for y, height in ((300.0, 0.3), (300.3, 0.7)):
            board = board.fuse(Part.makeBox(1.0, height, 20.0, FreeCAD.Vector(600.0, y, 10.0)))
        self.assertEqual(len(board.Solids), 1)
        joined = stair_bom._joined
        with patch.object(
            stair_bom,
            "_joined",
            lambda face, others: joined(face, others) if len(others) == 1 else face,
        ):
            piece, messages = self._list_with_board(board)
        self.assertEqual(messages, [])
        self.assertAlmostEqual(abs(polygon_area(piece.outline)), 250001.0, delta=0.1)
        self.assertAlmostEqual(piece.width, 301.0, places=3)

        # A tenon apart from its board joins no outline: left out, it was cut
        # off, and another part could be laid over it.
        tenon = Part.makeBox(50.0, 100.0, 40.0, FreeCAD.Vector(910.0, 100.0, 0.0))
        piece, messages = self._list_with_board(Part.makeCompound([notched, tenon]))
        self.assertEqual(len(messages), 1)
        self.assertAlmostEqual(piece.length, 960.0, places=3)
        origin, along, across = piece.frame
        corners = [
            ((point - origin).dot(along), (point - origin).dot(across))
            for point in (vertex.Point for vertex in piece.source.Shape.Vertexes)
        ]
        self.assertEqual(points_beyond(corners, piece.outline, 0.01), [])

    def test_a_board_with_slanted_ends_is_listed_from_tip_to_tip(self):
        # Its two sides are as long, one 0.1 mm further along than the other.
        side = Part.makePolygon(
            [
                FreeCAD.Vector(*point)
                for point in (
                    (0.0, 0.0, 0.0),
                    (900.0, 0.0, 0.0),
                    (900.1, 0.0, 40.0),
                    (0.1, 0.0, 40.0),
                    (0.0, 0.0, 0.0),
                )
            ]
        )
        board = Part.Face(side).extrude(FreeCAD.Vector(0.0, 300.0, 0.0))
        piece, messages = self._list_with_board(board)
        self.assertEqual(messages, [])
        self.assertAlmostEqual(max(x for x, _y in piece.outline), 900.1, places=3)
        self.assertAlmostEqual(piece.length, 900.1, places=3)

        # What the outline is a hair short of is still listed.
        chip = Part.makeBox(0.08, 300.0, 40.0, FreeCAD.Vector(900.02, 0.0, 0.0))
        whole = Part.makeCompound([Part.makeBox(900.0, 300.0, 40.0), chip])
        piece, messages = self._list_with_board(whole)
        self.assertEqual(messages, [])
        self.assertAlmostEqual(max(x for x, _y in piece.outline), 900.0, places=3)
        self.assertAlmostEqual(piece.length, 900.1, places=3)

    def test_a_thin_cheek_across_a_board_is_not_a_board(self):
        cheek = Part.makeBox(5.0, 300.0, 140.0, FreeCAD.Vector(400.0, 0.0, 40.0))
        piece, _messages = self._list_with_board(Part.makeBox(900.0, 300.0, 40.0).fuse(cheek))
        self.assertAlmostEqual(piece.length, 900.0, places=3)

    def test_a_board_with_an_edge_without_a_curve_is_listed(self):
        ball = Part.makeSphere(15.0, FreeCAD.Vector(450.0, 150.0, 40.0))
        shape = Part.makeBox(900.0, 300.0, 40.0).fuse(ball)

        def has_curve(edge):
            try:
                return bool(edge.Curve)
            except TypeError:
                return False

        self.assertFalse(all(has_curve(edge) for edge in shape.Edges))
        piece, _messages = self._list_with_board(shape)
        self.assertAlmostEqual(piece.length, 900.0, places=3)

    def test_treads_with_many_edges_keep_their_outline(self):
        # The kernel walks two of the 82 edges of a face of theirs, and stops.
        from stairdesigner import stair_bom
        from stairdesigner.stair_nesting import polygon_area

        stair = self._turning_stair(
            self._CIRCULAR_FLIGHT,
            StairType="Concrete",
            StepsEnabled=True,
            RiserUpperOffset=-8.0,
            RiserLowerOffset=-6.0,
        )
        treads = [piece for piece in stair_bom.flat_pieces(stair) if piece.kind == "Tread"]
        self.assertGreater(len(treads), 12)
        for piece in treads[1:13]:
            with self.subTest(tread=piece.label):
                self.assertFalse(piece.hulled)
                hull = stair_bom._convex_hull(piece.outline)
                hollow = abs(polygon_area(hull)) - abs(polygon_area(piece.outline))
                self.assertGreater(hollow, 500.0)

    def _drawn(self, page):
        view = next(view for view in page.Views if view.TypeId == "TechDraw::DrawViewPart")
        dimensions = [
            view for view in page.Views if view.isDerivedFrom("TechDraw::DrawViewDimension")
        ]
        return view, dimensions

    def _overall(self, dimensions):
        return [
            next(dimension.getRawValue() for dimension in dimensions if dimension.Type == kind)
            for kind in ("DistanceX", "DistanceY")
        ]

    def test_stair_drawings_are_dimensioned_techdraw_pages(self):
        from stairdesigner.stair_bom import flat_pieces
        from stairdesigner.stair_drawing import (
            DIMENSION_ROOM,
            DrawingSettings,
            distinct_parts,
            drawing_space,
            make_stair_drawings,
            remove_stair_drawings,
            template_file,
        )

        stair = make_stair()
        pieces = flat_pieces(stair)
        steps = [found for found in pieces if found.kind in ("Tread", "Riser")]
        self.assertGreater(len(steps), 4)
        parts = distinct_parts(pieces, ("Tread", "Riser"))
        self.assertEqual(
            sorted(label for _piece, labels in parts for label in labels),
            sorted(found.label for found in steps),
        )
        # The treads of a straight flight are all alike: they share a page.
        self.assertLess(len(parts), len(steps))

        pages = make_stair_drawings(stair, pieces, DrawingSettings())
        self.assertEqual(len(pages), len(parts))
        group = self.document.getObject(f"{stair.Name}_Drawings")
        self.assertEqual(group.Group, pages)
        self.assertIn(stair.Label, group.Label)
        for number, (page, (piece, labels)) in enumerate(zip(pages, parts), start=1):
            with self.subTest(page=page.Label):
                view, dimensions = self._drawn(page)
                self.assertEqual(view.Source, [piece.source])
                template = page.Template
                self.assertIn(labels[0], template.getEditFieldContent("title"))
                self.assertEqual(
                    template.getEditFieldContent("sheet_number"), f"{number} / {len(pages)}"
                )
                # The template's sample texts are gone.
                self.assertFalse(template.getEditFieldContent("approval_person"))
                notes = next(
                    view for view in page.Views if view.TypeId == "TechDraw::DrawViewAnnotation"
                )
                self.assertEqual(notes.Text[0], f"Quantity: {len(labels)}")
                self.assertIn(f"{math.ceil(piece.length - 0.05)}", notes.Text[1])
                # Never enlarged, and within the room its page leaves it.
                self.assertLessEqual(view.Scale, 1.0 + 1e-9)
                self.assertAlmostEqual(page.Scale, view.Scale)
                space = drawing_space(template.Template)
                self.assertLessEqual(
                    piece.length * view.Scale, space[2] - 2.0 * DIMENSION_ROOM + 1e-6
                )
                self.assertLessEqual(
                    piece.width * view.Scale, space[3] - 2.0 * DIMENSION_ROOM + 1e-6
                )
                # A rectangle: its length and its width say it all.
                self.assertEqual(
                    sorted(found.Type for found in dimensions), ["DistanceX", "DistanceY"]
                )
                length, width = self._overall(dimensions)
                self.assertAlmostEqual(length, piece.length, delta=0.05)
                self.assertAlmostEqual(width, piece.width, delta=0.05)

        # Making them again replaces them, and so does making others.
        count = len(self.document.Objects)
        self.assertEqual(len(make_stair_drawings(stair, pieces, DrawingSettings())), len(pages))
        self.assertEqual(len(self.document.Objects), count)
        settings = DrawingSettings(
            kinds=("Riser",), paper="A3", standard_scale=True, hidden_edges=True
        )
        pages = make_stair_drawings(stair, pieces, settings)
        self.assertEqual(len(pages), len(distinct_parts(pieces, ("Riser",))))
        self.assertLess(len(self.document.Objects), count)
        for page in pages:
            view, dimensions = self._drawn(page)
            self.assertEqual(sorted((page.PageWidth, page.PageHeight)), [297.0, 420.0])
            self.assertEqual(view.DisplayStyle, "Hidden Edges")
            reduction = 1.0 / view.Scale
            self.assertTrue(
                any(abs(reduction - step) < 1e-9 for step in (1.0, 2.0, 5.0, 10.0, 20.0)),
                reduction,
            )
        self.assertTrue(os.path.isfile(template_file("A3", True)))
        self.assertTrue(os.path.isfile(template_file("A4", False)))
        # None of the kinds asked for: no page, and none left.
        self.assertEqual(make_stair_drawings(stair, pieces, DrawingSettings(kinds=())), [])
        self.assertEqual(group.Group, [])
        remove_stair_drawings(stair)

    def test_drawings_follow_a_placed_stair(self):
        from stairdesigner.stair_bom import flat_pieces
        from stairdesigner.stair_drawing import DrawingSettings, make_stair_drawings

        stair = make_stair()
        stair.Placement = FreeCAD.Placement(
            FreeCAD.Vector(500.0, -200.0, 300.0),
            FreeCAD.Rotation(FreeCAD.Vector(0.3, 0.2, 1.0), 40.0),
        )
        self.document.recompute()
        pieces = flat_pieces(stair)
        pages = make_stair_drawings(stair, pieces, DrawingSettings())
        self.assertGreater(len(pages), 1)
        for page in pages:
            view, dimensions = self._drawn(page)
            piece = next(found for found in pieces if found.source == view.Source[0])
            length, width = self._overall(dimensions)
            self.assertAlmostEqual(length, piece.length, delta=0.05)
            self.assertAlmostEqual(width, piece.width, delta=0.05)

    def test_winder_drawings_give_edges_angles_and_radii(self):
        from stairdesigner.stair_bom import flat_pieces
        from stairdesigner.stair_drawing import DrawingSettings, make_stair_drawings

        stair, _flights = self._short_inner_side_stair("Housed stringer")
        stair.RoundedFirstStep = "Right"
        pieces = flat_pieces(stair)
        pages = make_stair_drawings(stair, pieces, DrawingSettings())
        steps = [found for found in pieces if found.kind in ("Tread", "Riser")]
        self.assertEqual(len(pages), len(steps))
        kinds = set()
        bevelled = 0
        for page in pages:
            with self.subTest(page=page.Label):
                view, dimensions = self._drawn(page)
                piece = next(found for found in steps if found.source == view.Source[0])
                # Between the part's extreme points: on an arc, and at the
                # hidden end of a riser cut on the bevel, which makes the
                # board longer than the face shown.
                origin, along, across = piece.frame
                shape = piece.source.Shape
                points = [
                    point for edge in shape.Edges for point in edge.discretize(Deflection=0.01)
                ]
                length, width = self._overall(dimensions)
                for value, axis, size in (
                    (length, along, piece.length),
                    (width, across, piece.width),
                ):
                    reach = [point.dot(axis) for point in points]
                    self.assertAlmostEqual(value, max(reach) - min(reach), delta=0.05)
                    # The bill of materials lists the board as long.
                    self.assertAlmostEqual(value, size, delta=0.5)
                face = max(shape.Faces, key=lambda found: found.Area)
                shown = [vertex.Point.dot(along) for vertex in face.Vertexes]
                bevelled += length > max(shown) - min(shown) + 1.0
                notes = next(
                    view for view in page.Views if view.TypeId == "TechDraw::DrawViewAnnotation"
                )
                self.assertIn(f"× {math.ceil(length - 0.05)} ×", notes.Text[1])
                # Straight edges run between corners of the part: of the
                # face shown, which a bevelled riser's outline reaches past.
                corners = [
                    (vertex.Point.dot(along), vertex.Point.dot(across))
                    for vertex in shape.Vertexes
                ]
                spans = [
                    math.dist(start, end)
                    for index, start in enumerate(corners)
                    for end in corners[index + 1 :]
                ]
                for dimension in dimensions:
                    kinds.add(dimension.Type)
                    self.assertEqual(dimension.State, ["Up-to-date"])
                    if dimension.Type == "Distance":
                        # The length of one of the part's own edges.
                        self.assertLess(
                            min(abs(dimension.getRawValue() - span) for span in spans), 0.05
                        )
                    elif dimension.Type == "Angle":
                        self.assertGreater(
                            min(
                                abs(dimension.getRawValue() - square)
                                for square in (0.0, 90.0, 180.0)
                            ),
                            0.5,
                        )
        self.assertEqual(kinds, {"DistanceX", "DistanceY", "Distance", "Angle", "Radius"})
        self.assertGreater(bevelled, 0)

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_drawings_are_exported_to_one_pdf_file(self):
        import re

        import TechDrawGui

        from stairdesigner.stair_bom import flat_pieces
        from stairdesigner.stair_drawing import DrawingSettings, make_stair_drawings

        stair = make_stair()
        pages = make_stair_drawings(stair, flat_pieces(stair), DrawingSettings())
        self.assertGreater(len(pages), 1)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "stair.pdf")
            TechDrawGui.exportPagesAsPdf(pages, path)
            with open(path, "rb") as stream:
                content = stream.read()
        self.assertTrue(content.startswith(b"%PDF"))
        self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", content)), len(pages))

    def _closest_housing_margins(self, stair, flights, timber):
        """Return each housed tread's smallest plumb margin to the second
        flight's inner board underside, sorted, checking ``timber`` square
        to the board under every corner."""

        steps = [
            (part.StairDesignerRole, part.Shape)
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole in ("Tread", "Riser")
        ]
        board = next(
            part
            for part in stair.StringersGroup.Group
            if part.SourceFlight == flights[1] and part.Side == "Right"
        )
        bounds = board.Shape.BoundBox
        # The board stands across x; its outer face, free of housings, is
        # the low-x one.
        slab = Part.makeBox(
            bounds.XLength,
            bounds.YLength,
            stair.FloorHeight.Value,
            FreeCAD.Vector(bounds.XMin, bounds.YMin, 0.0),
        )
        closest = []
        for role, step in steps:
            housed = step.common(slab)
            if housed.Volume < 1.0:
                continue
            lowest = min(vertex.Point.z for vertex in housed.Vertexes)
            if lowest < 1.0:
                continue
            margins = []
            for vertex in housed.Vertexes:
                point = vertex.Point
                if point.z > lowest + 1e-6 or not bounds.YMin + 1.0 < point.y < bounds.YMax - 1.0:
                    continue
                bottom = self._bottom_at(board.Shape, bounds.XMin + 1.0, point.y)
                if bottom is None:
                    continue
                margins.append(point.z - bottom)
                self.assertLessEqual(bottom, point.z - timber + 1e-3, (point.y, point.z))
            if margins and role == "Tread":
                closest.append(min(margins))
        self.assertGreater(len(closest), 3)
        return sorted(closest)

    def test_housed_board_starts_past_the_first_nosing(self):
        # Without posts, nothing trims the board's front end.
        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        tread = min(
            (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
            key=lambda part: part.Shape.BoundBox.ZMin,
        )
        board = next(
            part
            for part in stair.StringersGroup.Group
            if part.SourceFlight == flights[0] and part.Side == "Left"
        )
        self.assertAlmostEqual(stair.StringerStartExtension.Value, 30.0)
        # 30 mm beyond the nosing tip, which the board houses.
        self.assertAlmostEqual(
            board.Shape.BoundBox.XMin,
            tread.Shape.BoundBox.XMin - 30.0,
            places=3,
        )

    def test_short_inner_side_gets_a_short_board_on_the_floor(self):
        # The first flight's 110 mm inner side is shorter than one going: its
        # winders climb far too steeply for a board following their nosings.
        # A short board stands on the floor there instead, from the first
        # nosing to the corner newel, with no post in front and no rail.
        stair, flights = self._short_inner_side_stair("Housed stringer")
        boards = [
            part
            for part in stair.StringersGroup.Group
            if part.SourceFlight == flights[0] and part.Side == "Right"
        ]
        self.assertEqual(len(boards), 1)
        board = boards[0].Shape
        self.assertTrue(board.isValid())
        self.assertEqual(len(board.Solids), 1)
        bounds = board.BoundBox
        self.assertAlmostEqual(bounds.ZMin, 0.0, places=6)

        posts = [
            part for part in stair.HandrailsGroup.Group if part.StairDesignerRole == "HandrailPost"
        ]

        def near(post, x, y):
            centre = post.Shape.BoundBox.Center
            return math.dist((centre.x, centre.y), (x, y)) < 100.0

        self.assertFalse([post for post in posts if near(post, 0.0, 0.0)])
        self.assertFalse(
            [
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailTopRail"
                and part.SourceFlight == flights[0]
                and part.Side == "Right"
            ]
        )
        # The corner newel stands on the floor and takes the board's end.
        corner = next(post for post in posts if near(post, 110.0, 0.0))
        self.assertAlmostEqual(corner.Shape.BoundBox.ZMin, 0.0, places=6)
        self.assertLess(board.distToShape(corner.Shape)[0], 1e-6)

        # Its winders are clipped where they converge on the newel: only the
        # first tread ends in the board, which stands just above it, level,
        # from as far in front of the nosing as any board starts.
        treads = [
            part.Shape for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"
        ]
        first = min(treads, key=lambda tread: tread.BoundBox.ZMin)
        self.assertLess(first.distToShape(board)[0], 1e-6)
        self.assertAlmostEqual(
            bounds.ZMax, first.BoundBox.ZMax + stair.StringerNosingOffset.Value, places=3
        )
        self.assertAlmostEqual(
            bounds.XMin, first.BoundBox.XMin - stair.StringerStartExtension.Value, places=3
        )

        # The first step keeps its square end, housed in the board.
        nose = first.BoundBox.XMin
        self.assertTrue(
            first.isInside(FreeCAD.Vector(nose + 5.0, 37.0, first.BoundBox.ZMax - 1.0), 1e-6, True)
        )

    def test_short_board_shoulders_up_to_the_treads_it_houses(self):
        from stairdesigner.geometry_stringer_shapes import make_short_housed_stringer_shape

        # A side 190 long, along y = 0, the steps on its +y side.
        def section(u, top):
            return BalancedSection(
                center=(u, 350.0),
                tangent=(1.0, 0.0),
                left=(u, 700.0),
                right=(u, 0.0),
                station=u,
                width=700.0,
                flight_index=0,
                top_elevation=top,
            )

        sections = [section(0.0, 200.0), section(100.0, 400.0), section(190.0, 600.0)]

        def tread(start, end, top):
            return Part.makeBox(
                end - start, 300.0, 40.0, FreeCAD.Vector(start, 0.0, top - 40.0)
            )

        def board(steps):
            # 40 thick, housing the steps 20 deep; 60 before the first riser,
            # 20 of timber over the nosings of 30; the newel takes the treads
            # starting within 90 of the corner.
            shape = make_short_housed_stringer_shape(
                sections, 200.0, "Right", 40.0, 20.0, 60.0, 20.0, 30.0, steps, 90.0
            )
            self.assertTrue(shape.isValid())
            self.assertEqual(len(shape.Solids), 1)
            return shape

        def top(shape, x):
            line = Part.makeLine(
                FreeCAD.Vector(x, -10.0, -10.0), FreeCAD.Vector(x, -10.0, 2000.0)
            )
            return max(vertex.Point.z for vertex in shape.common(line).Vertexes)

        def front(shape):
            return max(
                vertex.Point.z
                for vertex in shape.Vertexes
                if abs(vertex.Point.x - shape.BoundBox.XMin) < 1e-6
            )

        # Three treads end in the board; the fourth starts at the newel.
        treads = [
            tread(-30.0, 100.0, 200.0),
            tread(70.0, 120.0, 400.0),
            tread(90.0, 190.0, 600.0),
            tread(160.0, 400.0, 800.0),
        ]
        shape = board(treads)
        bounds = shape.BoundBox
        for value, expected in (
            (bounds.XMin, -60.0),
            (bounds.XMax, 190.0),
            (bounds.YMin, -20.0),
            (bounds.YMax, 20.0),
            (bounds.ZMin, 0.0),
            (bounds.ZMax, 620.0),
        ):
            self.assertAlmostEqual(value, expected, places=6)
        # A plumb front as high as the first tread asks, then a quarter of
        # an ellipse up to the level top, reached above the last nosing.
        self.assertAlmostEqual(front(shape), 220.0, places=6)
        self.assertAlmostEqual(top(shape, 0.0), 220.0 + 400.0 * 0.8, places=3)
        self.assertAlmostEqual(top(shape, 90.0), 620.0, places=6)
        self.assertAlmostEqual(top(shape, 150.0), 620.0, places=6)
        # The timber kept in front of each nosing tip, and above it.
        for start, level in ((-30.0, 200.0), (70.0, 400.0), (90.0, 600.0)):
            for x, z in ((start - 19.0, level), (start, level + 19.0)):
                self.assertTrue(shape.isInside(FreeCAD.Vector(x, 0.0, z), 1e-6, True), (x, z))

        # A high tread far in front lifts the front for its nosing.
        high = board([treads[0], tread(-30.0, 100.0, 560.0), treads[2]])
        self.assertGreater(front(high), 500.0)
        self.assertAlmostEqual(high.BoundBox.ZMax, 620.0, places=6)
        for x, z in ((-49.0, 560.0), (-30.0, 579.0)):
            self.assertTrue(high.isInside(FreeCAD.Vector(x, 0.0, z), 1e-6, True), (x, z))

        # With only its first tread, or none given, the board is a level
        # block above the first step.
        for steps in (treads[:1], [treads[0], treads[3]], []):
            block = board(steps)
            self.assertAlmostEqual(block.BoundBox.ZMax, 220.0, places=6)
            self.assertAlmostEqual(block.Volume, 250.0 * 40.0 * 220.0, places=3)

    def test_rounded_first_step_frees_its_end(self):
        # On a side too short for a regular board the rounded end stands in
        # front of the corner newel, which carries the winders alone.
        stair, flights = self._short_inner_side_stair("Housed stringer")
        self.assertEqual(stair.RoundedFirstStep, "None")
        stair.RoundedFirstStep = "Right"
        self.assertFalse(
            [
                part
                for part in stair.StringersGroup.Group
                if part.SourceFlight == flights[0] and part.Side == "Right"
            ]
        )
        tread = min(
            (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
            key=lambda part: part.Shape.BoundBox.ZMin,
        ).Shape
        self.assertEqual(len(tread.Solids), 1)
        self.assertTrue(tread.isValid())
        bounds = tread.BoundBox
        nose = bounds.XMin
        # Through the whole thickness: the square corner at the nosing is
        # gone, the arc keeps the middle of the step's end, and the wall side
        # stays square. The steps end half a post (35) within the stair's
        # sides, y = 0 and 700.
        for z in (bounds.ZMin + 1.0, bounds.ZMax - 1.0):
            with self.subTest(z=z):

                def inside(x, y):
                    return tread.isInside(FreeCAD.Vector(x, y, z), 1e-6, True)

                self.assertFalse(inside(nose + 50.0, 37.0))
                self.assertTrue(inside(nose + 50.0, 95.0))
                self.assertTrue(inside(nose + 5.0, 660.0))

    def test_rounded_first_step_starts_the_boards_at_the_second_riser(self):
        for stringer_type in ("Housed stringer", "Notched stringer", "None"):
            with self.subTest(stringer_type=stringer_type):
                stair = make_stair(flight_length=3600.0, width=900.0, steps=16)
                flight = get_flights(stair)[0]
                for side in ("Left", "Right"):
                    setattr(flight, f"{side}StringerType", stringer_type)
                    setattr(flight, f"{side}HandrailEnabled", stringer_type != "None")
                stair.Proxy.rebuild(stair)

                def members():
                    steps = sorted(
                        (
                            part
                            for part in stair.StepsGroup.Group
                            if part.StairDesignerRole == "Tread"
                        ),
                        key=lambda part: part.Shape.BoundBox.ZMin,
                    )
                    boards = list(stair.StringersGroup.Group) if stair.StringersGroup else []
                    posts = (
                        [
                            part
                            for part in stair.HandrailsGroup.Group
                            if part.StairDesignerRole == "HandrailPost"
                        ]
                        if stair.HandrailsGroup
                        else []
                    )
                    return steps, boards, posts

                steps, boards, posts = members()
                whole = steps[0].Shape.copy()
                second = steps[1].Shape.Volume
                riser = steps[1].Shape.BoundBox.XMin + stair.Nosing.Value
                starts = {part.Side: part.Shape.BoundBox.XMin for part in boards}

                stair.RoundedFirstStep = "Both sides"
                steps, boards, posts = members()
                tread = steps[0].Shape
                self.assertTrue(tread.isValid())
                self.assertEqual(len(tread.Solids), 1)
                # The same bite out of both front corners, where it was.
                removed = whole.cut(tread)
                self.assertEqual(len(removed.Solids), 2)
                first, last = sorted(removed.Solids, key=lambda solid: solid.BoundBox.YMin)
                self.assertAlmostEqual(first.Volume, last.Volume, delta=1.0)
                self.assertGreater(first.Volume, 1e5)
                middle = whole.BoundBox.Center.y
                self.assertAlmostEqual(
                    middle - first.BoundBox.YMin, last.BoundBox.YMax - middle, places=3
                )
                self.assertAlmostEqual(tread.BoundBox.XMin, whole.BoundBox.XMin, places=6)
                # The second step is whole, but for the posts now beside it.
                self.assertGreater(steps[1].Shape.Volume, 0.95 * second)
                self.assertAlmostEqual(
                    steps[1].Shape.BoundBox.XMin, riser - stair.Nosing.Value, places=6
                )
                # The boards and the first posts stand behind the first step.
                for part in boards:
                    self.assertGreater(part.Shape.BoundBox.XMin, starts[part.Side] + 100.0)
                    self.assertLess(part.Shape.BoundBox.XMin, riser + 1.0)
                    self.assertTrue(part.Shape.isValid())
                for side in ("Left", "Right"):
                    if posts:
                        post = min(
                            (part for part in posts if part.Side == side),
                            key=lambda part: part.Shape.BoundBox.XMin,
                        )
                        self.assertAlmostEqual(post.Shape.BoundBox.Center.x, riser, delta=100.0)
                        self.assertGreater(post.Shape.BoundBox.XMin, starts.get(side, 0.0) + 100.0)

                stair.RoundedFirstStep = "Left"
                steps, boards, _posts = members()
                removed = whole.cut(steps[0].Shape)
                self.assertEqual(len(removed.Solids), 1)
                self.assertGreater(removed.BoundBox.YMin, middle)
                self.assertAlmostEqual(removed.Volume, first.Volume, delta=1.0)
                for part in boards:
                    if part.Side == "Right":
                        self.assertAlmostEqual(
                            part.Shape.BoundBox.XMin, starts["Right"], places=3
                        )

                stair.RoundedFirstStep = "None"
                steps, _boards, _posts = members()
                self.assertAlmostEqual(steps[0].Shape.Volume, whole.Volume, delta=1.0)

    def test_shapes_cut_in_place_keep_their_part_placement(self):
        from stairdesigner.object_utils import _set_global_shape

        part = self.document.addObject("Part::Feature", "Placed")
        part.Shape = Part.makeBox(100.0, 50.0, 20.0)
        placement = FreeCAD.Placement(
            FreeCAD.Vector(10.0, 35.0, 5.0), FreeCAD.Rotation(FreeCAD.Vector(0.0, 0.0, 1.0), 30.0)
        )
        part.Placement = placement
        whole = part.Shape.copy()
        corner = whole.Vertexes[0].Point
        cut = whole.cut(Part.makeSphere(15.0, corner))
        self.assertLess(cut.Volume, whole.Volume - 100.0)
        _set_global_shape(part, cut)
        self.assertTrue(part.Placement.isSame(placement, 1e-9))
        self.assertAlmostEqual(part.Shape.Volume, cut.Volume, places=3)
        self.assertLess(part.Shape.cut(cut).Volume, 1e-3)
        self.assertLess(cut.cut(part.Shape).Volume, 1e-3)

    def test_wall_boards_meet_level_at_corners(self):
        # The stair rises through a corner, so two sloping boards cannot be
        # flush across their thickness there. They meet on a level block,
        # the lower one ramping up to it, at the flight seam and at the turn
        # of the exit. Without posts, which would stand over both corners.
        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        # Each flight's boards, the second's end board with them: which of
        # two boards keeps a corner block is the stair's choice.
        boards = {}
        for part in stair.StringersGroup.Group:
            if part.Side == "Left":
                boards.setdefault(part.SourceFlight, []).append(part.Shape)
        first, second = (Part.makeCompound(boards[flight]) for flight in flights[:2])
        both = first.fuse(second)
        thickness = stair.StringerThickness.Value
        side = second.BoundBox
        corners = (
            # Flight seam: the second flight's side board crosses the first's.
            (side.XMax - thickness, side.XMax, first.BoundBox.YMin, first.BoundBox.YMax),
            # Exit turn: the end board crosses the side board.
            (side.XMax - thickness, side.XMax, side.YMin, side.YMin + thickness),
        )
        for x_min, x_max, y_min, y_max in corners:
            for probe in (self._top_at, self._bottom_at):
                with self.subTest(corner=(x_min, y_min), edge=probe.__name__):
                    heights = [
                        probe(both, x, y)
                        for x in (x_min + 2.0, (x_min + x_max) / 2.0, x_max - 2.0)
                        for y in (y_min + 2.0, (y_min + y_max) / 2.0, y_max - 2.0)
                    ]
                    self.assertNotIn(None, heights)
                    self.assertLess(max(heights) - min(heights), 1e-3)
                    level = heights[0]
                    # Both boards leave the block from its level, on either
                    # face, above and below.
                    for x, y in (
                        (x_min - 1.0, y_min + 2.0),
                        (x_min - 1.0, y_max - 2.0),
                        (x_min + 2.0, y_min - 1.0),
                        (x_max - 2.0, y_min - 1.0),
                        (x_min + 2.0, y_max + 1.0),
                        (x_max - 2.0, y_max + 1.0),
                    ):
                        height = probe(both, x, y)
                        if height is not None:
                            self.assertLess(abs(height - level), 1.0, (x, y))

    def test_exit_turn_end_board_runs_past_the_last_nosing(self):
        # Turning at its exit, the outer side's last board crosses the
        # flight under the last tread, whose nosing overhangs its end.
        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        last = max(
            (part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"),
            key=lambda part: part.Shape.BoundBox.ZMax,
        )
        # The end board is a part of its own, after the flight's main board.
        board = next(
            part
            for part in stair.StringersGroup.Group
            if part.SourceFlight == flights[1]
            and part.Side == "Left"
            and part.StairDesignerRole == "LeftStringerBoard"
        )
        self.assertIn(", end board", board.Label)
        self.assertAlmostEqual(stair.StringerEndExtension.Value, 0.0)
        self.assertLessEqual(board.Shape.BoundBox.XMin, last.Shape.BoundBox.XMin + 1e-3)

    def _side_entry_exit_stair(self, mirror=False, handrails=False):
        # Entering from the left and leaving to the right: the right side
        # turns the entry's outer corner, the left side the exit's. Its
        # ``mirror`` enters from the right and leaves to the left.
        stair = make_stair(stair_type="Wood")
        flight = get_flights(stair)[0]
        flight.Proxy._updating = True
        flight.EntryDirection = "From right" if mirror else "From left"
        flight.ExitDirection = "To left" if mirror else "To right"
        for side in ("Left", "Right"):
            setattr(flight, f"{side}StringerType", "Housed stringer")
            setattr(flight, f"{side}HandrailEnabled", handrails)
        flight.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        self.assertEqual(stair.GeometryStatus, "Balanced entry/exit stair")
        return stair

    @staticmethod
    def _corner_blocks(mirror=False):
        # The outer corners of ``_short_inner_side_stair`` and of
        # ``_side_entry_exit_stair``, without handrails: which stair, the
        # side, the corner's centre in plan, its lower and upper boards, and
        # the stringer and corner keeping its setting.
        outer = "Right" if mirror else "Left"
        y_turn, y_exit = (20.0, 2220.0) if mirror else (680.0, -1520.0)
        entry_side, exit_side = ("Left", "Right") if mirror else ("Right", "Left")
        y_entry, y_exit_turn = (980.0, 20.0) if mirror else (20.0, 980.0)
        return (
            (
                "short",
                outer,
                (790.0, y_turn),
                f"Flight 1: {outer} housed stringer",
                f"Flight 2: {outer} housed stringer",
                f"Flight 1: {outer} housed stringer",
                "End",
            ),
            (
                "short",
                outer,
                (790.0, y_exit),
                f"Flight 2: {outer} housed stringer",
                f"Flight 2: {outer} housed stringer, end board",
                f"Flight 2: {outer} housed stringer",
                "End",
            ),
            (
                "entry",
                entry_side,
                (20.0, y_entry),
                f"Flight 1: {entry_side} housed stringer, start board",
                f"Flight 1: {entry_side} housed stringer",
                f"Flight 1: {entry_side} housed stringer",
                "Start",
            ),
            (
                "entry",
                exit_side,
                (3480.0, y_exit_turn),
                f"Flight 1: {exit_side} housed stringer",
                f"Flight 1: {exit_side} housed stringer, end board",
                f"Flight 1: {exit_side} housed stringer",
                "End",
            ),
        )

    def _corner_stairs(self, mirror=False):
        # Without joinery, which tenons the butting board into the block.
        stairs = {
            "short": self._short_inner_side_stair(
                "Housed stringer", handrails=False, mirror=mirror
            )[0],
            "entry": self._side_entry_exit_stair(mirror),
        }
        for stair in stairs.values():
            stair.StringerJoinery = False
        return stairs

    @staticmethod
    def _corner_holders(stair, side, centre):
        """Return how much of the corner square about ``centre`` each
        stringer part of ``side`` holds, by label, where it holds any."""

        size = stair.StringerThickness.Value - 1.0
        column = Part.makeBox(
            size,
            size,
            100000.0,
            FreeCAD.Vector(centre[0] - size / 2.0, centre[1] - size / 2.0, -50000.0),
        )
        held = {}
        for part in stair.StringersGroup.Group:
            if part.Side == side:
                volume = part.Shape.common(column).Volume
                if volume > 1.0:
                    held[TestArchStairDesigner._board_name(part)] = volume
        return held

    @staticmethod
    def _corner_keeper(stair, side, centre):
        """Return the board keeping the corner block about ``centre``: with
        joinery, the other one's tenon goes into it."""

        held = TestArchStairDesigner._corner_holders(stair, side, centre)
        return max(held, key=held.get)

    @staticmethod
    def _board_name(part):
        """Return a stringer part's label as the first stair of a document
        has it: others get a number."""

        name = f"Flight {part.FlightIndex}: {part.Side} housed stringer"
        for board in (", start board", ", end board"):
            if part.Label.endswith(board):
                name += board
        return name

    @staticmethod
    def _stringer_part(stair, name):
        return next(
            part
            for part in stair.StringersGroup.Group
            if TestArchStairDesigner._board_name(part) == name
        )

    def test_corner_blocks_go_to_the_lower_board_by_default(self):
        # Where two housed boards turn an outer corner, the block where they
        # cross belongs to the board arriving at the corner, which runs
        # through it: at a turn between flights, at a side entry and at a
        # side exit, the same way round on mirror-image stairs. Both boards
        # are built to the middle of a side entry's or exit's block, so no
        # comparison of their shapes may decide it.
        blocks = {}
        boards = {}
        for mirror in (False, True):
            stairs = self._corner_stairs(mirror)
            for stair in stairs.values():
                self.assertEqual(stair.StringerCornerBlock, "Lower board")
            for kind, side, centre, lower, upper, keeper, corner in self._corner_blocks(mirror):
                with self.subTest(mirror=mirror, kind=kind, lower=lower):
                    stair = stairs[kind]
                    held = self._corner_holders(stair, side, centre)
                    self.assertEqual(list(held), [lower], held)
                    blocks[(mirror, kind, corner)] = held[lower]
                    part = self._stringer_part(stair, keeper)
                    self.assertFalse(getattr(part, f"Override{corner}CornerBlock"))
                    self.assertEqual(getattr(part, f"{corner}CornerBlock"), "Lower board")
            for kind, stair in stairs.items():
                for part in stair.StringersGroup.Group:
                    label = self._board_name(part)
                    if mirror:
                        label = label.replace("Left", "Mirrored").replace("Right", "Left")
                        label = label.replace("Mirrored", "Right")
                    boards[(mirror, kind, label)] = part.Shape.Volume
        for (mirror, kind, corner), volume in blocks.items():
            if not mirror:
                self.assertAlmostEqual(blocks[(True, kind, corner)], volume, delta=1e-3)
        for (mirror, kind, label), volume in boards.items():
            if not mirror:
                with self.subTest(kind=kind, board=label):
                    self.assertAlmostEqual(
                        boards[(True, kind, label)], volume, delta=1e-6 * volume
                    )

    def test_corner_block_goes_to_the_chosen_board(self):
        # The stair's choice moves each block, one board thickness along,
        # to the upper board, which then runs through the corner; the lower
        # one butts against it. Back to the lower board, all is as before.
        from stairdesigner.stair_bom import flat_pieces

        def flat_areas(stair):
            # Each board's outline as cut from its plank.
            areas = {}
            for piece in flat_pieces(stair):
                if piece.kind == "Stringer":
                    points = piece.outline
                    areas[self._board_name(piece.source)] = abs(
                        sum(
                            x0 * y1 - x1 * y0
                            for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1])
                        )
                    ) / 2.0
            return areas

        stairs = self._corner_stairs()
        corners = self._corner_blocks()
        before = {
            corner: self._corner_holders(stairs[corner[0]], corner[1], corner[2])
            for corner in corners
        }
        volumes = {
            kind: {
                self._board_name(part): part.Shape.Volume for part in stair.StringersGroup.Group
            }
            for kind, stair in stairs.items()
        }
        areas = {kind: flat_areas(stair) for kind, stair in stairs.items()}
        for stair in stairs.values():
            stair.StringerCornerBlock = "Upper board"
        expected = {kind: dict(found) for kind, found in areas.items()}
        for corner in corners:
            kind, side, centre, lower, upper, keeper, name = corner
            with self.subTest(kind=kind, lower=lower):
                stair = stairs[kind]
                held = self._corner_holders(stair, side, centre)
                self.assertEqual(list(held), [upper], held)
                self.assertAlmostEqual(held[upper], before[corner][lower], delta=1.0)
                part = self._stringer_part(stair, keeper)
                # The stringer shows the stair's choice, not as its own.
                self.assertEqual(getattr(part, f"{name}CornerBlock"), "Upper board")
                self.assertIn("ReadOnly", part.getEditorMode(f"{name}CornerBlock"))
                # The block's face, as high as it is and a board thick, moves
                # from the lower board's flat piece to the upper one's.
                thickness = stair.StringerThickness.Value
                face = held[upper] / (thickness - 1.0) ** 2 * thickness
                expected[kind][lower] -= face
                expected[kind][upper] += face
        for kind, stair in stairs.items():
            # The flat pieces follow their boards, a board turning two
            # corners losing one block and gaining the other.
            for name, area in flat_areas(stair).items():
                with self.subTest(kind=kind, piece=name):
                    self.assertAlmostEqual(area, expected[kind][name], delta=50.0)
            # No timber is lost or gained, only moved.
            self.assertAlmostEqual(
                sum(part.Shape.Volume for part in stair.StringersGroup.Group),
                sum(volumes[kind].values()),
                delta=1e-4 * sum(volumes[kind].values()),
            )
            for part in stair.StringersGroup.Group:
                self.assertTrue(part.Shape.isValid())
                part.Shape.check(True)
            stair.StringerCornerBlock = "Lower board"
            for part in stair.StringersGroup.Group:
                self.assertAlmostEqual(
                    part.Shape.Volume,
                    volumes[kind][self._board_name(part)],
                    delta=1e-6 * part.Shape.Volume,
                )
        # The joinery tenons the board butting against the block into it,
        # whichever keeps it.
        for stair in stairs.values():
            stair.StringerJoinery = True
        for owner in ("Lower board", "Upper board"):
            for stair in stairs.values():
                stair.StringerCornerBlock = owner
            for kind, side, centre, lower, upper, _keeper, _name in corners:
                with self.subTest(kind=kind, lower=lower, owner=owner):
                    held = self._corner_holders(stairs[kind], side, centre)
                    keeping, butting = (lower, upper) if owner == "Lower board" else (upper, lower)
                    whole = before[(kind, side, centre, lower, upper, _keeper, _name)][lower]
                    self.assertGreater(held[keeping], 0.75 * whole)
                    self.assertLess(held.get(butting, 0.0), 0.25 * whole)
                    self.assertGreater(held.get(butting, 0.0), 0.05 * whole)

    def test_corner_block_override_moves_only_its_corner(self):
        # Each corner's choice is kept on the stringer of its lower board,
        # shown only where its boards turn such a corner; overriding one
        # corner leaves the others with the stair's choice, also once an
        # unrelated setting changes.
        stairs = self._corner_stairs()
        corners = self._corner_blocks()
        shown = {}
        for kind, side, centre, lower, upper, keeper, name in corners:
            shown.setdefault((kind, keeper), set()).add(name)
        for kind, stair in stairs.items():
            for part in stair.StringersGroup.Group:
                if part.StairDesignerRole not in ("LeftStringer", "RightStringer"):
                    self.assertNotIn("StartCornerBlock", part.PropertiesList)
                    continue
                for name in ("Start", "End"):
                    with self.subTest(part=part.Label, corner=name):
                        hidden = "Hidden" in part.getEditorMode(f"Override{name}CornerBlock")
                        self.assertEqual(
                            hidden, name not in shown.get((kind, self._board_name(part)), ())
                        )
                        self.assertEqual(
                            "Hidden" in part.getEditorMode(f"{name}CornerBlock"), hidden
                        )
        for chosen in corners:
            kind, _side, _centre, _lower, _upper, keeper, name = chosen
            stair = stairs[kind]
            part = self._stringer_part(stair, keeper)
            setattr(part, f"Override{name}CornerBlock", True)
            setattr(part, f"{name}CornerBlock", "Upper board")
            stair.Proxy.rebuild(stair)
            for _pass in range(2):
                for corner in corners:
                    if corner[0] != kind:
                        continue
                    with self.subTest(chosen=chosen[3], corner=corner[3], again=_pass):
                        held = self._corner_holders(stair, corner[1], corner[2])
                        owner = corner[4] if corner is chosen else corner[3]
                        self.assertEqual(list(held), [owner])
                part = self._stringer_part(stair, keeper)
                self.assertNotIn("ReadOnly", part.getEditorMode(f"{name}CornerBlock"))
                # The stair's settings change around it.
                stair.StringerNosingOffset = stair.StringerNosingOffset.Value + 10.0
            setattr(part, f"Override{name}CornerBlock", False)
            stair.Proxy.rebuild(stair)
            self.assertEqual(getattr(part, f"{name}CornerBlock"), "Lower board")

    def test_corner_block_choices_survive_save_and_reload(self):
        stair = self._side_entry_exit_stair()
        stair.StringerCornerBlock = "Upper board"
        _kind, _side, _centre, _lower, _upper, keeper, name = self._corner_blocks()[3]
        part = self._stringer_part(stair, keeper)
        setattr(part, f"Override{name}CornerBlock", True)
        setattr(part, f"{name}CornerBlock", "Lower board")
        stair.Proxy.rebuild(stair)
        corners = [corner for corner in self._corner_blocks() if corner[0] == "entry"]
        owners = [corner[4] for corner in corners[:1]] + [corner[3] for corner in corners[1:]]

        def check(stair):
            for (_kind, side, centre, *_rest), owner in zip(corners, owners):
                self.assertEqual(self._corner_keeper(stair, side, centre), owner)

        check(stair)
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "stair.FCStd")
            self.document.recompute()
            self.document.saveAs(filename)
            FreeCAD.closeDocument(self.document.Name)
            self.document = FreeCAD.openDocument(filename)
            try:
                stair = self.document.getObject("Stair")
                self.assertEqual(stair.StringerCornerBlock, "Upper board")
                part = self._stringer_part(stair, keeper)
                self.assertTrue(getattr(part, f"Override{name}CornerBlock"))
                self.assertEqual(getattr(part, f"{name}CornerBlock"), "Lower board")
                # Which corners its boards turn is kept too.
                self.assertIn("Hidden", part.getEditorMode("OverrideStartCornerBlock"))
                self.assertNotIn("Hidden", part.getEditorMode(f"Override{name}CornerBlock"))
                check(stair)
                stair.Proxy.rebuild(stair)
                check(stair)
            finally:
                FreeCAD.closeDocument(self.document.Name)
                self.document = FreeCAD.newDocument(self.doc_name)

    def test_files_without_corner_block_settings_rebuild_to_the_default(self):
        # A stair saved before the corner blocks could be chosen loads with
        # the stair's choice set to the lower board, and its stringers get
        # their own choices, following it, when it is rebuilt.
        stair = self._side_entry_exit_stair()
        names = [
            f"{prefix}{corner}CornerBlock"
            for corner in ("Start", "End")
            for prefix in ("Override", "")
        ]
        stair.setPropertyStatus("StringerCornerBlock", "-LockDynamic")
        stair.removeProperty("StringerCornerBlock")
        for part in stair.StringersGroup.Group:
            for name in names:
                if name in part.PropertiesList:
                    part.setPropertyStatus(name, "-LockDynamic")
                    part.removeProperty(name)
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "stair.FCStd")
            self.document.recompute()
            self.document.saveAs(filename)
            FreeCAD.closeDocument(self.document.Name)
            self.document = FreeCAD.openDocument(filename)
            try:
                stair = self.document.getObject("Stair")
                self.assertEqual(stair.StringerCornerBlock, "Lower board")
                stair.Proxy.rebuild(stair)
                for part in stair.StringersGroup.Group:
                    if part.StairDesignerRole in ("LeftStringer", "RightStringer"):
                        for name in names:
                            self.assertIn(name, part.PropertiesList)
                for _kind, side, centre, lower, *_rest in self._corner_blocks():
                    if _kind == "entry":
                        self.assertEqual(self._corner_keeper(stair, side, centre), lower)
            finally:
                FreeCAD.closeDocument(self.document.Name)
                self.document = FreeCAD.newDocument(self.doc_name)

    def test_corner_posts_stand_on_the_block_whichever_board_keeps_it(self):
        # A newel over an outer corner stands on the block, down past the
        # boards, also when the next flight's board keeps it: its foot, its
        # joints and the boards it is let into, flat as cut, do not change,
        # the newel taking the block's place.
        from stairdesigner.stair_bom import flat_pieces

        stair, _flights = self._short_inner_side_stair("Housed stringer")

        def members():
            posts = {
                part.Label: (part.Shape.Volume, part.Shape.BoundBox)
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailPost"
            }
            pieces = {}
            for piece in flat_pieces(stair):
                if piece.kind == "Stringer":
                    points = piece.outline
                    area = abs(
                        sum(
                            x0 * y1 - x1 * y0
                            for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1])
                        )
                    ) / 2.0
                    extent = (max(x for x, _y in points), max(y for _x, y in points))
                    pieces[self._board_name(piece.source)] = (piece.thickness, area, extent)
            boards = {
                self._board_name(part): part.Shape.copy() for part in stair.StringersGroup.Group
            }
            return posts, pieces, boards

        posts, pieces, boards = members()
        turn = next(
            label
            for label, (_volume, bounds) in posts.items()
            if math.dist((bounds.Center.x, bounds.Center.y), (775.0, 665.0)) < 1.0
        )
        # The newel at the turn goes down through the block.
        lower = self._stringer_part(stair, "Flight 1: Left housed stringer")
        self.assertLess(posts[turn][1].ZMin, self._bottom_at(lower.Shape, 730.0, 665.0))
        stair.StringerCornerBlock = "Upper board"
        moved_posts, moved_pieces, moved_boards = members()
        self.assertEqual(sorted(moved_posts), sorted(posts))
        for label, (volume, bounds) in posts.items():
            with self.subTest(post=label):
                self.assertAlmostEqual(moved_posts[label][0], volume, delta=1e-6 * volume)
                # The same box, but for the last digits of a corner worked
                # out from the other board.
                for end in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
                    self.assertAlmostEqual(
                        getattr(moved_posts[label][1], end), getattr(bounds, end), places=6, msg=end
                    )
        self.assertEqual(sorted(moved_boards), sorted(boards))
        for name, board in boards.items():
            with self.subTest(board=name):
                self.assertLess(board.cut(moved_boards[name]).Volume, 1.0)
                self.assertLess(moved_boards[name].cut(board).Volume, 1.0)
        self.assertEqual(sorted(moved_pieces), sorted(pieces))
        for name, (thickness, area, extent) in pieces.items():
            with self.subTest(piece=name):
                self.assertAlmostEqual(moved_pieces[name][0], thickness, places=6)
                self.assertAlmostEqual(moved_pieces[name][1], area, delta=1e-6 * area)
                self.assertLess(math.dist(moved_pieces[name][2], extent), 1e-3)

    def _winding_quarter_turn(self, inner_handrails=(False, False)):
        # Two flights turning left on winders, housed boards on both sides
        # and no joinery. The left side is the inner one: each flight has a
        # handrail there as ``inner_handrails`` says.
        stair = make_stair(
            floor_height=2800.0,
            flight_length=1800.0,
            width=900.0,
            steps=15,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            flights = resize_flights(stair, 2, width=900.0, rotations=["Left"])
            for flight, handrail in zip(flights, inner_handrails):
                flight.Proxy._updating = True
                for side in ("Left", "Right"):
                    setattr(flight, f"{side}StringerType", "Housed stringer")
                flight.LeftHandrailEnabled = handrail
                flight.Proxy._updating = False
            stair.StringerJoinery = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
        return stair

    @staticmethod
    def _inner_corner(stair):
        """Return the centre of the square where the inner boards of
        ``_winding_quarter_turn`` cross: the first runs along X to the
        corner, the second leaves it along Y."""

        lower = TestArchStairDesigner._stringer_part(stair, "Flight 1: Left housed stringer")
        upper = TestArchStairDesigner._stringer_part(stair, "Flight 2: Left housed stringer")
        return (upper.Shape.BoundBox.Center.x, lower.Shape.BoundBox.Center.y)

    def test_inner_corner_boards_meet_where_no_newel_stands(self):
        # On the inner side of a turn the winders converge on the corner.
        # With no handrail there, no newel carries them: the two boards
        # house them, and meet on a level block as at an outer corner, each
        # edge arriving level at it. The block is the lower board's unless
        # the corner's setting gives it to the upper one.
        stair = self._winding_quarter_turn()
        self.assertFalse(
            [
                part
                for part in stair.HandrailsGroup.Group
                if part.Side == "Left" and part.StairDesignerRole == "HandrailPost"
            ]
            if stair.HandrailsGroup
            else []
        )
        lower_name = "Flight 1: Left housed stringer"
        upper_name = "Flight 2: Left housed stringer"
        lower = self._stringer_part(stair, lower_name)
        upper = self._stringer_part(stair, upper_name)
        thickness = stair.StringerThickness.Value
        x, y = self._inner_corner(stair)
        for part in (lower, upper):
            self.assertTrue(part.Shape.isValid(), part.Label)
            self.assertEqual(len(part.Shape.Solids), 1, part.Label)
        self.assertEqual(list(self._corner_holders(stair, "Left", (x, y))), [lower_name])
        # The upper board butts against the block over its whole height, and
        # its edges leave it level: a millimetre on, they have not moved.
        face = y + thickness / 2.0
        top = self._top_at(lower.Shape, x, y)
        bottom = self._bottom_at(lower.Shape, x, y)
        self.assertGreater(top - bottom, 2.0 * stair.RiserHeight.Value)
        self.assertAlmostEqual(self._top_at(upper.Shape, x, face + 1.0), top, delta=0.5)
        self.assertAlmostEqual(self._bottom_at(upper.Shape, x, face + 1.0), bottom, delta=0.5)
        before = x - thickness / 2.0 - 1.0
        self.assertAlmostEqual(self._top_at(lower.Shape, before, y), top, delta=0.5)
        self.assertAlmostEqual(self._bottom_at(lower.Shape, before, y), bottom, delta=0.5)
        pushed = upper.Shape.translated(FreeCAD.Vector(0.0, -0.5, 0.0))
        self.assertAlmostEqual(
            lower.Shape.common(pushed).Volume / 0.5,
            thickness * (top - bottom),
            delta=0.01 * thickness * (top - bottom),
        )
        # The steps converging on the corner end inside the boards: none
        # stands out over an upper edge or under a lower one.
        for part in (lower, upper):
            bounds = part.Shape.BoundBox
            band = Part.makeBox(
                bounds.XLength,
                bounds.YLength,
                bounds.ZLength + 2000.0,
                FreeCAD.Vector(bounds.XMin, bounds.YMin, bounds.ZMin - 1000.0),
            )
            housed = 0
            for step in stair.StepsGroup.Group:
                centre = step.Shape.common(band).BoundBox
                if not centre.isValid() or math.dist((centre.Center.x, centre.Center.y), (x, y)) > 400.0:
                    continue
                housed += 1
                with self.subTest(board=part.Label, step=step.Label):
                    self.assertLess(step.Shape.common(band).cut(part.Shape).Volume, 1.0)
            self.assertGreaterEqual(housed, 2, part.Label)
        # The corner has its setting, on the stringer of its lower board.
        self.assertNotIn("Hidden", lower.getEditorMode("OverrideEndCornerBlock"))
        self.assertIn("Hidden", upper.getEditorMode("OverrideEndCornerBlock"))
        volumes = (lower.Shape.Volume, upper.Shape.Volume)
        stair.StringerCornerBlock = "Upper board"
        stair.Proxy.rebuild(stair)
        self.assertEqual(list(self._corner_holders(stair, "Left", (x, y))), [upper_name])
        # The block, a board thickness square, changes boards. A board with
        # curved edges has its volume integrated to a ten-thousandth or so.
        block = thickness * thickness * (top - bottom)
        self.assertAlmostEqual(volumes[0] - lower.Shape.Volume, block, delta=5e-4 * volumes[0])
        self.assertAlmostEqual(upper.Shape.Volume - volumes[1], block, delta=5e-4 * volumes[1])

    def test_inner_corner_newel_carries_the_boards(self):
        # A handrail on the inner side of either flight stands a newel on
        # the corner. It carries the winders converging there and the joint:
        # each board ends on it at its own height, a fair board unbent by
        # the fan, and the corner has no block to choose a board for.
        free = self._winding_quarter_turn()
        free_volume = self._stringer_part(free, "Flight 1: Left housed stringer").Shape.Volume
        for handrails in ((True, True), (True, False), (False, True)):
            with self.subTest(handrails=handrails):
                stair = self._winding_quarter_turn(handrails)
                lower = self._stringer_part(stair, "Flight 1: Left housed stringer")
                upper = self._stringer_part(stair, "Flight 2: Left housed stringer")
                x, y = self._inner_corner(stair)
                thickness = stair.StringerThickness.Value
                posts = [
                    part
                    for part in stair.HandrailsGroup.Group
                    if part.Side == "Left"
                    and part.StairDesignerRole == "HandrailPost"
                    and math.dist(
                        (part.Shape.BoundBox.Center.x, part.Shape.BoundBox.Center.y), (x, y)
                    )
                    < thickness
                ]
                self.assertEqual(len(posts), 1)
                # The upper board starts well above where the lower one ends.
                self.assertGreater(
                    self._bottom_at(upper.Shape, x, y + thickness / 2.0 + 1.0)
                    - self._bottom_at(lower.Shape, x - thickness, y),
                    stair.RiserHeight.Value,
                )
                self.assertLess(lower.Shape.Volume, 0.9 * free_volume)
                for part in (lower, upper):
                    self.assertIn("Hidden", part.getEditorMode("OverrideEndCornerBlock"))

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_stringer_panel_chooses_corner_blocks(self):
        import FreeCADGui
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = self._side_entry_exit_stair()
        corners = [corner for corner in self._corner_blocks() if corner[0] == "entry"]
        panel = StairDesignerTaskPanel(stair)
        try:
            combo = panel.stringer_corner_block
            self.assertEqual(combo.itemData(combo.currentIndex()), "Lower board")
            self.assertEqual(
                [combo.itemData(index) for index in range(combo.count())],
                ["Lower board", "Upper board"],
            )
            panel._select_data(combo, "Upper board")
            self.assertEqual(stair.StringerCornerBlock, "Upper board")
            panel._regenerate()
            for _kind, side, centre, _lower, upper, *_rest in corners:
                self.assertEqual(self._corner_keeper(stair, side, centre), upper)
            panel._select_data(combo, "Lower board")
            panel._regenerate()

            # The stringer keeping the side entry's corner offers it alone.
            _kind, side, centre, lower, upper, keeper, name = corners[0]
            part = self._stringer_part(stair, keeper)
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(part)
            panel._update_stringer_selection()
            self.assertIs(panel.selected_stringer, part)
            checkbox, owner = panel.override_corner_blocks[name]
            other = panel.override_corner_blocks["End"]
            self.assertFalse(checkbox.isHidden())
            self.assertTrue(other[0].isHidden())
            self.assertTrue(other[1].isHidden())
            self.assertFalse(owner.isEnabled())
            checkbox.setChecked(True)
            self.assertTrue(owner.isEnabled())
            panel._select_data(owner, "Upper board")
            self.assertTrue(getattr(part, f"Override{name}CornerBlock"))
            self.assertEqual(getattr(part, f"{name}CornerBlock"), "Upper board")
            panel._regenerate()
            self.assertEqual(self._corner_keeper(stair, side, centre), upper)
            _kind, side, centre, lower, *_rest = corners[1]
            self.assertEqual(self._corner_keeper(stair, side, centre), lower)
        finally:
            FreeCADGui.Selection.clearSelection()
            panel.reject()

    def test_short_flight_straight_part_stops_at_inner_corner(self):
        from stairdesigner.geometry_winders import (
            _herse_corner_trims,
            _inner_corner_setbacks,
        )

        self.assertEqual(
            tuple(round(value, 9) for value in _inner_corner_setbacks((0, 700, 0), (0, 900, -90))),
            (450.0, 350.0),
        )
        self.assertEqual(_inner_corner_setbacks((0, 700, 0), (0, 700, 0)), (0.0, 0.0))
        # Inner side 110: perpendicular nosings must stop 350 before the
        # axis vertex, although 48% of the 460 axis would stop at 221.
        specs = [(460.0, 700.0, 0.0), (1890.0, 700.0, -90.0)]
        incoming, outgoing = _herse_corner_trims(specs, [(50.0, 1.0)])[0]
        self.assertGreaterEqual(incoming, 350.0)
        self.assertLessEqual(incoming, 460.0 * 0.98)
        self.assertAlmostEqual(outgoing, 700.0)
        # Unchanged where the requested zone already fits in the flight.
        long_specs = [(3500.0, 1000.0, 0.0), (3500.0, 1000.0, 90.0)]
        self.assertEqual(_herse_corner_trims(long_specs, [(50.0, 1.0)]), [(1000.0, 1000.0)])

    def test_off_rail_nosing_does_not_drag_its_neighbours(self):
        from stairdesigner.geometry_plan import (
            _boundary_data,
            _boundary_point,
            _monotone_boundary_parameters,
        )

        footprint = make_stair_footprint([(1000.0, 500.0, 0.0)])
        boundary = _boundary_data(footprint)
        # The middle nosing crossed to the opposite side; the others are
        # evenly spaced along the right side.
        points = [(0.0, 0.0), (250.0, 0.0), (500.0, 500.0), (750.0, 0.0), (1000.0, 0.0)]
        sections = [
            BalancedSection(
                center=(x, 250.0),
                tangent=(1.0, 0.0),
                left=(x, 500.0),
                right=point,
                station=x,
                width=500.0,
                flight_index=0,
            )
            for x, point in zip((0.0, 250.0, 500.0, 750.0, 1000.0), points)
        ]
        orientation = 1.0 if boundary["signed_area"] > 0.0 else -1.0
        parameters = _monotone_boundary_parameters(points, sections, boundary, orientation)
        for parameter, expected in zip(parameters, (0.0, 250.0, 500.0, 750.0, 1000.0)):
            point = _boundary_point(parameter, boundary)
            self.assertAlmostEqual(point[0], expected, places=6)
            self.assertAlmostEqual(point[1], 0.0, places=6)

    def test_walking_line_offset_changes_winder_distribution(self):
        from stairdesigner.geometry_winders import _walking_path_stations

        # The walking line 300 from the inner side of a 1000 wide quarter
        # turn runs 200 inside its middle: shorter by 200*pi/2. Past the
        # middle, it runs in the middle.
        points = [
            (1000 * math.cos(i * math.pi / 2000), 1000 * math.sin(i * math.pi / 2000), 1000.0, 0)
            for i in range(1001)
        ]
        center = _walking_path_stations(points)[-1]
        inside = _walking_path_stations(points, 300.0)[-1]
        self.assertAlmostEqual(center - inside, 200 * math.pi / 2, delta=0.4)
        self.assertEqual(_walking_path_stations(points, 1000.0)[-1], center)
        stair = make_stair()
        flight = get_flights(stair)[0]
        flight.EntryDirection = "From left"
        flight.ExitDirection = "To left"
        going = stair.TreadWidth.Value
        first_shape = stair.StepsGroup.Group[0].Shape.copy()
        # Nearer the inner side, the walking line is shorter.
        stair.WalkingLineOffset = 300.0
        self.assertLess(stair.TreadWidth.Value, going)
        self.assertFalse(first_shape.isEqual(stair.StepsGroup.Group[0].Shape))
        self.assertEqual(stair.GeometryStatus, "Balanced entry/exit stair")

    def test_standalone_landing_has_no_spurious_risers(self):
        stair = make_stair()
        flight = get_flights(stair)[0]
        flight.EntryDirection = "From left"
        flight.ExitDirection = "To right"
        flight.FlightType = "Straight landing"
        self.assertEqual(str(flight.EntryDirection), "Straight")
        self.assertEqual(str(flight.ExitDirection), "Straight")
        for entry, exit_direction in (("From left", "To right"), ("Straight", "Straight")):
            flight.EntryDirection = entry
            flight.ExitDirection = exit_direction
            self.assertEqual(stair.NumberOfTreads, 1)
            self.assertEqual(stair.RiserHeight.Value, 0.0)
            self.assertEqual(len(stair.StepsGroup.Group), 1)
            tread = stair.StepsGroup.Group[0]
            self.assertEqual(tread.StairDesignerRole, "Tread")
            self.assertAlmostEqual(tread.Shape.BoundBox.ZMax, 0.0)
            tread.Shape.check(True)
        flight.FlightType = "Straight"
        self.assertEqual(stair.NumberOfTreads, 14)
        self.assertAlmostEqual(stair.RiserHeight.Value, 2800.0 / 15)

    def test_setting_the_type_a_flight_has_changes_nothing(self):
        stair = self._turning_stair(
            {},
            {"FlightType": "Straight landing", "EntryDirection": "From left", "Angle": 60.0},
        )
        landing = get_flights(stair)[1]
        lengths = [(f.LeftLength.Value, f.RightLength.Value) for f in get_flights(stair)]
        landing.FlightType = "Straight landing"
        self.assertEqual(landing.Angle.Value, 60.0)
        self.assertEqual(landing.EntryDirection, "From left")
        self.assertEqual(
            [(f.LeftLength.Value, f.RightLength.Value) for f in get_flights(stair)], lengths
        )

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_choosing_the_type_a_flight_has_changes_nothing(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = self._turning_stair({}, {})
        landing = get_flights(stair)[1]
        panel = StairDesignerTaskPanel(stair)
        try:
            # Changed beside the panel, whose editors show the flight before.
            landing.FlightType = "Straight landing"
            landing.EntryDirection = "From left"
            landing.Angle = 60.0
            panel._select_data(panel.flight_editors[1]["flight_type"], "Straight landing")
            self.assertEqual(landing.Angle.Value, 60.0)
            self.assertEqual(landing.EntryDirection, "From left")
            self.assertAlmostEqual(panel.flight_editors[1]["angle"].value(), 60.0)
        finally:
            panel.reject()

    @staticmethod
    def _stair_state(stair):
        """What a stair is set to, what it says of itself and its parts."""

        def plain(item):
            values = {name: getattr(item, name) for name in item.PropertiesList}
            values = {name: getattr(value, "Value", value) for name, value in values.items()}
            return {
                name: value
                for name, value in values.items()
                if isinstance(value, (bool, int, float, str))
            }

        return (
            [plain(item) for item in (stair, *get_flights(stair))],
            sorted(
                (
                    part.Label,
                    round(part.Shape.Volume, 3),
                    *(round(value, 3) for value in part.Shape.BoundBox.Center),
                )
                for group in (stair.StepsGroup, stair.StringersGroup)
                if group
                for part in group.Group
            ),
        )

    @staticmethod
    def _boards_fail_with(flight_type):
        """Let a stair with a ``flight_type`` fail once its steps are made."""

        make_boards = StairProxy._update_stringers

        def failing(proxy, stair, *args):
            if any(str(flight.FlightType) == flight_type for flight in get_flights(stair)):
                raise ValueError("no board fits")
            return make_boards(proxy, stair, *args)

        return patch.object(StairProxy, "_update_stringers", failing)

    def test_a_failed_type_change_leaves_the_stair_as_it_was(self):
        stair = self._turning_stair(
            {"LeftStringerType": "Housed stringer"}, {"ExitDirection": "To left"}
        )
        flights = get_flights(stair)
        self._treads(stair)[2].ExtraWidth = 15.0
        stair.Proxy.rebuild(stair)
        self.document.recompute()
        before = self._stair_state(stair)
        for index, flight_type in ((0, "Straight landing"), (1, "Circular")):
            with self.subTest(flight=index + 1, flight_type=flight_type):
                self.document.UndoMode = 1
                self.document.openTransaction("Type")
                with (
                    self._boards_fail_with(flight_type),
                    patch.object(FreeCAD, "Console") as console,
                ):
                    flights[index].FlightType = flight_type
                self.document.commitTransaction()
                # One message tells the user, the type a macro.
                console.PrintError.assert_called_once()
                self.assertIn("no board fits", console.PrintError.call_args[0][0])
                self.assertEqual(flights[index].FlightType, "Straight")
                self.assertEqual(self._stair_state(stair), before)
                self.document.undo()
                self.assertEqual(self._stair_state(stair), before)
                self.document.redo()
                self.assertEqual(self._stair_state(stair), before)
        # The stair goes on following its flights.
        flights[0].FlightType = "Straight landing"
        self.assertIn("landing", stair.GeometryStatus)

    def test_a_failed_type_change_of_a_broken_stair_says_that_it_was_broken(self):
        stair = self._turning_stair({}, {})
        flight = get_flights(stair)[0]
        before = self._stair_state(stair)
        for error, reason in (
            (ValueError("\n no board fits \nat all"), "no board fits"),
            (IndexError(), "IndexError"),
        ):
            with (
                self.subTest(reason=reason),
                patch.object(StairProxy, "_update_stringers", side_effect=error),
            ):
                with self.assertRaises(type(error)):
                    stair.Proxy.rebuild(stair)
                with patch.object(FreeCAD, "Console") as console:
                    flight.FlightType = "Straight landing"
                console.PrintError.assert_called_once()
                message = console.PrintError.call_args[0][0]
                self.assertEqual(message.count("\n"), 1)
                self.assertTrue(message.startswith(f"{flight.Label}: the type stays 'Straight'"))
                self.assertIn(f"with 'Straight landing': {reason}. ", message)
                self.assertIn(f"the type before either: {reason}\n", message)
                self.assertEqual(flight.FlightType, "Straight")
        # Once it can be built again, it is the stair it was.
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        self.assertEqual(self._stair_state(stair), before)

    def test_a_board_that_cannot_be_made_is_left_out_and_named(self):
        stringers = import_module("stairdesigner.object_stringers")
        make_board = stringers.make_notched_stringer_shape
        others = []
        for error in (
            Part.OCCError("no solid"),
            FreeCAD.Base.CADKernelError("no solid"),
            ValueError("no solid"),
            # Nothing at all, or a sliver.
            Part.Shape(),
            Part.makeBox(1600.0, 40.0, 0.001),
        ):
            calls = itertools.count()

            def without_the_first(*args, _calls=calls, _error=error, **kwargs):
                if next(_calls):
                    return make_board(*args, **kwargs)
                if isinstance(_error, Part.Shape):
                    return _error
                raise _error

            with (
                self.subTest(error=repr(error)),
                patch.object(stringers, "make_notched_stringer_shape", without_the_first),
                patch.object(FreeCAD, "Console") as console,
            ):
                stair = self._turning_stair(
                    *[self._both_stringers("Notched stringer")] * 2, FlightLength=1930.0
                )
                (left_out,) = self._boards_of(stair, 1, "Left")
                self.assertTrue(left_out.Shape.isNull())
                volumes = []
                for flight, side in ((1, "Right"), (2, "Left"), (2, "Right")):
                    (board,) = self._boards_of(stair, flight, side)
                    self.assertFalse(board.Shape.isNull())
                    volumes.append(round(board.Shape.Volume))
                # A sliver leaves no joint behind in them either.
                others.append(volumes)
                self.assertEqual(volumes, others[0])
                named = f"{get_flights(stair)[0].Label} left"
                self.assertRegex(
                    stair.GeometryStatus, f"; no board could be made on: {re.escape(named)}(;|$)"
                )
                # The report view says why.
                console.PrintWarning.assert_called_once()
                self.assertIn(
                    f"{named}: " + (
                        "it comes out empty" if isinstance(error, Part.Shape) else "no solid"
                    ),
                    console.PrintWarning.call_args[0][0],
                )
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.assertFalse(left_out.Shape.isNull())
        self.assertNotIn("no board", stair.GeometryStatus)

    def test_a_sliver_on_a_side_of_no_length_is_not_named(self):
        stringers = import_module("stairdesigner.object_stringers")
        sliver = Part.makeBox(1600.0, 40.0, 0.001)
        for length, named in ((1600.0, True), (0.002, False)):
            with (
                self.subTest(length=length),
                patch.object(stringers, "make_notched_stringer_shape", return_value=sliver),
                patch.object(stringers, "_board_length", return_value=length),
            ):
                stair = self._turning_stair(
                    self._both_stringers("Notched stringer"), FlightLength=1930.0
                )
                for side in ("Left", "Right"):
                    (board,) = self._boards_of(stair, 1, side)
                    self.assertTrue(board.Shape.isNull())
                self.assertEqual("no board could be made on" in stair.GeometryStatus, named)

    def test_boards_on_a_line_across_their_flight_are_named(self):
        stringers = import_module("stairdesigner.object_stringers")
        lines = stringers._straight_flight_plane

        def across(*args):
            return tuple(
                (origin, (-direction[1], direction[0])) for origin, direction in lines(*args)
            )

        with patch.object(stringers, "_straight_flight_plane", across):
            stair = self._turning_stair(self._both_stringers("Notched stringer"))
        for side in ("Left", "Right"):
            (board,) = self._boards_of(stair, 1, side)
            self.assertTrue(board.Shape.isNull())
        name = get_flights(stair)[0].Label
        self.assertRegex(
            stair.GeometryStatus,
            f"; no board could be made on: {re.escape(f'{name} left, {name} right')}(;|$)",
        )

    def test_a_board_not_cut_to_its_housings_is_named(self):
        stringers = import_module("stairdesigner.object_stringers")
        make_board = stringers.make_housed_stringer_shape

        for result in (
            ValueError("no fair edge"),
            # Nothing at all, or a sliver.
            Part.Shape(),
            Part.makeBox(1600.0, 40.0, 0.001),
        ):

            def regular(*args, supports=(), _result=result, **kwargs):
                if not supports:
                    return make_board(*args, supports=supports, **kwargs)
                if isinstance(_result, Part.Shape):
                    return _result
                raise _result

            boards = [self._both_stringers("Housed stringer")] * 2
            with (
                self.subTest(result=repr(result)),
                patch.object(stringers, "make_housed_stringer_shape", regular),
            ):
                stair = self._turning_stair(*boards, FlightLength=1930.0)
                self.assertIn(
                    "; the board is not deep enough under its steps on: ", stair.GeometryStatus
                )
                self.assertNotIn("no board", stair.GeometryStatus)
                for flight, side in itertools.product((1, 2), ("Left", "Right")):
                    (board,) = self._boards_of(stair, flight, side)
                    self.assertGreater(abs(board.Shape.Volume), 1.0e6)
        stair.Proxy.rebuild(stair)
        self.assertNotIn("not deep enough", stair.GeometryStatus)

        def only_slivers(*args, supports=(), **kwargs):
            if supports:
                raise ValueError("no fair edge")
            return Part.makeBox(1600.0, 40.0, 0.001)

        # No board at all is not one too shallow.
        with (
            patch.object(stringers, "make_housed_stringer_shape", only_slivers),
            patch.object(stringers, "housed_board_supports", return_value=((0.0, 0.0),)),
        ):
            stair.Proxy.rebuild(stair)
        self.assertIn("; no board could be made on: ", stair.GeometryStatus)
        self.assertNotIn("not deep enough", stair.GeometryStatus)

    def test_what_the_user_puts_with_the_boards_is_left_alone(self):
        for name, shape in (
            ("sketch", Part.makePolygon([(0, 0, 0), (500, 0, 0), (500, 300, 0)])),
            ("face", Part.makePlane(500.0, 300.0)),
            ("small solid", Part.makeBox(4.0, 4.0, 4.0)),
        ):
            with self.subTest(name=name):
                rails = {**self._both_stringers("Notched stringer"), "LeftHandrailEnabled": True}
                stair = self._turning_stair(rails, rails, FlightLength=1930.0)
                status = stair.GeometryStatus
                if name == "sketch":
                    own = self.document.addObject("Sketcher::SketchObject", "Sketch")
                    own.addGeometry(
                        [
                            Part.LineSegment(edge.firstVertex().Point, edge.lastVertex().Point)
                            for edge in shape.Edges
                        ]
                    )
                else:
                    own = self.document.addObject("Part::Feature", "Own")
                    own.Shape = shape
                own.Placement.Base = FreeCAD.Vector(-5000.0, -5000.0, 0.0)
                self.document.recompute()
                size = (len(own.Shape.Edges), own.Shape.BoundBox.DiagonalLength)
                self.assertGreater(size[0], 0)
                for group in (stair.StringersGroup, stair.StepsGroup, stair.HandrailsGroup):
                    group.addObject(own)
                    stair.Proxy.rebuild(stair)
                    self.document.recompute()
                    self.assertEqual(
                        (len(own.Shape.Edges), own.Shape.BoundBox.DiagonalLength), size
                    )
                    self.assertEqual(stair.GeometryStatus, status)
                    self.assertTrue(stair.isValid())
                    group.removeObject(own)

    def test_a_board_that_is_gone_leaves_no_wedges_in_the_list(self):
        from stairdesigner.stair_bom import flat_pieces

        def wedged(side):
            return sum(
                piece.kind == "Wedge" and piece.label.startswith(f"Flight 1: {side}")
                for piece in flat_pieces(stair)
            )

        stringers = import_module("stairdesigner.object_stringers")
        make_board = stringers.make_housed_stringer_shape
        stair = self._turning_stair(
            *[self._both_stringers("Housed stringer")] * 2,
            FlightLength=1930.0,
            StringerOpenHousings=True,
            StringerWedgedHousings=True,
        )
        wedges = (wedged("Left"), wedged("Right"))
        self.assertTrue(all(wedges))
        calls = itertools.count()

        def without_the_first(*args, **kwargs):
            if next(calls):
                return make_board(*args, **kwargs)
            raise ValueError("no solid")

        with patch.object(stringers, "make_housed_stringer_shape", without_the_first):
            stair.Proxy.rebuild(stair)
        self.assertFalse(wedged("Left"))
        self.assertTrue(wedged("Right"))
        with patch.object(StairProxy, "_update_stringers", side_effect=TypeError("no run")):
            with self.assertRaises(TypeError):
                stair.Proxy.rebuild(stair)
        self.assertFalse(wedged("Right"))
        stair.Proxy.rebuild(stair)
        self.assertEqual((wedged("Left"), wedged("Right")), wedges)

    def test_a_stair_that_stops_on_the_way_says_so_and_keeps_no_old_parts(self):
        def volumes(group):
            return [part.Shape.Volume for part in group.Group if not part.Shape.isNull()]

        def parts():
            return [
                (part.Name, part.Label, round(part.Shape.Volume, 3))
                for group in (stair.StepsGroup, stair.StringersGroup, stair.HandrailsGroup)
                for part in group.Group
            ]

        rails = {**self._both_stringers("Notched stringer"), "LeftHandrailEnabled": True}
        stair = self._turning_stair(rails, rails, FlightLength=1930.0)
        before = self._stair_state(stair)
        made = parts()
        steps = len(volumes(stair.StepsGroup))
        with patch.object(StairProxy, "_update_stringers", side_effect=TypeError("\nno run\n")):
            with self.assertRaises(TypeError):
                stair.Proxy.rebuild(stair)
        self.assertEqual(stair.GeometryStatus, "Not finished, parts are missing: no run")
        self.assertEqual(len(volumes(stair.StepsGroup)), steps)
        self.assertEqual(volumes(stair.StringersGroup), [])
        self.assertEqual(volumes(stair.HandrailsGroup), [])
        stair.Proxy.rebuild(stair)
        self.document.recompute()
        self.assertEqual(self._stair_state(stair), before)
        self.assertEqual(parts(), made)
        # Before any part is made, those there are go together.
        with patch.object(StairProxy, "_flight_layouts", side_effect=TypeError("no plan")):
            with self.assertRaises(TypeError):
                stair.Proxy.rebuild(stair)
        self.assertEqual(stair.GeometryStatus, "Not rebuilt, still as it was before: no plan")
        self.assertEqual(self._stair_state(stair)[1], before[1])
        # Every part is there when the joints between them fail.
        stair.Proxy.rebuild(stair)
        self.assertEqual(parts(), made)
        status = stair.GeometryStatus
        with patch.object(StairProxy, "_update_stringer_joinery", side_effect=TypeError("no cut")):
            with self.assertRaises(TypeError):
                stair.Proxy.rebuild(stair)
        self.assertEqual(
            stair.GeometryStatus, f"{status}; not all joints between its parts are made: no cut"
        )
        self.assertEqual(len(volumes(stair.StringersGroup)), 4)
        self.assertGreater(len(volumes(stair.HandrailsGroup)), 0)
        stair.Proxy.rebuild(stair)
        self.assertEqual(parts(), made)

    def test_concrete_just_made_stays_when_its_steps_fail(self):
        stair = self._turning_stair({}, {}, StairType="Concrete", StepsEnabled=True)
        with patch.object(StairProxy, "_update_wood", side_effect=TypeError("no steps")):
            with self.assertRaises(TypeError):
                stair.Proxy.rebuild(stair)
        self.assertEqual(stair.GeometryStatus, "Not finished, parts are missing: no steps")
        self.assertEqual(len(stair.ConcreteGeometry.Shape.Solids), 1)
        self.assertTrue(all(part.Shape.isNull() for part in stair.StepsGroup.Group))

    def test_a_failed_type_change_gives_parts_made_again_their_settings(self):
        stair = self._turning_stair({}, {"FlightType": "Straight landing"}, {})
        # Without the landing the stair has a tread less.
        treads = self._treads(stair)
        treads[-1].LeftOffset = 15.0
        with self._boards_fail_with("Circular"):
            get_flights(stair)[1].FlightType = "Circular"
        self.assertEqual(get_flights(stair)[1].FlightType, "Straight landing")
        self.assertEqual(
            [tread.LeftOffset.Value for tread in self._treads(stair)],
            [0.0] * (len(treads) - 1) + [15.0],
        )

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_the_panel_shows_the_type_kept_after_a_failed_change(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        # The panel's editors have two decimals.
        stair = self._turning_stair({}, {"ExitDirection": "To left"}, FlightLength=2700.123)
        before = self._stair_state(stair)
        panel = StairDesignerTaskPanel(stair)
        try:
            panel.auto_update.setChecked(True)
            shown = [
                {
                    name: editor.value()
                    for name, editor in record.items()
                    if hasattr(editor, "value")
                }
                for record in panel.flight_editors
            ]
            with (
                self._boards_fail_with("Straight landing"),
                patch.object(FreeCAD, "Console") as console,
            ):
                panel._select_data(panel.flight_editors[0]["flight_type"], "Straight landing")
            console.PrintError.assert_called_once()
            self.assertEqual(self._stair_state(stair), before)
            for record, values in zip(panel.flight_editors, shown):
                self.assertEqual(panel._editor_flight_type(record), record["flight"].FlightType)
                self.assertEqual({name: record[name].value() for name in values}, values)
        finally:
            panel.reject()

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_the_panel_marks_a_landing_turning_by_another_angle_than_90(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = self._turning_stair({}, {}, {})
        landing = get_flights(stair)[1]
        landing.FlightType = "Straight landing"
        # It keeps the turns of the stair there.
        self.assertEqual(landing.EntryDirection, "From left")
        self.assertEqual(landing.ExitDirection, "To left")
        landing.EntryDirection = landing.ExitDirection = "Straight"
        panel = StairDesignerTaskPanel(stair)

        def marked():
            root = panel.flight_editors[1]["item"]
            rows = [root.child(row) for row in range(root.childCount())]
            return [row.text(0) for row in rows if row.toolTip(0)]

        def choose(name, value):
            panel._select_data(panel.flight_editors[1][name], value)

        try:
            panel.auto_update.setChecked(True)
            self.assertEqual(marked(), [])
            panel.flight_editors[1]["angle"].setValue(60.0)
            # Gone straight over, the landing does not turn.
            self.assertEqual(marked(), [])
            for name, value in (("entry_direction", "From left"), ("exit_direction", "To left")):
                with self.subTest(name=name):
                    choose(name, value)
                    self.assertEqual(marked(), ["\u26a0 Angle"])
                    self.assertIn("90 degrees", panel.flight_editors[1]["angle"].toolTip())
                    panel.flight_editors[1]["angle"].setValue(90.0)
                    self.assertEqual(marked(), [])
                    self.assertEqual(panel.flight_editors[1]["angle"].toolTip(), "")
                    panel.flight_editors[1]["angle"].setValue(60.0)
                    self.assertEqual(marked(), ["\u26a0 Angle"])
                    choose(name, "Straight")
                    self.assertEqual(marked(), [])
            # A corner's landing takes the shape of the corner.
            choose("flight_type", "Straight")
            choose("turn_type", "Landing")
            self.assertEqual(landing.Angle.Value, 60.0)
            self.assertEqual(marked(), [])
        finally:
            panel.reject()

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_the_panel_says_how_a_first_landing_gets_its_90_degrees(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = self._turning_stair({}, {}, {})
        landing = get_flights(stair)[1]
        landing.FlightType = "Straight landing"
        landing.Angle = 60.0
        landing.ExitDirection = "To left"
        panel = StairDesignerTaskPanel(stair)
        try:
            panel.auto_update.setChecked(True)
            panel._remove_flight_at(0)
            self.assertEqual(get_flights(stair)[0], landing)
            record = panel.flight_editors[0]
            self.assertNotIn("angle_item", record)
            self.assertEqual(record["exit_direction_item"].text(0), "\u26a0 Exit direction")
            self.assertIn("this one again", record["exit_direction"].toolTip())
            # What the tooltip says is so.
            for flight_type in ("Straight", "Straight landing"):
                panel._select_data(panel.flight_editors[0]["flight_type"], flight_type)
            self.assertEqual(landing.Angle.Value, 90.0)
            panel._select_data(panel.flight_editors[0]["exit_direction"], "To left")
            self.assertEqual(landing.ExitDirection, "To left")
            record = panel.flight_editors[0]
            self.assertEqual(record["exit_direction_item"].text(0), "Exit direction")
            self.assertEqual(record["exit_direction"].toolTip(), "")
        finally:
            panel.reject()

    def test_a_board_butted_on_a_corner_block_leaves_no_loose_tip(self):
        boards = dict.fromkeys(("LeftStringerType", "RightStringerType"), "Housed stringer")
        for angle in (60.0, 90.0, 120.0):
            stair = self._turning_stair(
                boards,
                {**boards, "Angle": angle},
                FlightLength=2300.0,
                StringerCornerBlock="Upper board",
            )
            self.assertEqual(len(stair.StringersGroup.Group), 4)
            for board in stair.StringersGroup.Group:
                with self.subTest(angle=angle, board=board.Label):
                    self.assertTrue(board.Shape.isValid())
                    self.assertEqual(len(board.Shape.Solids), 1)

    def test_boards_almost_in_line_end_at_the_nosing_they_share(self):
        from stairdesigner.object_stringers import _planar_stringer_runs

        def section(x, flight, tangent):
            return BalancedSection(
                center=(x, 450.0),
                tangent=tangent,
                left=(x, 900.0),
                right=(x, 0.0),
                station=x,
                width=900.0,
                flight_index=flight,
                top_elevation=x / 2.0,
            )

        profiles = {
            index: {"Thickness": 40.0, "StepOverlap": 15.0, "StringerType": stringer_type}
            for index, stringer_type in enumerate(("Housed stringer", "Notched stringer"))
        }
        # The second one's direction is off by the rounding of its sections:
        # the lines of the boards would meet some 20 kilometres away.
        ahead = (1.0, 0.0)
        turned = (math.cos(2e-6), math.sin(2e-6))
        runs = [
            (0, [section(x, 0, ahead) for x in (0.0, 500.0, 1000.0)]),
            (1, [section(x, 1, turned) for x in (1000.0, 1500.0, 2000.0)]),
        ]
        for flight_type in ("Straight", "Straight landing"):
            flight = SimpleNamespace(
                FlightType=flight_type,
                LeftLength=1000.0,
                RightLength=1000.0,
                Width=900.0,
                Angle=90.0,
                Rotation="Left",
                EntryDirection="Straight",
                ExitDirection="Straight",
            )
            ends = _planar_stringer_runs(runs, [flight] * 2, "Left", profiles)
            for (_index, sections), start, end in zip(ends, (0.0, 1000.0), (1000.0, 2000.0)):
                with self.subTest(flight_type=flight_type, start=start):
                    self.assertAlmostEqual(sections[0].left[0], start, places=2)
                    self.assertAlmostEqual(sections[-1].left[0], end, places=2)

    def test_boards_in_line_with_a_landing_end_at_the_edge_they_share(self):
        from stairdesigner.object_stringers import _planar_stringer_runs

        # The components of this direction have no end.
        along = (math.cos(math.radians(120.0)), math.sin(math.radians(120.0)))

        def section(distance, flight):
            def point(across):
                return (
                    distance * along[0] - across * along[1],
                    distance * along[1] + across * along[0],
                )

            return BalancedSection(
                center=point(0.0),
                tangent=along,
                left=point(450.0),
                right=point(-450.0),
                station=distance,
                width=900.0,
                flight_index=flight,
                top_elevation=distance / 2.0,
            )

        def flight(flight_type):
            return SimpleNamespace(
                FlightType=flight_type,
                LeftLength=1000.0,
                RightLength=1000.0,
                Width=900.0,
                Angle=90.0,
                Rotation="Left",
                EntryDirection="Straight",
                ExitDirection="Straight",
            )

        profile = {"Thickness": 40.0, "StepOverlap": 15.0, "StringerType": "Notched stringer"}
        ends = _planar_stringer_runs(
            [
                (0, [section(distance, 0) for distance in (3000.0, 3500.0, 4000.0)]),
                (1, [section(distance, 1) for distance in (4000.0, 5000.0)]),
            ],
            [flight("Straight"), flight("Straight landing")],
            "Left",
            {0: profile, 1: profile},
        )
        for (index, sections), start, end in zip(ends, (3000.0, 4000.0), (4000.0, 5000.0)):
            for position, distance in ((0, start), (-1, end)):
                with self.subTest(flight=index, position=position):
                    left = sections[position].left
                    reached = left[0] * along[0] + left[1] * along[1]
                    self.assertAlmostEqual(reached, distance, places=1)

    def test_a_landing_entered_from_a_side_runs_as_the_flight_in_line_with_it(self):
        stringers = import_module("stairdesigner.object_stringers")
        for heading, angle in itertools.product(
            (0.0, 37.0, 120.0), (90.0, 90.00001, 90.0005, 89.9995)
        ):
            with self.subTest(heading=heading, angle=angle):
                before, ahead = (
                    SimpleNamespace(
                        tangent=(math.cos(math.radians(turned)), math.sin(math.radians(turned))),
                        left=(0.0, 0.0),
                        right=(0.0, 0.0),
                        locked_to_flight=True,
                    )
                    for turned in (heading - angle, heading)
                )
                landing = SimpleNamespace(EntryDirection="From left", Angle=angle)
                direction = stringers._landing_direction(landing, [before])
                (_origin, in_line), _rail = stringers._stringer_run_plane([ahead], "Left", 900.0)
                self.assertLess(math.dist(direction, in_line), 1e-9)

    def test_a_board_is_sprung_over_a_bounded_number_of_pins(self):
        paths = import_module("stairdesigner.geometry_stringer_path")
        pins = []

        def sprung(given, *_args, **_kwargs):
            pins.append(len(given))
            raise ValueError("sprung")

        steps = [(0.0, 0.0), (250.0, 180.0), (700.0, 360.0)]
        for length, spacing in ((10000.0, 250.0), (1.0e7, 25000.0)):
            top = paths.FairCurve.through([*steps, (length, 540.0)])
            with patch.object(paths, "fair_curve", sprung):
                paths._lower_edge_under_supports(top, steps, 0.0, length, 250.0)
            self.assertAlmostEqual(pins.pop(), length / spacing, delta=3)

    def test_a_board_does_not_leap_over_winders_bunched_behind_its_block(self):
        paths = import_module("stairdesigner.geometry_stringer_path")
        block = paths.EdgeBlock(0.0)

        def sprung(points, end):
            edge = paths._upper_edge(points, 0.0, end, start_block=block)
            for u, z in points:
                self.assertGreater(edge.value(u), z - 1e-6)
            return edge, max(edge.value(end * index / 64.0) for index in range(65))

        # Held level at the block, the edge would rise to 5440.
        bunched = [(0, 1641), (12, 1908), (66, 2000), (327, 2160), (587, 2326), (1387, 2325)]
        self.assertLess(sprung(bunched, 1387.0)[1], 2326.0 + 100.0)
        # Another ends as high above its nosings only because it runs on past
        # the last one: that one stays level at its block.
        spread = [(0, 568), (173, 626), (587, 818), (905, 1011), (1181, 1195), (1560, 1384)]
        spread += [(1789, 1582), (2018, 1795), (2096, 1993), (2289, 2152)]
        edge, highest = sprung(spread, 2565.0)
        self.assertGreater(highest, 2152.0 + 300.0)
        self.assertAlmostEqual(edge.slope(0.0), 0.0, places=6)

    def test_a_board_let_go_at_one_block_keeps_to_the_other(self):
        paths = import_module("stairdesigner.geometry_stringer_path")
        # Winders behind the corner, and the floor at the end instead of a riser.
        points = [(0, 1527), (78, 2438), (263, 2608), (447, 2778), (700, 2778)]
        for turned in (False, True):
            with self.subTest(turned=turned):
                ends = [paths.EdgeBlock(40.0), paths.EdgeBlock(447.0)]
                nosings = points
                if turned:
                    nosings = [(700 - u, z) for u, z in reversed(points)]
                    ends = [block._replace(at=700.0 - block.at) for block in reversed(ends)]
                edge = paths._upper_edge(
                    nosings, 0.0, 700.0, start_block=ends[0], end_block=ends[1]
                )
                level_end = 0.0 if turned else 700.0
                self.assertAlmostEqual(edge.value(level_end), 2778.0, places=3)
                self.assertAlmostEqual(edge.slope(level_end), 0.0, places=6)
                highest = max(edge.value(700.0 * index / 64.0) for index in range(65))
                self.assertLess(highest, 2778.0 + 100.0)

    def test_a_corner_block_holds_to_the_lower_board_however_far_below_it_ends(self):
        shapes = import_module("stairdesigner.geometry_stringer_shapes")
        square = [
            FreeCAD.Vector(x, y, 0.0)
            for x, y in ((960.0, 0.0), (1000.0, 0.0), (1000.0, 40.0), (960.0, 40.0))
        ]
        corner = {"frames": (None, None), "square": square, "enter": 960.0, "leave": 40.0}
        # The upper board stands on the floor, and gives the block no underside.
        for top, floor in ((1350.0, 1290.0), (2100.0, 1270.0)):
            boards = [
                Part.makeBox(960.0, 40.0, 380.0, FreeCAD.Vector(0.0, 0.0, 950.0)),
                Part.makeBox(40.0, 1000.0, top, FreeCAD.Vector(960.0, 40.0, 0.0)),
            ]

            def edge(board, _frame, _u, lower=False):
                return board.BoundBox.ZMin if lower else board.BoundBox.ZMax

            with self.subTest(top=top), patch.object(shapes, "_board_edge", edge):
                levels = shapes._corner_levels(boards, corner)
                self.assertEqual(levels, (top, floor, False))
                for upper_owns in (False, True):
                    for joined in shapes._join_corner(boards, corner, *levels, upper_owns):
                        self.assertEqual(len(joined.Solids), 1, f"upper board owns: {upper_owns}")

    def test_a_board_the_kernel_leaves_uncut_is_cut_one_step_at_a_time(self):
        joinery = import_module("stairdesigner.geometry_joinery")
        board = Part.makeBox(1000.0, 40.0, 300.0)
        steps = [
            Part.makeBox(20.0, 15.0, 100.0, FreeCAD.Vector(x, 0.0, 100.0)) for x in (200.0, 600.0)
        ]
        sound_cut = joinery._sound_cut

        def failing(shape, tools):
            return shape if len(tools) > 1 else sound_cut(shape, tools)

        with patch.object(joinery, "_sound_cut", failing):
            cut = joinery._cut(board, steps)
            self.assertAlmostEqual(cut.Volume, board.Volume - 2.0 * steps[0].Volume, places=3)
            # Steps only beside it take nothing from it.
            beside = [step.translated(FreeCAD.Vector(0.0, 40.0, 0.0)) for step in steps]
            with patch.object(joinery, "_sound_cut", side_effect=failing) as cuts:
                self.assertAlmostEqual(joinery._cut(board, beside).Volume, board.Volume, places=3)
            cuts.assert_called_once()

    def test_side_entry_save_restore_preserves_stringer_overrides(self):
        stair = make_stair()
        flight = get_flights(stair)[0]
        flight.EntryDirection = "From left"
        flight.ExitDirection = "To right"
        flight.LeftStringerType = "Housed stringer"
        part = stair.StringersGroup.Group[0]
        part.OverrideThickness = True
        part.Thickness = 65.0
        stair.Proxy.rebuild(stair)
        expected_volume = part.Shape.Volume
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "stair.FCStd")
            self.document.recompute()
            self.document.saveAs(filename)
            FreeCAD.closeDocument(self.document.Name)
            self.document = FreeCAD.openDocument(filename)
            stair = self.document.getObject("Stair")
            stair.Proxy.rebuild(stair)
            part = stair.StringersGroup.Group[0]
            self.assertTrue(part.OverrideThickness)
            self.assertAlmostEqual(part.Thickness.Value, 65.0)
            self.assertAlmostEqual(part.Shape.Volume, expected_volume, delta=1e-3)
            part.Shape.check(True)
            FreeCAD.closeDocument(self.document.Name)
            self.document = FreeCAD.newDocument(self.doc_name)

    def test_ifc_export_includes_stair_and_separate_railing(self):
        try:
            import ifcopenshell
            import ifcopenshell.geom
            import ifcopenshell.validate
        except ImportError:
            self.skipTest("IfcOpenShell is not installed")
        from importers import exportIFC

        stair = make_stair(floor_height=600.0, flight_length=1000.0, steps=4)
        flight = get_flights(stair)[0]
        flight.LeftStringerType = "Housed stringer"
        flight.LeftHandrailEnabled = True
        container = self.document.addObject("App::Part", "Container")
        container.addObject(stair)
        container.Placement.Base = FreeCAD.Vector(10000, 20000, 3000)
        stair.Placement.Base = FreeCAD.Vector(1000, 2000, 300)
        self.document.recompute()
        preferences = exportIFC.getPreferences()
        preferences.update(STORE_UID=False, SERIALIZE=True, IFC_UNIT="metre", SCALE_FACTOR=0.001)
        with tempfile.TemporaryDirectory() as directory:
            for schema in ("IFC2X3", "IFC4"):
                with self.subTest(schema=schema):
                    preferences["SCHEMA"] = schema
                    filename = os.path.join(directory, schema + ".ifc")
                    exportIFC.export([stair], filename, preferences=preferences)
                    model = ifcopenshell.open(filename)
                    self.assertEqual(len(model.by_type("IfcStair")), 1)
                    self.assertEqual(len(model.by_type("IfcRailing")), 1)
                    logger = ifcopenshell.validate.json_logger()
                    ifcopenshell.validate.validate(model, logger)
                    self.assertEqual(logger.statements, [])
                    settings = ifcopenshell.geom.settings()
                    settings.set(settings.USE_WORLD_COORDS, True)
                    for product in model.by_type("IfcElement"):
                        shape = ifcopenshell.geom.create_shape(settings, product)
                        self.assertTrue(shape.geometry.faces)
                        vertices = shape.geometry.verts
                        self.assertGreater(min(vertices[0::3]), 10.0)
                        self.assertGreater(min(vertices[1::3]), 21.0)
                        self.assertGreater(min(vertices[2::3]), 3.0)

    def test_ifc_railing_is_on_the_storey_of_its_stair(self):
        try:
            import ifcopenshell
        except ImportError:
            self.skipTest("IfcOpenShell is not installed")
        import Arch
        from importers import exportIFC

        stair = make_stair(floor_height=600.0, flight_length=1000.0, steps=4)
        get_flights(stair)[0].LeftHandrailEnabled = True
        lower = Arch.makeFloor([stair], name="Lower")
        upper = Arch.makeFloor(name="Upper")
        building = Arch.makeBuilding([lower, upper])
        self.document.recompute()
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "storeys.ifc")
            exportIFC.export([building], filename)
            model = ifcopenshell.open(filename)
        for ifc_class in ("IfcStair", "IfcRailing"):
            (product,) = model.by_type(ifc_class)
            storeys = [r.RelatingStructure.Name for r in product.ContainedInStructure]
            self.assertEqual(storeys, [lower.Label], ifc_class)

    def test_ifc_railing_is_exported_from_an_app_part(self):
        try:
            import ifcopenshell
        except ImportError:
            self.skipTest("IfcOpenShell is not installed")
        from importers import exportIFC

        stair = make_stair(floor_height=600.0, flight_length=1000.0, steps=4)
        get_flights(stair)[0].LeftHandrailEnabled = True
        container = self.document.addObject("App::Part", "Container")
        container.addObject(stair)
        self.document.recompute()
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "app_part.ifc")
            exportIFC.export([container], filename)
            model = ifcopenshell.open(filename)
        for ifc_class in ("IfcStair", "IfcRailing"):
            (product,) = model.by_type(ifc_class)
            owners = [r.RelatingObject.Name for r in product.Decomposes]
            self.assertEqual(owners, [container.Label], ifc_class)
            self.assertEqual(len(product.ContainedInStructure), 0, ifc_class)

    def test_component_group_icons_are_available(self):
        import_module("Arch_rc")
        from PySide import QtCore

        paths = {
            "handrails": ":/icons/Arch_Handrail_Tree.svg",
            "stringers": ":/icons/Arch_Stringer_Tree.svg",
        }
        for path in (
            ":/icons/Arch_Handrail.svg",
            ":/icons/Arch_Stringer.svg",
            *paths.values(),
            ":/ui/TaskStairDesigner.ui",
            ":/ui/TaskStairDesignerHandrails.ui",
            ":/ui/TaskStairDesignerStair.ui",
            ":/ui/TaskStairDesignerSteps.ui",
            ":/ui/TaskStairDesignerStringers.ui",
        ):
            self.assertTrue(QtCore.QResource(path).isValid(), path)

        provider = ViewProviderComponentGroup.__new__(
            ViewProviderComponentGroup
        )
        provider.Object = type("ComponentGroup", (), {})()
        for section, path in paths.items():
            provider.Object.PanelSection = section
            self.assertEqual(provider.getIcon(), path)

    def test_straight_metrics(self):
        metrics = straight_stair_metrics(2800.0, 3500.0, 15)
        self.assertEqual(metrics.tread_count, 14)
        self.assertAlmostEqual(metrics.riser_height, 2800.0 / 15.0)
        self.assertAlmostEqual(metrics.tread_width, 250.0)
        self.assertAlmostEqual(metrics.blondel_value, 623.3333333333334)
        self.assertTrue(metrics.blondel_compliant)

    def test_deprecated_model_property_is_removed(self):
        stair = self.document.addObject("App::FeaturePython", "Stair")
        StairProxy(stair)
        stair.addProperty("App::PropertyString", "Model", "Stair")
        stair.Model = "Quarter turn"

        stair.Proxy.set_properties(stair)

        self.assertNotIn("Model", stair.PropertiesList)

    def test_generated_object_links_use_child_scope(self):
        stair = make_stair()

        for name in (
            "PlanSketch",
            "FlightsGroup",
            "StepsGroup",
            "StringersGroup",
            "HandrailsGroup",
            "ConcreteGeometry",
        ):
            self.assertEqual(
                stair.getTypeIdOfProperty(name),
                "App::PropertyLinkChild",
            )

    def test_stair_position_can_snap_origin_or_vertex(self):
        container = self.document.addObject("App::Part", "Container")
        container.Placement = FreeCAD.Placement(
            FreeCAD.Vector(500.0, -200.0, 100.0),
            FreeCAD.Rotation(FreeCAD.Vector(0.0, 0.0, 1.0), 30.0),
        )
        stair = make_stair()
        container.addObject(stair)
        stair.Placement = FreeCAD.Placement(
            FreeCAD.Vector(100.0, 200.0, 300.0),
            FreeCAD.Rotation(FreeCAD.Vector(0.0, 0.0, 1.0), 15.0),
        )

        target = FreeCAD.Vector(1200.0, 800.0, 450.0)
        stair.Placement = _translated_stair_placement(stair, target)
        self.assertLess(
            stair.getGlobalPlacement().Base.sub(target).Length,
            1e-7,
        )

        local_vertex = FreeCAD.Vector(250.0, 100.0, 180.0)
        source = stair.getGlobalPlacement().multVec(local_vertex)
        target = FreeCAD.Vector(-400.0, 600.0, 950.0)
        stair.Placement = _translated_stair_placement(
            stair,
            target,
            source,
        )
        moved_vertex = stair.getGlobalPlacement().multVec(local_vertex)
        self.assertLess(moved_vertex.sub(target).Length, 1e-7)

        external = self.document.addObject("Part::Feature", "External")
        external.Shape = Part.makeBox(100.0, 100.0, 100.0)
        external.Placement.Base = FreeCAD.Vector(1000.0, 0.0, 0.0)
        tread = next(
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        )

        def selection(obj):
            parents = obj.Parents
            if len(parents) == 1:
                root = parents[0][0]
                subname = parents[0][1] + "Vertex1"
            else:
                root = obj
                subname = "Vertex1"
            return type(
                "Selection",
                (),
                {
                    "Object": root,
                    "SubElementNames": (subname,),
                    # SelectionEx returns subshapes transformed into their
                    # selection context, including the object's placement.
                    "SubObjects": (root.getSubObject(subname),),
                },
            )()

        vertices = _selected_vertices(
            (selection(external), selection(tread)),
            stair,
        )
        self.assertEqual([owned for owned, _point in vertices], [False, True])
        external_vertex = external.Shape.Vertexes[0].Point
        self.assertAlmostEqual(external_vertex.x, 1000.0)
        self.assertLess(
            vertices[0][1].sub(external_vertex).Length,
            1e-7,
        )
        self.assertLess(
            vertices[1][1].sub(
                selection(tread).SubObjects[0].Point
            ).Length,
            1e-7,
        )
        stair.Placement = _translated_stair_placement(
            stair,
            vertices[0][1],
        )
        self.assertLess(
            stair.getGlobalPlacement().Base.sub(external_vertex).Length,
            1e-7,
        )

    def test_treads_are_distributed_over_flights(self):
        self.assertEqual(distribute_treads([2000.0, 1000.0], 9), [6, 3])
        self.assertEqual(distribute_treads([1000.0, 1000.0, 1000.0], 8), [3, 3, 2])

    def test_flight_side_lengths_are_linked(self):
        stair = make_stair(flight_length=1600.0, width=800.0)
        flights = resize_flights(
            stair, 2, length=1600.0, width=800.0, rotations=["Right"]
        )

        self.assertAlmostEqual(flights[0].LeftLength.Value, 2000.0)
        self.assertAlmostEqual(flights[0].RightLength.Value, 1200.0)
        self.assertAlmostEqual(flights[1].LeftLength.Value, 2000.0)
        self.assertAlmostEqual(flights[1].RightLength.Value, 1200.0)
        flights[0].RightLength = 1300.0
        self.assertAlmostEqual(flights[0].LeftLength.Value, 2100.0)
        flights[0].LeftLength = 2300.0
        self.assertAlmostEqual(flights[0].RightLength.Value, 1500.0)

        flights[1].Width = 1000.0
        self.assertAlmostEqual(flights[0].LeftLength.Value, 2400.0)
        self.assertAlmostEqual(flights[0].RightLength.Value, 1400.0)
        self.assertAlmostEqual(flights[1].LeftLength.Value, 2000.0)
        self.assertAlmostEqual(flights[1].RightLength.Value, 1200.0)
        flights[1].Rotation = "Left"
        self.assertAlmostEqual(flights[0].LeftLength.Value, 1400.0)
        self.assertAlmostEqual(flights[0].RightLength.Value, 2400.0)
        self.assertAlmostEqual(flights[1].LeftLength.Value, 1200.0)
        self.assertAlmostEqual(flights[1].RightLength.Value, 2000.0)

        flights[1].Angle = 45.0
        expected_difference = (
            1000.0 - 800.0 * math.cos(math.radians(45.0))
        ) / math.sin(math.radians(45.0))
        self.assertAlmostEqual(
            flights[0].RightLength.Value - flights[0].LeftLength.Value,
            expected_difference,
        )
        expected_incoming_difference = (
            800.0 - 1000.0 * math.cos(math.radians(45.0))
        ) / math.sin(math.radians(45.0))
        self.assertAlmostEqual(
            flights[1].RightLength.Value - flights[1].LeftLength.Value,
            expected_incoming_difference,
        )
        flights[1].Angle = 90.0

        flights[1].LeftLength = 1400.0
        self.assertAlmostEqual(flights[1].RightLength.Value, 2200.0)

        flights[1].FlightType = "Circular"
        self.assertAlmostEqual(flights[1].Angle.Value, 90.0)
        self.assertIn("Hidden", flights[1].getEditorMode("LeftLength"))
        self.assertIn("Hidden", flights[1].getEditorMode("RightLength"))
        self.assertNotIn("Hidden", flights[1].getEditorMode("InnerRadius"))
        self.assertNotIn("Hidden", flights[1].getEditorMode("OuterRadius"))
        self.assertAlmostEqual(flights[0].LeftLength.Value, 1900.0)
        self.assertAlmostEqual(flights[0].RightLength.Value, 1900.0)
        self.assertAlmostEqual(flights[1].InnerRadius.Value, 500.0)
        self.assertAlmostEqual(flights[1].OuterRadius.Value, 1500.0)
        flights[1].InnerRadius = 650.0
        self.assertAlmostEqual(flights[1].OuterRadius.Value, 1650.0)
        flights[1].OuterRadius = 1800.0
        self.assertAlmostEqual(flights[1].InnerRadius.Value, 800.0)
        flights[1].Width = 1100.0
        self.assertAlmostEqual(flights[1].OuterRadius.Value, 1900.0)
        flights[1].Angle = 60.0
        self.assertAlmostEqual(flights[1].Angle.Value, 60.0)
        inner_radius = flights[1].InnerRadius.Value
        outer_radius = flights[1].OuterRadius.Value
        flights[1].Rotation = "Right"
        self.assertAlmostEqual(
            flights[1].InnerRadius.Value,
            inner_radius,
        )
        self.assertAlmostEqual(
            flights[1].OuterRadius.Value,
            outer_radius,
        )
        self.assertEqual(stair.GeometryStatus, "Tangential circular stair")
        circular_treads = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        ]
        self.assertTrue(all(tread.Shape.isValid() for tread in circular_treads))
        self.assertTrue(all(len(tread.Shape.Solids) == 1 for tread in circular_treads))
        self.assertTrue(
            any(
                isinstance(item, Part.ArcOfCircle)
                for item in stair.PlanSketch.Geometry
            )
        )

    def test_winding_parameters_belong_to_junction_flights(self):
        stair = make_stair(flight_length=1800.0, width=800.0)
        flights = resize_flights(stair, 3, length=1800.0, width=800.0)

        self.assertAlmostEqual(stair.WalkingLineOffset.Value, 500.0)
        self.assertNotIn("WindingCoefficient", stair.PropertiesList)
        self.assertEqual(stair.StepsGroup.PanelSection, "steps")
        for flight in flights:
            self.assertIn("WindingLocal", flight.PropertiesList)
            self.assertIn("WindingDistant", flight.PropertiesList)
            self.assertEqual(flight.WindingLocal, 50)
            self.assertEqual(flight.WindingDistant, 50)
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.assertIn("Hidden", flights[0].getEditorMode("WindingLocal"))
        self.assertNotIn("Hidden", flights[1].getEditorMode("WindingLocal"))

        flights[1].WindingLocal = 80
        flights[2].WindingDistant = 20
        self.document.recompute()
        self.assertTrue(
            all(
                not child.Shape.isNull()
                for child in stair.StepsGroup.Group
                if hasattr(child, "Shape")
            )
        )

    def test_endpoint_angles_and_side_directions(self):
        width = 1000.0
        left_length = 2500.0
        difference = width * math.tan(math.radians(30.0))
        center_length = left_length + difference / 2.0
        specs = [(center_length, width, 0.0)]

        angled_footprint = make_stair_footprint(specs, 30.0, 0.0)
        angled_sections, _going = balanced_winder_sections(
            specs,
            12,
            1.0,
            None,
            30.0,
            0.0,
        )
        angled_sections = fit_balanced_sections_to_footprint(
            angled_sections, angled_footprint
        )
        angled_faces = balanced_tread_faces(
            angled_sections, angled_footprint
        )
        self.assertTrue(
            balanced_partition_is_valid(
                angled_faces, angled_footprint, 12
            )
        )
        self.assertAlmostEqual(
            angled_sections[0].left[0]
            - angled_sections[0].right[0],
            difference,
        )
        self.assertTrue(
            all(
                abs(section.tangent[1]) < 1e-7
                for section in angled_sections[6:]
            )
        )

        rectangular_footprint = make_stair_footprint(
            [(3500.0, width, 0.0)]
        )
        side_sections, _going = balanced_winder_sections(
            [(3500.0, width, 0.0)],
            14,
            1.0,
            None,
            0.0,
            0.0,
            "From right",
            "To left",
        )
        side_sections = fit_balanced_sections_to_footprint(
            side_sections, rectangular_footprint
        )
        side_faces = balanced_tread_faces(
            side_sections, rectangular_footprint
        )
        self.assertTrue(
            balanced_partition_is_valid(
                side_faces, rectangular_footprint, 14
            )
        )
        self.assertAlmostEqual(side_sections[0].tangent[0], 0.0)
        self.assertAlmostEqual(side_sections[0].tangent[1], 1.0)
        self.assertAlmostEqual(side_sections[-1].tangent[0], 0.0)
        self.assertAlmostEqual(side_sections[-1].tangent[1], 1.0)
        self.assertTrue(
            any(
                section.locked_to_flight
                and abs(section.tangent[0] - 1.0) < 1e-7
                for section in side_sections
            )
        )
        first_tread = make_balanced_tread_shape(
            side_sections[0],
            side_sections[1],
            rectangular_footprint,
            40.0,
            40.0,
            30.0,
            28.0,
            side_faces[0],
        )
        first_riser = make_balanced_riser_shape(
            side_sections[0],
            0.0,
            100.0,
            18.0,
            rectangular_footprint,
        )
        self.assertTrue(first_tread.isValid())
        self.assertEqual(len(first_tread.Solids), 1)
        self.assertAlmostEqual(first_tread.BoundBox.YMin, -30.0)
        self.assertTrue(first_riser.isValid())
        self.assertEqual(len(first_riser.Solids), 1)
        self.assertAlmostEqual(first_riser.BoundBox.XLength, width)
        self.assertAlmostEqual(first_riser.BoundBox.YLength, 18.0)

        stair = make_stair(
            flight_length=left_length,
            width=width,
            steps=13,
        )
        flight = get_flights(stair)[0]
        flight.StartAngle = 30.0
        self.assertAlmostEqual(flight.LeftLength.Value, left_length)
        self.assertAlmostEqual(
            flight.RightLength.Value, left_length + difference
        )
        flight.EndAngle = 10.0
        self.assertAlmostEqual(flight.LeftLength.Value, left_length)
        self.assertAlmostEqual(
            flight.RightLength.Value,
            left_length
            + difference
            - width * math.tan(math.radians(10.0)),
        )
        flight.EndAngle = 0.0
        flight.StartAngle = 0.0
        self.assertAlmostEqual(flight.LeftLength.Value, left_length)
        self.assertAlmostEqual(flight.RightLength.Value, left_length)
        flight.StartAngle = 30.0
        flight.EndAngle = 10.0
        flight.EntryDirection = "From right"
        flight.ExitDirection = "To left"
        self.document.recompute()
        self.assertEqual(stair.GeometryStatus, "Balanced entry/exit stair")
        generated_parts = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") in ("Tread", "Riser")
        ]
        self.assertTrue(generated_parts)
        self.assertTrue(
            all(
                part.Shape.isValid() and len(part.Shape.Solids) == 1
                for part in generated_parts
            )
        )

    def test_tangential_circular_flight_geometry(self):
        radius = 1000.0
        inner_radius = 600.0
        arc_length = math.pi * radius / 2.0
        specs = [
            ("Straight", 1200.0, 800.0, 0.0, "Left"),
            ("Circular", inner_radius, 800.0, 90.0, "Left"),
            ("Straight", 1000.0, 800.0, 90.0, "Left"),
        ]
        sections, going = tangent_flight_sections(specs, 12)
        footprint = make_tangent_stair_footprint(specs)
        sections = fit_tangent_sections_to_footprint(sections, footprint)

        self.assertEqual(len(sections), 13)
        self.assertAlmostEqual(sections[0].tangent[0], 1.0, places=3)
        self.assertAlmostEqual(sections[0].tangent[1], 0.0, places=3)
        self.assertAlmostEqual(sections[-1].tangent[0], 0.0, places=3)
        self.assertAlmostEqual(sections[-1].tangent[1], 1.0, places=3)
        self.assertTrue(
            any(
                abs(section.tangent[0]) > 0.1
                and abs(section.tangent[1]) > 0.1
                for section in sections
            )
        )
        self.assertAlmostEqual(
            going, (2200.0 + arc_length) / 12.0, delta=0.1
        )
        self.assertAlmostEqual(footprint.BoundBox.XMin, 0.0, delta=0.1)
        self.assertAlmostEqual(footprint.BoundBox.XMax, 2600.0, delta=0.1)
        self.assertAlmostEqual(footprint.BoundBox.YMin, 0.0, delta=0.1)
        self.assertAlmostEqual(footprint.BoundBox.YMax, 2400.0, delta=0.1)
        self.assertTrue(
            any(
                abs(
                    edge.curvatureAt(
                        (edge.FirstParameter + edge.LastParameter) / 2.0
                    )
                )
                > 1e-9
                for edge in footprint.Edges
            )
        )
        faces = balanced_tread_faces(sections, footprint)
        self.assertTrue(balanced_partition_is_valid(faces, footprint, 12))
        self.assertTrue(all(face.isValid() for face in faces))

        concrete = make_balanced_concrete_shape(
            sections, footprint, 180.0, 150.0
        )
        self.assertTrue(concrete.isValid())
        self.assertEqual(len(concrete.Solids), 1)
        cylindrical_sides = [
            face
            for face in concrete.Faces
            if isinstance(face.Surface, Part.Cylinder)
        ]
        helical_bottoms = [
            face
            for face in concrete.Faces
            if isinstance(face.Surface, Part.BSplineSurface)
        ]
        self.assertEqual(len(cylindrical_sides), 2)
        self.assertEqual(len(helical_bottoms), 1)
        self.assertEqual(
            sorted(round(face.Surface.Radius, 3) for face in cylindrical_sides),
            [inner_radius, inner_radius + 800.0],
        )
        inset_concrete = make_balanced_concrete_shape(
            sections,
            footprint,
            180.0,
            150.0,
            structure_width_offset=30.0,
        )
        inset_cylindrical_sides = [
            face
            for face in inset_concrete.Faces
            if isinstance(face.Surface, Part.Cylinder)
        ]
        self.assertEqual(
            sorted(
                round(face.Surface.Radius, 3)
                for face in inset_cylindrical_sides
            ),
            [inner_radius + 30.0, inner_radius + 800.0 - 30.0],
        )

        unequal_specs = [
            ("Straight", 1900.0, 800.0, 0.0, "Left"),
            ("Circular", 400.0, 1000.0, 90.0, "Right"),
        ]
        unequal_sections, _going = tangent_flight_sections(unequal_specs, 14)
        unequal_footprint = make_tangent_stair_footprint(unequal_specs)
        unequal_sections = fit_tangent_sections_to_footprint(
            unequal_sections, unequal_footprint
        )
        unequal_faces = balanced_tread_faces(
            unequal_sections, unequal_footprint
        )
        self.assertAlmostEqual(
            sum(face.Area for face in unequal_faces),
            unequal_footprint.Area,
            delta=1.0,
        )
        self.assertTrue(
            balanced_partition_is_valid(
                unequal_faces, unequal_footprint, 14
            ),
            (
                unequal_footprint.Area,
                sum(face.Area for face in unequal_faces),
                [face.isValid() for face in unequal_faces],
            ),
        )

        circular_pair = [
            ("Circular", inner_radius, 800.0, 90.0, "Left"),
            ("Circular", inner_radius, 800.0, 90.0, "Right"),
        ]
        pair_sections, _going = tangent_flight_sections(
            circular_pair, 10, turn_types=["Landing"]
        )
        pair_footprint = make_tangent_stair_footprint(
            circular_pair, ["Landing"]
        )
        pair_sections = fit_tangent_sections_to_footprint(
            pair_sections, pair_footprint
        )
        pair_faces = balanced_tread_faces(pair_sections, pair_footprint)
        self.assertFalse(any(section.landing_to_next for section in pair_sections))
        self.assertTrue(
            balanced_partition_is_valid(pair_faces, pair_footprint, 10)
        )

        angled_specs = [
            ("Straight", 1000.0, 800.0, 0.0, "Left"),
            ("Circular", inner_radius, 800.0, 60.0, "Left"),
            ("Straight", 500.0, 800.0, 90.0, "Left"),
        ]
        angled_sections, angled_going = tangent_flight_sections(
            angled_specs, 10
        )
        angled_footprint = make_tangent_stair_footprint(angled_specs)
        angled_sections = fit_tangent_sections_to_footprint(
            angled_sections, angled_footprint
        )
        angled_faces = balanced_tread_faces(
            angled_sections, angled_footprint
        )
        self.assertAlmostEqual(
            angled_sections[-1].tangent[0], math.cos(math.radians(60.0)), places=3
        )
        self.assertAlmostEqual(
            angled_sections[-1].tangent[1], math.sin(math.radians(60.0)), places=3
        )
        self.assertAlmostEqual(
            angled_going,
            (1500.0 + radius * math.radians(60.0)) / 10.0,
            delta=0.1,
        )
        self.assertTrue(
            balanced_partition_is_valid(angled_faces, angled_footprint, 10)
        )

    def test_explicit_straight_and_circular_landings_are_level(self):
        def sloped_faces(shape):
            result = []
            for face in shape.Faces:
                parameters = face.ParameterRange
                normal = face.normalAt(
                    (parameters[0] + parameters[1]) / 2.0,
                    (parameters[2] + parameters[3]) / 2.0,
                )
                if 0.01 < abs(normal.z) < 0.999999:
                    result.append(face)
            return result

        straight_landing_specs = [
            (
                "Straight",
                1600.0,
                800.0,
                0.0,
                "Left",
                "Straight",
                "Straight",
            ),
            (
                "Straight landing",
                2400.0,
                800.0,
                90.0,
                "Left",
                "From left",
                "To left",
            ),
            (
                "Straight",
                1600.0,
                800.0,
                0.0,
                "Left",
                "Straight",
                "Straight",
            ),
        ]

        def build(specs, landing_replaces_tread=True):
            sections, _going = tangent_flight_sections(
                specs,
                8,
                1.0,
                ["Landing", "Landing"],
                landing_replaces_tread=landing_replaces_tread,
            )
            footprint = make_tangent_stair_footprint(
                specs, ["Landing", "Landing"]
            )
            sections = fit_tangent_sections_to_footprint(
                sections, footprint
            )
            faces = tangent_tread_faces(sections, specs)
            concrete = make_balanced_concrete_shape(
                sections, footprint, 180.0, 150.0, faces
            )
            return sections, faces, concrete

        sections, faces, concrete = build(straight_landing_specs)
        level_indices = [
            index
            for index, section in enumerate(sections[:-1])
            if section.level_to_next
        ]
        self.assertEqual(level_indices, [4])
        self.assertEqual(len(sections), 9)
        self.assertEqual(sections[4].riser_index, 5)
        self.assertEqual(sections[5].riser_index, 6)
        self.assertAlmostEqual(faces[4].Area, 2400.0 * 800.0, delta=1.0)
        self.assertLess(faces[3].common(faces[4]).Area, 0.01)
        self.assertLess(faces[4].common(faces[5]).Area, 0.01)
        self.assertTrue(all(face.isValid() for face in faces))
        concrete_sections, concrete_faces, concrete = build(
            straight_landing_specs, False
        )
        concrete_index = next(
            index
            for index, section in enumerate(concrete_sections[:-1])
            if section.level_to_next
        )
        self.assertEqual(len(concrete_sections), 10)
        self.assertEqual(
            concrete_sections[concrete_index - 1].riser_index,
            concrete_sections[concrete_index].riser_index,
        )
        self.assertEqual(
            concrete_sections[concrete_index + 1].riser_index,
            concrete_sections[concrete_index].riser_index + 1,
        )
        self.assertTrue(concrete.isValid())
        self.assertEqual(len(concrete.Solids), 1)
        self.assertEqual(len(sloped_faces(concrete)), 2)
        landing_bottom = (
            concrete_sections[concrete_index].riser_index * 180.0 - 150.0
        )
        landing_bottoms = [
            face
            for face in concrete.Faces
            if face.BoundBox.ZLength < 1e-7
            and abs(face.BoundBox.ZMin - landing_bottom) < 0.01
        ]
        self.assertTrue(landing_bottoms)
        self.assertGreater(
            max(face.Area for face in landing_bottoms),
            concrete_faces[concrete_index].Area * 0.99,
        )

        circular_landing_specs = list(straight_landing_specs)
        circular_landing_specs[1] = (
            "Circular landing",
            500.0,
            800.0,
            90.0,
            "Left",
            "Straight",
            "Straight",
        )
        circular_sections, circular_faces, _circular_wood_concrete = build(
            circular_landing_specs
        )
        circular_index = next(
            index
            for index, section in enumerate(circular_sections[:-1])
            if section.level_to_next
        )
        self.assertEqual(circular_sections[circular_index].flight_index, 1)
        self.assertTrue(
            any(
                abs(
                    edge.curvatureAt(
                        (edge.FirstParameter + edge.LastParameter) / 2.0
                    )
                )
                > 1e-9
                for edge in circular_faces[circular_index].Edges
            )
        )
        (
            circular_concrete_sections,
            circular_concrete_faces,
            circular_concrete,
        ) = build(circular_landing_specs, False)
        circular_concrete_index = next(
            index
            for index, section in enumerate(circular_concrete_sections[:-1])
            if section.level_to_next
        )
        self.assertEqual(
            circular_concrete_sections[circular_concrete_index - 1].riser_index,
            circular_concrete_sections[circular_concrete_index].riser_index,
        )
        self.assertEqual(
            circular_concrete_sections[circular_concrete_index + 1].riser_index,
            circular_concrete_sections[circular_concrete_index].riser_index + 1,
        )
        self.assertTrue(circular_concrete.isValid())
        self.assertEqual(len(circular_concrete.Solids), 1)
        self.assertEqual(len(sloped_faces(circular_concrete)), 2)
        circular_bottom = (
            circular_concrete_sections[
                circular_concrete_index
            ].riser_index
            * 180.0
            - 150.0
        )
        circular_bottoms = [
            face
            for face in circular_concrete.Faces
            if face.BoundBox.ZLength < 1e-7
            and abs(face.BoundBox.ZMin - circular_bottom) < 0.01
        ]
        self.assertTrue(circular_bottoms)
        self.assertGreater(
            max(face.Area for face in circular_bottoms),
            circular_concrete_faces[circular_concrete_index].Area * 0.99,
        )

        outgoing = circular_concrete_sections[circular_concrete_index + 1]
        outgoing_probe = (
            outgoing.center[0] + outgoing.tangent[0] * 0.01,
            outgoing.center[1] + outgoing.tangent[1] * 0.01,
        )
        outgoing_cut = circular_concrete.common(
            Part.makeLine(
                FreeCAD.Vector(*outgoing_probe, -1.0),
                FreeCAD.Vector(*outgoing_probe, 4000.0),
            )
        )
        self.assertGreaterEqual(
            min(vertex.Point.z for vertex in outgoing_cut.Vertexes),
            circular_bottom - 0.1,
        )

        end = circular_concrete_sections[-1]
        end_probe = (
            end.center[0] - end.tangent[0] * 0.01,
            end.center[1] - end.tangent[1] * 0.01,
        )
        end_cut = circular_concrete.common(
            Part.makeLine(
                FreeCAD.Vector(*end_probe, -1.0),
                FreeCAD.Vector(*end_probe, 4000.0),
            )
        )
        end_elevations = [vertex.Point.z for vertex in end_cut.Vertexes]
        self.assertAlmostEqual(
            max(end_elevations) - min(end_elevations), 150.0, delta=0.1
        )

    def test_balanced_winder_sections_have_equal_goings(self):
        sections, going = balanced_winder_sections(
            [(1600.0, 800.0, 0.0), (1600.0, 800.0, 90.0)],
            9,
            1.0,
        )
        self.assertEqual(len(sections), 10)
        for first, second in zip(sections, sections[1:]):
            self.assertAlmostEqual(second.station - first.station, going)
        winding_sections = [
            section
            for section in sections
            if abs(section.tangent[0]) > 0.1 and abs(section.tangent[1]) > 0.1
        ]
        self.assertGreaterEqual(len(winding_sections), 2)
        self.assertTrue(
            any(
                abs(
                    (rear.left[0] - front.left[0]) ** 2
                    + (rear.left[1] - front.left[1]) ** 2
                    - going**2
                )
                > 1.0
                for front, rear in zip(sections, sections[1:])
            )
        )

        long_sections, _long_going = balanced_winder_sections(
            [(3000.0, 800.0, 0.0), (3000.0, 800.0, 90.0)],
            20,
            1.0,
        )
        long_footprint = make_stair_footprint(
            [(3000.0, 800.0, 0.0), (3000.0, 800.0, 90.0)]
        )
        long_sections = fit_balanced_sections_to_footprint(
            long_sections, long_footprint
        )
        nosed_sections, _nosed_going = balanced_winder_sections(
            [(3000.0, 800.0, 0.0), (3000.0, 800.0, 90.0)],
            20,
            1.0,
            nosing=30.0,
        )
        nosed_sections = fit_balanced_sections_to_footprint(
            nosed_sections, long_footprint
        )
        self.assertTrue(
            any(not section.locked_to_flight for section in long_sections)
        )
        self.assertLess(
            sum(not section.locked_to_flight for section in long_sections),
            len(long_sections) / 2,
        )
        for section in long_sections:
            far_from_turn = (
                section.flight_index == 0 and section.center[0] < 2200.0
            ) or (
                section.flight_index == 1 and section.center[1] > 1200.0
            )
            if not far_from_turn:
                continue
            self.assertTrue(section.locked_to_flight, section)
            direction = ((1.0, 0.0), (0.0, 1.0))[section.flight_index]
            self.assertAlmostEqual(
                section.tangent[0] * direction[1]
                - section.tangent[1] * direction[0],
                0.0,
            )
        for original, corrected in zip(long_sections, nosed_sections):
            if original.locked_to_flight and corrected.locked_to_flight:
                self.assertAlmostEqual(corrected.center[0], original.center[0])
                self.assertAlmostEqual(corrected.center[1], original.center[1])
        self.assertTrue(
            any(
                math.hypot(
                    corrected.center[0] - original.center[0],
                    corrected.center[1] - original.center[1],
                )
                > 0.01
                for original, corrected in zip(
                    long_sections, nosed_sections
                )
                if not original.locked_to_flight
            )
        )

        footprint = make_stair_footprint(
            [(1600.0, 800.0, 0.0), (1600.0, 800.0, 90.0)]
        )
        sections = fit_balanced_sections_to_footprint(sections, footprint)
        for section in sections:
            self.assertAlmostEqual(
                (section.left[0] - section.center[0]) * section.tangent[0]
                + (section.left[1] - section.center[1]) * section.tangent[1],
                0.0,
            )
            self.assertAlmostEqual(
                (section.right[0] - section.center[0]) * section.tangent[0]
                + (section.right[1] - section.center[1]) * section.tangent[1],
                0.0,
            )
        tread_faces = balanced_tread_faces(sections, footprint)
        self.assertAlmostEqual(footprint.Area, 2560000.0)
        tread_volume = sum(
            make_balanced_tread_shape(
                front,
                rear,
                footprint,
                1.0,
                1.0,
                0.0,
                base_face=base_face,
            ).Volume
            for front, rear, base_face in zip(
                sections, sections[1:], tread_faces
            )
        )
        self.assertAlmostEqual(tread_volume, footprint.Area, delta=1.0)
        self.assertAlmostEqual(
            sum(face.Area for face in tread_faces), footprint.Area, delta=1.0
        )
        for front, rear, base_face in zip(
            sections[:-2], sections[1:-1], tread_faces[:-1]
        ):
            tread = make_balanced_tread_shape(
                front,
                rear,
                footprint,
                40.0,
                40.0,
                30.0,
                28.0,
                base_face=base_face,
            )
            required_rear_support = make_balanced_riser_shape(
                rear,
                0.0,
                1.0,
                28.0,
                footprint,
            )
            actual_riser = make_balanced_riser_shape(
                rear,
                0.0,
                100.0,
                18.0,
                footprint,
            )
            self.assertTrue(tread.isValid())
            self.assertEqual(len(tread.Solids), 1)
            self.assertTrue(actual_riser.isValid())
            self.assertAlmostEqual(
                required_rear_support.cut(tread).Volume,
                0.0,
                delta=0.1,
            )

        half_turn_specs = [
            (1200.0, 800.0, 0.0),
            (1200.0, 800.0, 90.0),
            (1200.0, 800.0, 180.0),
        ]
        half_turn_sections, _going = balanced_winder_sections(
            half_turn_specs,
            9,
            1.0,
        )
        half_turn_footprint = make_stair_footprint(half_turn_specs)
        half_turn_sections = fit_balanced_sections_to_footprint(
            half_turn_sections, half_turn_footprint
        )
        half_turn_faces = balanced_tread_faces(
            half_turn_sections, half_turn_footprint
        )
        half_turn_treads = [
            make_balanced_tread_shape(
                front,
                rear,
                half_turn_footprint,
                1.0,
                1.0,
                0.0,
                base_face=base_face,
            )
            for front, rear, base_face in zip(
                half_turn_sections, half_turn_sections[1:], half_turn_faces
            )
        ]
        self.assertAlmostEqual(half_turn_footprint.Area, 2880000.0)
        self.assertAlmostEqual(
            sum(tread.Volume for tread in half_turn_treads),
            half_turn_footprint.Area,
            delta=1.0,
        )
        self.assertTrue(all(tread.isValid() for tread in half_turn_treads))
        self.assertTrue(all(len(tread.Solids) == 1 for tread in half_turn_treads))

        short_turn_specs = [(700.0, 800.0, 0.0), (700.0, 800.0, 90.0)]
        short_turn_sections, _going = balanced_winder_sections(
            short_turn_specs, 7, 1.0
        )
        short_turn_footprint = make_stair_footprint(short_turn_specs)
        short_turn_sections = fit_balanced_sections_to_footprint(
            short_turn_sections, short_turn_footprint
        )
        short_turn_faces = balanced_tread_faces(
            short_turn_sections, short_turn_footprint
        )
        short_turn_union = short_turn_faces[0]
        for face in short_turn_faces[1:]:
            short_turn_union = short_turn_union.fuse(face)
        self.assertAlmostEqual(
            sum(face.Area for face in short_turn_faces),
            short_turn_footprint.Area,
            delta=1.0,
        )
        self.assertAlmostEqual(
            short_turn_union.Area, short_turn_footprint.Area, delta=1.0
        )
        self.assertTrue(all(face.isValid() for face in short_turn_faces))

        angled_specs = [(1600.0, 800.0, 0.0), (1600.0, 800.0, 45.0)]
        angled_sections, _going = balanced_winder_sections(
            angled_specs, 9, 1.0
        )
        angled_footprint = make_stair_footprint(angled_specs)
        angled_sections = fit_balanced_sections_to_footprint(
            angled_sections, angled_footprint
        )
        angled_faces = balanced_tread_faces(
            angled_sections, angled_footprint
        )
        angled_vertices = [
            (vertex.Point.x, vertex.Point.y)
            for vertex in angled_footprint.OuterWire.OrderedVertexes
        ]
        miter_offset = 400.0 * math.tan(math.radians(22.5))
        self.assertEqual(len(angled_vertices), 6)
        self.assertTrue(
            any(
                abs(x - (1600.0 - miter_offset)) < 0.01
                and abs(y - 800.0) < 0.01
                for x, y in angled_vertices
            )
        )
        self.assertTrue(
            any(
                abs(x - (1600.0 + miter_offset)) < 0.01
                and abs(y) < 0.01
                for x, y in angled_vertices
            )
        )
        self.assertAlmostEqual(angled_footprint.Area, 2560000.0, delta=1.0)
        self.assertTrue(
            balanced_partition_is_valid(angled_faces, angled_footprint, 9)
        )

        angled_landing_sections, _going = balanced_winder_sections(
            angled_specs, 9, 1.0, ["Landing"]
        )
        angled_landing_sections = fit_balanced_sections_to_footprint(
            angled_landing_sections, angled_footprint
        )
        angled_landing_faces = balanced_tread_faces(
            angled_landing_sections, angled_footprint
        )
        self.assertEqual(
            sum(section.landing_to_next for section in angled_landing_sections),
            1,
        )
        self.assertTrue(
            balanced_partition_is_valid(
                angled_landing_faces, angled_footprint, 9
            )
        )

        variable_turn_specs = [
            (2200.0, 600.0, 0.0),
            (700.0, 1100.0, 90.0),
            (1500.0, 500.0, 180.0),
        ]
        variable_sections, _going = balanced_winder_sections(
            variable_turn_specs, 7, 1.0
        )
        variable_footprint = make_stair_footprint(variable_turn_specs)
        variable_sections = fit_balanced_sections_to_footprint(
            variable_sections, variable_footprint
        )
        variable_faces = balanced_tread_faces(
            variable_sections, variable_footprint
        )
        self.assertAlmostEqual(
            sum(face.Area for face in variable_faces),
            variable_footprint.Area,
            delta=1.0,
        )
        self.assertTrue(all(face.isValid() for face in variable_faces))

        overlapping_specs = [
            (700.0, 800.0, 0.0),
            (700.0, 800.0, 90.0),
            (700.0, 800.0, 180.0),
        ]
        overlapping_sections, _going = balanced_winder_sections(
            overlapping_specs, 12, 1.0
        )
        overlapping_footprint = make_stair_footprint(overlapping_specs)
        overlapping_sections = fit_balanced_sections_to_footprint(
            overlapping_sections, overlapping_footprint
        )
        overlapping_faces = balanced_tread_faces(
            overlapping_sections, overlapping_footprint
        )
        self.assertFalse(
            balanced_partition_is_valid(
                overlapping_faces, overlapping_footprint, 12
            )
        )

        wider_balance, _going = balanced_winder_sections(
            [(3000.0, 800.0, 0.0), (3000.0, 800.0, 90.0)],
            9,
            1.5,
        )
        reference_balance, _going = balanced_winder_sections(
            [(3000.0, 800.0, 0.0), (3000.0, 800.0, 90.0)],
            9,
            1.0,
        )
        self.assertTrue(
            any(
                abs(first.center[0] - second.center[0]) > 1.0
                or abs(first.center[1] - second.center[1]) > 1.0
                for first, second in zip(reference_balance, wider_balance)
            )
        )
        local_balance, _going = balanced_winder_sections(
            [(3000.0, 800.0, 0.0), (3000.0, 800.0, 90.0)],
            9,
            winding_parameters=[(100, 50)],
        )
        distant_balance, _going = balanced_winder_sections(
            [(3000.0, 800.0, 0.0), (3000.0, 800.0, 90.0)],
            9,
            winding_parameters=[(50, 100)],
        )
        for adjusted in (local_balance, distant_balance):
            self.assertTrue(
                any(
                    math.hypot(
                        first.center[0] - second.center[0],
                        first.center[1] - second.center[1],
                    )
                    > 1.0
                    for first, second in zip(reference_balance, adjusted)
                )
            )

    def test_balanced_nosings_do_not_cross_the_stair_sides(self):
        specs = [(1600.0, 800.0, 0.0), (1600.0, 800.0, 90.0)]
        footprint = make_stair_footprint(specs)
        sections, _going = balanced_winder_sections(specs, 9, 1.0)
        sections = fit_balanced_sections_to_footprint(
            sections, footprint
        )
        faces = balanced_tread_faces(sections, footprint)

        envelope_face = footprint.copy()
        envelope_face.translate(FreeCAD.Vector(0.0, 0.0, -1.0))
        envelope = envelope_face.extrude(
            FreeCAD.Vector(0.0, 0.0, 42.0)
        )
        checked = 0
        for index, (front, rear, face) in enumerate(
            zip(sections, sections[1:], faces)
        ):
            if index == 0 or front.locked_to_flight:
                continue
            tread = make_balanced_tread_shape(
                front,
                rear,
                footprint,
                40.0,
                40.0,
                30.0,
                base_face=face,
            )
            self.assertLess(tread.cut(envelope).Volume, 1e-3)
            for band_face in _section_band_faces(
                front, footprint, -30.0
            ):
                expected_band = band_face.extrude(
                    FreeCAD.Vector(0.0, 0.0, 40.0)
                )
                self.assertLess(expected_band.cut(tread).Volume, 1e-3)
            checked += 1
        self.assertGreater(checked, 0)

        corner_index = 5
        corner = (
            footprint.BoundBox.XMax,
            footprint.BoundBox.YMin,
        )
        corner_front = sections[corner_index]
        corner_nosing = -(
            (corner[0] - corner_front.center[0])
            * corner_front.tangent[0]
            + (corner[1] - corner_front.center[1])
            * corner_front.tangent[1]
        )
        self.assertGreater(corner_nosing, 0.0)
        corner_tread = make_balanced_tread_shape(
            corner_front,
            sections[corner_index + 1],
            footprint,
            40.0,
            40.0,
            corner_nosing,
            base_face=faces[corner_index],
        )
        for band_face in _section_band_faces(
            corner_front, footprint, -corner_nosing
        ):
            expected_band = band_face.extrude(
                FreeCAD.Vector(0.0, 0.0, 40.0)
            )
            self.assertLess(
                expected_band.cut(corner_tread).Volume, 1e-3
            )

    def test_landing_is_one_rectangular_corner_tread(self):
        specs = [(1600.0, 800.0, 0.0), (1600.0, 800.0, 90.0)]
        sections, _going = balanced_winder_sections(
            specs,
            9,
            1.0,
            ["Landing"],
        )
        self.assertEqual(len(sections), 10)
        landing_indices = [
            index
            for index, section in enumerate(sections[:-1])
            if section.landing_to_next
        ]
        self.assertEqual(len(landing_indices), 1)
        landing_index = landing_indices[0]

        footprint = make_stair_footprint(specs)
        sections = fit_balanced_sections_to_footprint(sections, footprint)
        directions = ((1.0, 0.0), (0.0, 1.0))
        for section in sections:
            direction = directions[section.flight_index]
            self.assertTrue(section.locked_to_flight)
            self.assertAlmostEqual(
                section.tangent[0] * direction[1]
                - section.tangent[1] * direction[0],
                0.0,
            )
        faces = balanced_tread_faces(sections, footprint)
        landing = faces[landing_indices[0]]
        self.assertAlmostEqual(landing.Area, 800.0 * 800.0, delta=1.0)
        self.assertAlmostEqual(landing.BoundBox.XLength, 800.0, delta=0.1)
        self.assertAlmostEqual(landing.BoundBox.YLength, 800.0, delta=0.1)
        self.assertTrue(balanced_partition_is_valid(faces, footprint, 9))

        concrete = make_balanced_concrete_shape(
            sections, footprint, 180.0, 150.0
        )
        self.assertTrue(concrete.isValid())
        self.assertEqual(len(concrete.Solids), 1)
        landing_top = (landing_index + 1) * 180.0
        expected_landing_bottom = landing_top - 150.0
        landing_bottoms = [
            face
            for face in concrete.Faces
            if face.BoundBox.ZLength < 1e-7
            and abs(face.BoundBox.ZMin - expected_landing_bottom) < 0.01
            and face.BoundBox.XMax > landing.BoundBox.XMin + 0.01
            and face.BoundBox.XMin < landing.BoundBox.XMax - 0.01
            and face.BoundBox.YMax > landing.BoundBox.YMin + 0.01
            and face.BoundBox.YMin < landing.BoundBox.YMax - 0.01
        ]
        self.assertEqual(len(landing_bottoms), 1)
        landing_bottom = landing_bottoms[0]
        self.assertGreater(landing_bottom.Area, landing.Area * 0.5)
        self.assertAlmostEqual(
            landing_top - landing_bottom.BoundBox.ZMin,
            150.0,
        )

        concrete_sections, _going = balanced_winder_sections(
            specs,
            9,
            1.0,
            ["Landing"],
            landing_replaces_tread=False,
        )
        concrete_sections = fit_balanced_sections_to_footprint(
            concrete_sections, footprint
        )
        concrete_faces = balanced_tread_faces(
            concrete_sections, footprint
        )
        concrete_landing_index = next(
            index
            for index, section in enumerate(concrete_sections[:-1])
            if section.landing_to_next
        )
        self.assertEqual(len(concrete_sections), 11)
        self.assertEqual(
            concrete_sections[concrete_landing_index - 1].riser_index,
            concrete_sections[concrete_landing_index].riser_index,
        )
        self.assertEqual(
            concrete_sections[concrete_landing_index + 1].riser_index,
            concrete_sections[concrete_landing_index].riser_index + 1,
        )
        self.assertTrue(
            balanced_partition_is_valid(
                concrete_faces, footprint, len(concrete_sections) - 1
            )
        )
        concrete_landing = make_balanced_concrete_shape(
            concrete_sections,
            footprint,
            180.0,
            150.0,
            concrete_faces,
        )
        self.assertTrue(concrete_landing.isValid())
        self.assertEqual(len(concrete_landing.Solids), 1)
        sloped_faces = []
        for face in concrete_landing.Faces:
            parameters = face.ParameterRange
            normal = face.normalAt(
                (parameters[0] + parameters[1]) / 2.0,
                (parameters[2] + parameters[3]) / 2.0,
            )
            if 0.01 < abs(normal.z) < 0.999999:
                sloped_faces.append(face)
        self.assertEqual(len(sloped_faces), 2)

        expected_end_bottom = (len(sections) - 1) * 180.0 - 150.0
        for point in (sections[-1].left, sections[-1].right):
            self.assertTrue(
                any(
                    math.hypot(
                        vertex.Point.x - point[0],
                        vertex.Point.y - point[1],
                    )
                    < 0.01
                    and abs(vertex.Point.z - expected_end_bottom) < 0.01
                    for vertex in concrete.Vertexes
                )
            )

        expanded_treads = []
        for index, (front, rear, face) in enumerate(
            zip(sections, sections[1:], faces)
        ):
            expanded_treads.append(
                make_balanced_tread_shape(
                    front,
                    rear,
                    footprint,
                    40.0,
                    40.0,
                    30.0,
                    28.0,
                    base_face=face,
                    local_expansion=(
                        front.landing_to_next
                        or rear.landing_to_next
                        or (
                            index > 0
                            and sections[index - 1].landing_to_next
                        )
                    ),
                )
            )
        self.assertLessEqual(
            expanded_treads[landing_index - 1].BoundBox.YMax, 800.1
        )
        self.assertGreaterEqual(
            expanded_treads[landing_index + 1].BoundBox.XMin, 1199.9
        )
        for index in (landing_index - 1, landing_index + 1):
            front = sections[index]
            rear = sections[index + 1]
            direction = front.tangent
            self.assertAlmostEqual(
                direction[0] * rear.tangent[1]
                - direction[1] * rear.tangent[0],
                0.0,
            )

            def projection_bounds(shape):
                projections = [
                    vertex.Point.x * direction[0]
                    + vertex.Point.y * direction[1]
                    for vertex in shape.Vertexes
                ]
                return min(projections), max(projections)

            tread_min, tread_max = projection_bounds(expanded_treads[index])
            front_riser_min, _front_riser_max = projection_bounds(
                make_balanced_riser_shape(front, 0.0, 100.0, 18.0)
            )
            _rear_riser_min, rear_riser_max = projection_bounds(
                make_balanced_riser_shape(rear, 0.0, 100.0, 18.0)
            )
            self.assertAlmostEqual(front_riser_min - tread_min, 30.0)
            self.assertAlmostEqual(tread_max - rear_riser_max, 10.0)

        mixed_specs = [
            (1600.0, 800.0, 0.0),
            (1600.0, 800.0, 90.0),
            (1600.0, 800.0, 180.0),
        ]
        mixed_sections, _going = balanced_winder_sections(
            mixed_specs,
            12,
            1.0,
            ["Landing", "Herse balancing"],
        )
        self.assertEqual(
            sum(section.landing_to_next for section in mixed_sections), 1
        )
        mixed_footprint = make_stair_footprint(mixed_specs)
        mixed_sections = fit_balanced_sections_to_footprint(
            mixed_sections, mixed_footprint
        )
        mixed_directions = ((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0))
        self.assertTrue(
            any(not section.locked_to_flight for section in mixed_sections)
        )
        for section in mixed_sections:
            if not section.locked_to_flight:
                continue
            direction = mixed_directions[section.flight_index]
            self.assertAlmostEqual(
                section.tangent[0] * direction[1]
                - section.tangent[1] * direction[0],
                0.0,
            )
        mixed_faces = balanced_tread_faces(mixed_sections, mixed_footprint)
        self.assertTrue(
            balanced_partition_is_valid(mixed_faces, mixed_footprint, 12)
        )

    def test_turn_and_half_turn_flights(self):
        stair = make_stair(
            floor_height=1800.0,
            flight_length=1600.0,
            width=800.0,
            steps=10,
        )
        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair, 2, length=1600.0, width=800.0, rotations=["Left"]
            )
            flights[0].Angle = 0.0
            flights[1].Angle = 90.0
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        flights = get_flights(stair)
        self.assertEqual(len(flights), 2)
        self.assertEqual(str(flights[1].Rotation), "Left")
        self.assertAlmostEqual(flights[1].Angle.Value, 90.0)
        self.assertEqual(sum(flight.NumberOfTreads for flight in flights), 9)
        second_flight_treads = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
            and child.FlightIndex == 2
        ]
        self.assertTrue(second_flight_treads)
        self.assertTrue(all(tread.Shape.isValid() for tread in second_flight_treads))
        self.assertTrue(
            all(len(tread.Shape.Solids) == 1 for tread in second_flight_treads)
        )
        herse_treads = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        ]
        self.assertTrue(
            all(len(tread.Shape.Solids) == 1 for tread in herse_treads)
        )
        self.assertGreater(
            max(tread.Shape.BoundBox.YMax for tread in second_flight_treads),
            800.0,
        )

        flights[1].TurnType = "Landing"
        self.document.recompute()
        self.assertEqual(stair.GeometryStatus, "Multi-flight stair with landing")
        self.assertTrue(
            all(
                child.Shape.isValid()
                for child in stair.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") in ("Tread", "Riser")
            )
        )
        landing_treads = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
            and 800.0 < child.Shape.BoundBox.XLength <= 830.1
            and 800.0 < child.Shape.BoundBox.YLength <= 828.1
        ]
        self.assertEqual(len(landing_treads), 1)
        generated_treads = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        ]
        self.assertTrue(
            all(
                tread.Shape.BoundBox.XLength <= 830.1
                and tread.Shape.BoundBox.YLength <= 828.1
                for tread in generated_treads
            )
        )

        flights[1].TurnType = "Herse balancing"
        flights[1].Rotation = "Right"
        self.document.recompute()
        self.assertLess(
            min(tread.Shape.BoundBox.YMin for tread in second_flight_treads),
            0.0,
        )

        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair,
                3,
                length=1200.0,
                width=800.0,
                rotations=["Left", "Left"],
            )
            for index, flight in enumerate(flights):
                flight.Proxy._updating = True
                try:
                    flight.LeftLength = 1200.0
                    flight.RightLength = 1200.0
                    flight.Width = 800.0
                    flight.Angle = 0.0 if index == 0 else 90.0
                    if index:
                        flight.Rotation = "Left"
                finally:
                    flight.Proxy._updating = False
            sync_all_flight_side_lengths(stair)
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        flights = get_flights(stair)
        self.assertEqual(len(flights), 3)
        self.assertEqual(
            [str(flight.Rotation) for flight in flights[1:]], ["Left", "Left"]
        )
        self.assertEqual(sum(flight.NumberOfTreads for flight in flights), 9)
        self.assertGreater(stair.PlanSketch.GeometryCount, stair.NumberOfTreads)

    def test_balanced_wood_risers_can_be_toggled(self):
        stair = make_stair(
            floor_height=1800.0,
            flight_length=1600.0,
            width=800.0,
            steps=10,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair, 2, length=1600.0, width=800.0, rotations=["Left"]
            )
            flights[0].Angle = 0.0
            flights[1].Angle = 90.0
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)

        stair.RisersEnabled = False
        self.document.recompute()
        self.assertFalse(
            any(
                getattr(child, "StairDesignerRole", "") == "Riser"
                for child in stair.StepsGroup.Group
            )
        )

        stair.RisersEnabled = True
        self.document.recompute()
        risers = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Riser"
        ]
        self.assertEqual(len(risers), stair.NumberOfTreads + 1)
        self.assertTrue(all(riser.Shape.isValid() for riser in risers))

    def test_individual_tread_extra_width_redistributes_the_going(self):
        stair = make_stair(
            floor_height=1800.0,
            flight_length=2400.0,
            width=800.0,
            steps=10,
            stair_type="Wood",
        )
        self.document.recompute()
        treads = sorted(
            (
                child
                for child in stair.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Tread"
            ),
            key=lambda child: child.Index,
        )
        target = treads[6]
        neighbour = treads[5]
        following = treads[7]
        terminal = treads[-1]
        self.assertIn("ExtraWidth", target.PropertiesList)
        terminal_end = terminal.Shape.BoundBox.XMax

        target.ExtraWidth = 50.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        general_going = (2400.0 - 50.0) / 9.0
        self.assertAlmostEqual(target.ExtraWidth.Value, 50.0)
        self.assertAlmostEqual(
            stair.TreadWidth.Value,
            general_going,
        )
        self.assertAlmostEqual(
            target.Shape.BoundBox.XMin - neighbour.Shape.BoundBox.XMin,
            general_going,
        )
        self.assertAlmostEqual(
            following.Shape.BoundBox.XMin - target.Shape.BoundBox.XMin,
            general_going + 50.0,
        )
        self.assertAlmostEqual(
            terminal.Shape.BoundBox.XMax,
            terminal_end,
        )

        following.ExtraWidth = 50.0
        terminal.ExtraWidth = 50.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        self.assertAlmostEqual(stair.TreadWidth.Value, 250.0)
        self.assertAlmostEqual(
            following.Shape.BoundBox.XMin - target.Shape.BoundBox.XMin,
            300.0,
        )
        self.assertAlmostEqual(
            terminal.Shape.BoundBox.XMin - following.Shape.BoundBox.XMin,
            300.0,
        )
        self.assertAlmostEqual(
            terminal.Shape.BoundBox.XMax,
            terminal_end,
        )

        following.ExtraWidth = 0.0
        terminal.ExtraWidth = 0.0
        target.ExtraWidth = -50.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        general_going = (2400.0 + 50.0) / 9.0
        self.assertEqual(
            target.getTypeIdOfProperty("ExtraWidth"),
            "App::PropertyDistance",
        )
        self.assertAlmostEqual(target.ExtraWidth.Value, -50.0)
        self.assertAlmostEqual(stair.TreadWidth.Value, general_going)
        self.assertAlmostEqual(
            target.Shape.BoundBox.XMin - neighbour.Shape.BoundBox.XMin,
            general_going,
        )
        self.assertAlmostEqual(
            following.Shape.BoundBox.XMin - target.Shape.BoundBox.XMin,
            general_going - 50.0,
        )
        self.assertAlmostEqual(
            terminal.Shape.BoundBox.XMax,
            terminal_end,
        )

        stair.Proxy._updating = True
        try:
            resize_flights(
                stair,
                2,
                length=1600.0,
                width=800.0,
                rotations=["Left"],
            )
        finally:
            stair.Proxy._updating = False
        target.ExtraWidth = 0.0
        following.ExtraWidth = 0.0
        terminal.ExtraWidth = 0.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        balanced_volume = target.Shape.Volume
        target.ExtraWidth = 50.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        self.assertTrue(target.Shape.isValid())
        self.assertEqual(len(target.Shape.Solids), 1)
        self.assertGreater(target.Shape.Volume, balanced_volume)

    def test_balanced_extra_width_changes_nosing_stations(self):
        specs = [(1600.0, 800.0, 0.0), (1600.0, 800.0, 90.0)]
        reference, _reference_going = balanced_winder_sections(specs, 9)
        extras = [0.0] * 9
        extras[6] = 50.0
        sections, going = balanced_winder_sections(
            specs,
            9,
            extra_widths=extras,
        )

        total_run = reference[-1].station
        self.assertAlmostEqual(going, (total_run - 50.0) / 9.0)
        self.assertAlmostEqual(sections[-1].station, total_run)
        for index, (front, rear) in enumerate(
            zip(sections, sections[1:])
        ):
            expected = going + (50.0 if index == 6 else 0.0)
            self.assertAlmostEqual(rear.station - front.station, expected)

        extras[6] = -50.0
        sections, going = balanced_winder_sections(
            specs,
            9,
            extra_widths=extras,
        )
        self.assertAlmostEqual(going, (total_run + 50.0) / 9.0)
        self.assertAlmostEqual(sections[-1].station, total_run)
        for index, (front, rear) in enumerate(
            zip(sections, sections[1:])
        ):
            expected = going + (-50.0 if index == 6 else 0.0)
            self.assertAlmostEqual(rear.station - front.station, expected)

    def test_individual_riser_extra_height_redistributes_the_rises(self):
        stair = make_stair(
            floor_height=1800.0,
            flight_length=2400.0,
            width=800.0,
            steps=10,
            stair_type="Wood",
        )
        stair.RisersEnabled = True
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        treads = sorted(
            (
                child
                for child in stair.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Tread"
            ),
            key=lambda child: child.Index,
        )
        risers = sorted(
            (
                child
                for child in stair.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Riser"
            ),
            key=lambda child: child.Index,
        )
        target = treads[6]
        neighbour = treads[5]
        following = treads[7]

        target.ExtraHeight = 50.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        general_height = (1800.0 - 50.0) / 10.0
        self.assertEqual(
            target.getTypeIdOfProperty("ExtraHeight"),
            "App::PropertyDistance",
        )
        self.assertAlmostEqual(target.ExtraHeight.Value, 50.0)
        self.assertAlmostEqual(stair.RiserHeight.Value, general_height)
        self.assertAlmostEqual(
            target.Shape.BoundBox.ZMax - neighbour.Shape.BoundBox.ZMax,
            general_height + 50.0,
        )
        self.assertAlmostEqual(
            following.Shape.BoundBox.ZMax - target.Shape.BoundBox.ZMax,
            general_height,
        )
        self.assertAlmostEqual(
            treads[-1].Shape.BoundBox.ZMax + general_height,
            stair.FloorHeight.Value,
        )
        self.assertAlmostEqual(
            risers[6].Shape.BoundBox.ZMax,
            target.Shape.BoundBox.ZMin,
        )

        target.ExtraHeight = -50.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        general_height = (1800.0 + 50.0) / 10.0
        self.assertAlmostEqual(target.ExtraHeight.Value, -50.0)
        self.assertAlmostEqual(stair.RiserHeight.Value, general_height)
        self.assertAlmostEqual(
            target.Shape.BoundBox.ZMax - neighbour.Shape.BoundBox.ZMax,
            general_height - 50.0,
        )
        self.assertAlmostEqual(
            following.Shape.BoundBox.ZMax - target.Shape.BoundBox.ZMax,
            general_height,
        )
        self.assertAlmostEqual(
            treads[-1].Shape.BoundBox.ZMax + general_height,
            stair.FloorHeight.Value,
        )

        stair.Proxy._updating = True
        try:
            resize_flights(
                stair,
                2,
                length=1600.0,
                width=800.0,
                rotations=["Left"],
            )
        finally:
            stair.Proxy._updating = False
        target.ExtraHeight = 50.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        self.assertTrue(target.Shape.isValid())
        self.assertTrue(risers[6].Shape.isValid())
        self.assertAlmostEqual(
            target.Shape.BoundBox.ZMax - neighbour.Shape.BoundBox.ZMax,
            (1800.0 - 50.0) / 10.0 + 50.0,
        )

    def test_wood_stair_supports_per_side_stringer_types(self):
        stair = make_stair(
            floor_height=1800.0,
            flight_length=1600.0,
            width=800.0,
            steps=10,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        # The broad-face checks below count the plain board faces.
        stair.StringerJoinery = False
        stair.Proxy._updating = False
        self.document.recompute()

        self.assertIsNone(stair.StringersGroup)
        self.assertNotIn("StepMaterial", stair.PropertiesList)
        self.assertNotIn("RiserMaterial", stair.PropertiesList)
        self.assertTrue(
            all(
                "Material" not in child.PropertiesList
                for child in stair.StepsGroup.Group
            )
        )

        first_flight = get_flights(stair)[0]
        first_flight.Proxy._updating = True
        try:
            first_flight.RightStringerType = [
                "None",
                "Housed stringer",
                "Cut stringer",
            ]
            first_flight.RightStringerType = "Cut stringer"
        finally:
            first_flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.assertEqual(
            str(first_flight.RightStringerType), "Notched stringer"
        )

        stair.Proxy._updating = True
        first_flight.Proxy._updating = True
        try:
            first_flight.LeftStringerType = "Housed stringer"
            first_flight.RightStringerType = "Notched stringer"
        finally:
            first_flight.Proxy._updating = False
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        self.assertIsNotNone(stair.StringersGroup)
        self.assertNotIn("LeftStringerType", stair.PropertiesList)
        self.assertNotIn("RightStringerType", stair.PropertiesList)
        stringers = stair.StringersGroup.Group
        self.assertEqual(
            {part.StairDesignerRole for part in stringers},
            {"LeftStringer", "RightStringer"},
        )
        self.assertTrue(
            all(
                part.Shape.isValid()
                and len(part.Shape.Solids) == 1
                and part.Shape.Volume > 0.0
                and "Material" not in part.PropertiesList
                for part in stringers
            )
        )
        self.assertFalse(stair.StringerCustomWidth)
        self.assertGreaterEqual(stair.StringerWidth.Value, 235.0)

        left_stringer = next(
            part
            for part in stringers
            if part.StairDesignerRole == "LeftStringer"
        )
        right_stringer = next(
            part
            for part in stringers
            if part.StairDesignerRole == "RightStringer"
        )
        broad_faces = [
            face
            for face in right_stringer.Shape.Faces
            if face.Vertexes
            and max(vertex.Point.y for vertex in face.Vertexes)
            - min(vertex.Point.y for vertex in face.Vertexes)
            < 1e-7
        ]
        self.assertEqual(len(broad_faces), 2)

        stair.RisersEnabled = True
        self.document.recompute()
        risers = [
            child
            for child in stair.StepsGroup.Group
            if child.StairDesignerRole == "Riser"
        ]
        self.assertTrue(risers)
        self.assertTrue(
            all(
                right_stringer.Shape.common(riser.Shape).Volume < 1e-7
                for riser in risers
            )
        )
        stair.RisersEnabled = False
        self.document.recompute()
        stair.Proxy._updating = True
        try:
            stair.StringerNosingOffset = 0.0
            stair.StringerStartExtension = 100.0
        finally:
            stair.Proxy._updating = False
        for direction in ("Perpendicular", "Vertical"):
            stair.Proxy._updating = True
            try:
                stair.StringerNosingOffsetDirection = direction
            finally:
                stair.Proxy._updating = False
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            section_plane = Part.makePlane(
                20000.0,
                20000.0,
                FreeCAD.Vector(-stair.Nosing.Value, 10000.0, -10000.0),
                FreeCAD.Vector(1.0, 0.0, 0.0),
            )
            section = left_stringer.Shape.section(section_plane)
            self.assertFalse(section.isNull())
            self.assertAlmostEqual(
                section.BoundBox.ZMax,
                stair.RiserHeight.Value,
                places=5,
            )

        stair.StringerCustomWidth = True
        stair.StringerWidth = 260.0
        stair.NumberOfSteps = 11
        self.document.recompute()
        self.assertAlmostEqual(stair.StringerWidth.Value, 260.0)
        self.assertTrue(
            all(
                abs(part.Width.Value - 260.0) < 1e-7
                for part in stair.StringersGroup.Group
            )
        )

        left_stringer.OverrideThickness = True
        left_stringer.Thickness = 55.0
        stair.StringerThickness = 45.0
        self.document.recompute()
        self.assertAlmostEqual(left_stringer.Thickness.Value, 55.0)
        self.assertTrue(
            all(
                abs(part.Thickness.Value - 45.0) < 1e-7
                for part in stair.StringersGroup.Group
                if part != left_stringer
            )
        )

        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair, 2, length=1600.0, width=800.0, rotations=["Left"]
            )
            flights[0].Angle = 0.0
            flights[1].Angle = 90.0
            flights[1].Proxy._updating = True
            flights[1].LeftStringerType = "Housed stringer"
            flights[1].RightStringerType = "None"
            flights[1].Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        self.assertEqual(len(stair.StringersGroup.Group), 3)
        self.assertEqual(
            sum(
                part.StairDesignerRole == "LeftStringer"
                for part in stair.StringersGroup.Group
            ),
            2,
        )
        flights[1].RightStringerType = "Notched stringer"
        self.document.recompute()
        self.assertEqual(len(stair.StringersGroup.Group), 4)
        self.assertEqual(left_stringer.SourceFlight.Name, flights[0].Name)
        self.assertAlmostEqual(left_stringer.Thickness.Value, 55.0)
        for role in ("LeftStringer", "RightStringer"):
            parts = sorted(
                (
                    part
                    for part in stair.StringersGroup.Group
                    if part.StairDesignerRole == role
                ),
                key=lambda part: part.FlightIndex,
            )
            self.assertEqual(len(parts), 2)
            self.assertLess(
                parts[0].Shape.distToShape(parts[1].Shape)[0],
                1e-7,
            )
            self.assertLess(
                parts[0].Shape.common(parts[1].Shape).Volume,
                1e-7,
            )
            for part in parts:
                broad_face_offsets = {
                    round(
                        vertex.Point.y
                        if part.FlightIndex == 1
                        else vertex.Point.x,
                        6,
                    )
                    for vertex in part.Shape.Vertexes
                }
                self.assertEqual(len(broad_face_offsets), 2)
        self.assertTrue(
            all(
                part.Shape.isValid()
                and len(part.Shape.Solids) == 1
                and part.Shape.Volume > 0.0
                for part in stair.StringersGroup.Group
            )
        )

        stair.Proxy._updating = True
        try:
            flights[1].Proxy._updating = True
            flights[1].FlightType = "Circular"
            flights[1].InnerRadius = 450.0
            flights[1].OuterRadius = 1250.0
            flights[1].Angle = 90.0
            flights[1].Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        self.assertEqual(len(stair.StringersGroup.Group), 4)
        tangent_x = (
            flights[0].LeftLength.Value + flights[0].RightLength.Value
        ) / 2.0
        for role in ("LeftStringer", "RightStringer"):
            parts = sorted(
                (
                    part
                    for part in stair.StringersGroup.Group
                    if part.StairDesignerRole == role
                ),
                key=lambda part: part.FlightIndex,
            )
            self.assertEqual(len(parts), 2)
            self.assertLessEqual(parts[0].Shape.BoundBox.XMax, tangent_x + 1e-5)
            self.assertLess(parts[0].Shape.distToShape(parts[1].Shape)[0], 1e-5)
            cylindrical_faces = [
                face
                for face in parts[1].Shape.Faces
                if isinstance(face.Surface, Part.Cylinder)
            ]
            cylindrical_radii = {
                round(face.Surface.Radius, 5) for face in cylindrical_faces
            }
            self.assertEqual(len(cylindrical_radii), 2, role)
            self.assertAlmostEqual(
                max(cylindrical_radii) - min(cylindrical_radii),
                parts[1].Thickness.Value,
                places=4,
            )
        self.assertTrue(
            all(
                part.Shape.isValid()
                and len(part.Shape.Solids) == 1
                and part.Shape.Volume > 0.0
                for part in stair.StringersGroup.Group
            )
        )

        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair, 3, length=1600.0, width=800.0,
                rotations=["Left", "Left"]
            )
            flight_types = ("Straight", "Straight landing", "Straight")
            lengths = (1600.0, 2400.0, 1600.0)
            angles = (0.0, 90.0, 0.0)
            for flight, flight_type, length, angle in zip(
                flights, flight_types, lengths, angles
            ):
                flight.Proxy._updating = True
                try:
                    flight.FlightType = flight_type
                    flight.LeftLength = length
                    flight.RightLength = length
                    flight.Width = 800.0
                    flight.Angle = angle
                    if flight_type == "Straight landing":
                        flight.EntryDirection = "From left"
                        flight.ExitDirection = "To left"
                        flight.LeftStringerType = "Housed stringer"
                        flight.RightStringerType = "Notched stringer"
                    else:
                        flight.LeftStringerType = "Housed stringer"
                        flight.RightStringerType = "Notched stringer"
                finally:
                    flight.Proxy._updating = False
            sync_all_flight_side_lengths(stair)
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        self.assertEqual(len(stair.StringersGroup.Group), 6)
        self.assertTrue(
            all(
                part.Shape.isValid()
                and len(part.Shape.Solids) == 1
                and part.Shape.Volume > 0.0
                for part in stair.StringersGroup.Group
            )
        )

        stair.StairType = "Concrete"
        self.document.recompute()
        self.assertIsNone(stair.StringersGroup)

    def test_circular_housed_stringer_keeps_nosing_clearance(self):
        specs = [
            ("Straight", 1600.0, 800.0, 0.0, "Left", "Straight", "Straight"),
            ("Circular", 500.0, 800.0, 90.0, "Left", "Straight", "Straight"),
        ]
        sections, _going = tangent_flight_sections(specs, 9)
        footprint = make_tangent_stair_footprint(specs)
        sections = fit_tangent_sections_to_footprint(sections, footprint)
        circular_run = stringer_flight_runs(
            sections, [spec[0] for spec in specs]
        )[1][1]
        elevations = _stringer_elevations(circular_run, 180.0)

        for side in ("Left", "Right"):
            shape = make_housed_stringer_shape(
                circular_run,
                180.0,
                side,
                40.0,
                330.0,
                20.0,
                0.0,
                0.0,
                50.0,
                "Perpendicular",
                20.0,
            )
            circular = _circular_stringer_data(
                circular_run, side, 40.0, 20.0, True
            )
            profile = circular["profile"]
            radius = (profile.inner_radius + profile.outer_radius) / 2.0
            clearances = []
            top_elevations = []
            for angle in circular["angles"]:
                x = profile.center[0] + radius * math.cos(angle)
                y = profile.center[1] + radius * math.sin(angle)
                probe = Part.makeLine(
                    FreeCAD.Vector(x, y, -1000.0),
                    FreeCAD.Vector(x, y, 3000.0),
                )
                intersection = shape.common(probe)
                self.assertTrue(intersection.Vertexes, side)
                top_elevations.append(
                    max(vertex.Point.z for vertex in intersection.Vertexes)
                )

            clearances = [
                top - elevation
                for top, elevation in zip(top_elevations[:-1], elevations[:-1])
            ]

            self.assertTrue(shape.isValid(), side)
            self.assertEqual(len(shape.Solids), 1, side)
            for clearance in clearances[1:]:
                self.assertAlmostEqual(clearance, clearances[0], places=5)
            self.assertAlmostEqual(
                top_elevations[-1] - top_elevations[-2], 180.0, places=5
            )

    def test_linear_stringer_after_circular_flight_has_straight_pitch(self):
        specs = [
            ("Straight", 1600.0, 800.0, 0.0, "Left", "Straight", "Straight"),
            ("Circular", 500.0, 800.0, 90.0, "Left", "Straight", "Straight"),
            ("Straight", 1600.0, 800.0, 0.0, "Left", "Straight", "Straight"),
        ]
        sections, _going = tangent_flight_sections(specs, 10)
        footprint = make_tangent_stair_footprint(specs)
        sections = fit_tangent_sections_to_footprint(sections, footprint)
        final_run = stringer_flight_runs(
            sections, [spec[0] for spec in specs]
        )[2][1]
        shape = make_housed_stringer_shape(
            final_run,
            180.0,
            "Left",
            40.0,
            330.0,
            20.0,
            0.0,
            100.0,
            50.0,
            "Perpendicular",
            20.0,
        )

        def top_at(point):
            probe = Part.makeLine(
                FreeCAD.Vector(point[0], point[1], -1000.0),
                FreeCAD.Vector(point[0], point[1], 3000.0),
            )
            intersection = shape.common(probe)
            self.assertTrue(intersection.Vertexes)
            return max(vertex.Point.z for vertex in intersection.Vertexes)

        rail_points = [section.left for section in final_run]
        tops = [top_at(point) for point in rail_points]
        for first, second in zip(tops, tops[1:]):
            self.assertAlmostEqual(second - first, 180.0, places=5)
        for first_point, second_point, first_top, second_top in zip(
            rail_points, rail_points[1:], tops, tops[1:]
        ):
            midpoint = (
                (first_point[0] + second_point[0]) / 2.0,
                (first_point[1] + second_point[1]) / 2.0,
            )
            self.assertAlmostEqual(
                top_at(midpoint), (first_top + second_top) / 2.0, places=5
            )

    def test_final_flight_end_angle_keeps_stringers_on_flight_axis(self):
        stair = make_stair(
            floor_height=1800.0,
            flight_length=1600.0,
            width=800.0,
            steps=10,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            # The coverage check below needs boards without housings.
            stair.StringerJoinery = False
            flights = resize_flights(
                stair,
                2,
                length=1600.0,
                width=800.0,
                rotations=["Left"],
            )
            for flight in flights:
                flight.Proxy._updating = True
                try:
                    flight.LeftStringerType = "Housed stringer"
                    flight.RightStringerType = "Housed stringer"
                finally:
                    flight.Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        heading = math.radians(90.0)
        normal = (-math.sin(heading), math.cos(heading))
        for end_angle in (0.0, 30.0):
            flights[-1].EndAngle = end_angle
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            self.document.recompute()

            final_stringers = [
                part
                for part in stair.StringersGroup.Group
                if part.SourceFlight == flights[-1]
            ]
            final_treads = [
                part
                for part in stair.StepsGroup.Group
                if part.StairDesignerRole == "Tread"
                and part.FlightIndex == 2
            ]
            self.assertEqual(len(final_stringers), 2)
            for stringer in final_stringers:
                projections = [
                    vertex.Point.x * normal[0]
                    + vertex.Point.y * normal[1]
                    for vertex in stringer.Shape.Vertexes
                ]
                self.assertTrue(stringer.Shape.isValid())
                self.assertEqual(len(stringer.Shape.Solids), 1)
                self.assertLessEqual(
                    max(projections) - min(projections),
                    stringer.Thickness.Value + 1e-5,
                )
                bounds = stringer.Shape.BoundBox
                plan_prism = Part.makeBox(
                    max(bounds.XLength, 0.01),
                    max(bounds.YLength, 0.01),
                    4000.0,
                    FreeCAD.Vector(
                        bounds.XMin,
                        bounds.YMin,
                        -1000.0,
                    ),
                )
                for tread in final_treads:
                    expected_overlap = tread.Shape.common(plan_prism)
                    if expected_overlap.Volume < 1e-6:
                        continue
                    uncovered = expected_overlap.cut(stringer.Shape)
                    self.assertAlmostEqual(
                        uncovered.Volume,
                        0.0,
                        delta=1e-3,
                        msg=(
                            f"end={end_angle}, "
                            f"side={stringer.Side}, "
                            f"step={tread.Index}, "
                            f"bounds={uncovered.BoundBox}, "
                            f"stringer={stringer.Shape.BoundBox}, "
                            f"tread={tread.Shape.BoundBox}"
                        ),
                    )

    def test_landing_after_circular_flight_rebuilds_and_has_stringers(self):
        for landing_type in ("Straight landing", "Circular landing"):
            stair = make_stair(
                floor_height=1800.0,
                flight_length=1600.0,
                width=800.0,
                steps=10,
                stair_type="Wood",
            )
            stair.Proxy._updating = True
            try:
                # Count only the board radii, not the housing faces.
                stair.StringerJoinery = False
                flights = resize_flights(
                    stair,
                    2,
                    length=1600.0,
                    width=800.0,
                    rotations=["Left"],
                )
                flights[1].Proxy._updating = True
                flights[1].FlightType = "Circular"
                flights[1].Proxy._updating = False
            finally:
                stair.Proxy._updating = False
            stair.Proxy.rebuild(stair, allow_structure_changes=True)

            stair.Proxy._updating = True
            try:
                flights = resize_flights(
                    stair,
                    3,
                    length=1600.0,
                    width=800.0,
                    rotations=["Left", "Left"],
                )
            finally:
                stair.Proxy._updating = False
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            self.document.recompute()
            self.assertEqual(str(flights[2].FlightType), "Straight")

            flights[2].FlightType = landing_type
            self.document.recompute()
            self.assertEqual(
                stair.GeometryStatus, "Multi-flight stair with landing"
            )
            self.assertTrue(
                all(
                    part.Shape.isValid()
                    and len(part.Shape.Solids) == 1
                    and part.Shape.Volume > 0.0
                    for part in stair.StepsGroup.Group
                )
            )

            stair.Proxy._updating = True
            try:
                for flight in flights:
                    flight.Proxy._updating = True
                    try:
                        flight.LeftStringerType = "Housed stringer"
                        flight.RightStringerType = "Notched stringer"
                    finally:
                        flight.Proxy._updating = False
            finally:
                stair.Proxy._updating = False
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            self.document.recompute()

            stringers = stair.StringersGroup.Group
            self.assertEqual(len(stringers), 6)
            self.assertTrue(
                all(
                    part.Shape.isValid()
                    and len(part.Shape.Solids) == 1
                    and part.Shape.Volume > 0.0
                    for part in stringers
                )
            )
            self.assertEqual(
                sum(part.SourceFlight == flights[2] for part in stringers),
                2,
            )
            for role in ("LeftStringer", "RightStringer"):
                parts = sorted(
                    (
                        part
                        for part in stringers
                        if part.StairDesignerRole == role
                    ),
                    key=lambda part: part.FlightIndex,
                )
                self.assertLess(
                    parts[1].Shape.distToShape(parts[2].Shape)[0],
                    1e-5,
                    f"{landing_type}: {role}",
                )
            if landing_type == "Circular landing":
                for part in (
                    part for part in stringers if part.FlightIndex == 3
                ):
                    radii = {
                        round(face.Surface.Radius, 5)
                        for face in part.Shape.Faces
                        if isinstance(face.Surface, Part.Cylinder)
                    }
                    self.assertEqual(len(radii), 2)

            stair.StairType = "Concrete"
            self.document.recompute()
            shape = stair.ConcreteGeometry.Shape
            self.assertFalse(shape.isNull())
            self.assertTrue(shape.isValid())
            self.assertEqual(len(shape.Solids), 1)
            self.assertIsNone(stair.StringersGroup)

    def test_handrails_support_linear_circular_wood_and_concrete_stairs(self):
        stair = make_stair(
            floor_height=1800.0,
            flight_length=2400.0,
            width=900.0,
            steps=10,
            stair_type="Wood",
        )
        first_flight = get_flights(stair)[0]
        first_flight.Proxy._updating = True
        try:
            first_flight.LeftStringerType = "Housed stringer"
            first_flight.LeftHandrailEnabled = True
        finally:
            first_flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        self.assertIsNotNone(stair.HandrailsGroup)
        parts = stair.HandrailsGroup.Group
        top_rails = [
            part
            for part in parts
            if part.StairDesignerRole == "HandrailTopRail"
        ]
        posts = [
            part
            for part in parts
            if part.StairDesignerRole == "HandrailPost"
        ]
        pickets = [
            part
            for part in parts
            if part.StairDesignerRole == "HandrailPicket"
        ]
        self.assertEqual(len(top_rails), 1)
        self.assertEqual(len(posts), 2)
        self.assertGreater(len(pickets), 1)
        self.assertTrue(
            all(
                part.Shape.isValid()
                and len(part.Shape.Solids) == 1
                and part.Shape.Volume > 0.0
                for part in parts
            )
        )
        self.assertTrue(
            all(
                isinstance(face.Surface, Part.Plane)
                for face in top_rails[0].Shape.Faces
            )
        )
        first_post = next(post for post in posts if post.ElementIndex == 0)
        self.assertAlmostEqual(first_post.Shape.BoundBox.ZMin, 0.0)
        post_centers = sorted(
            (post.Shape.BoundBox.XMin + post.Shape.BoundBox.XMax) / 2.0
            for post in posts
        )
        picket_centers = sorted(
            (picket.Shape.BoundBox.XMin + picket.Shape.BoundBox.XMax)
            / 2.0
            for picket in pickets
        )
        clear_gaps = [
            picket_centers[0]
            - post_centers[0]
            - (
                stair.HandrailPostThickness.Value
                + stair.HandrailPicketThickness.Value
            )
            / 2.0,
            *[
                second
                - first
                - stair.HandrailPicketThickness.Value
                for first, second in zip(
                    picket_centers, picket_centers[1:]
                )
            ],
            post_centers[-1]
            - picket_centers[-1]
            - (
                stair.HandrailPostThickness.Value
                + stair.HandrailPicketThickness.Value
            )
            / 2.0,
        ]
        self.assertLessEqual(
            max(clear_gaps),
            stair.HandrailPicketMaximumSpacing.Value + 1e-7,
        )

        initial_picket_count = len(pickets)
        stair.HandrailPicketMaximumSpacing = 50.0
        self.document.recompute()
        tighter_pickets = [
            part
            for part in stair.HandrailsGroup.Group
            if part.StairDesignerRole == "HandrailPicket"
        ]
        self.assertGreater(len(tighter_pickets), initial_picket_count)

        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair,
                2,
                length=1800.0,
                width=900.0,
                rotations=["Left"],
            )
            flights[1].Proxy._updating = True
            flights[1].FlightType = "Circular"
            flights[1].InnerRadius = 500.0
            flights[1].OuterRadius = 1400.0
            flights[1].Angle = 90.0
            flights[1].LeftHandrailEnabled = True
            flights[1].RightHandrailEnabled = True
            flights[1].Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.HandrailPicketMaximumSpacing = 100.0
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        circular_rails = [
            part
            for part in stair.HandrailsGroup.Group
            if part.StairDesignerRole == "HandrailTopRail"
            and part.FlightIndex == 2
        ]
        self.assertEqual(len(circular_rails), 2)
        for rail in circular_rails:
            cylindrical_radii = {
                round(face.Surface.Radius, 5)
                for face in rail.Shape.Faces
                if isinstance(face.Surface, Part.Cylinder)
            }
            self.assertEqual(len(cylindrical_radii), 2)
        corner_posts = [
            part
            for part in stair.HandrailsGroup.Group
            if part.StairDesignerRole == "HandrailPost"
        ]
        post_positions = {
            (
                round(
                    (post.Shape.BoundBox.XMin + post.Shape.BoundBox.XMax)
                    / 2.0,
                    5,
                ),
                round(
                    (post.Shape.BoundBox.YMin + post.Shape.BoundBox.YMax)
                    / 2.0,
                    5,
                ),
            )
            for post in corner_posts
        }
        self.assertEqual(len(post_positions), len(corner_posts))

        stair.Proxy._updating = True
        try:
            stair.HandrailTopRailShape = "Circular"
            stair.HandrailPicketShape = "Circular"
            stair.HandrailPostShape = "Circular"
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        self.assertTrue(
            all(
                part.Shape.isValid()
                and len(part.Shape.Solids) == 1
                for part in stair.HandrailsGroup.Group
            )
        )
        for role in ("HandrailPost", "HandrailPicket"):
            self.assertTrue(
                all(
                    any(
                        isinstance(face.Surface, Part.Cylinder)
                        for face in part.Shape.Faces
                    )
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == role
                )
            )

        stair.StairType = "Concrete"
        self.document.recompute()
        self.assertIsNone(stair.StringersGroup)
        self.assertIsNotNone(stair.HandrailsGroup)
        self.assertTrue(
            all(
                part.Shape.isValid()
                and len(part.Shape.Solids) == 1
                and part.Shape.BoundBox.ZMin >= -1e-7
                for part in stair.HandrailsGroup.Group
            )
        )

        for flight in flights:
            flight.Proxy._updating = True
            try:
                flight.LeftHandrailEnabled = False
                flight.RightHandrailEnabled = False
            finally:
                flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        self.assertIsNone(stair.HandrailsGroup)

    def test_concrete_balanced_pickets_meet_their_local_treads(self):
        stair = make_stair(
            floor_height=2800.0,
            flight_length=2600.0,
            width=900.0,
            steps=16,
            stair_type="Concrete",
        )
        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair,
                2,
                length=2600.0,
                width=900.0,
                rotations=["Left"],
            )
            for flight in flights:
                flight.Proxy._updating = True
                try:
                    flight.LeftHandrailEnabled = True
                    flight.RightHandrailEnabled = True
                finally:
                    flight.Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        concrete = stair.ConcreteGeometry.Shape
        pickets = [
            part
            for part in stair.HandrailsGroup.Group
            if part.StairDesignerRole == "HandrailPicket"
        ]
        self.assertGreater(len(pickets), 4)
        for picket in pickets:
            self.assertLess(
                picket.Shape.distToShape(concrete)[0],
                1e-5,
                picket.Label,
            )
            self.assertLess(
                picket.Shape.common(concrete).Volume,
                1e-5,
                picket.Label,
            )

    def test_single_flight_handrail_and_stringer_end_conditions(self):
        stair = make_stair(
            floor_height=1800.0,
            flight_length=2400.0,
            width=900.0,
            steps=10,
            stair_type="Wood",
        )
        self.assertAlmostEqual(stair.StringerStartExtension.Value, 30.0)
        self.assertAlmostEqual(stair.StringerEndExtension.Value, 0.0)
        self.assertAlmostEqual(
            stair.HandrailPostAboveTopRail.Value, 70.0
        )

        flight = get_flights(stair)[0]
        flight.Proxy._updating = True
        try:
            flight.LeftStringerType = "Housed stringer"
            flight.LeftHandrailEnabled = True
        finally:
            flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        stringer = stair.StringersGroup.Group[0]
        self.assertGreaterEqual(stringer.Shape.BoundBox.ZMin, -1e-7)
        posts = sorted(
            (
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailPost"
            ),
            key=lambda part: part.ElementIndex,
        )
        top_rail = next(
            part
            for part in stair.HandrailsGroup.Group
            if part.StairDesignerRole == "HandrailTopRail"
        )
        post_centers = [
            (post.Shape.BoundBox.XMin + post.Shape.BoundBox.XMax) / 2.0
            for post in posts
        ]
        # The housed board runs 30 mm past the first nosing by default, and
        # the first post stands on its front end.
        front = -(stair.Nosing.Value + 30.0)
        self.assertAlmostEqual(post_centers[0], front)
        self.assertAlmostEqual(post_centers[1], 2400.0)
        # A 35 mm penetration into a 70 mm post ends at its center.
        self.assertAlmostEqual(top_rail.Shape.BoundBox.XMin, front)
        self.assertAlmostEqual(top_rail.Shape.BoundBox.XMax, 2400.0)

        stair.Proxy._updating = True
        try:
            stair.StringerStartExtension = 100.0
            stair.StringerEndExtension = 100.0
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        self.assertGreaterEqual(stringer.Shape.BoundBox.ZMin, -1e-7)
        posts = sorted(
            (
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailPost"
            ),
            key=lambda part: part.ElementIndex,
        )
        post_centers = [
            (post.Shape.BoundBox.XMin + post.Shape.BoundBox.XMax) / 2.0
            for post in posts
        ]
        # The extended board is trimmed at the end posts and tenoned into
        # them: its ends stop inside the posts rather than at their centers.
        first_post = posts[0].Shape.BoundBox
        last_post = posts[1].Shape.BoundBox
        self.assertGreater(stringer.Shape.BoundBox.XMin, first_post.XMin)
        self.assertLess(stringer.Shape.BoundBox.XMin, -100.0)
        self.assertLess(stringer.Shape.BoundBox.XMax, last_post.XMax)
        self.assertGreater(stringer.Shape.BoundBox.XMax, 2500.0)
        self.assertLess(stringer.Shape.common(posts[0].Shape).Volume, 1e-3)
        self.assertLess(stringer.Shape.common(posts[1].Shape).Volume, 1e-3)
        # The start extension counts from the first nosing.
        front = -(stair.Nosing.Value + 100.0)
        self.assertAlmostEqual(post_centers[0], front)
        self.assertAlmostEqual(post_centers[1], 2500.0)
        self.assertAlmostEqual(top_rail.Shape.BoundBox.XMin, front)
        self.assertAlmostEqual(top_rail.Shape.BoundBox.XMax, 2500.0)

        stair.StairType = "Concrete"
        self.document.recompute()
        posts = sorted(
            (
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailPost"
            ),
            key=lambda part: part.ElementIndex,
        )
        top_post = posts[-1]
        self.assertAlmostEqual(top_post.Shape.BoundBox.ZMin, 1620.0)
        self.assertLess(
            top_post.Shape.distToShape(stair.ConcreteGeometry.Shape)[0],
            1e-7,
        )

    def test_housed_stringer_profile_does_not_loop_on_backtracking_sections(
        self,
    ):
        stations = (0.0, 850.0, 250.0, 1200.0, 1600.0)
        sections = [
            BalancedSection(
                center=(station, 450.0),
                tangent=(1.0, 0.0),
                left=(station, 900.0),
                right=(station, 0.0),
                station=float(index) * 400.0,
                width=900.0,
                flight_index=0,
                riser_index=index + 1,
            )
            for index, station in enumerate(stations)
        ]
        shape = make_housed_stringer_shape(
            sections,
            180.0,
            "Left",
            40.0,
            300.0,
            20.0,
            0.0,
            0.0,
            50.0,
            "Perpendicular",
            30.0,
        )

        self.assertFalse(shape.isNull())
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        # The edges are straight pitches or fair curves running evenly
        # along the board, never looping back over it.
        for edge in shape.Edges:
            self.assertIn(
                edge.Curve.TypeId, ("Part::GeomLine", "Part::GeomBSplineCurve")
            )
            along = [point.x for point in edge.discretize(Number=50)]
            steps = [second - first for first, second in zip(along, along[1:])]
            self.assertTrue(
                all(step >= -1e-9 for step in steps) or all(step <= 1e-9 for step in steps)
            )
        self.assertGreaterEqual(shape.BoundBox.XMin, -1e-7)
        self.assertLessEqual(shape.BoundBox.XMax, 1600.0 + 1e-7)
        self.assertGreaterEqual(shape.BoundBox.ZMin, -1e-7)

    def test_balanced_corner_posts_align_with_both_stringers(
        self,
    ):
        stair = make_stair(
            floor_height=2800.0,
            flight_length=3500.0,
            width=1000.0,
            steps=15,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair,
                2,
                length=3500.0,
                width=1000.0,
                rotations=["Left"],
            )
            for flight in flights:
                flight.Proxy._updating = True
                for side in ("Left", "Right"):
                    setattr(
                        flight,
                        f"{side}StringerType",
                        "Housed stringer",
                    )
                    setattr(
                        flight,
                        f"{side}HandrailEnabled",
                        True,
                    )
                flight.Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        for side in ("Left", "Right"):
            incoming_stringer = next(
                part
                for part in stair.StringersGroup.Group
                if part.SourceFlight == flights[0] and part.Side == side
            )
            outgoing_stringer = next(
                part
                for part in stair.StringersGroup.Group
                if part.SourceFlight == flights[1] and part.Side == side
            )
            corner_post = next(
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailPost"
                and part.SourceFlight == flights[0]
                and part.Side == side
                and part.ElementIndex == 1
            )
            bounds = corner_post.Shape.BoundBox
            distances = [
                corner_post.Shape.distToShape(stringer.Shape)[0]
                for stringer in (
                    incoming_stringer,
                    outgoing_stringer,
                )
            ]
            self.assertTrue(
                all(distance < 1e-7 for distance in distances),
                side,
            )
            self.assertLessEqual(
                bounds.ZMin,
                min(
                    incoming_stringer.Shape.BoundBox.ZMax,
                    outgoing_stringer.Shape.BoundBox.ZMax,
                )
                - stair.HandrailPostBelowStringer.Value,
            )

    def test_concrete_quarter_turn_is_monolithic(self):
        stair = make_stair(
            floor_height=1200.0,
            flight_length=1200.0,
            width=700.0,
            steps=7,
            stair_type="Concrete",
        )
        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair, 2, length=1200.0, width=700.0, rotations=["Left"]
            )
            flights[0].Angle = 0.0
            flights[1].Angle = 90.0
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        shape = stair.ConcreteGeometry.Shape
        self.assertFalse(shape.isNull())
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(sum(flight.NumberOfTreads for flight in get_flights(stair)), 6)

        flights[1].FlightType = "Circular"
        self.document.recompute()
        shape = stair.ConcreteGeometry.Shape
        self.assertEqual(stair.GeometryStatus, "Tangential circular stair")
        self.assertFalse(shape.isNull())
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertLess(len(shape.Faces), 80)

        flights[1].Angle = 60.0
        flights[1].Rotation = "Right"
        self.document.recompute()
        shape = stair.ConcreteGeometry.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertLess(len(shape.Faces), 80)

    def test_make_wood_stair(self):
        stair = make_stair(
            floor_height=2800.0,
            flight_length=3500.0,
            width=1000.0,
            steps=15,
            stair_type="Wood",
            name="Test Stair Designer",
        )
        self.document.recompute()

        self.assertIsNotNone(stair)
        self.assertEqual(stair.Label, "Test Stair Designer")
        self.assertTrue(stair.Name.startswith("Stair"))
        self.assertEqual(stair.Proxy.Type, "StairDesigner")
        self.assertTrue(stair.EndWithRiser)
        self.assertNotIn("Model", stair.PropertiesList)
        self.assertIsNotNone(stair.PlanSketch)
        self.assertEqual(stair.PlanSketch.GeometryCount, 18)
        self.assertIsNotNone(stair.FlightsGroup)
        self.assertIsNotNone(stair.StepsGroup)
        self.assertIsNone(stair.StringersGroup)
        self.assertIsNone(stair.HandrailsGroup)
        self.assertNotIn("LinksGroup", stair.PropertiesList)
        self.assertEqual(str(get_flights(stair)[0].TurnType), "Herse balancing")

        treads = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        ]
        risers = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Riser"
        ]
        self.assertEqual(len(treads), 14)
        self.assertEqual(len(risers), 15)
        self.assertTrue(all(not child.Shape.isNull() for child in treads + risers))
        self.assertTrue(stair.BlondelCompliant)

        first_riser = sorted(risers, key=lambda child: child.Index)[0]
        riser_box = first_riser.Shape.BoundBox
        self.assertAlmostEqual(riser_box.XMin, 0.0)
        self.assertAlmostEqual(riser_box.XMax, stair.RiserThickness.Value)
        self.assertAlmostEqual(
            riser_box.ZMax,
            stair.RiserHeight.Value - stair.StepThickness.Value,
        )

        ordered_treads = sorted(treads, key=lambda child: child.Index)
        ordered_risers = sorted(risers, key=lambda child: child.Index)
        terminal_riser = ordered_risers[-1]
        self.assertAlmostEqual(terminal_riser.Shape.BoundBox.XMin, 3500.0)
        self.assertAlmostEqual(
            terminal_riser.Shape.BoundBox.ZMax,
            stair.FloorHeight.Value,
        )
        self.assertAlmostEqual(
            ordered_treads[0].Shape.BoundBox.XMax,
            ordered_risers[1].Shape.BoundBox.XMax
            + stair.StepRiserOverlap.Value,
        )
        self.assertAlmostEqual(
            ordered_treads[-1].Shape.BoundBox.XMax,
            3500.0
            + stair.RiserThickness.Value
            + stair.StepRiserOverlap.Value,
        )
        self.assertTrue(
            all(
                abs(
                    tread.Shape.BoundBox.XLength
                    - ordered_treads[0].Shape.BoundBox.XLength
                )
                < 1e-7
                for tread in ordered_treads
            )
        )

        stair.PriorityToRiser = True
        self.document.recompute()
        lower_tread_box = ordered_treads[0].Shape.BoundBox
        next_riser_box = ordered_risers[1].Shape.BoundBox
        self.assertAlmostEqual(
            lower_tread_box.XMax,
            next_riser_box.XMin + stair.StepRiserOverlap.Value,
        )
        self.assertAlmostEqual(lower_tread_box.ZMin, next_riser_box.ZMin)

        stair.Proxy._updating = True
        try:
            stair.Nosing = 0.0
            stair.RiserUpperOffset = -10.0
            stair.RiserLowerOffset = -5.0
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        riser_box = first_riser.Shape.BoundBox
        self.assertAlmostEqual(riser_box.XMin, 0.0)
        # It stands on the floor: there is no tread to let it into.
        self.assertAlmostEqual(riser_box.ZMin, 0.0)
        self.assertAlmostEqual(
            ordered_risers[1].Shape.BoundBox.ZMin,
            stair.RiserHeight.Value - stair.StepThickness.Value - 5.0,
        )
        self.assertAlmostEqual(
            riser_box.ZMax,
            stair.RiserHeight.Value - stair.StepThickness.Value + 10.0,
        )

        stair.NumberOfSteps = 16
        self.document.recompute()
        treads = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        ]
        self.assertEqual(len(treads), 15)

    def test_stair_placement_moves_generated_hierarchy(self):
        stair = make_stair(stair_type="Wood")
        self.document.recompute()

        self.assertEqual(stair.TypeId, "Part::FeaturePython")
        self.assertTrue(
            stair.hasExtension("App::GeoFeatureGroupExtensionPython")
        )
        self.assertIn("Placement", stair.PropertiesList)

        tread = next(
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        )
        local_placement = tread.Placement
        stair_placement = FreeCAD.Placement(
            FreeCAD.Vector(120.0, -80.0, 30.0),
            FreeCAD.Rotation(FreeCAD.Vector(0.0, 0.0, 1.0), 35.0),
        )

        stair.Placement = stair_placement
        self.document.recompute()

        self.assertTrue(tread.Placement.isSame(local_placement))
        self.assertTrue(
            tread.getGlobalPlacement().isSame(
                stair_placement.multiply(local_placement)
            )
        )

    def test_copied_stair_is_independent(self):
        def parts(stair):
            groups = (stair.StepsGroup, stair.StringersGroup, stair.HandrailsGroup)
            return [[part.Name for part in group.Group] for group in groups]

        def volumes(stair):
            return [part.Shape.Volume for part in stair.StepsGroup.Group]

        stair = make_stair(floor_height=600.0, flight_length=1000.0, steps=4)
        flight = get_flights(stair)[0]
        flight.LeftStringerType = "Housed stringer"
        flight.LeftHandrailEnabled = True
        self.document.recompute()
        original_parts = parts(stair)
        original_volumes = volumes(stair)

        copy = self.document.copyObject(stair, True)
        self.document.recompute()
        self.assertNotEqual(copy.Name, stair.Name)
        copied_parts = parts(copy)
        self.assertEqual([len(p) for p in copied_parts], [len(p) for p in original_parts])

        # A rebuild of the copy updates its parts instead of making new ones,
        # and a change to its flight rebuilds the copy, not the original.
        copy.FloorHeight = 800.0
        get_flights(copy)[0].Width = 700.0
        self.document.recompute()
        self.assertEqual(parts(copy)[:2], copied_parts[:2])
        rails = [p for p in copy.HandrailsGroup.Group if p.StairDesignerRole == "HandrailTopRail"]
        self.assertEqual(len(rails), 1)
        self.assertEqual(parts(stair), original_parts)
        self.assertEqual(volumes(stair), original_volumes)
        self.assertNotEqual(volumes(copy), original_volumes)

        # Parts that are switched off are removed, not left in the stair.
        handrail_parts = parts(copy)[2]
        get_flights(copy)[0].LeftHandrailEnabled = False
        self.document.recompute()
        for name in handrail_parts:
            self.assertIsNone(self.document.getObject(name))
        self.assertEqual(parts(stair), original_parts)

    def test_stair_copied_without_its_parts_leaves_them_to_the_original(self):
        stair = make_stair(floor_height=600.0, flight_length=1000.0, steps=4)
        self.document.recompute()
        self.document.copyObject(stair, False)
        for group in (stair.FlightsGroup, stair.StepsGroup):
            self.assertEqual(group.StairName, stair.Name)
        for part in stair.StepsGroup.Group:
            self.assertEqual(part.GeneratedBy, stair.Name)

    def test_end_with_riser_controls_terminal_riser(self):
        wood = make_stair(
            floor_height=2800.0,
            flight_length=3500.0,
            width=1000.0,
            steps=15,
            stair_type="Wood",
        )
        self.document.recompute()

        wood.EndWithRiser = False
        self.document.recompute()
        treads = sorted(
            (
                child
                for child in wood.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Tread"
            ),
            key=lambda child: child.Index,
        )
        risers = sorted(
            (
                child
                for child in wood.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Riser"
            ),
            key=lambda child: child.Index,
        )
        self.assertEqual(len(treads), 15)
        self.assertEqual(len(risers), 15)
        self.assertTrue(
            all(
                abs(
                    tread.Shape.BoundBox.XLength
                    - treads[0].Shape.BoundBox.XLength
                )
                < 1e-7
                for tread in treads
            )
        )
        self.assertAlmostEqual(
            treads[-1].Shape.BoundBox.ZMax,
            wood.FloorHeight.Value,
        )
        self.assertLess(risers[-1].Shape.BoundBox.XMin, 3500.0)

        concrete = make_stair(
            floor_height=2800.0,
            flight_length=3500.0,
            width=1000.0,
            steps=15,
            stair_type="Concrete",
        )
        self.document.recompute()
        self.assertAlmostEqual(
            concrete.ConcreteGeometry.Shape.BoundBox.ZMax,
            concrete.FloorHeight.Value - concrete.RiserHeight.Value,
        )

        concrete.EndWithRiser = False
        self.document.recompute()
        self.assertEqual(concrete.NumberOfTreads, 15)
        self.assertAlmostEqual(
            concrete.ConcreteGeometry.Shape.BoundBox.ZMax,
            concrete.FloorHeight.Value,
        )

    def test_concrete_end_cut_distances_extend_only_the_structure(self):
        stair = make_stair(
            floor_height=2800.0,
            flight_length=3500.0,
            width=1000.0,
            steps=15,
            stair_type="Concrete",
        )
        self.document.recompute()
        dimensions = (
            stair.FloorHeight.Value,
            stair.RiserHeight.Value,
            stair.TreadWidth.Value,
            stair.NumberOfTreads,
        )
        baseline = stair.ConcreteGeometry.Shape
        self.assertAlmostEqual(stair.BottomCutDistance.Value, 0.0)
        self.assertAlmostEqual(stair.TopCutDistance.Value, 0.0)
        self.assertAlmostEqual(baseline.BoundBox.ZMin, 0.0)
        self.assertAlmostEqual(baseline.BoundBox.XMax, 3500.0)

        stair.BottomCutDistance = 100.0
        self.document.recompute()
        bottom_cut = stair.ConcreteGeometry.Shape
        self.assertTrue(bottom_cut.isValid())
        self.assertEqual(len(bottom_cut.Solids), 1)
        self.assertAlmostEqual(bottom_cut.BoundBox.ZMin, -100.0)
        self.assertGreater(bottom_cut.Volume, baseline.Volume)

        stair.BottomCutDistance = 1000000.0
        self.document.recompute()
        full_bottom = stair.ConcreteGeometry.Shape
        self.assertTrue(full_bottom.isValid())
        self.assertGreater(full_bottom.BoundBox.ZMin, -1000000.0)
        self.assertLess(full_bottom.BoundBox.ZMin, -100.0)

        stair.BottomCutDistance = 0.0
        stair.TopCutDistance = 100.0
        self.document.recompute()
        top_cut = stair.ConcreteGeometry.Shape
        self.assertTrue(top_cut.isValid())
        self.assertEqual(len(top_cut.Solids), 1)
        self.assertAlmostEqual(top_cut.BoundBox.XMax, 3600.0)
        self.assertAlmostEqual(
            top_cut.BoundBox.ZMax,
            baseline.BoundBox.ZMax,
        )
        vertical_cut_edges = [
            edge
            for edge in top_cut.Edges
            if len(edge.Vertexes) == 2
            and all(
                abs(vertex.Point.x - 3600.0) < 1e-6
                for vertex in edge.Vertexes
            )
            and abs(
                edge.Vertexes[0].Point.z - edge.Vertexes[1].Point.z
            )
            > 1e-6
        ]
        self.assertTrue(vertical_cut_edges)
        self.assertGreater(top_cut.Volume, baseline.Volume)

        stair.TopCutDistance = 1000000.0
        self.document.recompute()
        full_top = stair.ConcreteGeometry.Shape
        self.assertTrue(full_top.isValid())
        self.assertEqual(len(full_top.Solids), 1)
        self.assertGreater(full_top.BoundBox.XMax, top_cut.BoundBox.XMax)
        self.assertEqual(
            (
                stair.FloorHeight.Value,
                stair.RiserHeight.Value,
                stair.TreadWidth.Value,
                stair.NumberOfTreads,
            ),
            dimensions,
        )

        balanced = make_stair(
            floor_height=1800.0,
            flight_length=1600.0,
            width=800.0,
            steps=10,
            stair_type="Concrete",
        )
        balanced.Proxy._updating = True
        try:
            flights = resize_flights(
                balanced,
                2,
                length=1600.0,
                width=800.0,
                rotations=["Left"],
            )
            flights[0].Angle = 0.0
            flights[1].Angle = 90.0
            balanced.BottomCutDistance = 100.0
            balanced.TopCutDistance = 100.0
        finally:
            balanced.Proxy._updating = False
        balanced.Proxy.rebuild(
            balanced,
            allow_structure_changes=True,
        )
        self.document.recompute()
        balanced_shape = balanced.ConcreteGeometry.Shape
        self.assertTrue(balanced_shape.isValid())
        self.assertEqual(len(balanced_shape.Solids), 1)
        self.assertAlmostEqual(balanced_shape.BoundBox.ZMin, -100.0)

        flights[1].FlightType = "Circular"
        self.document.recompute()
        circular_shape = balanced.ConcreteGeometry.Shape
        self.assertTrue(circular_shape.isValid())
        self.assertEqual(len(circular_shape.Solids), 1)
        self.assertAlmostEqual(circular_shape.BoundBox.ZMin, -100.0)

    def _turning_stair(self, *flights, **settings):
        """A stair of flights 2700 long, or ``FlightLength``, and 900 wide, each
        turning left, with the properties given for each of them and for the
        stair."""

        length = settings.pop("FlightLength", 2700.0)
        stair = make_stair(
            floor_height=2800.0,
            flight_length=length,
            width=900.0,
            steps=15,
            stair_type=settings.pop("StairType", "Wood"),
        )
        stair.Proxy._updating = True
        try:
            if len(flights) > 1:
                resize_flights(
                    stair,
                    len(flights),
                    length=length,
                    width=900.0,
                    rotations=["Left"] * (len(flights) - 1),
                )
            for flight, values in zip(get_flights(stair), flights):
                for name, value in values.items():
                    setattr(flight, name, value)
            for name, value in settings.items():
                setattr(stair, name, value)
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        return stair

    # One circular flight, from 400 to 1400 mm around its axis.
    _CIRCULAR_FLIGHT = {
        "FlightType": "Circular",
        "Width": 1000.0,
        "InnerRadius": 400.0,
        "OuterRadius": 1400.0,
        "Angle": 270.0,
    }

    @staticmethod
    def _steps_by_index(stair, role):
        return {
            part.Index: part.Shape
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == role
        }

    def test_last_riser_reaches_the_upper_floor(self):
        landing = ({}, {"TurnType": "Landing"})
        dressed = {"StairType": "Concrete", "StepsEnabled": True}
        for name, flights, settings in (
            ("circular", (self._CIRCULAR_FLIGHT,), {}),
            ("cast circular", (self._CIRCULAR_FLIGHT,), dressed),
            ("cast landing", landing, dressed),
            ("landing flight", ({}, {"FlightType": "Straight landing"}, {}), {}),
        ):
            with self.subTest(stair=name):
                stair = self._turning_stair(*flights, RisersEnabled=True, **settings)
                risers = self._steps_by_index(stair, "Riser")
                bounds = risers[max(risers)].BoundBox
                self.assertAlmostEqual(bounds.ZMax, 2800.0, places=3)
                self.assertAlmostEqual(bounds.ZLength, stair.RiserHeight.Value, places=3)

    def test_risers_stay_between_the_floors(self):
        # Negative offsets let a riser into the treads above and below it.
        # The first stands on the lower floor, the last ends at the upper.
        for name, flights, settings in (
            ("straight", ({},), {}),
            ("priority", ({},), {"PriorityToRiser": True}),
            ("winders", ({}, {}), {}),
            ("cast", ({}, {}), {"StairType": "Concrete", "StepsEnabled": True}),
        ):
            with self.subTest(stair=name):
                stair = self._turning_stair(
                    *flights,
                    RisersEnabled=True,
                    RiserUpperOffset=-8.0,
                    RiserLowerOffset=-8.0,
                    **settings,
                )
                risers = self._steps_by_index(stair, "Riser")
                self.assertAlmostEqual(risers[1].BoundBox.ZMin, 0.0, places=6)
                self.assertAlmostEqual(risers[max(risers)].BoundBox.ZMax, 2800.0, places=6)
                self.assertAlmostEqual(
                    risers[1].BoundBox.ZMax, 2800.0 / 15 - stair.StepThickness.Value + 8.0, places=6
                )

    def test_going_of_a_stair_with_a_landing_leaves_the_landing_out(self):
        short = {"LeftLength": 1930.0}
        stair = self._turning_stair(short, {**short, "TurnType": "Landing"})
        goings = list(stair.WalkingLineGoings)
        landing = goings.index(max(goings))
        steps = goings[:landing] + goings[landing + 1 :]
        self.assertEqual(len(steps), 13)
        self.assertGreater(goings[landing], 1.5 * max(steps))
        self.assertAlmostEqual(stair.TreadWidth.Value, sum(steps) / len(steps), places=6)

    def test_steps_beside_a_cast_landing_share_the_flights(self):
        # The landing is level with the step before it: the fourteen steps of
        # two like flights are shared seven and seven, all of one going.
        specs = [(2700.0, 900.0, 0.0), (2700.0, 900.0, 90.0)]
        sections, _going = balanced_winder_sections(
            specs, 14, 1.0, ["Landing"], landing_replaces_tread=False
        )
        landing = next(index for index, section in enumerate(sections) if section.landing_to_next)
        self.assertEqual((landing, len(sections) - 2 - landing), (7, 7))
        goings = [
            math.dist(front.center, rear.center)
            for front, rear in zip(sections, sections[1:])
            if not front.landing_to_next
        ]
        for going in goings:
            self.assertAlmostEqual(going, 2250.0 / 7.0, places=6)

        # And beside a landing of its own flight.
        stair = self._turning_stair(
            {}, {"FlightType": "Straight landing"}, {}, StairType="Concrete"
        )
        self.assertEqual([flight.NumberOfTreads for flight in get_flights(stair)], [7, 1, 7])

    def test_strongly_gathered_winders_stay_between_the_square_steps(self):
        for local, distant in ((90, 90), (50, 100), (100, 100)):
            for stair_type in ("Wood", "Concrete"):
                with self.subTest(local=local, distant=distant, stair_type=stair_type):
                    stair = self._turning_stair(
                        {}, {"WindingLocal": local, "WindingDistant": distant}, StairType=stair_type
                    )
                    self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
                    self.assertEqual(len(stair.WalkingLineGoings), 14)

    def test_a_stair_without_a_plan_says_why(self):
        def turning(count, length, stair_type="Wood", **turn):
            stair = make_stair(
                floor_height=2800.0,
                flight_length=length,
                width=900.0,
                steps=15,
                stair_type=stair_type,
            )
            stair.Proxy._updating = True
            try:
                flights = resize_flights(
                    stair, count, length=length, width=900.0, rotations=["Left"] * (count - 1)
                )
                for flight in flights[1:]:
                    for name, value in turn.items():
                        setattr(flight, name, value)
            finally:
                stair.Proxy._updating = False
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            return stair

        # Four flights as long as they are wide, each turning left: the last
        # comes back over the first.
        self.assertIn("Flights overlap in plan", turning(4, 900.0).GeometryStatus)
        # Two flights turned back on each other do not: they have no room for
        # the turn. The steps of five turned a little end off the outline.
        for name, count, length, turn in (
            ("sharp", 2, 2700.0, {"TurnType": "Landing", "Angle": 170.0}),
            ("slight", 5, 1930.0, {"Angle": 10.0}),
        ):
            for stair_type in ("Wood", "Concrete"):
                with self.subTest(stair=name, stair_type=stair_type):
                    stair = turning(count, length, stair_type, **turn)
                    self.assertNotIn("overlap", stair.GeometryStatus)
                    self.assertIn("cannot be laid out", stair.GeometryStatus)

    def test_risers_at_a_wide_side_exit_keep_their_order(self):
        # A riser ending on the newel's face is not passed by the next one,
        # whose inner end lay in the corner behind it.
        for width in (900.0, 950.0, 1040.0, 1200.0):
            with self.subTest(width=width):
                # 1930 long in their middle.
                flight = {
                    "LeftLength": 1480.0,
                    "LeftStringerType": "Housed stringer",
                    "RightStringerType": "Housed stringer",
                    "LeftHandrailEnabled": True,
                    "RightHandrailEnabled": True,
                }
                turn = {"TurnType": "Landing", "ExitDirection": "To right", "ExitWidth": width}
                stair = self._turning_stair(flight, {**flight, **turn})
                self.assertEqual(stair.GeometryStatus, "Multi-flight stair with landing")

    def test_posts_and_pickets_beside_a_landing_stand_on_it(self):
        # A picket's foot is let into the landing. The outer newel stands at
        # the landing's corner: on it, or on boards passing under it.
        for stringers in ("None", "Notched stringer"):
            with self.subTest(stringers=stringers):
                flight = {
                    "LeftStringerType": stringers,
                    "RightStringerType": stringers,
                    "RightHandrailEnabled": True,
                }
                stair = self._turning_stair(flight, {**flight, "TurnType": "Landing"})
                treads = self._steps_by_index(stair, "Tread")
                index = max(
                    treads,
                    key=lambda item: min(
                        treads[item].BoundBox.XLength, treads[item].BoundBox.YLength
                    ),
                )
                top = index * 2800.0 / 15.0
                self.assertAlmostEqual(treads[index].BoundBox.ZMax, top, places=6)
                edge = treads[index + 1].BoundBox.YMin
                feet = [
                    part.Shape.BoundBox.ZMin
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPicket"
                    and part.FlightIndex == 2
                    and part.Shape.BoundBox.YMax < edge
                ]
                self.assertGreaterEqual(len(feet), 3)
                depth = stair.HandrailPicketStringerPenetration.Value
                for foot in feet:
                    self.assertAlmostEqual(foot, top - depth, places=6)
                newel = next(
                    post.Shape.BoundBox
                    for post in self._handrail_posts(stair)
                    if post.Shape.BoundBox.XMax > treads[index].BoundBox.XMax - 100.0
                    and post.Shape.BoundBox.YMin < 100.0
                )
                if stringers == "None":
                    self.assertAlmostEqual(newel.ZMin, top, places=6)
                else:
                    self.assertLess(newel.ZMin, top - stair.StepThickness.Value)

    def test_pickets_beside_a_turned_exit_stand_on_their_steps(self):
        # The last riser lies in line with the side left by: the steps along
        # the rest of that side are lower than the floor it leads to.
        for side, count in (("Left", 1), ("Right", 1), ("Left", 2)):
            with self.subTest(side=side, flights=count):
                flights = [{f"{side}HandrailEnabled": True} for _ in range(count)]
                flights[-1]["ExitDirection"] = f"To {side.lower()}"
                stair = self._turning_stair(*flights, StairType="Concrete")
                concrete = stair.ConcreteGeometry.Shape
                pickets = [
                    part.Shape
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPicket"
                ]
                self.assertGreater(len(pickets), 10)
                for picket in pickets:
                    foot = picket.BoundBox.Center
                    # Fixed through its middle, which is on the side's edge.
                    tops = [
                        self._top_at(concrete, foot.x + x, foot.y + y)
                        for x, y in ((0.0, -1.0), (0.0, 1.0), (-1.0, 0.0), (1.0, 0.0))
                    ]
                    top = max(top for top in tops if top is not None)
                    self.assertAlmostEqual(picket.BoundBox.ZMin, top, places=3)
                    self.assertGreater(picket.BoundBox.ZLength, 500.0)

    def test_last_riser_of_a_turned_exit_is_as_long_as_the_opening(self):
        # Dressing a cast stair, it ran along the whole side, through the rail.
        for side in ("Left", "Right"):
            for width in (0.0, 700.0):
                with self.subTest(side=side, width=width):
                    stair = self._turning_stair(
                        {
                            "ExitDirection": f"To {side.lower()}",
                            "ExitWidth": width,
                            f"{side}HandrailEnabled": True,
                        },
                        StairType="Concrete",
                        StepsEnabled=True,
                    )
                    last = max(self._steps_by_index(stair, "Riser").items())[1]
                    self.assertAlmostEqual(last.BoundBox.XMax, 2700.0, places=3)
                    self.assertAlmostEqual(last.BoundBox.XLength, width or 900.0, places=3)
                    for part in stair.HandrailsGroup.Group:
                        self.assertLess(part.Shape.common(last).Volume, 1.0)

    def test_concrete_lengthened_at_a_turned_exit_stays_beside_the_opening(self):
        # Where it joins the last step it does not rise along the whole side,
        # as a sheet a hundredth of a millimetre thick.
        for side, edge, inside in (("Left", 899.995, 890.0), ("Right", 0.005, 10.0)):
            with self.subTest(side=side):
                stair = self._turning_stair(
                    {"ExitDirection": f"To {side.lower()}"},
                    StairType="Concrete",
                    TopCutDistance=100.0,
                )
                concrete = stair.ConcreteGeometry.Shape
                self.assertTrue(concrete.isValid())
                self.assertAlmostEqual(
                    self._top_at(concrete, 500.0, edge),
                    self._top_at(concrete, 500.0, inside),
                    places=3,
                )

    def test_a_turned_entry_before_another_flight_keeps_its_outer_newel(self):
        # The rail along the entry and the one along the flight meet in it.
        for entry, side, corner in (("left", "Right", 0.0), ("right", "Left", 900.0)):
            for stringers in ("Housed stringer", "Notched stringer"):
                with self.subTest(entry=entry, stringers=stringers):
                    flight = {
                        "LeftStringerType": stringers,
                        "RightStringerType": stringers,
                        f"{side}HandrailEnabled": True,
                    }
                    stair = self._turning_stair(
                        {**flight, "EntryDirection": f"From {entry}"}, flight
                    )
                    posts = [post.Shape for post in self._handrail_posts(stair)]
                    self.assertEqual(len(posts), 4)
                    newel = [
                        post
                        for post in posts
                        if abs(post.BoundBox.Center.x) < 60.0
                        and abs(post.BoundBox.Center.y - corner) < 60.0
                    ]
                    self.assertEqual(len(newel), 1)
                    rails = [
                        part.Shape
                        for part in stair.HandrailsGroup.Group
                        if part.StairDesignerRole == "HandrailTopRail" and part.FlightIndex == 1
                    ]
                    self.assertEqual(len(rails), 2)
                    for rail in rails:
                        self.assertLess(rail.distToShape(newel[0])[0], 1e-6)
                    # The newel between the flights hangs on the boards there.
                    self.assertEqual(sum(post.BoundBox.ZMin < 500.0 for post in posts), 2)

    def test_boards_carry_the_first_steps_of_a_turned_entry_without_a_newel(self):
        # The steps fan out from the entry's inner corner. Without a handrail
        # on that side no newel stands there: the board's end takes them.
        for entry, side, other in (("left", "Left", "Right"), ("right", "Right", "Left")):
            for flights in (1, 2):
                for outer_rail in (False, True):
                    with self.subTest(entry=entry, flights=flights, outer_rail=outer_rail):
                        flight = {
                            "LeftStringerType": "Housed stringer",
                            "RightStringerType": "Housed stringer",
                            f"{other}HandrailEnabled": outer_rail,
                        }
                        stair = self._turning_stair(
                            {**flight, "EntryDirection": f"From {entry}"},
                            *[flight] * (flights - 1),
                        )
                        boards = [
                            part.Shape for part in stair.StringersGroup.Group if part.Side == side
                        ]
                        for role in ("Tread", "Riser"):
                            steps = self._steps_by_index(stair, role)
                            for index in (1, 2, 3):
                                gap = min(
                                    steps[index].distToShape(board)[0] for board in boards
                                )
                                self.assertLess(gap, 1e-3)

    def test_boards_reach_up_to_the_last_steps_of_a_turned_exit_without_a_newel(self):
        # As at the entry. The board ends with the lowest nosing at the exit's
        # inner corner: it houses the steps up to there, and its end stays up
        # to 50 mm under the last tread and 90 mm under the riser on that. In
        # a shorter flight three nosings share the corner, not two, and these
        # stay a rise further above it.
        for exit_side, side, other in (("left", "Left", "Right"), ("right", "Right", "Left")):
            for flights, length in ((1, 3500.0), (2, 1930.0)):
                for outer_rail in (False, True):
                    with self.subTest(exit=exit_side, flights=flights, outer_rail=outer_rail):
                        flight = {
                            "LeftStringerType": "Housed stringer",
                            "RightStringerType": "Housed stringer",
                            f"{other}HandrailEnabled": outer_rail,
                        }
                        stair = self._turning_stair(
                            *[flight] * (flights - 1),
                            {**flight, "ExitDirection": f"To {exit_side}"},
                            FlightLength=length,
                        )
                        boards = [
                            part.Shape for part in stair.StringersGroup.Group if part.Side == side
                        ]
                        for role, last, gap in (("Tread", 14, 50.0), ("Riser", 15, 90.0)):
                            steps = self._steps_by_index(stair, role)
                            for index in range(last - 2, last + 1):
                                distance = min(
                                    steps[index].distToShape(board)[0] for board in boards
                                )
                                self.assertLess(
                                    distance,
                                    gap if index == last else 1e-3,
                                    f"{role} {index}",
                                )

    def test_the_newel_before_a_flight_with_a_turned_exit_ends_above_its_rails(self):
        # It took the height of the rail along the exit, a flight higher.
        for stringers in ("Housed stringer", "Notched stringer"):
            with self.subTest(stringers=stringers):
                flight = {
                    "LeftStringerType": stringers,
                    "RightStringerType": stringers,
                    "RightHandrailEnabled": True,
                }
                stair = self._turning_stair(flight, {**flight, "ExitDirection": "To left"})
                posts = [post.Shape for post in self._handrail_posts(stair)]
                self.assertEqual(len(posts), 4)
                newel = min(
                    posts, key=lambda post: abs(post.BoundBox.YMin) - post.BoundBox.XMax
                )
                rails = [
                    part.Shape
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailTopRail"
                    and part.Shape.distToShape(newel)[0] < 1e-6
                ]
                self.assertEqual(len(rails), 2)
                box = newel.BoundBox
                box.enlarge(1.0)
                near = max(
                    rail.common(
                        Part.makeBox(
                            box.XLength, box.YLength, 10000.0, FreeCAD.Vector(box.XMin, box.YMin, 0.0)
                        )
                    ).BoundBox.ZMax
                    for rail in rails
                )
                self.assertGreater(newel.BoundBox.ZMax, near)
                self.assertLess(newel.BoundBox.ZMax, near + 150.0)

    def test_pickets_set_in_beside_their_board_stand_on_the_steps(self):
        # Clear of the board, they stood in the air at its top edge's height.
        for offset in (40.0, 60.0):
            with self.subTest(offset=offset):
                stair = self._turning_stair(
                    {
                        "LeftStringerType": "Housed stringer",
                        "RightStringerType": "Housed stringer",
                        "LeftHandrailEnabled": True,
                        "RightHandrailEnabled": True,
                    },
                    HandrailOffset=offset,
                )
                pickets = [
                    part.Shape
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPicket"
                ]
                self.assertGreater(len(pickets), 20)
                treads = Part.makeCompound(
                    list(self._steps_by_index(stair, "Tread").values())
                )
                for picket in pickets:
                    self.assertLess(picket.distToShape(treads)[0], 1e-3)
                self._assert_no_part_overlaps(stair)

        # Along the boards' lengthening no step lies under them, but the floor.
        stair.StringerStartExtension = 300.0
        stair.StringerEndExtension = 300.0
        stair.Proxy.rebuild(stair)
        treads = Part.makeCompound(list(self._steps_by_index(stair, "Tread").values()))
        feet = [
            part.Shape.BoundBox.ZMin
            for part in stair.HandrailsGroup.Group
            if part.StairDesignerRole == "HandrailPicket"
            and part.Shape.distToShape(treads)[0] > 1e-3
        ]
        self.assertIn(0.0, [round(foot, 3) for foot in feet])
        self.assertIn(2800.0, [round(foot, 3) for foot in feet])
        for foot in feet:
            self.assertAlmostEqual(foot, 2800.0 if foot > 1400.0 else 0.0, places=3)

    def test_one_newel_stands_where_only_one_flight_has_a_board(self):
        # The board ends in it, whichever flight's rail places it.
        rails = {"LeftHandrailEnabled": True, "RightHandrailEnabled": True}
        for stringers in ("Housed stringer", "Notched stringer"):
            boards = {"LeftStringerType": stringers, "RightStringerType": stringers}
            for bare, turn in ((0, "Landing"), (1, "Landing"), (0, "Herse balancing")):
                with self.subTest(stringers=stringers, bare=bare, turn=turn):
                    flights = [{**rails, **boards}, {**rails, **boards, "TurnType": turn}]
                    flights[bare]["RightStringerType"] = "None"
                    stair = self._turning_stair(*flights)
                    posts = [post.Shape for post in self._handrail_posts(stair)]
                    self.assertEqual(len(posts), 6)
                    self._assert_no_part_overlaps(stair)
                    outer = min(posts, key=lambda post: post.BoundBox.YMin - post.BoundBox.XMax)
                    (board,) = [
                        part.Shape for part in stair.StringersGroup.Group if part.Side == "Right"
                    ]
                    self.assertLess(outer.distToShape(board)[0], 1e-3)
                    # The board's end has the newel over its whole height.
                    box = outer.BoundBox
                    box.enlarge(1.0)
                    end = board.common(
                        Part.makeBox(
                            box.XLength, box.YLength, 10000.0, FreeCAD.Vector(box.XMin, box.YMin, 0.0)
                        )
                    ).BoundBox
                    self.assertLess(outer.BoundBox.ZMin, end.ZMin)

    def test_notched_boards_do_not_rise_above_the_step_at_their_corner(self):
        # Without risers a strip of the next flight's board was left above
        # the landing, or the winder, at the corner.
        flight = {"LeftStringerType": "Notched stringer", "RightStringerType": "Notched stringer"}
        for turn in ("Landing", "Herse balancing"):
            with self.subTest(turn=turn):
                stair = self._turning_stair(
                    flight, {**flight, "TurnType": turn}, RisersEnabled=False
                )
                treads = self._steps_by_index(stair, "Tread")
                corner = max(
                    (tread for tread in treads.values()),
                    key=lambda tread: tread.BoundBox.XMax - tread.BoundBox.YMin,
                )
                (board,) = [
                    part.Shape
                    for part in stair.StringersGroup.Group
                    if part.Side == "Right" and part.Shape.BoundBox.YLength > 500.0
                ]
                box = corner.BoundBox
                start = board.BoundBox.YMin
                above = board.common(
                    Part.makeBox(
                        10000.0, 100.0, 1000.0, FreeCAD.Vector(0.0, start, box.ZMax + 0.01)
                    )
                )
                self.assertLess(above.Volume, 1.0)

        # On the inner side the riser after a landing lies on both boards.
        for settings in ({}, {"ExitDirection": "To right"}, {"ExitDirection": "To left"}):
            with self.subTest(turn="Landing, both sides", **settings):
                stair = self._turning_stair(
                    flight, {**flight, "TurnType": "Landing", **settings}, RisersEnabled=False
                )
                treads = self._steps_by_index(stair, "Tread")
                landing = max(treads, key=lambda number: treads[number].Volume)
                box = treads[landing].BoundBox
                (visible,) = [
                    face
                    for face in treads[landing].Faces
                    if face.BoundBox.ZMin > box.ZMax - 1e-3
                ]
                following = treads[landing + 1].copy()
                following.translate(FreeCAD.Vector(0, 0, box.ZMax - following.BoundBox.ZMax))
                above = visible.extrude(FreeCAD.Vector(0, 0, 1000.0))
                above = above.cut(
                    Part.makeCompound(
                        [
                            face.extrude(FreeCAD.Vector(0, 0, 1000.0))
                            for face in following.Faces
                            if face.BoundBox.ZMin > box.ZMax - 1e-3
                        ]
                    )
                )
                self.assertGreater(above.Volume, 1e8)
                above.translate(FreeCAD.Vector(0, 0, 0.01))
                for part in stair.StringersGroup.Group:
                    self.assertLess(part.Shape.common(above).Volume, 1.0, part.Label)

    def test_notched_boards_reach_steps_of_extra_height(self):
        # The step a board begins on is not always a rise under the next.
        flight = {"LeftStringerType": "Notched stringer", "RightStringerType": "Notched stringer"}
        landing = {**flight, "TurnType": "Landing"}

        def rests(stair):
            # The risers of a board touch its treads too: the area a tread
            # rests on is what counts.
            areas = {}
            for number, tread in self._steps_by_index(stair, "Tread").items():
                lowered = tread.copy()
                lowered.translate(FreeCAD.Vector(0, 0, -1))
                for part in stair.StringersGroup.Group:
                    key = (number, part.Side)
                    areas[key] = areas.get(key, 0) + lowered.common(part.Shape).Volume
            return areas

        for name, flights, index in (
            ("straight", (flight,), 2),
            ("before a landing", (flight, landing), 2),
            ("landing", (flight, landing), 8),
            ("after a landing", (flight, landing), 9),
        ):
            for extra in (-20.0, 20.0):
                for risers in (True, False):
                    with self.subTest(step=name, extra=extra, risers=risers):
                        stair = self._turning_stair(*flights, RisersEnabled=risers)
                        before = rests(stair)
                        self.assertGreater(min(before.values()), 1000)
                        next(
                            part
                            for part in stair.StepsGroup.Group
                            if part.StairDesignerRole == "Tread" and part.Index == index
                        ).ExtraHeight = extra
                        stair.Proxy.rebuild(stair)
                        after = rests(stair)
                        self.assertEqual(set(after), set(before))
                        for key, area in before.items():
                            self.assertGreater(after[key], 0.75 * area, key)
                        for part in stair.StringersGroup.Group:
                            self.assertGreaterEqual(part.Shape.BoundBox.ZMin, -1e-6)

    def test_landings_over_ninety_degrees_have_a_plan(self):
        # Their risers crossed before the inner corner.
        for angle in (100.0, 120.0, 135.0):
            for stair_type in ("Wood", "Concrete"):
                with self.subTest(angle=angle, stair_type=stair_type):
                    stair = self._turning_stair(
                        {}, {"TurnType": "Landing", "Angle": angle}, StairType=stair_type
                    )
                    self.assertIn("landing", stair.GeometryStatus)
                    if stair_type == "Concrete":
                        shape = stair.ConcreteGeometry.Shape
                        self.assertTrue(shape.isValid())
                        self.assertEqual(len(shape.Solids), 1)
                    else:
                        self._assert_no_part_overlaps(stair)

    def _stair_with_landings(self, inner_lengths, steps, rails="", **settings):
        """A wood stair with housed stringers turning left over a landing after
        each flight, whose left sides have the given lengths. ``rails`` has a
        1 for each flight with a handrail on that side."""

        flights = []
        for index, length in enumerate(inner_lengths):
            landings = (index > 0) + (index + 1 < len(inner_lengths))
            flights.append(
                {
                    "LeftStringerType": "Housed stringer",
                    "RightStringerType": "Housed stringer",
                    "LeftHandrailEnabled": rails[index : index + 1] == "1",
                    "LeftLength": length,
                    "RightLength": length + 900.0 * landings,
                    **({"TurnType": "Landing"} if index else {}),
                }
            )
        return self._turning_stair(
            *flights, NumberOfSteps=steps, FloorHeight=steps * 180.0, **settings
        )

    @staticmethod
    def _boards_of(stair, flight, side):
        return [
            part
            for part in stair.StringersGroup.Group
            if part.Label.startswith(f"Flight {flight}: {side}")
        ]

    def _assert_treads_carried(self, stair, sides=("Left", "Right")):
        """Each tread touches a board or a post on each of the sides."""

        holders = list(stair.StringersGroup.Group)
        if stair.HandrailsGroup:
            holders += [
                part
                for part in stair.HandrailsGroup.Group
                if part.StairDesignerRole == "HandrailPost"
            ]
        for side in sides:
            beside = [
                part.Shape
                for part in holders
                if side.lower() in part.Label.lower() and not part.Shape.isNull()
            ]
            for index, tread in self._steps_by_index(stair, "Tread").items():
                self.assertLess(
                    min((tread.distToShape(shape)[0] for shape in beside), default=math.inf),
                    0.01,
                    f"step {index}, {side}",
                )

    def test_short_flights_beside_a_landing_keep_their_boards(self):
        # Steps square to the flight, on a side shorter than the stair's
        # average going: no newel is near them.
        for name, lengths, steps, short, settings in (
            ("first", (280.0, 1500.0), 8, 1, {}),
            ("last", (1500.0, 280.0), 8, 2, {}),
            ("middle", (1500.0, 120.0, 1500.0), 14, 2, {}),
            # A newel stands at one end of it, or at the other.
            ("middle, rail before", (1500.0, 120.0, 1500.0), 14, 2, {"rails": "110"}),
            ("middle, rail behind", (1500.0, 120.0, 1500.0), 14, 2, {"rails": "011"}),
            # Behind the rounded step one step is left.
            ("rounded", (280.0, 1500.0), 8, 1, {"RoundedFirstStep": "Left"}),
        ):
            with self.subTest(short=name):
                stair = self._stair_with_landings(lengths, steps, **settings)
                for side in ("Left", "Right"):
                    self.assertEqual(len(self._boards_of(stair, short, side)), 1, side)
                self._assert_treads_carried(stair)
                self._assert_no_part_overlaps(stair)

    def test_sides_too_short_for_a_board_beside_a_landing_have_none(self):
        for name, lengths, steps, short, settings in (
            # The newels at both ends are one, over the whole side.
            ("one newel", (1500.0, 120.0, 1500.0), 14, 2, {"rails": "111"}),
            # Only the rounded step, which stands free there.
            ("rounded", (150.0, 1500.0), 7, 1, {"RoundedFirstStep": "Left"}),
            # Steeper than a board can climb.
            ("steep", (1500.0, 1.0, 1500.0), 14, 2, {"rails": "111"}),
        ):
            with self.subTest(short=name):
                stair = self._stair_with_landings(lengths, steps, **settings)
                self.assertEqual(self._boards_of(stair, short, "Left"), [])
                self._assert_no_part_overlaps(stair)

    def _narrow_u_stair(self, width, well, turns, stringer_type, rails=(), mirror=False):
        """A stair of three flights about a well ``well`` wide, with the given
        ``turns`` at its two corners and a handrail on the ``rails`` of its
        "inner" and "outer" sides. It turns left, its ``mirror`` right."""

        inner, outer = ("Right", "Left") if mirror else ("Left", "Right")
        steps = round((3200.0 + well + 2.0 * width) / 265.0) + 1
        stair = make_stair(
            floor_height=steps * 175.0,
            flight_length=1600.0,
            width=width,
            steps=steps,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            flights = resize_flights(stair, 3, width=width, rotations=[inner] * 2)
            for index, (flight, length, corners) in enumerate(
                zip(flights, (1600.0, well, 1600.0), (1, 2, 1))
            ):
                flight.Proxy._updating = True
                setattr(flight, f"{inner}Length", length)
                setattr(flight, f"{outer}Length", length + corners * width)
                if index:
                    flight.TurnType = turns[index - 1]
                for side, name in ((inner, "inner"), (outer, "outer")):
                    setattr(flight, f"{side}StringerType", stringer_type)
                    setattr(flight, f"{side}HandrailEnabled", name in rails)
                flight.Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        return stair

    def _assert_boards_beside_their_steps(self, stair, above, below):
        """Every side board reaches under the lowest step it touches, but not
        further than ``below``, nor further ``above`` the highest one."""

        treads = self._steps_by_index(stair, "Tread").values()
        for part in stair.StringersGroup.Group:
            board = part.Shape
            self.assertTrue(board.isValid(), part.Label)
            self.assertEqual(len(board.Solids), 1, part.Label)
            carried = [
                tread.BoundBox for tread in treads if tread.distToShape(board)[0] < 0.01
            ]
            self.assertTrue(carried, part.Label)
            self.assertLess(
                board.BoundBox.ZMax - max(box.ZMax for box in carried), above, part.Label
            )
            under = min(box.ZMin for box in carried) - board.BoundBox.ZMin
            self.assertGreater(under, 0.0, part.Label)
            self.assertLess(under, below, part.Label)

    def test_a_short_board_between_two_newels_stays_beside_its_steps(self):
        # The newels at both its ends take the nosings beside them: those left
        # between them, a few winders', lie within some 10 mm. Following them
        # alone, a housed board climbed to twice the stair's height, and a
        # notched one hung above its lowest step.
        winders = ("Landing", "Herse balancing")
        for stringer_type in ("Housed stringer", "Notched stringer"):
            housed = stringer_type == "Housed stringer"
            for rails in ((), ("inner",), ("outer",), ("inner", "outer")):
                for mirror in (False, True) if rails == ("inner",) and housed else (False,):
                    with self.subTest(type=stringer_type, rails=rails, mirror=mirror):
                        stair = self._narrow_u_stair(
                            900.0, 200.0, winders, stringer_type, rails, mirror
                        )
                        self.assertEqual(
                            len(self._boards_of(stair, 2, "Right" if mirror else "Left")), 1
                        )
                        self._assert_boards_beside_their_steps(stair, 700.0, 550.0)
                        self._assert_treads_carried(stair)
                        self._assert_no_part_overlaps(stair)
        for width in (800.0, 1000.0):
            with self.subTest(width=width):
                stair = self._narrow_u_stair(width, 200.0, winders, "Housed stringer", ("inner",))
                self.assertEqual(len(self._boards_of(stair, 2, "Left")), 1)
                self._assert_boards_beside_their_steps(stair, 700.0, 550.0)

    def _stair_over_a_landing(
        self, turns=("Left", "Left"), length=1900.0, depth=900.0, each=None, **settings
    ):
        """Two flights of 1890 mm sharing a landing that is a flight of its
        own, ``length`` mm along it and ``depth`` across, with the turns to and
        from it and the properties given for each of the three."""

        each = each or {}
        first, second = turns
        stair = self._turning_stair(
            each,
            {
                **each,
                "Rotation": first,
                "FlightType": "Straight landing",
                "EntryDirection": f"From {first.lower()}",
                "ExitDirection": f"To {second.lower()}",
                "Width": depth,
            },
            {**each, "Rotation": second},
            FloorHeight=2720.0,
            NumberOfSteps=16,
            **settings,
        )
        # The landing tells how the sides of the flights beside it differ.
        stair.Proxy._updating = True
        for flight, flight_length in zip(get_flights(stair), (1890.0, length, 1890.0)):
            flight.LeftLength = flight_length
        stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        return stair

    @staticmethod
    def _both_stringers(stringer_type):
        return {"LeftStringerType": stringer_type, "RightStringerType": stringer_type}

    def _stair_around_a_well(self, lengths, turns, steps, stringer_type, rise=178.0, **more):
        """A stair of three flights 900 wide around a stairwell, whose inner
        sides have the given lengths, with winders or a landing at each turn."""

        around = (900.0, 1800.0, 900.0)
        flights = [
            {
                **self._both_stringers(stringer_type),
                **more,
                "LeftLength": length,
                "RightLength": length + longer,
                **({"TurnType": turn} if turn else {}),
            }
            for length, longer, turn in zip(lengths, around, (None, *turns))
        ]
        return self._turning_stair(
            *flights, FlightLength=1930.0, FloorHeight=steps * rise, NumberOfSteps=steps
        )

    def test_boards_of_a_short_middle_flight_lie_along_it(self):
        from stairdesigner.stair_bom import flat_pieces

        # The winders turn every nosing of that flight. The only square one
        # its boards had to go by is the first of the flight behind it, whose
        # own outer board then stopped short of the corner.
        joinery = import_module("stairdesigner.geometry_joinery")
        for stringer_type, well, rails, inner in (
            ("Housed stringer", 300.0, {}, True),
            # Its inner side is too short for a housed board.
            ("Housed stringer", 200.0, self._RAILS, False),
            ("Notched stringer", 200.0, {}, True),
            ("Notched stringer", 300.0, {}, True),
        ):
            with self.subTest(stringers=stringer_type, well=well, rails=bool(rails)):
                stair = self._stair_around_a_well(
                    (2000.0, well, 1500.0),
                    ("Herse balancing", "Landing"),
                    19 if well < 300.0 else 20,
                    stringer_type,
                    **rails,
                )
                pieces = [piece for piece in flat_pieces(stair) if piece.kind == "Stringer"]
                for flight, side, length in (
                    *([(2, "Left", well)] if inner else []),
                    (2, "Right", well + 1800.0),
                    (3, "Right", 2400.0),
                ):
                    (board,) = self._boards_of(stair, flight, side)
                    bounds = board.Shape.BoundBox
                    across, along = bounds.XLength, bounds.YLength
                    if flight == 3:
                        across, along = along, across
                    self.assertLess(across, 41.0 + joinery.TENON_MAXIMUM_DEPTH, board.Label)
                    self.assertAlmostEqual(along, length, delta=150.0, msg=board.Label)
                    (piece,) = (piece for piece in pieces if piece.source is board)
                    self.assertGreater(piece.length, along - 1.0, board.Label)
                    self.assertLess(
                        piece.length, math.hypot(along, bounds.ZLength) + 1.0, board.Label
                    )
                self._assert_boards_beside_their_flights(stair)
                self._assert_treads_carried(stair)
                self._assert_no_part_overlaps(stair)

    @staticmethod
    def _flight_side_lines(stair):
        """Return, for each flight and side of a stair of straight flights and
        landings, its corners square, where that side starts and ends in plan.
        They follow from the lengths, widths and turns alone. Beside a landing
        turning square, the outer side runs on along it, to its far edge."""

        sides = (("Left", 1.0), ("Right", -1.0))
        turns = {"left": 1.0, "right": -1.0}
        lines = []
        heading = 0.0
        flights = get_flights(stair)
        width = float(flights[0].Width)
        middle = FreeCAD.Vector(0.0, width / 2.0, 0.0)
        ends = {side: middle + FreeCAD.Vector(0.0, sign * width / 2.0, 0.0) for side, sign in sides}
        beside_landing = True
        run_on = {}
        for flight in flights:
            before, width = width, float(flight.Width)
            outer = None
            forward = FreeCAD.Vector(math.cos(heading), math.sin(heading), 0.0)
            landing = flight.FlightType == "Straight landing"
            entry = turns.get(flight.EntryDirection.split()[-1], 0.0) if landing else 0.0
            mean = (float(flight.LeftLength) + float(flight.RightLength)) / 2.0
            if entry:
                # The flight before it comes in at its near end, from a side.
                square = float(flight.Angle) == 90.0
                if square:
                    beyond = "Right" if entry > 0.0 else "Left"
                    start, end = lines[-1][beyond]
                    lines[-1][beyond] = (start, end + forward * width)
                heading += entry * math.radians(float(flight.Angle))
                forward = FreeCAD.Vector(math.cos(heading), math.sin(heading), 0.0)
                middle = (
                    middle
                    + FreeCAD.Vector(forward.y, -forward.x, 0.0) * (entry * width / 2.0)
                    - forward * ((before if square else min(width, mean)) / 2.0)
                )
            elif not landing and not beside_landing:
                # It turns on the corner of the inner side.
                turn = turns[flight.Rotation.lower()]
                corner, outer = (
                    (ends["Left"], "Right") if turn > 0.0 else (ends["Right"], "Left")
                )
                heading += turn * math.pi / 2.0
                forward = FreeCAD.Vector(math.cos(heading), math.sin(heading), 0.0)
                middle = corner - FreeCAD.Vector(-forward.y, forward.x, 0.0) * (turn * width / 2.0)
            across = FreeCAD.Vector(-forward.y, forward.x, 0.0) * (width / 2.0)
            # The outer side of a corner starts at the outer side before it.
            starts = {
                side: middle + across * sign - forward * (before if side == outer else 0.0)
                for side, sign in sides
            }
            ends = {
                side: starts[side] + forward * float(getattr(flight, f"{side}Length"))
                for side, _sign in sides
            }
            angles = (flight.StartAngle, flight.EndAngle)
            slants = [math.tan(math.radians(float(angle))) for angle in angles]
            lines.append(
                {
                    side: (
                        starts[side]
                        + forward * (slants[0] * sign * width / 2.0 - run_on.pop(side, 0.0)),
                        ends[side] + forward * (slants[1] * sign * width / 2.0),
                    )
                    for side, sign in sides
                }
            )
            middle = (ends["Left"] + ends["Right"]) / 2.0
            beside_landing = landing
            leaves = turns.get(flight.ExitDirection.split()[-1], 0.0) if landing else 0.0
            if leaves:
                # The flight behind it goes out at its far end, to a side.
                square = float(flight.Angle) == 90.0
                if square:
                    run_on["Right" if leaves > 0.0 else "Left"] = width
                following = float(flights[len(lines)].Width) if square else min(width, mean)
                middle = middle - forward * (following / 2.0) + across * leaves
                heading += leaves * math.radians(float(flight.Angle))
        return lines

    def _assert_boards_beside_their_flights(self, stair, delta=150.0):
        """Each straight flight's boards lie along its own sides, no farther
        from them than their thickness, beside the whole of them, but for
        ``delta`` at the ends, and are as long in the parts list."""

        from stairdesigner.stair_bom import flat_pieces

        self.assertNotIn("do not lie along", stair.GeometryStatus)
        pieces = {piece.source: piece for piece in flat_pieces(stair) if piece.kind == "Stringer"}
        for number, (flight, lines) in enumerate(
            zip(get_flights(stair), self._flight_side_lines(stair)), start=1
        ):
            if flight.FlightType != "Straight":
                continue
            for side, (start, end) in lines.items():
                boards = [board for board in self._boards_of(stair, number, side)]
                length = (end - start).Length
                forward = (end - start) / length
                housed = getattr(flight, f"{side}StringerType") == "Housed stringer"
                if length < (float(stair.TreadWidth) if housed else 50.0):
                    # Newels carry the steps, or the neighbours' boards.
                    continue
                self.assertEqual(len(boards), 1, f"flight {number}, {side}")
                (board,) = boards
                self.assertFalse(board.Shape.isNull(), board.Label)
                self._assert_board_on_line(board, start, forward, length, delta)
                bounds = board.Shape.BoundBox
                along = abs(bounds.XLength * forward.x) + abs(bounds.YLength * forward.y)
                self.assertGreater(pieces[board].length, along - 1.0, board.Label)
                self.assertLess(
                    pieces[board].length, math.hypot(along, bounds.ZLength) + 1.0, board.Label
                )

    def _assert_board_on_line(self, board, start, forward, length, delta):
        across = FreeCAD.Vector(-forward.y, forward.x, 0.0)
        broad = max(
            (face for face in board.Shape.Faces if abs(face.normalAt(0.0, 0.0).z) < 1e-6),
            key=lambda face: face.Area,
        )
        self.assertAlmostEqual(broad.normalAt(0.0, 0.0).dot(forward), 0.0, 6, board.Label)
        reach = float(board.Thickness) + float(board.StepOverlap) + 1.0
        self.assertLess(abs((broad.CenterOfMass - start).dot(across)), reach, board.Label)
        along = [(vertex.Point - start).dot(forward) for vertex in board.Shape.Vertexes]
        # At a corner the boards run on to the newel or into each other, and
        # notched ones start behind the riser.
        self.assertAlmostEqual(min(along), 0.0, delta=delta, msg=board.Label)
        self.assertAlmostEqual(max(along), length, delta=delta, msg=board.Label)

    def test_boards_behind_a_landing_lie_along_their_flight(self):
        landing = {"FlightType": "Straight landing", "Angle": 90.0}
        lengths = {"LeftLength": 1000.0, "RightLength": 1000.0}
        for stringer_type, (entry, leaves), angle, (first, last, rise) in (
            *itertools.product(
                ("Notched stringer", "Housed stringer"),
                (
                    ("Straight", "Straight"),
                    ("Straight", "To left"),
                    ("From left", "Straight"),
                    ("From right", "Straight"),
                ),
                (-40.0, -20.0, 15.0, 40.0),
                ((1890.0, 1890.0, 2700.0),),
            ),
            ("Housed stringer", ("From left", "Straight"), -40.0, (2600.0, 1500.0, 2880.0)),
        ):
            with self.subTest(
                stringers=stringer_type, entry=entry, exit=leaves, angle=angle, last=last
            ):
                boards = self._both_stringers(stringer_type)
                stair = self._turning_stair(
                    boards,
                    {
                        **boards,
                        **landing,
                        **lengths,
                        "EntryDirection": entry,
                        "ExitDirection": leaves,
                    },
                    {**boards, "LeftLength": last, "RightLength": last, "EndAngle": angle},
                    FlightLength=first,
                    FloorHeight=rise,
                    NumberOfSteps=round(rise / 180.0),
                )
                self._assert_boards_beside_their_flights(stair)
                self._assert_no_part_overlaps(stair)

    def test_only_a_landing_joined_with_a_corner_is_askew(self):
        utils = import_module("stairdesigner.object_utils")

        def flight(kind="Straight", angle=90.0, entry="Straight", leaves="Straight"):
            return SimpleNamespace(
                FlightType=kind, Angle=angle, EntryDirection=entry, ExitDirection=leaves
            )

        landing = "Straight landing"
        for middle, askew in (
            ((landing, 30.0, "From left"), True),
            ((landing, 120.0, "Straight", "To right"), True),
            ((landing, 90.0, "From left", "To left"), False),
            ((landing, 90.0005, "From left"), False),
            ((landing, 30.0), False),
            (("Circular landing", 30.0, "From left"), False),
            (("Straight", 30.0, "From left"), False),
        ):
            with self.subTest(middle=middle):
                flights = [flight(), flight(*middle), flight()]
                self.assertEqual(utils.joins_askew(flights, 1), askew)
                self.assertEqual(utils.has_askew_landing(flights), askew)
        # At the stair's own end no flight joins it.
        self.assertFalse(
            utils.has_askew_landing([flight(), flight(landing, 30.0, leaves="To left")])
        )

    def _boards_astray(self, stair):
        """Return the boards clearly away from their flight's side and those
        clearly along it, by their finished shape, as the status names them.
        Beside a landing turning askew a flight ends square, both its sides as
        long as its middle."""

        wrong, right = set(), set()
        flights = get_flights(stair)
        for number, (flight, lines) in enumerate(
            zip(flights, self._flight_side_lines(stair)), start=1
        ):
            for side, (start, end) in lines.items():
                boards = [
                    board
                    for board in self._boards_of(stair, number, side)
                    if not board.Shape.isNull()
                ]
                if not boards:
                    continue
                (board,) = boards
                forward = (end - start) / (end - start).Length
                across = FreeCAD.Vector(-forward.y, forward.x, 0.0)
                length = (float(flight.LeftLength) + float(flight.RightLength)) / 2.0
                broad = max(
                    (face for face in board.Shape.Faces if abs(face.normalAt(0.0, 0.0).z) < 1e-6),
                    key=lambda face: face.Area,
                )
                turned = abs(broad.normalAt(0.0, 0.0).dot(forward))
                aside = abs((broad.CenterOfMass - start).dot(across))
                along = [(vertex.Point - start).dot(forward) for vertex in board.Shape.Vertexes]
                past = max(
                    -min(along) if number > 1 else 0.0,
                    max(along) - length if number < len(flights) else 0.0,
                )
                name = f"{flight.Label} {side.lower()}"
                if turned > 0.02 or aside > 70.0 or past > 250.0:
                    wrong.add(name)
                elif aside < 45.0 and past < 50.0:
                    right.add(name)
        return wrong, right

    def test_boards_beside_a_landing_turning_askew_are_named(self):
        for stringer_type, angle, turns, width, length in (
            ("Housed stringer", 30.0, ("From left", "To right"), 900.0, 1000.0),
            ("Notched stringer", 60.0, ("From left", "To left"), 900.0, 2000.0),
            ("Notched stringer", 30.0, ("From left", "To left"), 1200.0, 2200.0),
            ("Housed stringer", 45.0, ("Straight", "To right"), 900.0, 2200.0),
            # Its last flight's left board runs out across the flight.
            ("Housed stringer", 120.0, ("From right", "To right"), 900.0, 2000.0),
            # Its last flight's boards are on the sides of the narrower landing.
            ("Housed stringer", 45.0, ("From left", "Straight"), 700.0, 1000.0),
        ):
            with self.subTest(stringers=stringer_type, angle=angle, turns=turns):
                boards = self._both_stringers(stringer_type)
                stair = self._turning_stair(
                    boards,
                    {
                        **boards,
                        "FlightType": "Straight landing",
                        "Angle": angle,
                        "EntryDirection": turns[0],
                        "ExitDirection": turns[1],
                        "Width": width,
                        "LeftLength": length,
                        "RightLength": length,
                    },
                    {**boards, "Rotation": "Right" if "right" in "".join(turns) else "Left"},
                    FlightLength=1890.0,
                    FloorHeight=2720.0,
                    NumberOfSteps=16,
                )
                wrong, right = self._boards_astray(stair)
                self.assertTrue(wrong)
                (named,) = (
                    set(part.split(": ", 1)[1].split(", "))
                    for part in stair.GeometryStatus.split("; ")
                    if part.startswith("these boards do not lie along their flight: ")
                )
                self.assertLessEqual(wrong, named)
                self.assertFalse(right & named)
                labels = [flight.Label for flight in get_flights(stair)]
                unmade = "; no board could be made on: "
                if angle == 60.0:
                    # It begins 1.1 m before its flight, and the flights fill
                    # the landing's left side.
                    self.assertIn(f"{labels[2]} right", named)
                    self.assertIn(f"{unmade}{labels[1]} left;", stair.GeometryStatus)
                else:
                    self.assertNotIn(unmade, stair.GeometryStatus)
                    for side in ("Left", "Right"):
                        (board,) = self._boards_of(stair, 2, side)
                        self.assertFalse(board.Shape.isNull(), board.Label)

    def test_a_board_beside_its_flight_is_named(self):
        stringers = import_module("stairdesigner.object_stringers")
        line_of = stringers._straight_flight_plane
        boards = self._both_stringers("Housed stringer")
        landing = {
            **boards,
            "FlightType": "Straight landing",
            "EntryDirection": "Straight",
            "ExitDirection": "Straight",
            "LeftLength": 1000.0,
            "RightLength": 1000.0,
        }
        for flights, (aside, turned) in itertools.product(
            ((boards, boards), (boards, landing, boards)),
            ((150.0, 0.0), (0.0, 2.0), (50.0, 0.0)),
        ):

            def moved(found, index, layouts, sections, side, _off=aside, _turn=turned):
                (origin, direction), (rail, _direction) = line_of(
                    found, index, layouts, sections, side
                )
                if index or side == "Right":
                    return (origin, direction), (rail, direction)
                angle = math.radians(_turn)
                direction = (
                    direction[0] * math.cos(angle) - direction[1] * math.sin(angle),
                    direction[0] * math.sin(angle) + direction[1] * math.cos(angle),
                )
                normal = (-direction[1], direction[0])
                origin, rail = (
                    (point[0] + normal[0] * _off, point[1] + normal[1] * _off)
                    for point in (origin, rail)
                )
                return (origin, direction), (rail, direction)

            with self.subTest(flights=len(flights), aside=aside, turned=turned):
                with patch.object(stringers, "_straight_flight_plane", moved):
                    stair = self._turning_stair(*flights, FlightLength=1930.0)
                named = "; these boards do not lie along their flight: "
                if aside > 100.0 or turned:
                    self.assertIn(
                        f"{named}{get_flights(stair)[0].Label} left", stair.GeometryStatus
                    )
                else:
                    self.assertNotIn(named, stair.GeometryStatus)
                (board,) = self._boards_of(stair, 1, "Left")
                self.assertFalse(board.Shape.isNull())
                stair.Proxy.rebuild(stair)
                self.assertNotIn(named, stair.GeometryStatus)

    def test_a_step_the_kernel_cannot_measure_counts_as_held(self):
        stringers = import_module("stairdesigner.object_stringers")
        box = Part.makeBox(900.0, 250.0, 40.0)
        for broken, error in (
            ("isInside", Part.OCCError("no solution")),
            ("distToShape", RuntimeError("BRepExtrema_DistShapeShape failed")),
        ):
            step = Mock(BoundBox=box.BoundBox, Solids=[box])
            step.isInside.return_value = False
            step.distToShape.return_value = (5.0,)
            holders = [(box, box.BoundBox, [box.Vertexes[0].Point])]
            self.assertFalse(stringers._held(step, holders))
            getattr(step, broken).side_effect = error
            self.assertTrue(stringers._held(step, holders))

    def test_a_board_turned_inside_out_is_named(self):
        make_joints = StairProxy._update_stringer_joinery

        def one_inside_out(proxy, stair):
            make_joints(proxy, stair)
            (board,) = self._boards_of(stair, 1, "Left")
            shape = board.Shape.copy()
            shape.reverse()
            board.Shape = shape

        stair = self._turning_stair(
            *[self._both_stringers("Housed stringer")] * 2, FlightLength=1930.0
        )
        self.assertNotIn("do not lie along", stair.GeometryStatus)
        with patch.object(StairProxy, "_update_stringer_joinery", one_inside_out):
            stair.Proxy.rebuild(stair)
        (board,) = self._boards_of(stair, 1, "Left")
        self.assertLess(board.Shape.Volume, 0.0)
        self.assertIn(
            f"; these boards do not lie along their flight: {get_flights(stair)[0].Label} left",
            stair.GeometryStatus,
        )

    # Stairs with a flight folding back by 150 degrees: the turns, the treads on
    # each flight, the flight whose left board goes astray there and the values
    # of the flights. Both lengths of a flight are the same.
    _FOLDED_BACK_STAIRS = {
        "behind a landing": (
            ("Right", "Left", "Right"),
            [1, 6, 3, 1],
            2,
            [
                {
                    "FlightType": "Straight landing",
                    "Angle": 90.0,
                    "LeftLength": 1000.0,
                    "ExitDirection": "To left",
                },
                {"LeftLength": 1306.6177135412809},
                {"LeftLength": 1414.7545647090847, "Angle": 150.0},
                {"LeftLength": 120.0, "Angle": 120.0, "TurnType": "Landing"},
            ],
        ),
        "behind a round flight": (
            ("Left", "Right", "Left", "Left", "Right"),
            [6, 5, 2, 3, 1, 5],
            4,
            [
                {"LeftLength": 1164.755756606114},
                {"FlightType": "Circular", "InnerRadius": 200.0, "Angle": 90.0},
                {"LeftLength": 1377.1764186315936},
                {"LeftLength": 1741.4136226291837, "Angle": 150.0, "TurnType": "Landing"},
                {
                    "FlightType": "Straight landing",
                    "Angle": 90.0,
                    "LeftLength": 1000.0,
                    "EntryDirection": "From left",
                    "ExitDirection": "To left",
                },
                {"LeftLength": 1398.556560688082},
            ],
        ),
    }

    def _folded_back_stair(self, where, width):
        """Build one of ``_FOLDED_BACK_STAIRS`` and check that it came out as
        given."""

        turns, treads, _astray, table = self._FOLDED_BACK_STAIRS[where]
        steps = sum(treads) + 1
        stair = make_stair(
            floor_height=175.0 * steps,
            flight_length=1890.0,
            width=900.0,
            steps=steps,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            stair.RisersEnabled = True
            flights = resize_flights(
                stair, len(table), length=1890.0, width=900.0, rotations=list(turns)
            )
            for flight, row in zip(flights, table):
                # The two lengths are set as they are, whatever the turn: a
                # flight on its own changes one with the other.
                flight.Proxy._updating = True
                values = {"Width": width, **self._both_stringers("Housed stringer"), **row}
                if row.get("InnerRadius"):
                    values["OuterRadius"] = row["InnerRadius"] + width
                if "LeftLength" in row:
                    values["RightLength"] = row["LeftLength"]
                for name, value in values.items():
                    setattr(flight, name, value)
                flight.Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()

        for flight, turn, row in zip(get_flights(stair), (None, *turns), table):
            self.assertIn(turn, (None, str(flight.Rotation)))
            for name, value in row.items():
                if isinstance(value, float):
                    self.assertAlmostEqual(float(getattr(flight, name)), value, places=6)
                else:
                    self.assertEqual(str(getattr(flight, name)), value)
        on_flights = [
            part.FlightIndex
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == "Tread"
        ]
        self.assertEqual([on_flights.count(index + 1) for index in range(len(table))], treads)
        return stair

    def test_boards_in_line_with_a_landing_meet_where_its_steps_begin(self):
        # Turned by 60 degrees the direction has no exact figures: taken
        # differently for the two boards, they met as if at a corner.
        boards = self._both_stringers("Notched stringer")
        turned = {**boards, "Angle": 60.0, "TurnType": "Herse balancing"}
        landing = {
            **boards,
            "FlightType": "Straight landing",
            "Angle": 90.0,
            "EntryDirection": "Straight",
            "ExitDirection": "Straight",
            "LeftLength": 1000.0,
            "RightLength": 1000.0,
        }
        from stairdesigner.stair_bom import flat_pieces

        stair = self._turning_stair(
            boards,
            turned,
            landing,
            boards,
            FlightLength=1890.0,
            FloorHeight=20 * 175.0,
            NumberOfSteps=20,
        )
        self.assertEqual(stair.GeometryStatus, "Multi-flight stair with landing")
        along = (math.cos(math.radians(60.0)), math.sin(math.radians(60.0)))
        # Where the landing starts, on the middle of the stair.
        start = (1890.0 + 1890.0 * along[0], 450.0 + 1890.0 * along[1])
        pieces = {piece.label: piece for piece in flat_pieces(stair)}
        for side in ("Left", "Right"):
            with self.subTest(side=side):
                (board,) = self._boards_of(stair, 3, side)
                corners = {
                    (
                        round((v.X - start[0]) * along[0] + (v.Y - start[1]) * along[1], 2),
                        round(v.Z, 2),
                    )
                    for v in board.Shape.Vertexes
                }
                self.assertAlmostEqual(min(x for x, _z in corners), 0.0, places=2)
                # Behind the riser of 18 on the last tread, whose nosing of 10
                # past that riser is let into the board.
                self.assertLessEqual(
                    {(0.0, 2060.0), (28.0, 2060.0), (28.0, 2100.0), (18.0, 2100.0), (18.0, 2235.0)},
                    corners,
                )
                # In the parts list as long as the landing with the tenon of 60
                # behind it.
                length = max(x for x, _y in pieces[board.Label].outline)
                self.assertAlmostEqual(length, 1060.0, places=2)
        self._assert_no_part_overlaps(stair)

    def test_a_board_run_out_across_a_folded_back_flight_is_left_out(self):
        # The left board before or on the flight that folds back runs over all of
        # its width.
        from stairdesigner.stair_bom import flat_pieces, stair_stock
        from stairdesigner.stair_dxf import stock_dxf
        from stairdesigner.stair_nesting import lay_out

        for where, width, loose in (
            ("behind a landing", 900.0, {"left": ["3", "4", "5", "6", "7"]}),
            ("behind a round flight", 1000.0, {}),
        ):
            with self.subTest(where=where):
                stair = self._folded_back_stair(where, width)
                astray = self._FOLDED_BACK_STAIRS[where][2]
                (left_out,) = self._boards_of(stair, astray, "Left")
                self.assertTrue(left_out.Shape.isNull())
                name = re.escape(get_flights(stair)[astray - 1].Label)
                self.assertRegex(
                    stair.GeometryStatus,
                    f"; no board could be made on: ([^;]*, )?{name} left(, |;|$)",
                )
                self.assertNotRegex(
                    stair.GeometryStatus, f"do not lie along their flight: [^;]*{name} left"
                )
                self.assertEqual(self._loose_steps(stair), loose)
                # Nor is it in the parts list or the file they are cut from.
                pieces = flat_pieces(stair)
                listed = {
                    label for row in stair_stock(stair, pieces=pieces) for label in row["parts"]
                }
                stocks = lay_out(
                    [(piece, piece.outline) for piece in pieces], 20000.0, 5000.0, 10.0
                )[0]
                drawn = stock_dxf(stocks)
                (kept,) = self._boards_of(stair, astray, "Right")
                for found in (listed, drawn):
                    self.assertIn(kept.Label, found)
                    self.assertNotIn(left_out.Label, found)

    def test_boards_set_off_with_the_handrail_are_not_named(self):
        for offset in (-250.0, 250.0):
            with self.subTest(offset=offset):
                stair = self._turning_stair(
                    *[
                        {
                            **self._both_stringers("Housed stringer"),
                            "LeftHandrailEnabled": True,
                            "RightHandrailEnabled": True,
                        }
                    ]
                    * 2,
                    HandrailOffset=offset,
                )
                self.assertNotIn("do not lie along", stair.GeometryStatus)

    def test_a_slanted_short_flight_behind_a_landing_has_its_boards(self):
        for stringer_type, angle in itertools.product(
            ("Notched stringer", "Housed stringer"), (-40.0, -20.0, 20.0, 40.0)
        ):
            with self.subTest(stringers=stringer_type, angle=angle):
                boards = {**self._both_stringers(stringer_type), "Width": 1200.0}
                stair = self._turning_stair(
                    boards,
                    {
                        **boards,
                        "FlightType": "Straight landing",
                        "EntryDirection": "Straight",
                        "ExitDirection": "Straight",
                        "LeftLength": 1000.0,
                        "RightLength": 1000.0,
                    },
                    {**boards, "LeftLength": 500.0, "RightLength": 500.0, "EndAngle": angle},
                    FlightLength=2600.0,
                    FloorHeight=2275.0,
                    NumberOfSteps=13,
                )
                self._assert_boards_beside_their_flights(stair)
                self._assert_no_part_overlaps(stair)

    def test_a_short_flight_of_winders_beside_a_landing_has_straight_boards(self):
        # Around a narrow stairwell no nosing of the flight between the two
        # corners is square to it, whether a landing comes before or after.
        for stringer_type, turns, landing_first in itertools.product(
            ("Notched stringer", "Housed stringer"),
            (("Herse balancing", "Landing"), ("Herse balancing", "Herse balancing")),
            (False, True),
        ):
            with self.subTest(stringers=stringer_type, turns=turns, landing_first=landing_first):
                boards = self._both_stringers(stringer_type)
                first, well, steps = 1600.0, 200.0, 25
                if stringer_type == "Notched stringer" and turns[1] == "Landing":
                    # Around 200 mm winders end at one point there: no board yet.
                    first, well, steps = 2100.0, 400.0, 28
                around = [
                    {**boards, "LeftLength": first, "RightLength": first + 900.0},
                    {
                        **boards,
                        "LeftLength": well,
                        "RightLength": well + 1800.0,
                        "TurnType": turns[0],
                    },
                    {**boards, "LeftLength": 1600.0, "RightLength": 2500.0, "TurnType": turns[1]},
                ]
                landing = {
                    **boards,
                    "FlightType": "Straight landing",
                    "Angle": 90.0,
                    "EntryDirection": "Straight",
                    "ExitDirection": "Straight",
                    "LeftLength": 1000.0,
                    "RightLength": 1000.0,
                }
                straight = {**boards, "LeftLength": 1300.0, "RightLength": 1300.0}
                flights = [*around, landing, straight]
                if landing_first:
                    flights = [straight, landing, *around]
                stair = self._turning_stair(
                    *flights,
                    FlightLength=2600.0,
                    FloorHeight=steps * 175.0,
                    NumberOfSteps=steps,
                )
                self._assert_boards_beside_their_flights(stair)
                self._assert_no_part_overlaps(stair)

    def _loose_steps(self, stair):
        """Return the numbers of the steps the status calls loose, by side."""

        return {
            side: re.findall(r"\d+", found[1])
            for side in ("left", "right")
            if (
                found := re.search(
                    f"nothing holds these steps on the {side} side: ([0-9, ]+)",
                    stair.GeometryStatus,
                )
            )
        }

    def test_a_step_nothing_holds_on_a_side_is_named(self):
        # Around a stairwell of 200 mm the notched board of the flight between
        # the corners cannot be made.
        boards = self._both_stringers("Notched stringer")
        landing = {
            **boards,
            "FlightType": "Straight landing",
            "Angle": 90.0,
            "EntryDirection": "Straight",
            "ExitDirection": "Straight",
            "LeftLength": 1000.0,
            "RightLength": 1000.0,
        }
        for rails, expected in (({}, {"left": ["15"]}), (self._RAILS, {})):
            with self.subTest(rails=bool(rails)):
                stair = self._turning_stair(
                    *(
                        {**flight, **rails}
                        for flight in (
                            {**boards, "LeftLength": 1300.0, "RightLength": 1300.0},
                            landing,
                            {**boards, "LeftLength": 1600.0, "RightLength": 2500.0},
                            {
                                **boards,
                                "LeftLength": 200.0,
                                "RightLength": 2000.0,
                                "TurnType": "Herse balancing",
                            },
                            {
                                **boards,
                                "LeftLength": 1600.0,
                                "RightLength": 2500.0,
                                "TurnType": "Landing",
                            },
                        )
                    ),
                    FlightLength=2600.0,
                    FloorHeight=26 * 175.0,
                    NumberOfSteps=26,
                )
                missing = f"no board could be made on: {get_flights(stair)[3].Label} left"
                self.assertIn(missing, stair.GeometryStatus)
                self.assertEqual(self._loose_steps(stair), expected)

    def test_steps_beside_a_missing_housed_board_are_named(self):
        stringers = import_module("stairdesigner.object_stringers")
        make_board = stringers.make_housed_stringer_shape
        calls = itertools.count()

        def without_the_first(*args, **kwargs):
            if next(calls):
                return make_board(*args, **kwargs)
            raise ValueError("no board")

        with patch.object(stringers, "make_housed_stringer_shape", without_the_first):
            stair = self._turning_stair(self._both_stringers("Housed stringer"))
        steps = [part for part in stair.StepsGroup.Group if part.StairDesignerRole == "Tread"]
        self.assertEqual(self._loose_steps(stair), {"left": [str(part.Index) for part in steps]})
        stair.Proxy.rebuild(stair)
        self.assertEqual(self._loose_steps(stair), {})

    def test_steps_are_not_called_loose_without_reason(self):
        housed = self._both_stringers("Housed stringer")
        notched = self._both_stringers("Notched stringer")
        # One side may be left without a board, as against a wall.
        one_sided = {**housed, "LeftStringerType": "None"}
        for flights, settings in (
            ((housed,), {}),
            ((notched,), {}),
            ((one_sided,), {}),
            ((one_sided, one_sided), {}),
            ((self._both_stringers("None"),) * 2, {}),
            ((housed, {**housed, "TurnType": "Herse balancing"}), {}),
            ((notched, {**notched, "TurnType": "Herse balancing"}), {}),
            ((housed, {**housed, "TurnType": "Landing"}), {}),
            ((notched, {**notched, "TurnType": "Landing"}), {}),
            ((housed,) * 3, {"NumberOfSteps": 30, "FloorHeight": 5400.0}),
            (({**housed, "FlightType": "Circular"},), {}),
            (({**notched, "FlightType": "Circular"},), {}),
            (({**notched, **self._RAILS},), {"StringerJoinery": False}),
            # At a turned exit no board reaches the last steps' inner ends: no
            # board is missing there.
            (({**housed, "ExitDirection": "To left"},), {}),
            (({**notched, "ExitDirection": "To left"},), {}),
            (({}, {}), {"StairType": "Concrete", "StepsEnabled": True}),
        ):
            with self.subTest(flights=flights, settings=settings):
                stair = self._turning_stair(*flights, **settings)
                self.assertNotIn("nothing holds", stair.GeometryStatus)

    def test_a_side_cut_away_at_a_sharp_corner_has_no_board(self):
        # Along one side of the landing the flight behind it starts before the
        # landing itself does.
        boards = self._both_stringers("Notched stringer")
        stair = self._turning_stair(
            boards,
            {
                **boards,
                "FlightType": "Straight landing",
                "Angle": 120.0,
                "EntryDirection": "From left",
                "ExitDirection": "Straight",
                "LeftLength": 1000.0,
                "RightLength": 1000.0,
            },
            boards,
            FlightLength=1890.0,
            FloorHeight=2720.0,
            NumberOfSteps=16,
        )
        # Every other side has its board.
        (left_out,) = (
            f"Flight {flight} {side.lower()}"
            for flight, side in itertools.product((1, 2, 3), ("Left", "Right"))
            if any(board.Shape.isNull() for board in self._boards_of(stair, flight, side))
        )
        self.assertEqual(left_out, "Flight 2 left")
        self.assertRegex(
            stair.GeometryStatus, f"; no board could be made on: {left_out}(;|$)"
        )
        self._assert_treads_carried(stair)
        self._assert_no_part_overlaps(stair)

    def test_flights_side_by_side_share_one_landing(self):
        for turn, stringer_type, gap, depth in (
            ("Left", "Housed stringer", 100.0, 900.0),
            ("Right", "Housed stringer", 100.0, 1100.0),
            ("Left", "Housed stringer", 500.0, 1200.0),
            ("Left", "None", 100.0, 700.0),
            ("Left", "Notched stringer", 100.0, 900.0),
        ):
            with self.subTest(turn=turn, stringers=stringer_type, gap=gap, depth=depth):
                stair = self._stair_over_a_landing(
                    (turn, turn), 1800.0 + gap, depth, self._both_stringers(stringer_type)
                )
                treads = self._steps_by_index(stair, "Tread")
                landing = treads[8].BoundBox
                self.assertAlmostEqual(landing.ZMax, 8 * 170.0, places=3)
                self.assertAlmostEqual(landing.XMax, 1890.0 + depth, delta=60.0)
                # The upper flight lies beside the lower one and is as wide.
                low, high = treads[3].BoundBox, treads[12].BoundBox
                between = high.YMin - low.YMax if turn == "Left" else low.YMin - high.YMax
                self.assertAlmostEqual(between, gap, delta=45.0)
                self.assertAlmostEqual(low.YLength, high.YLength, places=3)
                self.assertAlmostEqual(low.XLength, high.XLength, places=3)
                self._assert_no_part_overlaps(stair)
                if stringer_type != "None":
                    self._assert_treads_carried(stair)

    @staticmethod
    def _stair_outline(stair):
        """The plan of a stair with a straight landing, its corners filled."""

        flights = get_flights(stair)
        return make_tangent_stair_footprint(
            _flight_path_specs(flights),
            [str(flight.TurnType) for flight in flights[1:]],
            flights[0].StartAngle.Value,
            flights[-1].EndAngle.Value,
        )

    def _uncovered_floor(self, stair):
        """What no finished tread covers of the stair's outline, in mm2."""

        steps = []
        for tread in self._steps_by_index(stair, "Tread").values():
            middle = (tread.BoundBox.ZMin + tread.BoundBox.ZMax) / 2.0
            for wire in tread.slice(FreeCAD.Vector(0.0, 0.0, 1.0), middle):
                face = Part.Face(wire)
                face.translate(FreeCAD.Vector(0.0, 0.0, -middle))
                steps.append(face)
        return self._stair_outline(stair).cut(steps).Area

    def test_steps_beside_a_landing_fill_a_mitred_corner_once(self):
        tangent = import_module("stairdesigner.geometry_tangent")
        flight, landing = ("Straight", "Straight landing")
        for angle, rotation, widths, turn in itertools.product(
            (45.0, 60.0, 90.0, 120.0, 135.0),
            ("Left", "Right"),
            ((900.0, 900.0), (1000.0, 800.0)),
            ("Landing", "Herse balancing"),
        ):
            with self.subTest(angle=angle, rotation=rotation, widths=widths, turn=turn):
                first, second = widths
                specs = (
                    (flight, 1890.0, first, 0.0, "Left"),
                    (flight, 1890.0, second, angle, rotation),
                    (landing, 1000.0, second, 90.0, "Left", "Straight", "Straight"),
                    (flight, 1890.0, second, 0.0, "Left"),
                )
                turns = [turn, "Landing", "Landing"]
                outline = make_tangent_stair_footprint(specs, turns)
                # The landing goes straight on: flights alone have this outline.
                heading = angle if rotation == "Left" else -angle
                plain = make_stair_footprint(((1890.0, first, 0.0), (4780.0, second, heading)))
                self.assertAlmostEqual(
                    outline.Area, 1890.0 * first + 4780.0 * second, delta=1.0
                )
                self.assertLess(outline.cut(plain).Area + plain.cut(outline).Area, 1.0)

                sections, _going = tangent.tangent_flight_sections(specs, 16, 1.0, turns)
                sections = fit_tangent_sections_to_footprint(sections, outline)
                steps = tangent_tread_faces(sections, specs, turns)
                self.assertEqual(len(steps), len(sections) - 1)
                self.assertAlmostEqual(
                    sum(step.Area for step in steps), outline.Area, delta=1.0
                )
                self.assertLess(outline.cut(steps).Area, 1.0)

    def test_a_short_flight_between_corners_keeps_its_steps(self):
        # The mitres of the two corners cross on its inside.
        for length in (60.0, 300.0, 800.0):
            for angle in (60.0, 90.0):
                with self.subTest(length=length, angle=angle):
                    specs = (
                        ("Straight", 1890.0, 900.0, 0.0, "Left"),
                        ("Straight", length, 900.0, angle, "Left"),
                        ("Straight", 1890.0, 900.0, angle, "Left"),
                        ("Straight landing", 1000.0, 900.0, 90.0, "Left", "Straight", "Straight"),
                    )
                    outline = make_tangent_stair_footprint(specs, ["Landing"] * 3)
                    self.assertEqual(len(outline.Faces), 1)
                    for x, y in ((1000.0, 100.0), (1800.0, 440.0), (2000.0, 100.0)):
                        self.assertTrue(
                            outline.isInside(FreeCAD.Vector(x, y, 0.0), 1e-3, True)
                        )

    def test_corner_steps_cover_the_corner_on_a_stair_with_a_landing(self):
        landing = {"FlightType": "Straight landing", "LeftLength": 1000.0}
        bare = self._both_stringers("None")
        for turn, angle, flights in (
            ("Landing", 90.0, lambda corner: ({}, corner, landing, {})),
            ("Herse balancing", 90.0, lambda corner: ({}, corner, landing, {})),
            ("Landing", 60.0, lambda corner: ({}, corner, landing, {})),
            ("Herse balancing", 45.0, lambda corner: ({}, corner, landing, {})),
            ("Herse balancing", 120.0, lambda corner: ({}, corner, landing, {})),
            ("Landing", 120.0, lambda corner: ({"Width": 1000.0}, corner, landing, {})),
            # The landing first, and the corner behind the last landing.
            ("Landing", 90.0, lambda corner: (landing, {}, corner)),
            ("Herse balancing", 90.0, lambda corner: ({}, landing, {}, corner)),
        ):
            for stair_type in ("Wood", "Concrete"):
                with self.subTest(turn=turn, angle=angle, stair_type=stair_type):
                    corner = {"TurnType": turn, "Angle": angle}
                    parts = [{**bare, **values} for values in flights(corner)]
                    if stair_type == "Concrete" and parts[0].get("FlightType"):
                        # A landing on the floor has no concrete.
                        continue
                    stair = self._turning_stair(*parts, StairType=stair_type)
                    self.assertNotIn("outline open", stair.GeometryStatus)
                    if stair_type == "Wood":
                        self.assertLess(self._uncovered_floor(stair), 100.0)
                        for tread in self._steps_by_index(stair, "Tread").values():
                            self.assertEqual(len(tread.Solids), 1)
                        continue
                    # Seen from above the concrete reaches into every corner.
                    outline = self._stair_outline(stair)
                    for vertex, x, y in itertools.product(
                        outline.OuterWire.Vertexes, (-60.0, 60.0), (-60.0, 60.0)
                    ):
                        foot = vertex.Point + FreeCAD.Vector(x, y, 0.0)
                        if outline.isInside(foot, 1e-3, False):
                            column = Part.makeLine(foot, foot + FreeCAD.Vector(0.0, 0.0, 4000.0))
                            self.assertLess(
                                stair.ConcreteGeometry.Shape.distToShape(column)[0], 1e-6
                            )

    def test_a_riser_beside_a_narrower_landing_stays_between_its_posts(self):
        landing = self._landing_flight("Straight", "Straight", "Housed stringer", width=700.0)
        flight = {**self._both_stringers("Housed stringer"), **self._RAILS}
        stair = self._turning_stair(flight, {**landing, **self._RAILS}, flight, RisersEnabled=True)
        self.assertEqual(stair.GeometryStatus, "Multi-flight stair with landing")
        treads = self._steps_by_index(stair, "Tread")
        level = max(treads, key=lambda index: treads[index].BoundBox.XLength)
        for index, riser in self._steps_by_index(stair, "Riser").items():
            with self.subTest(riser=index):
                self.assertEqual(len(riser.Solids), 1)
                if index in (level, level + 1):
                    self.assertLess(riser.BoundBox.YLength, 700.0 + 1e-3)

    def test_a_riser_ends_with_its_step_where_another_flight_runs_on(self):
        landing = {
            "FlightType": "Straight landing",
            "LeftLength": 1000.0,
            "EntryDirection": "Straight",
            "ExitDirection": "Straight",
        }
        beside = {
            "FlightType": "Straight landing",
            "EntryDirection": "From left",
            "ExitDirection": "To left",
        }
        for name, flights in (
            # Two flights on one side of a landing, touching or nearly so.
            ("no gap", ({}, {**beside, "LeftLength": 1800.0}, {})),
            ("10 mm", ({}, {**beside, "LeftLength": 1810.0}, {})),
            # Past the inner corner the riser lines run into the other flight.
            ("120 left", ({}, {"Angle": 120.0}, landing, {})),
            ("120 landing", ({}, {"Angle": 120.0, "TurnType": "Landing"}, landing, {})),
        ):
            for kind in ("Housed stringer", "Notched stringer"):
                with self.subTest(name=name, kind=kind):
                    board = self._both_stringers(kind)
                    stair = self._turning_stair(
                        *({**board, **values} for values in flights), RisersEnabled=True
                    )
                    treads = self._steps_by_index(stair, "Tread")
                    risers = self._steps_by_index(stair, "Riser")
                    for index, riser in risers.items():
                        above, below = treads.get(index), treads.get(index - 1)
                        near = [step for step in (above, below) if step is not None]
                        reach = near[0].fuse(near[1:]) if near[1:] else near[0]
                        # Seen from above no riser stands out past its steps.
                        plan = riser.BoundBox
                        self.assertTrue(near)
                        box = reach.BoundBox
                        self.assertGreater(plan.XMin, box.XMin - 1.0)
                        self.assertLess(plan.XMax, box.XMax + 1.0)
                        self.assertGreater(plan.YMin, box.YMin - 1.0)
                        self.assertLess(plan.YMax, box.YMax + 1.0)
                    # Nor does a nosing reach over the steps of another flight.
                    for one, other in itertools.combinations(sorted(treads), 2):
                        if other - one < 2:
                            continue
                        first, second = treads[one].copy(), treads[other].copy()
                        first.translate(FreeCAD.Vector(0, 0, -first.BoundBox.ZMin))
                        second.translate(FreeCAD.Vector(0, 0, -second.BoundBox.ZMin))
                        area = first.common(second).Volume / first.BoundBox.ZLength
                        self.assertLess(area, 4000.0, (one, other))

    def test_a_riser_beside_a_landing_at_an_angle_is_as_long_as_its_step(self):
        for angle in (45.0, 60.0):
            for exit_ in ("Straight", "To left", "To right"):
                with self.subTest(angle=angle, exit=exit_):
                    stair = self._turning_stair(
                        {},
                        {
                            "FlightType": "Straight landing",
                            "LeftLength": 1200.0,
                            "Angle": angle,
                            "EntryDirection": "From left",
                            "ExitDirection": exit_,
                        },
                        {},
                        RisersEnabled=True,
                    )
                    for index, riser in self._steps_by_index(stair, "Riser").items():
                        points = [vertex.Point for vertex in riser.Vertexes]
                        length = max(
                            math.dist(one[:2], other[:2])
                            for one, other in itertools.combinations(points, 2)
                        )
                        self.assertLess(length, 950.0, index)

    def test_a_check_of_the_floor_that_fails_stops_no_stair(self):
        plan = import_module("stairdesigner.geometry_plan")
        for error in (Part.OCCError, FreeCAD.Base.CADKernelError, ValueError):

            class Outline:
                Area = 1000.0

                def cut(self, faces):
                    raise error("no result")

            with self.subTest(error=error.__name__):
                step = Part.makePlane(20.0, 30.0)
                with patch.object(FreeCAD, "Console") as console:
                    self.assertAlmostEqual(plan.uncovered_area([step], Outline()), 400.0)
                console.PrintWarning.assert_called_once()

    def test_a_slanted_start_or_end_beside_a_landing_has_a_whole_floor(self):
        landing = {"FlightType": "Straight landing", "LeftLength": 1300.0}
        for first, last in (({"StartAngle": 15.0}, {}), ({}, {"EndAngle": 15.0})):
            with self.subTest(first=first, last=last):
                stair = self._turning_stair(first, landing, last)
                self.assertLess(self._uncovered_floor(stair), 1.0)
                self.assertNotIn("outline open", stair.GeometryStatus)

    def test_a_landing_at_an_angle_meets_a_round_flight_without_a_gap(self):
        landing = {"FlightType": "Straight landing", "LeftLength": 1000.0, "Angle": 120.0}
        for entry in ("Straight", "From left"):
            with self.subTest(entry=entry):
                stair = self._turning_stair(
                    {**self._CIRCULAR_FLIGHT, "Angle": 90.0},
                    {**landing, "EntryDirection": entry, "ExitDirection": "Straight"},
                )
                self.assertLess(self._uncovered_floor(stair), 1.0)
                self.assertNotIn("outline open", stair.GeometryStatus)

    def test_an_open_floor_is_named_in_the_status(self):
        def half_a_step(*args):
            faces = tangent_tread_faces(*args)
            box = faces[2].BoundBox
            faces[2] = faces[2].common(
                Part.makePlane(box.XLength / 2.0, box.YLength, FreeCAD.Vector(box.XMin, box.YMin, 0.0))
            ).Faces[0]
            return faces

        landing = {"FlightType": "Straight landing", "LeftLength": 1000.0}
        with patch(
            "stairdesigner.object_stair_base.tangent_tread_faces", side_effect=half_a_step
        ):
            stair = self._turning_stair({}, landing, {})
            self.assertIn("outline open", stair.GeometryStatus)
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.assertNotIn("outline open", stair.GeometryStatus)

    def _stair_with_a_length_formula(self, sides=("LeftLength",), index=0):
        """A stair as in an older document: the sides of a flight differ for
        the turn at the landing, and formulas set ``sides``."""

        stair = self._stair_over_a_landing()
        flight = get_flights(stair)[index]
        flight.Proxy._updating = True
        flight.LeftLength = 1440.0
        flight.RightLength = 2340.0
        for side in sides:
            flight.setExpression(side, f"{getattr(flight, side).Value} mm")
        self.document.recompute()
        flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        return stair, flight

    def test_a_length_formula_beside_a_landing_keeps_the_sides_apart(self):
        for name, change, lengths in (
            (
                "flight's width",
                lambda flights: setattr(flights[0], "Width", 950.0),
                (1440.0, 2340.0),
            ),
            (
                "landing's depth",
                lambda flights: setattr(flights[1], "Width", 1100.0),
                (1440.0, 2540.0),
            ),
            (
                "landing's depth, doubled",
                lambda flights: setattr(flights[1], "Width", 1800.0),
                (1440.0, 3240.0),
            ),
            (
                "turn at the landing",
                lambda flights: setattr(flights[1], "Rotation", "Right"),
                (1440.0, 540.0),
            ),
            (
                "formula",
                lambda flights: flights[0].setExpression("LeftLength", "2100 mm"),
                (2100.0, 3000.0),
            ),
        ):
            with self.subTest(changed=name):
                stair, first = self._stair_with_a_length_formula()
                change(get_flights(stair))
                self.document.recompute()
                self.assertEqual((first.LeftLength.Value, first.RightLength.Value), lengths)

    def test_a_length_formula_that_fails_does_not_stop_the_stair(self):
        for prop, value in (("Width", 950.0), ("FlightType", "Straight landing")):
            with self.subTest(changed=prop):
                stair, flight = self._stair_with_a_length_formula(
                    ("LeftLength", "RightLength"), index=2
                )
                sheet = self.document.addObject("Spreadsheet::Sheet", "Spreadsheet")
                sheet.set("A1", "1440 mm")
                self.document.recompute()
                flight.setExpression("LeftLength", f"{sheet.Name}.A1")
                self.document.recompute()
                # No length any more.
                sheet.set("A1", "none")
                sheet.recompute()
                with patch.object(stair.Proxy, "rebuild", wraps=stair.Proxy.rebuild) as rebuild:
                    setattr(flight, prop, value)
                self.assertEqual(rebuild.call_count, 1)
                changed = getattr(flight, prop)
                self.assertEqual(getattr(changed, "Value", changed), value)
                self.assertEqual(
                    (flight.LeftLength.Value, flight.RightLength.Value), (1440.0, 2340.0)
                )
                landing = get_flights(stair)[1]
                self.assertAlmostEqual(
                    landing.RightLength.Value - landing.LeftLength.Value,
                    flight_side_length_difference(stair, landing),
                )

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_the_panel_keeps_the_sides_with_a_length_formula_apart(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair, first = self._stair_with_a_length_formula()
        panel = StairDesignerTaskPanel(stair)
        try:
            for index, name, value, right in (
                (0, "width", 950.0, 2340.0),
                (1, "width", 1800.0, 3240.0),
                (1, "width", 900.0, 2340.0),
                (1, "angle", 60.0, None),
                (1, "angle", 90.0, 2340.0),
                (1, "flight_type", "Straight", 2340.0),
                (1, "flight_type", "Straight landing", 2340.0),
            ):
                editor = panel.flight_editors[index][name]
                if name == "flight_type":
                    panel._select_data(editor, value)
                else:
                    editor.setValue(value)
                panel._regenerate()
                self.document.recompute()
                self.assertEqual(first.LeftLength.Value, 1440.0)
                if right is not None:
                    # The panel's editors have two decimals.
                    self.assertAlmostEqual(
                        first.RightLength.Value, right, delta=0.011, msg=f"{name} {value}"
                    )
        finally:
            panel.reject()

    @unittest.skipUnless(FreeCAD.GuiUp, "Requires the GUI")
    def test_a_flight_made_a_landing_in_the_panel_keeps_the_turns(self):
        from stairdesigner.taskpanel import StairDesignerTaskPanel

        stair = make_stair(floor_height=2720.0, flight_length=1890.0, width=900.0, steps=16)
        resize_flights(stair, 3, length=1890.0, width=900.0, rotations=("Left", "Right"))
        landing = get_flights(stair)[1]
        panel = StairDesignerTaskPanel(stair)
        try:
            panel._select_data(panel.flight_editors[1]["flight_type"], "Straight landing")
            panel._regenerate()
            self.assertEqual(str(landing.FlightType), "Straight landing")
            self.assertEqual(str(landing.EntryDirection), "From left")
            self.assertEqual(str(landing.ExitDirection), "To right")
            for index, length in enumerate((1890.0, 2000.0, 1890.0)):
                panel.flight_editors[index]["left_length"].setValue(length)
            panel._regenerate()
            for flight, length in zip(get_flights(stair), (1890.0, 2000.0, 1890.0)):
                self.assertAlmostEqual(flight.LeftLength.Value, length)
                self.assertAlmostEqual(flight.RightLength.Value, length)
            # Turned otherwise, the sides differ as at any corner.
            panel.flight_editors[1]["angle"].setValue(60.0)
            panel._regenerate()
            for flight in get_flights(stair):
                self.assertGreater(abs(flight.RightLength.Value - flight.LeftLength.Value), 300.0)
                self.assertAlmostEqual(
                    flight.RightLength.Value - flight.LeftLength.Value,
                    flight_side_length_difference(stair, flight),
                    # The panel's editors have two decimals.
                    delta=0.011,
                )
            panel.flight_editors[1]["angle"].setValue(90.0)
            panel._regenerate()
            for flight in get_flights(stair):
                self.assertAlmostEqual(flight.LeftLength.Value, flight.RightLength.Value)
            panel._select_data(panel.flight_editors[1]["flight_type"], "Straight")
            panel._regenerate()
            self.assertEqual(str(landing.EntryDirection), "Straight")
            self.assertEqual(str(landing.ExitDirection), "Straight")
        finally:
            panel.reject()

    def test_boards_run_on_under_the_landing_beside_them(self):
        for name, stringer_type, settings in (
            ("housed", "Housed stringer", {}),
            ("notched", "Notched stringer", {}),
            ("notched, no risers", "Notched stringer", {"RisersEnabled": False}),
        ):
            with self.subTest(stair=name):
                stair = self._stair_over_a_landing(
                    each=self._both_stringers(stringer_type), **settings
                )
                landing = self._steps_by_index(stair, "Tread")[8].BoundBox
                # The outer boards reach the landing's far edge.
                for flight in (1, 3):
                    (board,) = self._boards_of(stair, flight, "Right")
                    self.assertGreater(board.Shape.BoundBox.XMax, landing.XMax - 40.0)
                self._assert_treads_carried(stair)
                self._assert_no_part_overlaps(stair)
                if stringer_type == "Housed stringer":
                    continue
                # Between the flights the landing has no board of its own: it
                # lies on their inner boards.
                self.assertEqual(self._boards_of(stair, 2, "Left"), [])
                for flight in (1, 3):
                    (board,) = self._boards_of(stair, flight, "Left")
                    self.assertGreater(board.Shape.BoundBox.XMax, 1890.0 + 40.0)
                # No board stands over the landing before the next step.
                above = Part.makeBox(
                    1000.0,
                    landing.YLength + 200.0,
                    1000.0,
                    FreeCAD.Vector(landing.XMin + 100.0, landing.YMin - 100.0, landing.ZMax + 0.1),
                )
                for board in stair.StringersGroup.Group:
                    self.assertLess(board.Shape.common(above).Volume, 1.0, board.Label)

    def test_a_landing_turned_one_way_and_back_has_boards_at_its_edges(self):
        # The flights end at opposite edges of the landing, which is 1000 mm
        # long: 100 mm of either edge are left beside the flight there, less
        # than a board needs.
        stair = self._stair_over_a_landing(
            ("Left", "Right"),
            1000.0,
            each={**self._both_stringers("Housed stringer"), "LeftHandrailEnabled": True},
        )
        treads = self._steps_by_index(stair, "Tread")
        self.assertGreater(treads[12].BoundBox.XMin, treads[8].BoundBox.XMax)
        for side in ("Left", "Right"):
            self.assertEqual(self._boards_of(stair, 2, side), [])
        self._assert_treads_carried(stair)
        self._assert_no_part_overlaps(stair)

    def test_a_landing_keeps_the_flights_beside_it_as_long_as_their_middles(self):
        stair = make_stair(floor_height=2720.0, flight_length=1890.0, width=900.0, steps=16)
        resize_flights(stair, 3, length=1890.0, width=900.0)
        first, landing, last = get_flights(stair)
        landing.FlightType = "Straight landing"
        first.LeftLength = 1890.0
        landing.LeftLength = 2000.0
        last.LeftLength = 1890.0
        self.assertEqual(
            [flight.RightLength.Value for flight in (first, landing, last)],
            [1890.0, 2000.0, 1890.0],
        )
        for index, going in enumerate(stair.WalkingLineGoings):
            if index != 7:
                self.assertAlmostEqual(going, 270.0, delta=3.0)

    def _opened_again(self, filename, name):
        """The stair of the document opened from ``filename``, and the
        messages that gave."""

        FreeCAD.closeDocument(self.document.Name)
        with patch.object(FreeCAD, "Console") as console:
            self.document = FreeCAD.openDocument(filename)
        return self.document.getObject(name), [
            call[0][0] for call in console.PrintMessage.call_args_list
        ]

    def test_lengths_beside_a_landing_not_met_square_stay_on_opening(self):
        for name, length, exit_ in (
            ("shorter than a flight is wide", 700.0, "Straight"),
            ("no room for two flights on one side", 1500.0, "To left"),
        ):
            with self.subTest(landing=name):
                stair = self._stair_over_a_landing(length=length)
                flights = get_flights(stair)
                flights[1].ExitDirection = exit_
                lengths = [(1440.0, 2340.0), (length - 450.0, length + 450.0), (1440.0, 2340.0)]
                for flight, (left, right) in zip(flights, lengths):
                    flight.Proxy._updating = True
                    flight.LeftLength = left
                    flight.RightLength = right
                    flight.Proxy._updating = False
                stair_name = stair.Name
                with tempfile.TemporaryDirectory() as directory:
                    filename = os.path.join(directory, "landing.FCStd")
                    self.document.saveAs(filename)
                    stair, messages = self._opened_again(filename, stair_name)
                    self.assertEqual(messages, [])
                    self.assertEqual(
                        [
                            (flight.LeftLength.Value, flight.RightLength.Value)
                            for flight in get_flights(stair)
                        ],
                        lengths,
                    )

    def test_lengths_beside_a_landing_of_an_older_document_are_linked(self):
        # Those differed by the widths of the flights around the turn.
        stair = self._stair_over_a_landing()
        first, landing, last = get_flights(stair)
        lengths = ((first, 1440.0, 2340.0), (landing, 1000.0, 2800.0), (last, 1440.0, 2340.0))
        for flight, left, right in lengths:
            flight.Proxy._updating = True
            flight.LeftLength = left
            flight.RightLength = right
            flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        treads = {
            index: tread.BoundBox for index, tread in self._steps_by_index(stair, "Tread").items()
        }
        name = stair.Name
        stair.Label = "Stair to the attic"
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "landing.FCStd")
            self.document.saveAs(filename)
            for reported in (1, 0):
                stair, messages = self._opened_again(filename, name)
                self.assertEqual(len(messages), reported)
                for message in messages:
                    self.assertIn("Stair to the attic", message)
                self.assertEqual(
                    [
                        (flight.LeftLength.Value, flight.RightLength.Value)
                        for flight in get_flights(stair)
                    ],
                    [(1890.0, 1890.0), (1900.0, 1900.0), (1890.0, 1890.0)],
                )
                for flight in get_flights(stair):
                    self.assertNotIn("Touched", flight.State)
                self.document.save()
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            self.document.recompute()
            for index, tread in self._steps_by_index(stair, "Tread").items():
                for bound in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
                    self.assertAlmostEqual(
                        getattr(tread.BoundBox, bound),
                        getattr(treads[index], bound),
                        places=3,
                        msg=f"step {index} {bound}",
                    )

    def test_lengths_beside_a_landing_with_a_formula_stay_on_opening(self):
        # The formula puts its length back: linked to it, the stair would
        # get shorter.
        stair = self._stair_over_a_landing()
        lengths = [(1440.0, 2340.0), (1000.0, 2800.0), (1440.0, 2340.0)]
        for flight, (left, right) in zip(get_flights(stair), lengths):
            flight.Proxy._updating = True
            flight.LeftLength = left
            flight.RightLength = right
            if flight == get_flights(stair)[0]:
                flight.setExpression("LeftLength", "1440 mm")
            flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.document.recompute()
        treads = {
            index: tread.BoundBox for index, tread in self._steps_by_index(stair, "Tread").items()
        }
        name = stair.Name
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "landing.FCStd")
            self.document.saveAs(filename)
            stair, messages = self._opened_again(filename, name)
            self.assertEqual(messages, [])
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            self.document.recompute(None, True)
            self.assertEqual(
                [path for path, *_ in get_flights(stair)[0].ExpressionEngine], ["LeftLength"]
            )
            self.assertEqual(
                [
                    (flight.LeftLength.Value, flight.RightLength.Value)
                    for flight in get_flights(stair)
                ],
                lengths,
            )
            for index, tread in self._steps_by_index(stair, "Tread").items():
                for bound in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
                    self.assertAlmostEqual(
                        getattr(tread.BoundBox, bound),
                        getattr(treads[index], bound),
                        places=3,
                        msg=f"step {index} {bound}",
                    )

    def test_a_concrete_stair_begins_with_a_landing_on_the_floor(self):
        landing = self._landing_flight("Straight", "Straight", "None", width=900.0)
        for steps in (False, True):
            with self.subTest(steps=steps):
                stair = self._turning_stair(
                    landing, {}, StairType="Concrete", StepsEnabled=steps
                )
                shape = stair.ConcreteGeometry.Shape
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                self.assertAlmostEqual(shape.BoundBox.XMin, 1200.0, delta=1e-3)
                self.assertAlmostEqual(shape.BoundBox.ZMin, 0.0, delta=1e-3)

        # Behind the landing the flight is cast as it is without one.
        from stairdesigner.geometry_core import assign_section_elevations

        tangent = import_module("stairdesigner.geometry_tangent")
        flight = ("Straight", 2700.0, 900.0, 0.0, "Left")
        level = ("Straight landing", 1200.0, 900.0, 90.0, "Left", "Straight", "Straight")
        cast = []
        for specs, count in (((flight,), 14), ((level, flight), 15)):
            sections, _going = tangent.tangent_flight_sections(specs, count, 1.0)
            outline = make_tangent_stair_footprint(specs)
            steps = tangent_tread_faces(sections, specs)
            # The landing lies on the floor: the first riser stands behind it.
            tops = [180.0 * max(rise + 1 - len(specs), 0) for rise in range(17)]
            sections = assign_section_elevations(sections, tops)
            cast.append(make_balanced_concrete_shape(sections, outline, 180.0, 150.0, steps))
        self.assertAlmostEqual(cast[0].Volume, cast[1].Volume, delta=1e3)

    def _landing_flight(self, entry, exit_, stringers, width=1000.0, length=1200.0, **more):
        return {
            **self._both_stringers(stringers),
            "FlightType": "Straight landing",
            "EntryDirection": entry,
            "ExitDirection": exit_,
            "Width": width,
            "LeftLength": length,
            "RightLength": length,
            **more,
        }

    def _assert_boards_along_edges(self, stair, tenon=0.0):
        """Each board of a straight stair turning square lies along an axis,
        but for a ``tenon`` across, into a newel beside it."""

        for board in stair.StringersGroup.Group:
            box = board.Shape.BoundBox
            self.assertLess(min(box.XLength, box.YLength), 41.0 + tenon, board.Label)

    def test_two_landings_in_a_row_meet_square(self):
        joinery = import_module("stairdesigner.geometry_joinery")
        # The path crosses each of them askew: no flight beside the edge
        # between the two says how that one lies.
        for stringers, first, second in (
            ("Housed stringer", ("From left", "Straight"), ("Straight", "To left")),
            ("Housed stringer", ("From left", "Straight"), ("From left", "Straight")),
            ("Housed stringer", ("Straight", "To left"), ("Straight", "To left")),
            ("Notched stringer", ("From left", "Straight"), ("Straight", "To left")),
            # A newel ends the first one's inner board at the edge.
            ("Notched stringer", ("Straight", "Straight"), ("From left", "Straight")),
        ):
            with self.subTest(stringers=stringers, first=first, second=second):
                each = self._both_stringers(stringers)
                if first == ("Straight", "Straight"):
                    each.update(LeftHandrailEnabled=True, RightHandrailEnabled=True)
                stair = self._turning_stair(
                    each,
                    {**self._landing_flight(*first, stringers), **each},
                    {**self._landing_flight(*second, stringers), **each},
                    each,
                    FlightLength=1890.0,
                    FloorHeight=2720.0,
                    NumberOfSteps=16,
                )
                newels = bool(each.get("LeftHandrailEnabled"))
                self._assert_boards_along_edges(
                    stair, joinery.TENON_MAXIMUM_DEPTH if newels else 0.0
                )
                if newels:
                    # The 200 mm beside that newel lie between two of them.
                    self.assertEqual(self._boards_of(stair, 3, "Left"), [])
                self._assert_treads_carried(stair)
                self._assert_no_part_overlaps(stair)

    def _assert_boards_above(self, stair, index):
        """The boards along the edges of a step stand above its top, all the
        way to the corners. Where two meet, one of them may be cut back."""

        step = self._steps_by_index(stair, "Tread")[index].BoundBox
        boards = stair.StringersGroup.Group
        checked = 0
        for board in boards:
            box = board.Shape.BoundBox
            along, across = ("X", "Y") if box.XLength > box.YLength else ("Y", "X")
            gap = max(
                getattr(box, f"{across}Min") - getattr(step, f"{across}Max"),
                getattr(step, f"{across}Min") - getattr(box, f"{across}Max"),
            )
            start = max(getattr(box, f"{along}Min"), getattr(step, f"{along}Min")) + 1.0
            end = min(getattr(box, f"{along}Max"), getattr(step, f"{along}Max")) - 1.0
            if gap > 1.0 or end - start < 100.0:
                continue
            for number in range(41):
                place = start + (end - start) * number / 40.0
                corner = FreeCAD.Vector(box.XMin, box.YMin, 0.0)
                setattr(corner, along.lower(), place)
                size = {"X": box.XLength, "Y": box.YLength, along: 0.5}
                column = Part.makeBox(size["X"], size["Y"], 5000.0, corner)
                met = [other.Shape.common(column) for other in boards]
                tops = [part.BoundBox.ZMax for part in met if part.Volume > 1.0]
                where = f"{board.Label} at {along} {place:.0f}"
                if not tops:  # a newel stands there, or a board has a gap
                    self.assertTrue(stair.HandrailsGroup, where)
                    continue
                checked += 1
                self.assertGreater(max(tops), step.ZMax, where)
        self.assertGreater(checked, 40)

    def test_boards_stand_above_both_of_two_landings_in_a_row(self):
        in_line, from_left = ("Straight", "Straight"), ("From left", "Straight")
        rails = {"LeftHandrailEnabled": True, "RightHandrailEnabled": True}
        upper = {"StringerCornerBlock": "Upper board"}
        for first, second, each, settings in (
            (in_line, from_left, {}, {}),
            (in_line, from_left, {}, upper),
            (in_line, from_left, rails, {}),
            (in_line, ("From left", "To right"), {}, {}),
            (from_left, from_left, {}, {}),
            (from_left, ("From right", "Straight"), {}, {}),
            (("Straight", "To left"), in_line, {}, {}),
        ):
            with self.subTest(first=first, second=second, each=each, settings=settings):
                each = {**self._both_stringers("Housed stringer"), **each}
                stair = self._turning_stair(
                    each,
                    {**self._landing_flight(*first, "Housed stringer"), **each},
                    {**self._landing_flight(*second, "Housed stringer"), **each},
                    each,
                    FlightLength=1890.0,
                    FloorHeight=2720.0,
                    NumberOfSteps=16,
                    **settings,
                )
                self._assert_boards_above(stair, 8)
                self._assert_boards_above(stair, 9)

    def test_a_stair_begins_on_a_landing_entered_from_a_side(self):
        for stringers in ("Housed stringer", "Notched stringer"):
            for turn in ("left", "right"):
                with self.subTest(stringers=stringers, turn=turn):
                    each = self._both_stringers(stringers)
                    stair = self._turning_stair(
                        self._landing_flight(f"From {turn}", "Straight", stringers),
                        each,
                        FlightLength=1890.0,
                        FloorHeight=1620.0,
                        NumberOfSteps=9,
                        RisersEnabled=True,
                    )
                    first = self._steps_by_index(stair, "Riser")[1].BoundBox
                    self.assertLess(first.YLength, 20.0)
                    self._assert_boards_along_edges(stair)
                    self._assert_treads_carried(stair)
                    self._assert_no_part_overlaps(stair)

    def test_a_landing_open_at_the_end_is_no_wider_there_than_it_is_long(self):
        tangent = import_module("stairdesigner.geometry_tangent")
        flight = ("Straight", 1890.0, 900.0, 90.0, "Left")

        def landing(entry, exit_):
            return ("Straight landing", 800.0, 1000.0, 90.0, "Left", entry, exit_)

        for end, specs in (
            (0, (landing("From left", "Straight"), flight)),
            (-1, (flight, landing("Straight", "To right"))),
        ):
            with self.subTest(end=end):
                sections, _going = tangent.tangent_flight_sections(specs, 9, 1.0)
                self.assertAlmostEqual(
                    math.dist(sections[end].left, sections[end].right), 800.0, delta=0.1
                )

    def test_a_landing_behind_a_curve_lies_square_to_its_end(self):
        tangent = import_module("stairdesigner.geometry_tangent")
        for exit_ in ("Straight", "To right"):
            with self.subTest(exit=exit_):
                sections, _going = tangent.tangent_flight_sections(
                    (
                        ("Circular", 1050.0, 900.0, 90.0, "Left"),
                        ("Straight landing", 1000.0, 900.0, 90.0, "Left", "Straight", exit_),
                        ("Straight", 1890.0, 900.0, 90.0, "Left"),
                    ),
                    16,
                    1.0,
                )
                edge = next(section for section in sections if section.flight_index == 1)
                self.assertAlmostEqual(edge.tangent[0], 0.0, places=9)
                self.assertAlmostEqual(edge.tangent[1], 1.0, places=9)

    def test_a_short_side_of_a_landing_at_the_end_keeps_its_notched_board(self):
        # Left at a side of its own, it is open there as wide as it is deep:
        # no flight's board reaches the 200 mm beside that.
        notched = self._both_stringers("Notched stringer")
        for length, boards in ((1200.0, 1), (800.0, 0)):
            with self.subTest(length=length):
                stair = self._turning_stair(
                    notched,
                    self._landing_flight("Straight", "To left", "Notched stringer", length=length),
                    FlightLength=1890.0,
                    FloorHeight=1620.0,
                    NumberOfSteps=9,
                )
                self.assertEqual(len(self._boards_of(stair, 2, "Left")), boards)
                self._assert_no_part_overlaps(stair)
                if boards:
                    self._assert_treads_carried(stair)

    def test_a_landing_wider_than_its_flight_has_boards_at_its_own_edges(self):
        housed = self._both_stringers("Housed stringer")
        stair = self._turning_stair(
            housed,
            self._landing_flight("Straight", "To left", "Housed stringer", 1300.0, 1500.0),
            housed,
            FlightLength=1890.0,
            FloorHeight=2720.0,
            NumberOfSteps=16,
        )
        (board,) = self._boards_of(stair, 2, "Right")
        landing = self._steps_by_index(stair, "Tread")[8].BoundBox
        self.assertLess(abs(board.Shape.BoundBox.YMin - landing.YMin), 41.0)
        self._assert_no_part_overlaps(stair)

    def test_a_landing_as_long_as_its_flights_are_wide_has_no_rail_without_length(self):
        # Entered from the left and left to the right: its left side runs
        # along the first flight's end and has no length of its own.
        notched = self._both_stringers("Notched stringer")
        rails = {"LeftHandrailEnabled": True, "RightHandrailEnabled": True}
        stair = self._turning_stair(
            {**notched, "RightHandrailEnabled": True},
            self._landing_flight("From left", "To right", "Notched stringer", 900.0, 900.0, **rails),
            {**notched, "Rotation": "Right"},
            FlightLength=1890.0,
            FloorHeight=2720.0,
            NumberOfSteps=16,
        )
        self._assert_no_part_overlaps(stair)

    def test_linking_the_lengths_beside_a_landing_moves_no_flight(self):
        utils = import_module("stairdesigner.object_utils")
        stair = make_stair(floor_height=2720.0, flight_length=1890.0, width=900.0, steps=16)
        resize_flights(stair, 3, length=1890.0, width=900.0, rotations=("Left", "Right"))
        landing, short, last = get_flights(stair)
        landing.FlightType = "Straight landing"
        for flight, length in ((landing, 900.0), (short, 300.0)):
            flight.Proxy._updating = True
            flight.LeftLength = flight.RightLength = length
            flight.Proxy._updating = False
        self.document.recompute()
        landing.touch()
        # For the corner behind it one side of the short flight would have to
        # be 900 mm longer than the other.
        utils.link_lengths_beside_landings(stair)
        self.assertEqual((short.LeftLength.Value, short.RightLength.Value), (300.0, 300.0))
        self.assertIn("Touched", landing.State)
        self.assertNotIn("Touched", short.State)

    def test_a_landing_turning_at_another_angle_is_built_without_errors(self):
        # Boards square to such a landing do not fit it.
        for angle, turns, width, length, stringer_type in (
            (45.0, ("Left", None), 900.0, 1000.0, "Notched stringer"),
            (30.0, ("Right", None), 900.0, 1000.0, "Notched stringer"),
            (30.0, ("Left", "Left"), 1200.0, 2200.0, "Notched stringer"),
            (60.0, ("Left", None), 1200.0, 1000.0, "Notched stringer"),
            (60.0, ("Left", None), 1200.0, 1000.0, "Housed stringer"),
        ):
            with self.subTest(angle=angle, turns=turns, width=width, stringers=stringer_type):
                each = self._both_stringers(stringer_type)
                first, second = turns
                stair = self._turning_stair(
                    each,
                    {
                        **each,
                        "FlightType": "Straight landing",
                        "Angle": angle,
                        "EntryDirection": f"From {first.lower()}",
                        "ExitDirection": f"To {second.lower()}" if second else "Straight",
                        "Width": width,
                        "LeftLength": length,
                        "RightLength": length,
                    },
                    each,
                    FlightLength=1890.0,
                    FloorHeight=2720.0,
                    NumberOfSteps=16,
                )
                boards = stair.StringersGroup.Group
                self.assertGreaterEqual(len(boards), 5)
                for board in boards:
                    self.assertGreater(board.Shape.Volume, 0.0, board.Label)
                    self.assertLess(board.Shape.BoundBox.DiagonalLength, 6000.0, board.Label)

    def test_only_a_landing_turning_square_is_entered_beside_its_edge(self):
        tangent = import_module("stairdesigner.geometry_tangent")
        for angle, offset in ((90.0, 450.0), (-90.0, 450.0), (89.0, 600.0), (60.0, 600.0)):
            with self.subTest(angle=angle):
                _specs, primitives = tangent._tangent_path_primitives(
                    [
                        ("Straight", 1890.0, 900.0, 0.0, "Left"),
                        ("Straight landing", 2000.0, 1200.0, angle, "Left", "From left", "To left"),
                        ("Straight", 1890.0, 900.0, 90.0, "Left"),
                    ]
                )
                landing = primitives[1]
                inward = sum(
                    (port - corner) * along
                    for port, corner, along in zip(
                        landing["path_start"], landing["face_start"], landing["tangent"]
                    )
                )
                self.assertAlmostEqual(inward, offset)

    def test_flights_on_one_side_of_a_landing_need_room_beside_each_other(self):
        core = import_module("stairdesigner.geometry_core")
        flight = ("Straight", 1890.0, 900.0, 90.0, "Left", "Straight", "Straight")

        def landing(length, *turns):
            return ("Straight landing", length, 1000.0, 90.0, "Left", *turns)

        for square, specs in (
            (True, (flight, landing(1800.0, "From left", "To left"), flight)),
            (False, (flight, landing(1799.0, "From left", "To left"), flight)),
            (True, (flight, landing(900.0, "From left", "To right"), flight)),
            # The stair's own end is open as wide as the landing is deep.
            (True, (landing(1900.0, "From right", "To right"), flight)),
            (False, (landing(1899.0, "From right", "To right"), flight)),
            (True, (landing(800.0, "From left", "Straight"), flight)),
        ):
            with self.subTest(specs=specs):
                self.assertEqual(core.flights_meet_landings_square(specs), square)

    def test_a_landing_shorter_than_a_flight_is_wide_is_not_entered_beside_its_edge(self):
        tangent = import_module("stairdesigner.geometry_tangent")
        for length, offset in ((900.0, 450.0), (899.0, 350.0)):
            with self.subTest(length=length):
                _specs, primitives = tangent._tangent_path_primitives(
                    [
                        ("Straight", 1890.0, 900.0, 0.0, "Left"),
                        ("Straight landing", length, 700.0, 90.0, "Left", "From left", "Straight"),
                        ("Straight", 1890.0, 900.0, 90.0, "Left"),
                    ]
                )
                landing = primitives[1]
                inward = sum(
                    (port - corner) * along
                    for port, corner, along in zip(
                        landing["path_start"], landing["face_start"], landing["tangent"]
                    )
                )
                self.assertAlmostEqual(inward, offset, delta=0.01)

    def test_a_stair_begins_or_ends_square_on_a_turned_landing(self):
        for stringer_type in ("Housed stringer", "Notched stringer"):
            each = self._both_stringers(stringer_type)
            for at_start, turn, depth in (
                (True, "Left", 1100.0),
                (True, "Right", 750.0),
                (False, "Left", 750.0),
            ):
                with self.subTest(stringers=stringer_type, first=at_start, turn=turn):
                    landing = {
                        **each,
                        "Rotation": turn,
                        "FlightType": "Straight landing",
                        "Width": depth,
                        "LeftLength": 1500.0,
                        "RightLength": 1500.0,
                        ("ExitDirection" if at_start else "EntryDirection"): (
                            f"To {turn.lower()}" if at_start else f"From {turn.lower()}"
                        ),
                    }
                    stair = self._turning_stair(
                        *((landing, each) if at_start else (each, landing)),
                        FlightLength=1890.0,
                        FloorHeight=1575.0,
                        NumberOfSteps=9,
                        RisersEnabled=True,
                    )
                    boards = [
                        board.Shape.BoundBox
                        for side in ("Left", "Right")
                        for board in self._boards_of(stair, 1 if at_start else 2, side)
                    ]
                    self.assertEqual(len(boards), 2)
                    for board in boards:
                        self.assertLess(board.YLength if at_start else board.XLength, 41.0)
                    risers = self._steps_by_index(stair, "Riser")
                    if at_start:
                        first = risers[1].BoundBox
                        self.assertLess(first.XLength, 20.0)
                        self.assertGreater(first.YLength, depth - 90.0)
                    self._assert_treads_carried(stair)
                    self._assert_no_part_overlaps(stair)

    def test_rails_beside_a_landing_as_long_as_the_flights_are_wide_share_a_newel(self):
        for stringer_type in ("Notched stringer", "Housed stringer", "None"):
            with self.subTest(stringers=stringer_type):
                each = {**self._both_stringers(stringer_type), **self._RAILS}
                stair = self._turning_stair(
                    each,
                    {
                        **each,
                        "FlightType": "Straight landing",
                        "EntryDirection": "Straight",
                        "ExitDirection": "To right",
                        "Width": 750.0,
                        "LeftLength": 900.0,
                        "RightLength": 900.0,
                    },
                    {**each, "Rotation": "Right"},
                    FlightLength=1890.0,
                    FloorHeight=2720.0,
                    NumberOfSteps=16,
                )
                corner = [
                    part.Label
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPost"
                    and "right" in part.Label.lower()
                    and part.Shape.BoundBox.XMin > 1700.0
                    and part.Shape.BoundBox.YMin > -200.0
                ]
                self.assertEqual(len(corner), 1, corner)
                self._assert_no_part_overlaps(stair)

    def test_the_rail_of_a_landing_without_a_board_goes_on_in_line(self):
        # The landing's inner side is 200 mm long: too short for a board.
        each = {**self._both_stringers("Notched stringer"), **self._RAILS}
        stair = self._turning_stair(
            each,
            {
                **each,
                "FlightType": "Straight landing",
                "EntryDirection": "Straight",
                "ExitDirection": "To right",
                "LeftLength": 1100.0,
                "RightLength": 1100.0,
            },
            {**each, "Rotation": "Right"},
            FlightLength=1890.0,
            FloorHeight=2720.0,
            NumberOfSteps=16,
        )
        self.assertEqual(self._boards_of(stair, 2, "Right"), [])
        self._assert_no_part_overlaps(stair)

    def test_a_side_without_length_has_no_rail_of_its_own(self):
        each = self._both_stringers("Housed stringer")
        stair = self._turning_stair(
            {
                **each,
                **self._RAILS,
                "FlightType": "Straight landing",
                "ExitDirection": "To left",
                "LeftLength": 900.0,
                "RightLength": 900.0,
            },
            each,
            FlightLength=1890.0,
            FloorHeight=1575.0,
            NumberOfSteps=9,
        )
        labels = [part.Label.lower() for part in stair.HandrailsGroup.Group]
        self.assertTrue(any("right" in label for label in labels))
        self.assertFalse(any("left" in label for label in labels), labels)
        self._assert_no_part_overlaps(stair)

    def test_boards_at_a_sharp_corner_behind_a_landing_lie_beside_their_steps(self):
        each = self._both_stringers("Housed stringer")
        stair = self._turning_stair(
            each,
            {
                **each,
                "FlightType": "Straight landing",
                "EntryDirection": "From left",
                "ExitDirection": "Straight",
                "LeftLength": 900.0,
                "RightLength": 900.0,
            },
            each,
            {**each, "Rotation": "Right", "Angle": 120.0, "TurnType": "Landing"},
            FlightLength=1890.0,
            FloorHeight=4375.0,
            NumberOfSteps=25,
        )
        treads = self._steps_by_index(stair, "Tread")
        beside = [
            board.Shape for index in (1, 2, 3, 4) for board in self._boards_of(stair, index, "Right")
        ]
        loose = [
            index
            for index, tread in treads.items()
            if min(tread.distToShape(board)[0] for board in beside) > 0.01
        ]
        # The two at the corner itself end on the other flight, past the board.
        self.assertLessEqual(len(loose), 2, loose)

    def test_winders_bunched_before_a_landing_are_housed_in_a_board_of_their_height(self):
        each = self._both_stringers("Housed stringer")
        stair = self._turning_stair(
            each,
            each,
            {
                **each,
                "Rotation": "Right",
                "FlightType": "Straight landing",
                "EntryDirection": "From right",
                "Width": 750.0,
            },
            FloorHeight=2450.0,
            NumberOfSteps=14,
        )
        flights = get_flights(stair)
        for flight, length in zip(flights, (2294.93, 1087.42, 1500.0)):
            flight.Proxy._updating = True
            flight.LeftLength = flight.RightLength = length
            flight.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        for board in stair.StringersGroup.Group:
            # The landing's top, and the board's margin above its steps.
            self.assertLess(board.Shape.BoundBox.ZMax, 2275.0 + 250.0, board.Label)
            for step in stair.StepsGroup.Group:
                self.assertLess(
                    board.Shape.common(step.Shape).Volume, 1e-3, f"{board.Label} / {step.Label}"
                )

    def test_lengths_beside_landings_follow_whether_they_all_turn_square(self):
        def differences():
            return [
                round(flight.RightLength.Value - flight.LeftLength.Value, 3) for flight in flights
            ]

        stair = make_stair(floor_height=2720.0, flight_length=1890.0, width=900.0, steps=16)
        resize_flights(stair, 5, length=1890.0, width=900.0)
        flights = get_flights(stair)
        stair.Proxy._updating = True
        for index in (1, 3):
            flights[index].FlightType = "Straight landing"
        self.assertEqual(differences(), [0.0] * 5)
        # As at a corner without a landing, at both of them.
        flights[1].Angle = 60.0
        turned = round(900.0 * math.tan(math.radians(30.0)), 3)
        self.assertEqual(
            differences(), [turned, round(turned + 900.0, 3), 1800.0, 1800.0, 900.0]
        )
        flights[1].Angle = 90.0
        self.assertEqual(differences(), [0.0] * 5)
        for flight in flights:
            self.assertAlmostEqual(flight.LeftLength.Value, 1890.0)

    def test_a_failed_type_change_beside_a_landing_takes_the_turns_back(self):
        make_boards = StairProxy._update_stringers

        def state(stair):
            # Parts made again are numbered anew.
            settings, parts = self._stair_state(stair)
            return settings, sorted(part[1:] for part in parts)

        for flight_type, other in (
            ("Straight", "Straight landing"),
            ("Straight landing", "Straight"),
            ("Straight landing", "Circular"),
        ):
            stair = make_stair(flight_length=1650.0, width=900.0, steps=15)
            resize_flights(stair, 3, length=1650.0, width=900.0, rotations=("Left", "Right"))
            middle = get_flights(stair)[1]
            middle.FlightType = flight_type
            stair.Proxy.rebuild(stair)
            self.document.recompute()
            before = state(stair)

            def failing(proxy, stair, *args):
                if middle.FlightType == other:
                    raise ValueError("no board fits")
                return make_boards(proxy, stair, *args)

            with (
                self.subTest(change=(flight_type, other)),
                patch.object(StairProxy, "_update_stringers", failing),
                patch.object(FreeCAD, "Console") as console,
            ):
                middle.FlightType = other
                console.PrintError.assert_called_once()
                self.assertEqual(str(middle.FlightType), flight_type)
                self.assertEqual(state(stair), before)

    def test_a_flight_made_a_landing_keeps_the_turns_of_the_stair(self):
        for first, second, entry, leaving in (
            ("Left", "Left", "From left", "To left"),
            ("Right", "Right", "From right", "To right"),
            ("Left", "Right", "From left", "To right"),
        ):
            with self.subTest(turns=(first, second)):
                stair = make_stair(flight_length=1650.0, width=900.0, steps=15)
                resize_flights(stair, 3, length=1650.0, width=900.0, rotations=(first, second))
                landing = get_flights(stair)[1]
                landing.FlightType = "Straight landing"
                self.assertEqual(str(landing.EntryDirection), entry)
                self.assertEqual(str(landing.ExitDirection), leaving)
                landing.FlightType = "Straight"
                self.assertEqual(str(landing.EntryDirection), "Straight")
                self.assertEqual(str(landing.ExitDirection), "Straight")
        # A turn at another angle is not kept: the landing would turn square.
        stair = make_stair(flight_length=1650.0, width=900.0, steps=15)
        resize_flights(stair, 3, length=1650.0, width=900.0)
        landing, last = get_flights(stair)[1:]
        last.Angle = 60.0
        landing.FlightType = "Straight landing"
        self.assertEqual(str(landing.EntryDirection), "Straight")
        self.assertEqual(str(landing.ExitDirection), "Straight")
        # Straight on, and in place of a circular flight, it is straight.
        stair = make_stair(flight_length=1650.0, width=900.0, steps=15)
        resize_flights(stair, 3, length=1650.0, width=900.0)
        landing, last = get_flights(stair)[1:]
        landing.Angle = last.Angle = 0.0
        landing.FlightType = "Straight landing"
        self.assertEqual(str(landing.EntryDirection), "Straight")
        self.assertEqual(str(landing.ExitDirection), "Straight")
        landing.FlightType = "Circular"
        landing.Angle = last.Angle = 90.0
        landing.FlightType = "Straight landing"
        self.assertEqual(str(landing.EntryDirection), "Straight")
        self.assertEqual(str(landing.ExitDirection), "Straight")

    def test_winders_turned_about_their_narrow_ends_keep_their_smallest_going(self):
        plan = import_module("stairdesigner.geometry_plan")
        base = import_module("stairdesigner.object_stair_base")
        landing = {"TurnType": "Landing"}
        housed = {"LeftStringerType": "Housed stringer", "RightStringerType": "Housed stringer"}
        offsets = {"RiserUpperOffset": -8.0, "RiserLowerOffset": -6.0}
        for name, length, rotations, flights, settings in (
            # Evened until they settle, the steps at the exit's corner would
            # be 4 mm wide there instead of 28 or 15.
            ("exit right", 1930.0, ("Left",), ({}, {**landing, "ExitDirection": "To right"}), {}),
            ("exit left", 1930.0, ("Left",), ({}, {**landing, "ExitDirection": "To left"}), {}),
            ("both ways", 1800.0, ("Left", "Right"), (housed, housed, housed), offsets),
        ):
            with self.subTest(stair=name):
                spreads = []
                least = []
                for pivots in ({}, None):
                    plans = []

                    def kept(sections, *args):
                        plans.append(list(sections))
                        return assign(sections, *args)

                    assign = base.assign_section_elevations
                    turned = (
                        patch.object(plan, "_winder_pivots", return_value=pivots)
                        if pivots is not None
                        else patch.object(plan, "_winder_pivots", wraps=plan._winder_pivots)
                    )
                    with turned as pivoted, patch.object(base, "assign_section_elevations", kept):
                        stair = make_stair(
                            floor_height=2800.0, flight_length=length, width=900.0, steps=15
                        )
                        stair.Proxy._updating = True
                        resize_flights(
                            stair, len(flights), length=length, width=900.0, rotations=rotations
                        )
                        for flight, values in zip(get_flights(stair), flights):
                            for key, value in values.items():
                                setattr(flight, key, value)
                        for key, value in settings.items():
                            setattr(stair, key, value)
                        stair.Proxy._updating = False
                        plans.clear()
                        pivoted.reset_mock()
                        stair.Proxy.rebuild(stair, allow_structure_changes=True)
                    self.assertTrue(pivoted.called)
                    least.append(
                        min(
                            math.dist(getattr(first, side), getattr(second, side))
                            for first, second in zip(plans[-1], plans[-1][1:])
                            if not first.landing_to_next
                            for side in ("left", "right")
                        )
                    )
                    goings = list(stair.WalkingLineGoings)
                    if len(flights) == 2:
                        # Not the landing, across its corner.
                        goings.remove(max(goings))
                    spreads.append(max(goings) - min(goings))
                self.assertGreater(least[1], least[0] - 0.2)
                self.assertLess(spreads[1], 0.6 * spreads[0])

    def test_winders_are_not_evened_to_more_uneven_goings(self):
        # Turning both ways in a short space, they went from 278 to 414 mm to
        # 198 to 349 mm.
        for turns in (("Left", "Right"), ("Right", "Left")):
            with self.subTest(turns=turns):
                stair = make_stair(floor_height=2800.0, flight_length=1500.0, width=900.0, steps=15)
                resize_flights(stair, 3, length=1500.0, width=900.0, rotations=turns)
                stair.Proxy.rebuild(stair, allow_structure_changes=True)
                goings = list(stair.WalkingLineGoings)
                self.assertEqual(len(goings), 14)
                self.assertLess(max(goings) - min(goings), 137.0)
        # Between a turned entry and exit most of them can be even, though a
        # few then differ a little more from those than they did.
        housed = {"LeftStringerType": "Housed stringer", "RightStringerType": "Housed stringer"}
        stair = self._turning_stair(
            {**housed, "EntryDirection": "From right", "ExitDirection": "To left"},
            FlightLength=3500.0,
        )
        goings = sorted(stair.WalkingLineGoings)
        middle = goings[len(goings) // 2]
        self.assertGreaterEqual(sum(abs(going - middle) < 0.5 for going in goings), 7)

    def test_top_post_of_a_cast_stair_stands_on_the_upper_floor(self):
        rail = {"RightHandrailEnabled": True}
        for name, flights in (
            ("winders", (rail, rail)),
            ("landing", (rail, {**rail, "TurnType": "Landing"})),
            ("circular", ({**self._CIRCULAR_FLIGHT, **rail},)),
        ):
            with self.subTest(stair=name):
                stair = self._turning_stair(*flights, StairType="Concrete")
                feet = [
                    min(vertex.Z for vertex in post.Shape.Vertexes)
                    for post in self._handrail_posts(stair)
                ]
                self.assertAlmostEqual(min(feet), 0.0, places=3)
                self.assertAlmostEqual(max(feet), 2800.0, places=3)

    def test_nothing_rises_to_a_dressed_cast_landing(self):
        for priority_to_riser in (False, True):
            for name, flights, landing in (
                # Level with the step before it, or with the floor.
                ("turn", ({}, {"TurnType": "Landing"}), 8),
                ("first flight", ({"FlightType": "Straight landing"}, {}), 1),
            ):
                with self.subTest(landing=name, priority_to_riser=priority_to_riser):
                    stair = self._turning_stair(
                        *flights,
                        StairType="Concrete",
                        StepsEnabled=True,
                        RisersEnabled=True,
                        PriorityToRiser=priority_to_riser,
                    )
                    treads = self._steps_by_index(stair, "Tread")
                    risers = self._steps_by_index(stair, "Riser")
                    self.assertEqual(set(range(1, 17)) - set(risers), {landing})
                    for riser in risers.values():
                        self.assertGreater(riser.BoundBox.ZLength, 100.0)
                    if landing > 1:
                        before = treads[landing - 1]
                        self.assertAlmostEqual(
                            before.BoundBox.ZMax, treads[landing].BoundBox.ZMax, places=6
                        )
                        # The two boards meet without running into each other.
                        self.assertLess(before.common(treads[landing]).Volume, 1.0)
                        self.assertLess(before.distToShape(treads[landing])[0], 1e-3)

    def test_concrete_stair_can_have_finish_steps_and_risers(self):
        stair = make_stair(
            floor_height=2800.0,
            flight_length=3500.0,
            width=1000.0,
            steps=15,
            stair_type="Concrete",
        )
        self.document.recompute()
        structural_top = stair.ConcreteGeometry.Shape.BoundBox.ZMax
        self.assertFalse(stair.StepsEnabled)
        self.assertAlmostEqual(stair.StructureWidthOffset.Value, 0.0)
        self.assertIsNone(stair.StepsGroup)
        self.assertIn("Hidden", stair.getEditorMode("StepRiserOverlap"))

        stair.StepsEnabled = True
        self.document.recompute()
        treads = sorted(
            (
                child
                for child in stair.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Tread"
            ),
            key=lambda child: child.Index,
        )
        risers = sorted(
            (
                child
                for child in stair.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Riser"
            ),
            key=lambda child: child.Index,
        )
        self.assertEqual(len(treads), stair.NumberOfTreads)
        self.assertEqual(len(risers), stair.NumberOfTreads + 1)
        self.assertAlmostEqual(stair.StepRiserOverlap.Value, 0.0)
        self.assertAlmostEqual(
            stair.ConcreteGeometry.Shape.BoundBox.ZMax
            + stair.StepThickness.Value,
            structural_top,
        )
        self.assertAlmostEqual(treads[-1].Shape.BoundBox.ZMax, structural_top)
        self.assertAlmostEqual(risers[-1].Shape.BoundBox.ZMax, 2800.0)
        self.assertAlmostEqual(
            risers[-1].Shape.BoundBox.ZMin,
            treads[-1].Shape.BoundBox.ZMax,
        )
        self.assertAlmostEqual(risers[0].Shape.BoundBox.XMin, -18.0)
        self.assertAlmostEqual(risers[0].Shape.BoundBox.XMax, 0.0)
        self.assertAlmostEqual(
            risers[0].Shape.BoundBox.ZMax,
            stair.RiserHeight.Value - stair.StepThickness.Value,
        )
        self.assertTrue(all(tread.Shape.isValid() for tread in treads))
        self.assertTrue(all(riser.Shape.isValid() for riser in risers))

        full_width_volume = stair.ConcreteGeometry.Shape.Volume
        stair.StructureWidthOffset = 30.0
        self.document.recompute()
        self.assertAlmostEqual(
            stair.ConcreteGeometry.Shape.BoundBox.YMin,
            30.0,
        )
        self.assertAlmostEqual(
            stair.ConcreteGeometry.Shape.BoundBox.YMax,
            970.0,
        )
        self.assertLess(
            stair.ConcreteGeometry.Shape.Volume,
            full_width_volume,
        )
        self.assertAlmostEqual(treads[0].Shape.BoundBox.YMin, 0.0)
        self.assertAlmostEqual(treads[0].Shape.BoundBox.YMax, 1000.0)

        stair.PriorityToRiser = True
        self.document.recompute()
        treads = sorted(
            (
                child
                for child in stair.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Tread"
            ),
            key=lambda child: child.Index,
        )
        risers = sorted(
            (
                child
                for child in stair.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Riser"
            ),
            key=lambda child: child.Index,
        )
        self.assertAlmostEqual(
            treads[0].Shape.BoundBox.XMax,
            stair.TreadWidth.Value - stair.RiserThickness.Value,
        )
        self.assertAlmostEqual(
            risers[1].Shape.BoundBox.ZMin,
            stair.RiserHeight.Value - stair.StepThickness.Value,
        )
        self.assertAlmostEqual(
            risers[1].Shape.BoundBox.ZMax,
            2.0 * stair.RiserHeight.Value - stair.StepThickness.Value,
        )
        self.assertAlmostEqual(
            risers[-1].Shape.BoundBox.ZMin,
            treads[-1].Shape.BoundBox.ZMin,
        )

        stair.PriorityToRiser = False
        stair.EndWithRiser = False
        self.document.recompute()
        treads = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        ]
        risers = [
            child
            for child in stair.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Riser"
        ]
        self.assertEqual(len(treads), 15)
        self.assertEqual(len(risers), 15)
        self.assertAlmostEqual(treads[-1].Shape.BoundBox.ZMax, 2800.0)
        self.assertAlmostEqual(
            stair.ConcreteGeometry.Shape.BoundBox.ZMax,
            2800.0 - stair.StepThickness.Value,
        )

        stair.RisersEnabled = False
        self.document.recompute()
        self.assertFalse(
            any(
                getattr(child, "StairDesignerRole", "") == "Riser"
                for child in stair.StepsGroup.Group
            )
        )
        self.assertEqual(
            sum(
                getattr(child, "StairDesignerRole", "") == "Tread"
                for child in stair.StepsGroup.Group
            ),
            15,
        )

        stair.StepsEnabled = False
        self.document.recompute()
        self.assertIsNone(stair.StepsGroup)
        self.assertAlmostEqual(
            stair.ConcreteGeometry.Shape.BoundBox.ZMax,
            2800.0,
        )
        self.assertAlmostEqual(
            stair.ConcreteGeometry.Shape.BoundBox.YLength,
            1000.0,
        )

        balanced = make_stair(
            floor_height=1800.0,
            flight_length=1600.0,
            width=800.0,
            steps=10,
            stair_type="Concrete",
        )
        balanced.Proxy._updating = True
        try:
            flights = resize_flights(
                balanced,
                2,
                length=1600.0,
                width=800.0,
                rotations=["Left"],
            )
            flights[0].Angle = 0.0
            flights[1].Angle = 90.0
            balanced.StepsEnabled = True
        finally:
            balanced.Proxy._updating = False
        balanced.Proxy.rebuild(
            balanced,
            allow_structure_changes=True,
        )
        self.document.recompute()
        self.assertTrue(balanced.ConcreteGeometry.Shape.isValid())
        self.assertEqual(len(balanced.ConcreteGeometry.Shape.Solids), 1)
        self.assertTrue(
            all(
                child.Shape.isValid() and len(child.Shape.Solids) == 1
                for child in balanced.StepsGroup.Group
                if hasattr(child, "Shape")
            )
        )

        balanced_full_width_volume = balanced.ConcreteGeometry.Shape.Volume
        balanced_tread_bounds = [
            (
                child.Shape.BoundBox.XMin,
                child.Shape.BoundBox.XMax,
                child.Shape.BoundBox.YMin,
                child.Shape.BoundBox.YMax,
            )
            for child in balanced.StepsGroup.Group
            if getattr(child, "StairDesignerRole", "") == "Tread"
        ]
        balanced.StructureWidthOffset = 30.0
        self.document.recompute()
        self.assertTrue(balanced.ConcreteGeometry.Shape.isValid())
        self.assertEqual(len(balanced.ConcreteGeometry.Shape.Solids), 1)
        self.assertLess(
            balanced.ConcreteGeometry.Shape.Volume,
            balanced_full_width_volume,
        )
        self.assertEqual(
            [
                (
                    child.Shape.BoundBox.XMin,
                    child.Shape.BoundBox.XMax,
                    child.Shape.BoundBox.YMin,
                    child.Shape.BoundBox.YMax,
                )
                for child in balanced.StepsGroup.Group
                if getattr(child, "StairDesignerRole", "") == "Tread"
            ],
            balanced_tread_bounds,
        )
        flights[1].FlightType = "Circular"
        self.document.recompute()
        self.assertTrue(balanced.ConcreteGeometry.Shape.isValid())
        self.assertEqual(len(balanced.ConcreteGeometry.Shape.Solids), 1)
        circular_side_radii = sorted(
            round(face.Surface.Radius, 3)
            for face in balanced.ConcreteGeometry.Shape.Faces
            if isinstance(face.Surface, Part.Cylinder)
        )
        self.assertIn(
            round(flights[1].InnerRadius.Value + 30.0, 3),
            circular_side_radii,
        )
        self.assertIn(
            round(flights[1].OuterRadius.Value - 30.0, 3),
            circular_side_radii,
        )
        self.assertTrue(
            all(
                child.Shape.isValid() and len(child.Shape.Solids) == 1
                for child in balanced.StepsGroup.Group
                if hasattr(child, "Shape")
            )
        )

    def test_structure_width_offset_applies_to_single_circular_flights(self):
        for rotation in ("Left", "Right"):
            stair = make_stair(
                floor_height=2800.0,
                flight_length=3500.0,
                width=1000.0,
                steps=15,
                stair_type="Concrete",
            )
            flight = get_flights(stair)[0]
            stair.Proxy._updating = True
            try:
                flight.FlightType = "Circular"
                flight.InnerRadius = 500.0
                flight.Angle = 90.0
                flight.Rotation = rotation
                stair.StepsEnabled = True
                stair.StructureWidthOffset = 30.0
            finally:
                stair.Proxy._updating = False
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            self.document.recompute()

            radii = sorted(
                round(face.Surface.Radius, 3)
                for face in stair.ConcreteGeometry.Shape.Faces
                if isinstance(face.Surface, Part.Cylinder)
            )
            self.assertIn(round(flight.InnerRadius.Value + 30.0, 3), radii)
            self.assertIn(round(flight.OuterRadius.Value - 30.0, 3), radii)
            for cut_distance in (89.0, 90.0, 1000000.0):
                stair.BottomCutDistance = cut_distance
                self.document.recompute()
                self.assertTrue(stair.ConcreteGeometry.Shape.isValid())
                self.assertEqual(
                    len(stair.ConcreteGeometry.Shape.Solids),
                    1,
                    (rotation, cut_distance),
                )
            stair.BottomCutDistance = 0.0
            for cut_distance in (89.0, 90.0, 1000000.0):
                stair.TopCutDistance = cut_distance
                self.document.recompute()
                self.assertTrue(stair.ConcreteGeometry.Shape.isValid())
                self.assertEqual(
                    len(stair.ConcreteGeometry.Shape.Solids),
                    1,
                    (rotation, cut_distance),
                )

    def test_concrete_stair_is_monolithic(self):
        stair = make_stair(stair_type="Concrete")
        self.document.recompute()

        self.assertEqual(stair.Label, "Stair")
        self.assertIsNone(stair.StepsGroup)
        self.assertIsNone(stair.StringersGroup)
        self.assertIsNone(stair.HandrailsGroup)
        self.assertIsNotNone(stair.ConcreteGeometry)
        self.assertFalse(stair.ConcreteGeometry.Shape.isNull())
        self.assertEqual(len(stair.ConcreteGeometry.Shape.Solids), 1)

        shape = stair.ConcreteGeometry.Shape
        self.assertTrue(shape.isValid())
        self.assertAlmostEqual(shape.BoundBox.ZMin, 0.0)
        self.assertAlmostEqual(
            shape.BoundBox.ZMax,
            stair.NumberOfTreads * stair.RiserHeight.Value,
        )
        sloped_edges = []
        for edge in shape.Edges:
            if len(edge.Vertexes) != 2:
                continue
            first = edge.Vertexes[0].Point
            last = edge.Vertexes[1].Point
            delta_x = abs(last.x - first.x)
            delta_z = abs(last.z - first.z)
            if delta_x > 1.0 and delta_z > 1.0 and edge.BoundBox.YLength < 0.01:
                sloped_edges.append((first, last))
        self.assertEqual(len(sloped_edges), 2)
        for first, last in sloped_edges:
            self.assertAlmostEqual(
                abs(last.z - first.z) / abs(last.x - first.x),
                stair.RiserHeight.Value / stair.TreadWidth.Value,
            )
            self.assertAlmostEqual(min(first.x, last.x), stair.TreadWidth.Value)
        enclosing_volume = (
            shape.BoundBox.XLength
            * shape.BoundBox.YLength
            * shape.BoundBox.ZLength
        )
        self.assertLess(shape.Volume, enclosing_volume * 0.7)
        initial_volume = shape.Volume

        stair.ConcreteThickness = 0.0
        self.document.recompute()
        minimum_shape = stair.ConcreteGeometry.Shape
        self.assertTrue(minimum_shape.isValid())
        minimum_slopes = []
        for edge in minimum_shape.Edges:
            if len(edge.Vertexes) != 2:
                continue
            first = edge.Vertexes[0].Point
            last = edge.Vertexes[1].Point
            if (
                abs(last.x - first.x) > 1.0
                and abs(last.z - first.z) > 1.0
                and edge.BoundBox.YLength < 0.01
            ):
                minimum_slopes.append((first, last))
        self.assertEqual(len(minimum_slopes), 2)
        for first, last in minimum_slopes:
            self.assertAlmostEqual(min(first.x, last.x), 0.0, delta=0.1)

        stair.ConcreteThickness = stair.RiserHeight.Value * (
            stair.TreadWidth.Value
            / (stair.TreadWidth.Value**2 + stair.RiserHeight.Value**2) ** 0.5
        )
        self.document.recompute()
        self.assertAlmostEqual(stair.ConcreteGeometry.Shape.Volume, initial_volume)

        stair.ConcreteThickness = stair.ConcreteThickness.Value + 60.0
        self.document.recompute()
        self.assertAlmostEqual(stair.ConcreteGeometry.Shape.BoundBox.ZMin, 0.0)
        self.assertGreater(stair.ConcreteGeometry.Shape.Volume, initial_volume)

        stair.ConcreteThickness = stair.ConcreteThickness.Value - 120.0
        self.document.recompute()
        thinner_shape = stair.ConcreteGeometry.Shape
        self.assertTrue(thinner_shape.isValid())
        self.assertAlmostEqual(thinner_shape.BoundBox.ZMin, 0.0)
        thinner_slopes = []
        for edge in thinner_shape.Edges:
            if len(edge.Vertexes) != 2:
                continue
            first = edge.Vertexes[0].Point
            last = edge.Vertexes[1].Point
            if (
                abs(last.x - first.x) > 1.0
                and abs(last.z - first.z) > 1.0
                and edge.BoundBox.YLength < 0.01
            ):
                thinner_slopes.append((first, last))
        self.assertEqual(len(thinner_slopes), 2)
        for first, last in thinner_slopes:
            self.assertLess(min(first.x, last.x), stair.TreadWidth.Value)
            self.assertAlmostEqual(
                abs(last.z - first.z) / abs(last.x - first.x),
                stair.RiserHeight.Value / stair.TreadWidth.Value,
            )

    def test_abort_transaction_removes_generated_tree(self):
        self.document.UndoMode = 1
        self.document.openTransaction("Create Stair Designer")
        stair = make_stair(
            floor_height=600.0,
            flight_length=800.0,
            width=700.0,
            steps=3,
        )
        resize_flights(
            stair, 2, length=800.0, width=700.0, rotations=["Right"]
        )
        object_names = [obj.Name for obj in self.document.Objects]
        self.assertNotEqual(self.document.getBookedTransactionID(), 0)

        self.document.abortTransaction()
        self.document.recompute()

        for name in object_names:
            self.assertIsNone(self.document.getObject(name))
        self.assertEqual(self.document.Objects, [])
        self.assertEqual(self.document.getUniqueObjectName("Stair"), "Stair")

    def _joinery_stair(self, flights=1):
        stair = make_stair()
        stair.Proxy._updating = True
        stair.Nosing = 30
        stair.RisersEnabled = True
        stair.Proxy._updating = False
        if flights > 1:
            resize_flights(stair, flights, length=1800.0, width=1000.0)
        for flight in get_flights(stair):
            flight.Proxy._updating = True
            flight.LeftStringerType = "Housed stringer"
            flight.RightStringerType = "Housed stringer"
            flight.LeftHandrailEnabled = True
            flight.RightHandrailEnabled = True
            flight.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        return stair

    def test_housed_stringers_house_steps_and_tenon_into_posts(self):
        stair = self._joinery_stair()
        stringers = list(stair.StringersGroup.Group)
        steps = [p for p in stair.StepsGroup.Group if p.StairDesignerRole in ("Tread", "Riser")]
        members = list(stair.HandrailsGroup.Group)
        posts = [p for p in members if p.StairDesignerRole == "HandrailPost"]
        pickets = [p for p in members if p.StairDesignerRole == "HandrailPicket"]
        self.assertEqual(len(stringers), 2)
        self.assertEqual(len(posts), 4)
        for stringer in stringers:
            shape = stringer.Shape
            shape.check(True)
            self.assertEqual(len(shape.Solids), 1)
            envelope = Part.makeBox(
                shape.BoundBox.XLength,
                shape.BoundBox.YLength,
                shape.BoundBox.ZLength,
                FreeCAD.Vector(shape.BoundBox.XMin, shape.BoundBox.YMin, shape.BoundBox.ZMin),
            )
            for part in steps + pickets + posts:
                # Nothing overlaps the board any more: every end is housed.
                self.assertLess(shape.common(part.Shape).Volume, 1e-3, part.Label)
            for step in steps:
                self.assertGreater(step.Shape.common(envelope).Volume, 1.0, step.Label)
            for picket in pickets:
                if picket.Side == stringer.Side:
                    self.assertGreater(picket.Shape.common(envelope).Volume, 1.0)
            for post in posts:
                if post.Side != stringer.Side:
                    continue
                bounds = post.Shape.BoundBox
                post_box = Part.makeBox(
                    bounds.XLength,
                    bounds.YLength,
                    bounds.ZLength,
                    FreeCAD.Vector(bounds.XMin, bounds.YMin, bounds.ZMin),
                )
                tenon = shape.common(post_box)
                mortise = post_box.cut(post.Shape)
                self.assertGreater(tenon.Volume, 1000.0)
                self.assertAlmostEqual(mortise.common(shape).Volume, tenon.Volume, delta=1.0)
                # The tenon is a stub: shoulders keep it inside the board.
                self.assertLess(tenon.BoundBox.YLength, stringer.Thickness.Value * 0.5)

    def test_housed_stringer_profile_is_square_and_level_cut(self):
        stair = self._joinery_stair()
        stringer = next(p for p in stair.StringersGroup.Group if p.Side == "Left")
        shape = stringer.Shape
        floor_faces = [
            face
            for face in shape.Faces
            if face.Surface.TypeId == "Part::GeomPlane"
            and abs(abs(face.normalAt(0, 0).z) - 1.0) < 1e-9
            and face.BoundBox.ZMax < 1e-6
        ]
        self.assertTrue(floor_faces, "The board foot must be a level floor cut")
        self.assertGreaterEqual(shape.BoundBox.ZMin, -1e-6)
        # The lower edge stays parallel to the pitch: no curl at the floor.
        spans = []
        for x in (600.0, 1500.0, 2400.0):
            probe = Part.makeLine(FreeCAD.Vector(x, 990.0, -10), FreeCAD.Vector(x, 990.0, 4000))
            spans.append(shape.common(probe).BoundBox)
        for span in spans[1:]:
            self.assertAlmostEqual(span.ZMin - spans[0].ZMin, span.ZMax - spans[0].ZMax, places=4)

    def test_winder_stringers_meet_without_overlap_or_hooks(self):
        stair = self._joinery_stair(flights=2)
        self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
        stringers = list(stair.StringersGroup.Group)
        self.assertEqual(len(stringers), 4)
        for stringer in stringers:
            stringer.Shape.check(True)
            self.assertEqual(len(stringer.Shape.Solids), 1, stringer.Label)
            # No profile hook at a newel: the board stays below the floor
            # height plus one board width.
            self.assertLess(
                stringer.Shape.BoundBox.ZMax,
                stair.FloorHeight.Value + stringer.Width.Value,
            )
            for other in stringers:
                if other is not stringer:
                    self.assertLess(stringer.Shape.common(other.Shape).Volume, 1e-3)
        outer = sorted(
            (p for p in stringers if p.Side == "Right"), key=lambda p: p.FlightIndex
        )
        # The outer boards meet at the corner at one common height.
        corner = FreeCAD.Vector(outer[0].Shape.BoundBox.XMax, 0.0, 0.0)
        tops = []
        for board, offset in ((outer[0], FreeCAD.Vector(-60.0, 10.0, 0.0)), (outer[1], FreeCAD.Vector(-20.0, 60.0, 0.0))):
            point = corner + offset
            probe = Part.makeLine(point, point + FreeCAD.Vector(0.0, 0.0, 4000.0))
            tops.append(board.Shape.common(probe).BoundBox.ZMax)
        self.assertAlmostEqual(tops[0], tops[1], delta=60.0)

    def test_square_top_rail_keeps_its_thickness_on_any_pitch(self):
        from stairdesigner.geometry_handrails import make_handrail_top_rail_shape

        for rise in (0.0, 500.0, 1000.0):
            path = {
                "kind": "Linear",
                "start": (0.0, 0.0),
                "end": (1000.0, 0.0),
                "tangent": (1.0, 0.0),
                "length": 1000.0,
                "top_elevations": [900.0, 900.0 + rise],
                "support_elevations": [0.0, rise],
                "cell_count": 1,
            }
            # A 50 x 40 rail between the centres of two 70 mm posts.
            rail = make_handrail_top_rail_shape(path, "Square", 50.0, 40.0, 35.0, 70.0)
            self.assertTrue(rail.isValid())
            run = math.hypot(1000.0, rise)
            # 40 mm square to the rail: its section is 50 x 40 whatever
            # the pitch, and it stands deeper plumb as the pitch steepens.
            self.assertAlmostEqual(rail.Volume, 50.0 * 40.0 * run, places=3)
            probe = Part.makeLine(
                FreeCAD.Vector(500.0, 0.0, 0.0), FreeCAD.Vector(500.0, 0.0, 3000.0)
            )
            crossing = rail.common(probe).BoundBox
            self.assertAlmostEqual(crossing.ZMax, 900.0 + rise / 2.0, places=6)
            self.assertAlmostEqual(crossing.ZLength, 40.0 * run / 1000.0, places=6)

    def test_classic_rail_sections_stand_square_within_their_size(self):
        from stairdesigner.geometry_handrails import make_handrail_top_rail_shape
        from stairdesigner.geometry_profiles import RAIL_PROFILES

        path = {
            "kind": "Linear",
            "start": (0.0, 0.0),
            "end": (1000.0, 0.0),
            "tangent": (1.0, 0.0),
            "length": 1000.0,
            "top_elevations": [900.0, 1600.0],
            "support_elevations": [0.0, 700.0],
            "cell_count": 1,
        }
        run = math.hypot(1000.0, 700.0)
        # Section areas of a 60 x 45 rail, by construction.
        areas = {
            "Square": 60.0 * 45.0,
            "Circular": math.pi * 30.0**2,
            "Rounded": 60.0 * 45.0 - 2.0 * (1.0 - math.pi / 4.0) * 15.0**2,
            "Oval": math.pi * 30.0 * 22.5,
        }
        self.assertEqual(RAIL_PROFILES[:2], ("Square", "Circular"))
        for profile in RAIL_PROFILES:
            with self.subTest(profile=profile):
                rail = make_handrail_top_rail_shape(path, profile, 60.0, 45.0, 35.0, 70.0)
                self.assertTrue(rail.isValid())
                self.assertEqual(len(rail.Solids), 1)
                # Cut plumb at both ends where the square rail is, and no
                # wider than asked...
                if profile != "Circular":
                    for corner in (
                        FreeCAD.Vector(-500.0, -500.0, 0.0),
                        FreeCAD.Vector(1000.0, -500.0, 0.0),
                        FreeCAD.Vector(-500.0, -530.0, 0.0),
                        FreeCAD.Vector(-500.0, 30.0, 0.0),
                    ):
                        size = (
                            (500.0, 1000.0) if corner.y == -500.0 else (2000.0, 500.0)
                        )
                        outside = Part.makeBox(size[0], size[1], 3000.0, corner)
                        self.assertLess(rail.common(outside).Volume, 1e-3)
                    for x in (0.5, 999.5):
                        self.assertTrue(rail.slice(FreeCAD.Vector(1.0, 0.0, 0.0), x))
                # ... its top on the rail's line whatever the pitch ...
                probe = Part.makeLine(
                    FreeCAD.Vector(500.0, 0.0, 0.0), FreeCAD.Vector(500.0, 0.0, 3000.0)
                )
                crossing = rail.common(probe).BoundBox
                self.assertAlmostEqual(crossing.ZMax, 1250.0, places=4)
                # ... and its section square to the rail, inside its size.
                area = rail.Volume / run
                self.assertLess(area, math.pi * 30.0**2 + 1e-3)
                self.assertGreater(area, 0.7 * 60.0 * 45.0)
                if profile in areas:
                    self.assertAlmostEqual(area, areas[profile], delta=0.5)
                if profile != "Circular":
                    self.assertAlmostEqual(crossing.ZLength, 45.0 * run / 1000.0, places=3)

    def test_worked_posts_keep_square_blocks_for_their_joints(self):
        from stairdesigner.geometry_profiles import MEMBER_SHAPES, POST_CAPS, make_member_shape

        def section(shape, elevation):
            return Part.Face(shape.slice(FreeCAD.Vector(0.0, 0.0, 1.0), elevation)).Area

        plain = 70.0 * 70.0
        for shape in MEMBER_SHAPES:
            for cap in POST_CAPS:
                with self.subTest(shape=shape, cap=cap):
                    post = make_member_shape(
                        (0.0, 0.0), (1.0, 0.0), 0.0, 1300.0, shape, 70.0, 70.0, (350.0, 950.0), cap
                    )
                    self.assertTrue(post.isValid())
                    self.assertEqual(len(post.Solids), 1)
                    self.assertAlmostEqual(post.BoundBox.ZMin, 0.0, places=6)
                    full = math.pi * 35.0**2 if shape == "Circular" else plain
                    # Whole where the joints are cut, below and above.
                    self.assertAlmostEqual(section(post, 200.0), full, delta=1.0)
                    self.assertAlmostEqual(section(post, 1100.0), full, delta=1.0)
                    middle = section(post, 650.0)
                    if shape == "Chamfered":
                        # Four 14 mm chamfers along the shaft.
                        self.assertAlmostEqual(middle, plain - 2.0 * 14.0**2, delta=1.0)
                    elif shape == "Turned":
                        self.assertLess(middle, math.pi * 35.0**2)
                        self.assertGreater(middle, math.pi * 12.0**2)
                    else:
                        self.assertAlmostEqual(middle, full, delta=1.0)
                    # A ball or an acorn stands on the post; the other ends
                    # are worked within its length.
                    if cap in ("Ball", "Acorn"):
                        self.assertGreater(post.BoundBox.ZMax, 1300.0 + 50.0)
                    else:
                        self.assertLess(post.BoundBox.ZMax, 1300.0 + 1e-6)
                        tip = section(post, 1299.0)
                        if cap == "Flat":
                            self.assertAlmostEqual(tip, full, delta=1.0)
                        else:
                            self.assertLess(tip, 0.95 * full)
        # Too short for a shaft between its blocks, a member stays square.
        stub = make_member_shape((0.0, 0.0), (1.0, 0.0), 0.0, 400.0, "Turned", 70.0, 70.0, (150.0, 250.0))
        self.assertAlmostEqual(stub.Volume, plain * 400.0, places=3)

    def test_stair_takes_classic_handrail_shapes(self):
        stair = self._joinery_stair()
        self.assertEqual(stair.HandrailPostCap, "Flat")
        stair.Proxy.defer_rebuilds(stair, True)
        stair.HandrailPostShape = "Turned"
        stair.HandrailPostCap = "Ball"
        stair.HandrailPicketShape = "Chamfered"
        stair.HandrailTopRailShape = "Moulded"
        stair.Proxy.defer_rebuilds(stair, False)
        members = {}
        for part in stair.HandrailsGroup.Group:
            members.setdefault(part.StairDesignerRole, []).append(part.Shape)
            self.assertTrue(part.Shape.isValid(), part.Label)
            self.assertEqual(len(part.Shape.Solids), 1, part.Label)
        self.assertEqual(len(members["HandrailPost"]), 4)
        plain = stair.HandrailPostWidth.Value * stair.HandrailPostThickness.Value
        for post in members["HandrailPost"]:
            # Turned, with its ball above the rail.
            self.assertLess(post.Volume, 0.95 * plain * post.BoundBox.ZLength)
        for rail in members["HandrailTopRail"]:
            for post in members["HandrailPost"]:
                self.assertLess(rail.common(post).Volume, 1e-3)
            for picket in members["HandrailPicket"]:
                self.assertLess(rail.common(picket).Volume, 1e-3)
        for stringer in stair.StringersGroup.Group:
            self.assertTrue(stringer.Shape.isValid())
            self.assertEqual(len(stringer.Shape.Solids), 1)
            for post in members["HandrailPost"]:
                self.assertLess(stringer.Shape.common(post).Volume, 1e-3)

    def test_pickets_are_cut_to_their_rail_and_board_and_tenoned(self):
        from stairdesigner.geometry_handrails import (
            handrail_picket_tenon,
            handrail_plumb_depth,
            make_handrail_picket_shape,
        )

        # A tenon between shoulders; none for a picket too slight or round.
        self.assertIsNone(handrail_picket_tenon("Square", 20.0, 20.0))
        self.assertIsNone(handrail_picket_tenon("Circular", 60.0, 60.0))
        for shape, width, thickness, expected in (
            # A slat: tenoned at its full width, shoulders on its edges.
            ("Square", 20.0, 60.0, (20.0, 42.0)),
            ("Square", 30.0, 30.0, (12.0, 20.0)),
            ("Chamfered", 40.0, 40.0, (40.0 / 3.0, 28.0)),
            ("Turned", 60.0, 100.0, (20.0, 70.0)),
        ):
            with self.subTest(shape=shape, width=width, thickness=thickness):
                across, along = handrail_picket_tenon(shape, width, thickness)
                self.assertAlmostEqual(across, expected[0], places=9)
                self.assertAlmostEqual(along, expected[1], places=9)

        # Between a board climbing at 0.7 and a rail at 0.5, 20 and 10 mm
        # deep in them, square to their faces.
        centre = (100.0, 50.0)
        foot = (500.0, 0.7, 20.0)
        head = (1400.0, 0.5, 10.0)
        deep = (handrail_plumb_depth(20.0, 0.7), handrail_plumb_depth(10.0, 0.5))
        self.assertAlmostEqual(deep[0], 20.0 * math.hypot(1.0, 0.7), places=9)

        def member(face, lift):
            elevation, slope, _penetration = face
            corners = [
                FreeCAD.Vector(x, 0.0, elevation + slope * (x - centre[0]) + rise)
                for x, rise in ((-100.0, 0.0), (300.0, 0.0), (300.0, lift), (-100.0, lift))
            ]
            return Part.Face(Part.makePolygon(corners + corners[:1])).extrude(
                FreeCAD.Vector(0.0, 100.0, 0.0)
            )

        board = member(foot, -300.0)
        rail = member(head, 300.0)

        def ends(shape, station):
            probe = Part.makeLine(
                FreeCAD.Vector(centre[0] + station, centre[1], 0.0),
                FreeCAD.Vector(centre[0] + station, centre[1], 3000.0),
            )
            bounds = shape.common(probe).BoundBox
            return bounds.ZMin, bounds.ZMax

        def check(picket):
            self.assertTrue(picket.isValid())
            self.assertEqual(len(picket.Solids), 1)

        slat = make_handrail_picket_shape(centre, (1.0, 0.0), foot, head, "Square", 20.0, 60.0)
        check(slat)
        self.assertAlmostEqual(
            slat.Volume, 20.0 * 60.0 * 900.0 + 20.0 * 42.0 * sum(deep), places=3
        )
        for station in (-29.0, 29.0):
            # Its shoulders lie on both faces, at either edge.
            low, high = ends(slat, station)
            self.assertAlmostEqual(low, 500.0 + 0.7 * station, places=6)
            self.assertAlmostEqual(high, 1400.0 + 0.5 * station, places=6)
        for station in (-20.0, 0.0, 20.0):
            # Its tenons go in as deep all along.
            low, high = ends(slat, station)
            self.assertAlmostEqual(low, 500.0 + 0.7 * station - deep[0], places=6)
            self.assertAlmostEqual(high, 1400.0 + 0.5 * station + deep[1], places=6)
        # Nothing but the tenons enters the members.
        self.assertAlmostEqual(slat.common(board).Volume, 20.0 * 42.0 * deep[0], places=3)
        self.assertAlmostEqual(slat.common(rail).Volume, 20.0 * 42.0 * deep[1], places=3)

        # Too slight for a tenon, a picket enters whole, its ends cut to
        # the faces all the same.
        slight = make_handrail_picket_shape(centre, (1.0, 0.0), foot, head, "Square", 20.0, 20.0)
        check(slight)
        self.assertAlmostEqual(slight.Volume, 20.0 * 20.0 * (900.0 + sum(deep)), places=3)
        for station in (-9.0, 9.0):
            low, high = ends(slight, station)
            self.assertAlmostEqual(low, 500.0 + 0.7 * station - deep[0], places=6)
            self.assertAlmostEqual(high, 1400.0 + 0.5 * station + deep[1], places=6)
        round_one = make_handrail_picket_shape(
            centre, (1.0, 0.0), foot, head, "Circular", 30.0, 30.0
        )
        check(round_one)
        self.assertAlmostEqual(
            round_one.Volume, math.pi * 15.0**2 * (900.0 + sum(deep)), delta=1.0
        )
        low, high = ends(round_one, 14.0)
        self.assertAlmostEqual(low, 500.0 + 0.7 * 14.0 - deep[0], places=5)
        self.assertAlmostEqual(high, 1400.0 + 0.5 * 14.0 + deep[1], places=5)

        # A worked picket keeps its blocks square past both faces, and its
        # tenons.
        for shape in ("Chamfered", "Turned"):
            with self.subTest(shape=shape):
                worked = make_handrail_picket_shape(
                    centre, (1.0, 0.0), foot, head, shape, 40.0, 40.0
                )
                check(worked)
                self.assertLess(worked.Volume, 40.0 * 40.0 * 900.0)
                tenon = 40.0 / 3.0 * 28.0
                self.assertAlmostEqual(worked.common(board).Volume, tenon * deep[0], places=3)
                self.assertAlmostEqual(worked.common(rail).Volume, tenon * deep[1], places=3)
                for elevation in (500.0 + 0.7 * 20.0 + 50.0, 1400.0 - 0.5 * 20.0 - 50.0):
                    section = Part.Face(worked.slice(FreeCAD.Vector(0.0, 0.0, 1.0), elevation))
                    self.assertAlmostEqual(section.Area, 40.0 * 40.0, places=3)
                for station in (-19.0, 19.0):
                    low, high = ends(worked, station)
                    self.assertAlmostEqual(low, 500.0 + 0.7 * station, places=6)
                    self.assertAlmostEqual(high, 1400.0 + 0.5 * station, places=6)

        # As steep as the inner side of a turn, climbing or falling.
        for shape, width in (("Chamfered", 20.0), ("Turned", 40.0), ("Circular", 30.0)):
            for pitch in (3.5, -3.5):
                with self.subTest(shape=shape, pitch=pitch):
                    steep = make_handrail_picket_shape(
                        centre,
                        (1.0, 0.0),
                        (500.0, pitch, 20.0),
                        (1400.0, pitch, 10.0),
                        shape,
                        width,
                        width,
                    )
                    check(steep)
                    whole = handrail_picket_tenon(shape, width, width) is None
                    for station in (2.0 - width / 2.0, width / 2.0 - 2.0):
                        low, high = ends(steep, station)
                        self.assertAlmostEqual(
                            low,
                            500.0
                            + pitch * station
                            - (handrail_plumb_depth(20.0, pitch) if whole else 0.0),
                            places=5,
                        )
                        self.assertAlmostEqual(
                            high,
                            1400.0
                            + pitch * station
                            + (handrail_plumb_depth(10.0, pitch) if whole else 0.0),
                            places=5,
                        )

        # On a step the foot stands level and whole; the head is tenoned.
        standing = make_handrail_picket_shape(
            centre, (1.0, 0.0), (500.0, 0.0, 20.0), head, "Square", 20.0, 60.0, (False, True)
        )
        check(standing)
        self.assertAlmostEqual(
            standing.Volume, 20.0 * 60.0 * 920.0 + 20.0 * 42.0 * deep[1], places=3
        )
        self.assertAlmostEqual(standing.BoundBox.ZMin, 480.0, places=6)
        # No room between the faces: still a picket, plumb and plain.
        check(
            make_handrail_picket_shape(
                centre, (1.0, 0.0), foot, (510.0, 0.5, 10.0), "Square", 20.0, 60.0
            )
        )

    def _assert_no_part_overlaps(self, stair):
        parts = [
            part
            for group in (stair.StepsGroup, stair.StringersGroup, stair.HandrailsGroup)
            if group
            for part in group.Group
            if not part.Shape.isNull()
        ]
        if stair.ConcreteGeometry:
            parts.append(stair.ConcreteGeometry)
        for part in parts:
            self.assertTrue(part.Shape.isValid(), part.Label)
            self.assertEqual(len(part.Shape.Solids), 1, part.Label)
        for index, first in enumerate(parts):
            for second in parts[index + 1 :]:
                if first.Shape.BoundBox.intersect(second.Shape.BoundBox):
                    self.assertLess(
                        first.Shape.common(second.Shape).Volume,
                        1e-3,
                        f"{first.Label} / {second.Label}",
                    )

    # Handrails on both sides of a flight.
    _RAILS = {"LeftHandrailEnabled": True, "RightHandrailEnabled": True}

    def _railed_quarter_turn(self, stringer_type="None", **settings):
        """Two short flights round winders, handrails on both sides."""

        flight = {
            **self._RAILS,
            "LeftStringerType": stringer_type,
            "RightStringerType": stringer_type,
            "LeftLength": 1930.0,
            "RightLength": 1930.0,
        }
        return self._turning_stair(flight, flight, **settings)

    def test_newel_leaves_no_loose_end_of_a_step_behind_it(self):
        # The inner newel stands in a riser's end: what is left of the riser
        # behind the newel is an offcut, and the board is not cut for it.
        for post_shape in ("Square", "Circular"):
            with self.subTest(posts=post_shape):
                stair = self._railed_quarter_turn(
                    "Notched stringer", HandrailPostShape=post_shape
                )
                self._assert_no_part_overlaps(stair)
                self._assert_posts_keep_their_section(stair)

    def _assert_posts_keep_their_section(self, stair):
        # What the steps leave of a post at every height: a quarter of a
        # square one, a third of a round one.
        share = 0.25 if stair.HandrailPostShape == "Square" else 1.0 / 3.0
        for post in self._handrail_posts(stair):
            bounds = post.Shape.optimalBoundingBox(False, False)
            size = stair.HandrailPostWidth.Value
            self.assertAlmostEqual(bounds.XLength, size, places=3)
            whole = size**2 if stair.HandrailPostShape == "Square" else math.pi * size**2 / 4.0
            levels = sorted({round(vertex.Point.z, 3) for vertex in post.Shape.Vertexes})
            for low, high in zip(levels, levels[1:]):
                if high - low < 0.1:
                    continue
                wires = post.Shape.slice(FreeCAD.Vector(0.0, 0.0, 1.0), (low + high) / 2.0)
                section = Part.makeFace(wires, "Part::FaceMakerBullseye")
                self.assertGreater(
                    section.Area, share * whole, f"{post.Label} at {(low + high) / 2.0}"
                )

    def test_steps_leave_round_newels_their_core(self):
        # The steps enter a round newel by the housing depth or are notched
        # around it: none runs through it.
        for name, flights, kind in (
            ("notched", 1, "Notched stringer"),
            ("housed", 1, "Housed stringer"),
            ("bare", 2, "None"),
        ):
            with self.subTest(stair=name):
                flight = {**self._RAILS, "LeftStringerType": kind, "RightStringerType": kind}
                stair = self._turning_stair(*[flight] * flights, HandrailPostShape="Circular")
                self._assert_no_part_overlaps(stair)
                self._assert_posts_keep_their_section(stair)
                self.assertNotIn("posts", stair.GeometryStatus)

    def test_a_step_no_post_can_be_let_into_is_reported(self):
        # A post parting a step leaves nothing to build.
        from stairdesigner.geometry_joinery import make_stair_joinery

        post = Part.makeCylinder(35.0, 500.0)
        whole = Part.makeBox(900.0, 300.0, 40.0, FreeCAD.Vector(0.0, -150.0, 200.0))
        narrow = Part.makeBox(900.0, 40.0, 40.0, FreeCAD.Vector(-450.0, -20.0, 300.0))
        unfitted = []
        _boards, _posts, steps = make_stair_joinery(
            [], [post], [whole, narrow], housing_depth=20.0, unfitted=unfitted
        )
        self.assertEqual([len(step.Solids) for step in steps], [1, 2])
        self.assertEqual(unfitted, [1])

        # The stair names such a step.
        def parted(*args, unfitted, **kwargs):
            result = make_stair_joinery(*args, unfitted=unfitted, **kwargs)
            unfitted.append(0)
            return result

        with patch("stairdesigner.object_stringers.make_stair_joinery", parted):
            stair = self._turning_stair(self._RAILS)
        self.assertIn(stair.StepsGroup.Group[0].Label, stair.GeometryStatus)

    def test_riser_with_priority_takes_the_tread_let_into_it(self):
        for overlap, offsets in ((10.0, {}), (25.0, {}), (25.0, {"RiserLowerOffset": -6.0})):
            with self.subTest(overlap=overlap, **offsets):
                stair = self._turning_stair(
                    {}, PriorityToRiser=True, StepRiserOverlap=overlap, **offsets
                )
                self._assert_no_part_overlaps(stair)
                rise = stair.RiserHeight.Value
                risers = self._steps_by_index(stair, "Riser")
                for index in range(2, 15):
                    # The tread takes its thickness of 40 mm from the riser's
                    # foot, as deep as it runs in; one running through the
                    # riser of 18 mm leaves nothing under it.
                    self.assertAlmostEqual(
                        risers[index].Volume,
                        900.0 * (18.0 * rise - 40.0 * min(overlap, 18.0)),
                        delta=0.01,
                    )
                # The treads keep their depth.
                for tread in self._steps_by_index(stair, "Tread").values():
                    self.assertAlmostEqual(
                        tread.BoundBox.XLength, stair.TreadWidth.Value + 30.0 + overlap, places=6
                    )

    def test_treads_stop_at_risers_with_priority_on_a_cast_stair(self):
        stair = self._turning_stair(
            {}, {}, StairType="Concrete", StepsEnabled=True, PriorityToRiser=True
        )
        self._assert_no_part_overlaps(stair)

    def test_risers_with_negative_offsets_enter_the_treads(self):
        for settings in (
            {},
            {"NosingTopFillet": 8.0, "NosingBottomFillet": 5.0},
            {"StairType": "Concrete", "StepsEnabled": True},
        ):
            with self.subTest(**settings):
                full = self._steps_by_index(self._turning_stair({}, **settings), "Tread")
                stair = self._turning_stair(
                    {}, RiserUpperOffset=-8.0, RiserLowerOffset=-6.0, **settings
                )
                self._assert_no_part_overlaps(stair)
                for index, tread in self._steps_by_index(stair, "Tread").items():
                    # A groove 8 mm deep under it, one 6 mm deep on it.
                    self.assertAlmostEqual(
                        full[index].Volume - tread.Volume,
                        900.0 * 18.0 * (8.0 + 6.0),
                        delta=0.01,
                    )

    def test_joints_between_steps_leave_the_boards_as_they_are(self):
        # Together a tread and a riser fill the same housing, let into each
        # other or not: the boards' cuts and wedges are the same.
        found = []
        for join in (StairProxy._join_steps, lambda proxy, stair: None):
            with patch.object(StairProxy, "_join_steps", join):
                stair = self._railed_quarter_turn(
                    "Housed stringer",
                    PriorityToRiser=True,
                    RiserUpperOffset=-8.0,
                    StringerOpenHousings=True,
                    StringerWedgedHousings=True,
                )
            found.append(
                [
                    (board.Shape.Volume, [tuple(size) for size in sizes])
                    for board in stair.StringersGroup.Group
                    for sizes in (board.TreadWedges, board.RiserWedges)
                ]
            )
        for (volume, wedges), (plain_volume, plain_wedges) in zip(*found, strict=True):
            self.assertAlmostEqual(volume, plain_volume, delta=1.0)
            self.assertEqual(len(wedges), len(plain_wedges))
            for size, plain in zip(wedges, plain_wedges):
                for value, expected in zip(size, plain):
                    self.assertAlmostEqual(value, expected, places=3)

    def test_no_wedge_slot_is_cut_into_a_tenon(self):
        # Behind the last tread of a flight there may be nothing but the
        # board's tenon, inside the newel: no wedge can be driven there.
        from stairdesigner import geometry_joinery

        cuts = []

        def recorded(*args, **kwargs):
            found = housing_slots(*args, **kwargs)
            cuts.extend(found)
            return found

        housing_slots = geometry_joinery.housing_slots
        with patch.object(geometry_joinery, "housing_slots", recorded):
            stair = self._railed_quarter_turn(
                "Housed stringer", StringerOpenHousings=True, StringerWedgedHousings=True
            )
        self.assertGreater(len(cuts), 100)
        for post in self._handrail_posts(stair):
            for cut in cuts:
                self.assertFalse(post.Shape.BoundBox.isInside(cut.BoundBox), post.Label)
        for board in stair.StringersGroup.Group:
            for size in board.TreadWedges:
                self.assertGreater(size.x, 50.0, board.Label)

    def test_housings_open_where_boards_meet_without_a_newel(self):
        # At a corner without a newel a riser may be housed in the end of a
        # board, and a board's tenon in the other board: both are opened like
        # any other, and the riser slides up into its place.
        board = {"LeftStringerType": "Housed stringer", "RightStringerType": "Housed stringer"}
        sides = {"LeftLength": 1930.0, "RightLength": 1930.0}
        stair = self._turning_stair(
            {**board, **sides},
            {**board, **sides, "TurnType": "Landing"},
            StringerOpenHousings=True,
            StringerWedgedHousings=True,
        )
        boards = stair.StringersGroup.Group
        self.assertEqual(
            sorted((len(part.TreadWedges), len(part.RiserWedges)) for part in boards),
            [(6, 7), (7, 6), (8, 8), (8, 9)],
        )
        riser = self._steps_by_index(stair, "Riser")[9]
        foot = min(riser.Faces, key=lambda face: face.CenterOfMass.z)
        below = foot.extrude(FreeCAD.Vector(0.0, 0.0, -400.0))
        # A sliver of the board's tenon at most.
        self.assertLess(sum(below.common(part.Shape).Volume for part in boards), 10000.0)

    def test_rail_mortises_stay_open_in_thick_round_newels(self):
        # Housing the steps in the newel leaves the rail its mortise.
        flight = {
            **self._RAILS,
            "LeftStringerType": "Notched stringer",
            "RightStringerType": "Notched stringer",
        }
        # One of 80 mm just touches the end of the treads, and is cut out of
        # them all the same.
        for size in (80.0, 95.0, 100.0):
            with self.subTest(size=size):
                stair = self._turning_stair(
                    flight,
                    HandrailPostShape="Circular",
                    HandrailPostWidth=size,
                    HandrailPostThickness=size,
                )
                self._assert_no_part_overlaps(stair)
                self._assert_posts_keep_their_section(stair)
                self.assertNotIn("posts", stair.GeometryStatus)

    def test_wedge_slots_start_behind_a_riser_let_into_the_tread(self):
        # The riser under a tread ends in its groove or short of it: the
        # tread's wedge is driven up to the riser's back all the same.
        flight = {"LeftStringerType": "Housed stringer", "RightStringerType": "Housed stringer"}
        lengths = {}
        for offset in (0.0, -1.0, -3.0, -8.0, -30.0, 3.0):
            stair = self._turning_stair(
                flight,
                RiserUpperOffset=offset,
                StringerOpenHousings=True,
                StringerWedgedHousings=True,
            )
            lengths[offset] = [
                size.x for board in stair.StringersGroup.Group for size in board.TreadWedges
            ]
        self.assertEqual(len(lengths[0.0]), 28)
        for offset, found in lengths.items():
            with self.subTest(offset=offset):
                self.assertEqual(len(found), 28)
                for length, plain in zip(found, lengths[0.0]):
                    self.assertAlmostEqual(length, plain, places=3)

    def test_grooved_treads_are_listed_as_one_board(self):
        # The groove for a riser leaves a narrow strip along a winder's
        # nosing, which is no board of its own.
        from stairdesigner.stair_bom import flat_pieces

        stair = self._turning_stair(
            {}, {}, StairType="Concrete", StepsEnabled=True, RiserUpperOffset=-8.0
        )
        pieces = [piece for piece in flat_pieces(stair) if piece.kind == "Tread"]
        self.assertEqual(len(pieces), stair.NumberOfTreads)
        for piece in pieces:
            self.assertAlmostEqual(piece.thickness, 40.0, places=6, msg=piece.label)
            self.assertIn(8.0, [depth for depth, _outline in piece.pockets], piece.label)

        # All treads of a circular flight are listed alike, to their full size.
        stair = self._turning_stair(
            {**self._CIRCULAR_FLIGHT, "LeftStringerType": "Housed stringer"},
            RiserUpperOffset=-8.0,
            RiserLowerOffset=-6.0,
        )
        pieces = [piece for piece in flat_pieces(stair) if piece.kind == "Tread"]
        for piece in pieces:
            along, across = piece.frame[1:]
            points = [vertex.Point for vertex in piece.source.Shape.Vertexes]
            for size, axis in ((piece.length, along), (piece.width, across)):
                stations = [point.dot(axis) for point in points]
                self.assertAlmostEqual(
                    size, max(stations) - min(stations), delta=0.5, msg=piece.label
                )

    def test_riser_through_a_whole_tread_does_not_part_it(self):
        stair = self._turning_stair({}, RiserUpperOffset=-50.0)
        for tread in self._steps_by_index(stair, "Tread").values():
            self.assertEqual(len(tread.Solids), 1)

    def test_grooves_for_the_risers_keep_a_wall_of_the_treads(self):
        # An offset deeper than the tread of 40 mm would part it and bring
        # the riser out through it: its groove leaves 5 mm, as a mortise.
        for settings in ({}, {"StairType": "Concrete", "StepsEnabled": True}):
            with self.subTest(**settings):
                full = self._steps_by_index(self._turning_stair({}, **settings), "Tread")
                stair = self._turning_stair(
                    {}, RiserUpperOffset=-45.0, RiserLowerOffset=-50.0, **settings
                )
                self._assert_no_part_overlaps(stair)
                for index, tread in self._steps_by_index(stair, "Tread").items():
                    self.assertAlmostEqual(
                        full[index].Volume - tread.Volume, 900.0 * 18.0 * 2 * 35.0, delta=0.01
                    )
                # What is asked for is kept, for a thicker step.
                self.assertAlmostEqual(stair.RiserUpperOffset.Value, -45.0)

    def test_risers_with_priority_stop_at_the_concrete(self):
        # There is no tread under them for a negative lower offset to enter.
        settings = {"StairType": "Concrete", "StepsEnabled": True, "PriorityToRiser": True}
        self._assert_no_part_overlaps(self._turning_stair({}, RiserLowerOffset=-6.0, **settings))

    def test_picket_feet_are_let_into_risers_grooved_into_the_treads(self):
        # The riser comes up into the tread past the foot of a picket over it.
        flight = {
            **self._RAILS,
            "LeftStringerType": "Notched stringer",
            "RightStringerType": "Notched stringer",
        }
        self._assert_no_part_overlaps(self._turning_stair(flight, RiserUpperOffset=-25.0))

    def test_a_cast_stair_tells_of_risers_no_post_can_stand_in(self):
        # Rails set in put the first and last posts in the middle of a riser.
        # Cut around them it would come apart, and is left as it is.
        settings = {"StairType": "Concrete", "StepsEnabled": True}
        stair = self._turning_stair(self._RAILS, HandrailOffset=60.0, **settings)
        risers = {
            part.Index: part
            for part in stair.StepsGroup.Group
            if part.StairDesignerRole == "Riser"
        }
        for index, riser in risers.items():
            self.assertEqual(len(riser.Shape.Solids), 1)
            self.assertEqual(
                riser.Label in stair.GeometryStatus.replace(",", " ,").split(": ")[-1].split(" , "),
                index in (1, 15),
                stair.GeometryStatus,
            )
        stair.HandrailOffset = 0.0
        self.document.recompute()
        self.assertNotIn("posts", stair.GeometryStatus)

    def test_handrail_members_stand_clear_of_a_cast_stair_and_its_dressing(self):
        for name, flights, settings in (
            ("cast", 2, {}),
            ("dressed", 2, {"StepsEnabled": True, "RiserUpperOffset": -8.0}),
            (
                "dressed with priority, round posts",
                1,
                {"StepsEnabled": True, "PriorityToRiser": True, "HandrailPostShape": "Circular"},
            ),
        ):
            with self.subTest(stair=name):
                stair = self._turning_stair(
                    *[self._RAILS] * flights, StairType="Concrete", **settings
                )
                self._assert_no_part_overlaps(stair)
                # The first posts still stand on the floor, beside the first
                # step and in front of it.
                feet = sorted(post.Shape.BoundBox.ZMin for post in self._handrail_posts(stair))
                self.assertAlmostEqual(feet[0], 0.0, places=6)
                self.assertAlmostEqual(feet[1], 0.0, places=6)

    def test_pickets_of_a_cast_stair_stand_on_the_step_under_their_middle(self):
        # A picket over the front of a step is fixed through its middle. One
        # only just reaching over the next step stands on the lower one, cut
        # around the concrete, not on a sliver of the higher.
        for name, flights, width in (
            ("straight", 1, 20.0),
            ("straight, thick", 1, 40.0),
            ("quarter turn", 2, 20.0),
        ):
            with self.subTest(stair=name):
                stair = self._turning_stair(
                    *[self._RAILS] * flights,
                    StairType="Concrete",
                    HandrailPicketWidth=width,
                    HandrailPicketThickness=width,
                )
                self._assert_no_part_overlaps(stair)
                concrete = stair.ConcreteGeometry.Shape
                cut = 0
                for picket in stair.HandrailsGroup.Group:
                    if picket.StairDesignerRole != "HandrailPicket":
                        continue
                    shape = picket.Shape
                    bottom = shape.BoundBox.ZMin
                    foot = min(shape.Faces, key=lambda face: face.CenterOfMass.z)
                    cut += foot.Area < width * width - 1e-3
                    under = concrete.common(foot.extrude(FreeCAD.Vector(0.0, 0.0, -1.0)))
                    # The outer half stands clear beside the stair: of the
                    # inner one at least half has a step under it.
                    self.assertGreater(under.Volume, 0.24 * width * width, picket.Label)
                    self.assertGreater(bottom, 1.0)
                self.assertGreater(cut, 0)

        # On a dressed stair that is the tread, whose nosing stands in front
        # of the riser and the concrete: no picket passes through either.
        for flights in (1, 2):
            with self.subTest(stair="dressed, rails set in", flights=flights):
                stair = self._turning_stair(
                    *[self._RAILS] * flights,
                    StairType="Concrete",
                    StepsEnabled=True,
                    HandrailOffset=60.0,
                )
                treads = [
                    part.Shape
                    for part in stair.StepsGroup.Group
                    if part.StairDesignerRole == "Tread"
                ]
                risers = [
                    part.Shape
                    for part in stair.StepsGroup.Group
                    if part.StairDesignerRole == "Riser"
                ]
                for picket in stair.HandrailsGroup.Group:
                    if picket.StairDesignerRole != "HandrailPicket":
                        continue
                    shape = picket.Shape
                    self.assertAlmostEqual(
                        sum(riser.common(shape).Volume for riser in risers), 0.0, places=3
                    )
                    foot = min(shape.Faces, key=lambda face: face.CenterOfMass.z)
                    slab = foot.extrude(FreeCAD.Vector(0.0, 0.0, -1.0))
                    self.assertGreater(
                        sum(tread.common(slab).Volume for tread in treads),
                        0.49 * foot.Area,
                        picket.Label,
                    )

    def test_offset_rails_end_in_their_corner_newels(self):
        # Set in or out, a rail moves along with the corner its flight's line
        # makes with the next one's, and still ends in that newel.
        flight = {
            **self._RAILS,
            "LeftStringerType": "Housed stringer",
            "RightStringerType": "Housed stringer",
        }
        for flights, length, offset in ((2, 1930.0, 60.0), (2, 1930.0, -60.0), (3, 1500.0, 60.0)):
            with self.subTest(flights=flights, offset=offset):
                sides = {"LeftLength": length, "RightLength": length}
                stair = self._turning_stair(*[{**flight, **sides}] * flights, HandrailOffset=offset)
                handrail = list(stair.HandrailsGroup.Group)
                posts = [p for p in handrail if p.StairDesignerRole == "HandrailPost"]
                rails = [p for p in handrail if p.StairDesignerRole == "HandrailTopRail"]
                # The inner side of a half turn's middle flight is too short
                # for a rail.
                self.assertEqual(len(rails), 4 if flights == 2 else 5)
                for rail in rails:
                    # Each is let into the newels at both its ends.
                    joined = [p for p in posts if p.Shape.distToShape(rail.Shape)[0] < 1e-3]
                    self.assertEqual(len(joined), 2, rail.Label)
                    for post in joined:
                        self.assertAlmostEqual(
                            post.Shape.common(rail.Shape).Volume, 0.0, places=3, msg=rail.Label
                        )

    def test_rails_do_not_run_into_each_other_beside_a_round_post(self):
        stair = self._railed_quarter_turn("Housed stringer", HandrailPostShape="Circular")
        self._assert_no_part_overlaps(stair)

    def test_picket_feet_over_treads_are_let_into_them(self):
        # Over notched boards, and with none, no board's top edge carries a
        # picket: it stands on the tread under it and enters it by its set
        # depth, in a mortise of its own, and no further. The first steps
        # meet the first posts as the stair joinery joins steps to posts.
        for kind in ("Notched stringer", "None"):
            with self.subTest(stringers=kind):
                stair = make_stair()
                stair.Proxy._updating = True
                stair.Nosing = 30
                stair.Proxy._updating = False
                for flight in get_flights(stair):
                    flight.Proxy._updating = True
                    flight.LeftStringerType = kind
                    flight.RightStringerType = kind
                    flight.LeftHandrailEnabled = True
                    flight.RightHandrailEnabled = True
                    flight.Proxy._updating = False
                stair.Proxy.rebuild(stair)
                depth = stair.HandrailPicketStringerPenetration.Value
                treads = [
                    part.Shape.optimalBoundingBox(False, False)
                    for part in stair.StepsGroup.Group
                    if part.StairDesignerRole == "Tread"
                ]
                pickets = [
                    part.Shape
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPicket"
                ]
                self.assertGreater(len(pickets), 10)
                for picket in pickets:
                    bounds = picket.optimalBoundingBox(False, False)
                    # The tread it stands in: the highest one under it.
                    top = max(
                        tread.ZMax
                        for tread in treads
                        if tread.XMin < bounds.XMax
                        and tread.XMax > bounds.XMin
                        and tread.YMin < bounds.YMax
                        and tread.YMax > bounds.YMin
                        and tread.ZMax > bounds.ZMin
                        and tread.ZMin < bounds.ZMin
                    )
                    self.assertAlmostEqual(bounds.ZMin, top - depth, places=6)
                # Nothing overlaps: every foot is in its mortise, none
                # passes through a tread into a riser or a board, and the
                # steps are joined to the posts.
                self._assert_no_part_overlaps(stair)

    def test_tenoned_picket_feet_have_their_mortises(self):
        # A picket large enough stands on its board by a tenon, its flat
        # shoulders on the board's top edge. Round a turn that edge is
        # faired, never quite flat under a picket: the board is mortised for
        # the tenon alone, whatever the edge does under the shoulders, and
        # no tenon is left standing in solid timber.
        stair = make_stair(
            floor_height=2800.0,
            flight_length=1800.0,
            width=900.0,
            steps=15,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            for flight in resize_flights(stair, 2, width=900.0, rotations=["Left"]):
                flight.Proxy._updating = True
                for side in ("Left", "Right"):
                    setattr(flight, f"{side}StringerType", "Housed stringer")
                    setattr(flight, f"{side}HandrailEnabled", True)
                flight.Proxy._updating = False
            stair.HandrailPicketWidth = 30.0
            stair.HandrailPicketThickness = 30.0
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair, allow_structure_changes=True)
        self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
        self.assertTrue(stair.StringerJoinery)

        boards = [part for part in stair.StringersGroup.Group if not part.Shape.isNull()]
        self.assertEqual(len(boards), 4)
        for board in boards:
            self.assertTrue(board.Shape.isValid(), board.Label)
            self.assertEqual(len(board.Shape.Solids), 1, board.Label)
        pickets = [
            part
            for part in stair.HandrailsGroup.Group
            if part.StairDesignerRole == "HandrailPicket"
        ]
        self.assertGreater(len(pickets), 40)
        standing_in_timber = []
        for picket in pickets:
            shape = picket.Shape
            box = shape.optimalBoundingBox(False, False)
            # Up the middle of the foot, through its tenon: wherever the
            # picket is, the board has been cut away.
            points = [
                point
                for point in (
                    FreeCAD.Vector(box.Center.x, box.Center.y, box.ZMin + rise)
                    for rise in range(4, 32, 4)
                )
                if shape.isInside(point, 1e-7, False)
            ]
            self.assertGreater(len(points), 2, picket.Label)
            if any(
                board.Shape.BoundBox.isInside(point) and board.Shape.isInside(point, 1e-7, False)
                for point in points
                for board in boards
            ):
                standing_in_timber.append(picket.Label)
        self.assertEqual(standing_in_timber, [])

    def test_deep_picket_feet_stop_short_of_the_step_housings(self):
        from stairdesigner.geometry_joinery import MORTISE_WALL

        # Set to go 60 mm into a housed board, the feet over the steps would
        # break into the housings under them. Each goes as deep as the timber
        # over its own housings allows, keeping a mortise wall to them, and
        # the board is mortised to match. The others go the full depth, and
        # the stair says some were shortened.
        for kind, size in (("straight", 30.0), ("winders", 20.0)):
            with self.subTest(stair=kind, picket=size):
                if kind == "straight":
                    stair = make_stair(stair_type="Wood")
                    flights = get_flights(stair)
                    status = "Straight flight"
                else:
                    stair = make_stair(
                        floor_height=2800.0,
                        flight_length=1800.0,
                        width=900.0,
                        steps=15,
                        stair_type="Wood",
                    )
                    flights = resize_flights(stair, 2, width=900.0, rotations=["Left"])
                    status = "Balanced multi-flight stair"
                stair.Proxy._updating = True
                try:
                    for flight in flights:
                        flight.Proxy._updating = True
                        for side in ("Left", "Right"):
                            setattr(flight, f"{side}StringerType", "Housed stringer")
                            setattr(flight, f"{side}HandrailEnabled", True)
                        flight.Proxy._updating = False
                    stair.HandrailPicketWidth = size
                    stair.HandrailPicketThickness = size
                    stair.HandrailPicketStringerPenetration = 60.0
                finally:
                    stair.Proxy._updating = False
                stair.Proxy.rebuild(stair, allow_structure_changes=True)
                self.assertTrue(stair.StringerJoinery)
                steps = [
                    part.Shape
                    for part in stair.StepsGroup.Group
                    if part.StairDesignerRole in ("Tread", "Riser")
                ]
                boards = [part.Shape for part in stair.StringersGroup.Group]
                for board in boards:
                    self.assertTrue(board.isValid())
                    self.assertEqual(len(board.Solids), 1)
                pickets = [
                    part
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPicket"
                ]
                self.assertGreater(len(pickets), 40)
                shortened, full = [], []
                for picket in pickets:
                    shape = picket.Shape
                    reach = FreeCAD.BoundBox(shape.BoundBox)
                    reach.enlarge(MORTISE_WALL + 1.0)
                    gap = min(
                        (
                            shape.distToShape(step)[0]
                            for step in steps
                            if reach.intersect(step.BoundBox)
                        ),
                        default=math.inf,
                    )
                    # Timber between its mortise and every housing.
                    self.assertGreaterEqual(gap, MORTISE_WALL - 1e-3, picket.Label)
                    (shortened if gap < MORTISE_WALL + 0.1 else full).append(picket)
                    # Up its axis the foot ends on the floor of its mortise:
                    # neither standing in timber nor short of the floor.
                    box = shape.optimalBoundingBox(False, False)
                    axis = Part.makeLine(
                        FreeCAD.Vector(box.Center.x, box.Center.y, box.ZMin - 1.0),
                        FreeCAD.Vector(box.Center.x, box.Center.y, box.ZMax + 1.0),
                    )
                    end = shape.common(axis).BoundBox.ZMin
                    for rise, timber in ((-0.5, True), (0.5, False)):
                        point = FreeCAD.Vector(box.Center.x, box.Center.y, end + rise)
                        self.assertEqual(
                            any(board.isInside(point, 1e-7, False) for board in boards),
                            timber,
                            f"{picket.Label} {rise}",
                        )
                # Each foot by what is under it, not all by the worst one.
                self.assertTrue(shortened)
                self.assertTrue(full)
                self.assertEqual(
                    stair.GeometryStatus, status + "; picket feet stop short of the step housings"
                )
                if kind == "straight":
                    # Clear of the housings, a foot goes as deep as asked,
                    # square to the board's edge. Beside the picket that
                    # edge is whole.
                    slopes = set()
                    for picket in full:
                        box = picket.Shape.optimalBoundingBox(False, False)

                        def edge(x):
                            tops = []
                            for y in (box.YMin - 2.0, box.YMax + 2.0):
                                probe = Part.makeLine(
                                    FreeCAD.Vector(x, y, 0.0), FreeCAD.Vector(x, y, 5000.0)
                                )
                                tops += [
                                    vertex.Point.z
                                    for board in boards
                                    for vertex in board.common(probe).Vertexes
                                ]
                            return max(tops)

                        axis = Part.makeLine(
                            FreeCAD.Vector(box.Center.x, box.Center.y, 0.0),
                            FreeCAD.Vector(box.Center.x, box.Center.y, 5000.0),
                        )
                        end = picket.Shape.common(axis).BoundBox.ZMin
                        slope = (edge(box.XMax) - edge(box.XMin)) / box.XLength
                        slopes.add(round(slope, 4))
                        self.assertAlmostEqual(
                            edge(box.Center.x) - end, 60.0 * math.hypot(1.0, slope), places=4
                        )
                    self.assertEqual(len(slopes), 1)

    def test_rails_meeting_in_one_post_keep_timber_between_their_tenons(self):
        from stairdesigner.geometry_handrails import make_handrail_top_rail_shape
        from stairdesigner.geometry_joinery import (
            MORTISE_WALL,
            TENON_MINIMUM_SHOULDER,
            make_handrail_joinery,
        )

        post = Part.makeBox(70.0, 70.0, 1600.0, FreeCAD.Vector(-35.0, -35.0, 0.0))

        def rail(x, y, length, width=50.0):
            return Part.makeBox(length, width, 40.0, FreeCAD.Vector(x, y - width / 2.0, 900.0))

        # Two rails from opposite faces, each entering 35 mm, to the post's
        # centre, at one height.
        rails = [rail(-1000.0, 0.0, 1000.0), rail(0.0, 0.0, 1000.0)]
        jointed, (mortised,) = make_handrail_joinery(rails, [post], [])
        self.assertEqual(len(mortised.Solids), 1)
        tenons = []
        for original, made in zip(rails, jointed):
            self.assertEqual(len(made.Solids), 1)
            self.assertLess(made.common(mortised).Volume, 1e-6)
            # Its shoulder stays on the post's face: only the tenon changed.
            self.assertAlmostEqual(
                made.cut(post).Volume, original.cut(post).Volume, places=3
            )
            tenon = made.common(post)
            self.assertGreater(tenon.Volume, 1000.0)
            tenons.append(tenon)
        for index, first in enumerate(tenons):
            for second in tenons[index + 1 :]:
                self.assertGreater(first.distToShape(second)[0], MORTISE_WALL - 1e-6)

        # A rail wider than its post is tenoned a third of its own width,
        # keeps the post's cheeks either side and is cut square at its face.
        (wide,), (cheeked,) = make_handrail_joinery([rail(0.0, 0.0, 1000.0, 90.0)], [post], [])
        tenon = wide.common(post).optimalBoundingBox(False, False)
        self.assertAlmostEqual(tenon.YLength, 30.0, places=6)
        self.assertGreaterEqual(tenon.YMin + 35.0, TENON_MINIMUM_SHOULDER - 1e-6)
        beside = Part.makeBox(70.0, 90.0, 1600.0, FreeCAD.Vector(-35.0, -45.0, 0.0)).cut(post)
        self.assertLess(wide.common(beside).Volume, 1e-6)
        self.assertEqual(len(cheeked.Solids), 1)

        # A round post takes the tenon on its curved face.
        round_post = Part.makeCylinder(35.0, 1600.0)
        (entered,), (bored,) = make_handrail_joinery([rail(0.0, 0.0, 1000.0)], [round_post], [])
        self.assertGreater(entered.common(round_post).Volume, 1000.0)
        self.assertLess(entered.common(bored).Volume, 1e-6)

        # However deep the rail is set to go in, its tenon never comes
        # through: the post keeps a wall behind the mortise.
        path = {
            "kind": "Linear",
            "start": (0.0, 0.0),
            "end": (1000.0, 0.0),
            "tangent": (1.0, 0.0),
            "length": 1000.0,
            "top_elevations": [900.0, 1400.0],
            "support_elevations": [0.0, 500.0],
            "cell_count": 1,
        }
        for penetration in (70.0, 120.0):
            with self.subTest(penetration=penetration):
                deep = make_handrail_top_rail_shape(path, "Square", 50.0, 40.0, penetration, 70.0)
                (made,), (holed,) = make_handrail_joinery([deep], [post], [])
                self.assertLess(made.common(holed).Volume, 1e-6)
                reach = made.common(post).optimalBoundingBox(False, False)
                self.assertAlmostEqual(reach.XMin, -35.0 + MORTISE_WALL, places=6)
                behind = Part.makeBox(100.0, 100.0, 3000.0, FreeCAD.Vector(-135.0, -50.0, 0.0))
                self.assertLess(made.common(behind).Volume, 1e-6)

    def test_a_short_middle_side_shares_one_newel(self):
        # A half turn whose middle flight's inner side is 1 mm: the corner
        # posts at its ends would stand 1 mm apart. They are one newel,
        # which both neighbouring rails enter, and no rail runs between.
        stair = make_stair(floor_height=2800.0, flight_length=1800.0, width=900.0, steps=16)
        stair.Proxy.defer_rebuilds(stair, True)
        flights = resize_flights(stair, 3, length=1800.0, width=900.0, rotations=["Left", "Left"])
        for index, flight in enumerate(flights):
            for side in ("Left", "Right"):
                setattr(flight, f"{side}HandrailEnabled", True)
                setattr(flight, f"{side}StringerType", "Housed stringer")
            if index == 1:
                flight.LeftLength = 1000.0
                flight.RightLength = 1000.0
        stair.Proxy.end_deferral()
        stair.Proxy.regenerate(stair)
        self.assertAlmostEqual(flights[1].LeftLength.Value, 1.0, places=6)
        members = [part for part in stair.HandrailsGroup.Group if part.Side == "Left"]
        rails = [part for part in members if part.StairDesignerRole == "HandrailTopRail"]
        posts = [part for part in members if part.StairDesignerRole == "HandrailPost"]
        self.assertEqual(len(rails), 2)
        self.assertEqual({part.SourceFlight.Name for part in rails}, {flights[0].Name, flights[2].Name})
        self.assertEqual(len(posts), 3)
        newel = [
            post
            for post in posts
            if all(rail.Shape.distToShape(post.Shape)[0] < 1e-3 for rail in rails)
        ]
        self.assertEqual(len(newel), 1)
        bounds = newel[0].Shape.optimalBoundingBox(False, False)
        for rail in rails:
            # Tenoned into it, square to the rail's own face.
            column = Part.makeBox(
                bounds.XLength, bounds.YLength, 10000.0, FreeCAD.Vector(bounds.XMin, bounds.YMin, 0.0)
            )
            self.assertGreater(rail.Shape.common(column).Volume, 5000.0)
            self.assertLess(rail.Shape.common(newel[0].Shape).Volume, 1e-3)
        for index, first in enumerate(posts):
            for second in posts[index + 1 :]:
                self.assertGreater(first.Shape.distToShape(second.Shape)[0], 50.0)

    def test_picket_heads_enter_the_rails_underside_whatever_its_section(self):
        from stairdesigner.geometry_joinery import MORTISE_WALL
        from stairdesigner.geometry_profiles import rail_profile_depth, rail_profile_face

        # A mopstick is round as wide as the rail, its flat underside kept
        # within 0.6 to 0.9 of the width: 50 wide, it is 45 deep, not 60.
        self.assertAlmostEqual(rail_profile_depth("Mopstick", 50.0, 60.0), 45.0, places=9)
        self.assertAlmostEqual(rail_profile_depth("Mopstick", 90.0, 30.0), 54.0, places=9)
        self.assertAlmostEqual(rail_profile_depth("Circular", 50.0, 30.0), 50.0, places=9)
        self.assertAlmostEqual(rail_profile_depth("Oval", 50.0, 30.0), 30.0, places=9)
        face = rail_profile_face(
            "Mopstick",
            50.0,
            60.0,
            FreeCAD.Vector(),
            FreeCAD.Vector(1.0, 0.0, 0.0),
            FreeCAD.Vector(0.0, 0.0, -1.0),
        )
        self.assertAlmostEqual(face.BoundBox.ZLength, 45.0, places=6)

        # Set to go 60 into a rail 45 deep, the heads stop short of its top
        # by the mortise wall; set to 10, they go 10 in, square to its pitch.
        stair = self._joinery_stair()
        for setting, expected in ((60.0, 45.0 - MORTISE_WALL), (10.0, 10.0)):
            with self.subTest(penetration=setting):
                stair.Proxy.defer_rebuilds(stair, True)
                stair.HandrailTopRailShape = "Mopstick"
                stair.HandrailTopRailWidth = 50.0
                stair.HandrailTopRailThickness = 60.0
                stair.HandrailPicketTopRailPenetration = setting
                stair.Proxy.defer_rebuilds(stair, False)
                rails = [
                    part.Shape
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailTopRail"
                ]
                pickets = [
                    part.Shape
                    for part in stair.HandrailsGroup.Group
                    if part.StairDesignerRole == "HandrailPicket"
                ]
                for rail in rails:
                    self.assertEqual(len(rail.Solids), 1)
                for picket in pickets:
                    bounds = picket.optimalBoundingBox(False, False)
                    rail = next(
                        rail for rail in rails if rail.distToShape(picket)[0] < 1e-6
                    )
                    self.assertLess(rail.common(picket).Volume, 1e-3)

                    def span(x):
                        probe = Part.makeLine(
                            FreeCAD.Vector(x, bounds.Center.y, 0.0),
                            FreeCAD.Vector(x, bounds.Center.y, 10000.0),
                        )
                        return rail.common(probe).BoundBox

                    # The underside under the picket's axis, between the
                    # rail on either side of the head.
                    before, after = span(bounds.XMin - 1.0), span(bounds.XMax + 1.0)
                    underside = (before.ZMin + after.ZMin) / 2.0
                    slope = (after.ZMin - before.ZMin) / (bounds.XLength + 2.0)
                    top = picket.common(
                        Part.makeLine(
                            FreeCAD.Vector(bounds.Center.x, bounds.Center.y, 0.0),
                            FreeCAD.Vector(bounds.Center.x, bounds.Center.y, 10000.0),
                        )
                    ).BoundBox.ZMax
                    self.assertAlmostEqual(
                        top - underside, expected * math.hypot(1.0, slope), places=4
                    )

    def test_large_picket_heads_enter_a_rounded_rail_whole(self):
        # A picket's flat shoulders cannot bear on a rail rounded across
        # it: they would stand off its underside. Under such a rail a picket
        # large enough for tenons enters whole, as a slight one does, and
        # the rail is housed for all of it, on a straight rail as on a
        # helical one. Under a mopstick's flat it keeps its tenon. A head
        # as wide as the round up where it ends would be mortised to a
        # feather edge along its arrises: the rail is trenched right across
        # for it instead, and stays whole.
        def straight_stair():
            stair = make_stair(stair_type="Wood")
            for flight in get_flights(stair):
                flight.Proxy._updating = True
                for side in ("Left", "Right"):
                    setattr(flight, f"{side}StringerType", "Housed stringer")
                    setattr(flight, f"{side}HandrailEnabled", True)
                flight.Proxy._updating = False
            return stair

        def helical_stair():
            stair = make_stair(
                floor_height=1800.0,
                flight_length=2400.0,
                width=900.0,
                steps=10,
                stair_type="Wood",
            )
            stair.Proxy._updating = True
            try:
                flights = resize_flights(stair, 2, length=1800.0, width=900.0, rotations=["Left"])
                flights[1].Proxy._updating = True
                flights[1].FlightType = "Circular"
                flights[1].InnerRadius = 500.0
                flights[1].OuterRadius = 1400.0
                flights[1].Angle = 90.0
                flights[1].LeftHandrailEnabled = True
                flights[1].RightHandrailEnabled = True
                flights[1].Proxy._updating = False
            finally:
                stair.Proxy._updating = False
            return stair

        size = 40.0
        for build, section, whole in (
            (straight_stair, "Circular", True),
            (helical_stair, "Oval", True),
            (helical_stair, "Circular", True),
            (straight_stair, "Mopstick", False),
        ):
            with self.subTest(stair=build.__name__, section=section):
                stair = build()
                stair.Proxy._updating = True
                stair.HandrailTopRailShape = section
                stair.HandrailPicketWidth = size
                stair.HandrailPicketThickness = size
                stair.Proxy._updating = False
                stair.Proxy.rebuild(stair, allow_structure_changes=True)
                members = list(stair.HandrailsGroup.Group)
                rails = [part.Shape for part in members if part.StairDesignerRole == "HandrailTopRail"]
                pickets = [part for part in members if part.StairDesignerRole == "HandrailPicket"]
                self.assertGreater(len(pickets), 10)
                for rail in rails:
                    self.assertTrue(rail.isValid())
                    self.assertEqual(len(rail.Solids), 1)
                for picket in pickets:
                    shape = picket.Shape
                    box = shape.optimalBoundingBox(False, False)
                    rail = min(rails, key=lambda rail: rail.distToShape(shape)[0])
                    self.assertLess(rail.common(shape).Volume, 1.0, picket.Label)
                    # Its faces, from its section below the head.
                    edges = Part.Face(
                        shape.slice(FreeCAD.Vector(0.0, 0.0, 1.0), box.ZMax - 200.0)[0]
                    ).Edges
                    faces = [edges[0].Curve.Direction, edges[1].Curve.Direction]
                    axis = FreeCAD.Vector(box.Center.x, box.Center.y, 0.0)

                    def head(offset):
                        point = axis + offset
                        probe = Part.makeLine(
                            FreeCAD.Vector(point.x, point.y, box.ZMax - 300.0),
                            FreeCAD.Vector(point.x, point.y, box.ZMax + 300.0),
                        )
                        top = shape.common(probe).BoundBox.ZMax
                        # The rail over that point: it starts where the
                        # picket ends, with neither a gap between them nor
                        # timber left in the head.
                        over = rail.common(
                            Part.makeLine(
                                FreeCAD.Vector(point.x, point.y, top - 100.0),
                                FreeCAD.Vector(point.x, point.y, top + 300.0),
                            )
                        )
                        self.assertTrue(over.Edges, picket.Label)
                        self.assertAlmostEqual(over.BoundBox.ZMin, top, places=3, msg=picket.Label)
                        return top

                    middle = head(FreeCAD.Vector())
                    for face in faces:
                        sides = [head(face * (sign * 0.45 * size)) for sign in (-1.0, 1.0)]
                        # A head entering whole ends in one plane; a tenon
                        # stands proud of its shoulders.
                        if whole:
                            self.assertAlmostEqual(middle, sum(sides) / 2.0, places=4, msg=picket.Label)
                        else:
                            self.assertGreater(middle - sum(sides) / 2.0, 9.0, picket.Label)

        # The flat under each section of a rail 50 wide and 40 thick, as
        # it carries pickets 30, 40 and 60 wide. Wider than the rail, a
        # picket's shoulders reach past it, with nothing over them.
        from stairdesigner.geometry_profiles import RAIL_PROFILES, rail_underside_is_flat

        flat = {
            "Square": (True, True, True),
            "Circular": (False, False, False),
            "Rounded": (True, True, True),
            "Mopstick": (True, True, False),
            "Oval": (False, False, False),
            "Moulded": (True, False, False),
        }
        self.assertEqual(set(flat), set(RAIL_PROFILES))
        for section, expected in flat.items():
            for width, carried in zip((30.0, 40.0, 60.0), expected):
                with self.subTest(section=section, picket=width):
                    self.assertEqual(rail_underside_is_flat(section, 50.0, 40.0, width), carried)

        # The trench of a whole head: for one that keeps no wall of the rail
        # beside it, right across the rail, as long as the picket is thick
        # and as deep as the head goes in.
        from stairdesigner.geometry_handrails import make_handrail_picket_head_cutter
        from stairdesigner.geometry_joinery import MORTISE_WALL

        def trench(shape, width, tenons, section, penetration=10.0):
            return make_handrail_picket_head_cutter(
                (0.0, 0.0),
                (1.0, 0.0),
                (0.0, 0.0, 0.0),
                (900.0, 0.0, penetration),
                shape,
                width,
                30.0,
                tenons,
                section,
                50.0,
                40.0,
            )

        # Half a 50 round is 20 wide 10 up: a head 30 wide keeps its wall.
        self.assertIsNone(trench("Square", 30.0, (True, False), "Circular"))
        self.assertIsNone(trench("Square", 40.0, (True, True), "Square"))
        self.assertIsNone(trench("Circular", 40.0, (True, False), "Circular"))
        self.assertIsNone(trench("Square", 40.0, (True, False), "Circular", penetration=0.0))
        for width in (40.0, 60.0):
            with self.subTest(trench=width):
                box = trench("Chamfered", width, (True, False), "Circular").BoundBox
                self.assertAlmostEqual(box.XLength, 30.0, places=6)
                self.assertAlmostEqual(box.YLength, max(width, 50.0) + 2.0 * MORTISE_WALL, places=6)
                self.assertAlmostEqual(box.Center.y, 0.0, places=6)
                self.assertAlmostEqual(box.ZMax, 910.0, places=6)
                self.assertLess(box.ZMin, 900.0 - 1.0)

    def test_wide_pickets_bear_on_the_rail_and_the_board(self):
        from stairdesigner.geometry_handrails import handrail_picket_tenon, handrail_plumb_depth

        stair = self._joinery_stair()
        stair.Proxy.defer_rebuilds(stair, True)
        # Slats, 60 mm along the rail.
        stair.HandrailPicketThickness = 60.0
        stair.Proxy.defer_rebuilds(stair, False)
        across, along = handrail_picket_tenon("Square", 20.0, 60.0)
        members = list(stair.HandrailsGroup.Group)
        pickets = [part for part in members if part.StairDesignerRole == "HandrailPicket"]
        self.assertGreater(len(pickets), 10)
        for picket in pickets:
            shape = picket.Shape
            self.assertTrue(shape.isValid(), picket.Label)
            self.assertEqual(len(shape.Solids), 1, picket.Label)
            rail = next(
                part.Shape
                for part in members
                if part.StairDesignerRole == "HandrailTopRail" and part.Side == picket.Side
            )
            board = next(
                part.Shape for part in stair.StringersGroup.Group if part.Side == picket.Side
            )
            bounds = shape.BoundBox
            self.assertAlmostEqual(bounds.XLength, 60.0, places=6)
            self.assertAlmostEqual(bounds.YLength, 20.0, places=6)

            def spans(station):
                probe = Part.makeLine(
                    FreeCAD.Vector(bounds.Center.x + station, bounds.Center.y, -1000.0),
                    FreeCAD.Vector(bounds.Center.x + station, bounds.Center.y, 10000.0),
                )
                return [member.common(probe).BoundBox for member in (board, shape, rail)]

            # At both edges the picket's shoulders lie on the board's top
            # and under the rail: no gap, whatever the pitch.
            edges = {}
            for station in (-29.0, 29.0):
                under, own, over = spans(station)
                self.assertAlmostEqual(own.ZMin, under.ZMax, places=4, msg=picket.Label)
                self.assertAlmostEqual(own.ZMax, over.ZMin, places=4, msg=picket.Label)
                edges[station] = (own.ZMin, own.ZMax)
            foot_slope = (edges[29.0][0] - edges[-29.0][0]) / 58.0
            head_slope = (edges[29.0][1] - edges[-29.0][1]) / 58.0
            self.assertGreater(foot_slope, 0.3)
            self.assertGreater(head_slope, 0.3)
            # Between them its tenons stand in mortises as deep as asked,
            # square to the board's edge and to the rail's underside.
            under, own, over = spans(0.0)
            self.assertAlmostEqual(own.ZMin, under.ZMax, places=4)
            self.assertAlmostEqual(own.ZMax, over.ZMin, places=4)
            self.assertAlmostEqual(
                (edges[-29.0][0] + edges[29.0][0]) / 2.0 - own.ZMin,
                handrail_plumb_depth(stair.HandrailPicketStringerPenetration.Value, foot_slope),
                places=4,
            )
            self.assertAlmostEqual(
                own.ZMax - (edges[-29.0][1] + edges[29.0][1]) / 2.0,
                handrail_plumb_depth(stair.HandrailPicketTopRailPenetration.Value, head_slope),
                places=4,
            )
            self.assertLess(rail.common(shape).Volume, 1e-3)
            self.assertLess(board.common(shape).Volume, 1e-3)
        self.assertAlmostEqual(along, 42.0, places=9)
        self.assertAlmostEqual(across, 20.0, places=9)

    def test_posts_stand_above_the_rail_where_it_enters_them(self):
        from stairdesigner.geometry_handrails import handrail_top_at_post

        path = {
            "kind": "Linear",
            "start": (0.0, 0.0),
            "end": (1000.0, 0.0),
            "tangent": (1.0, 0.0),
            "length": 1000.0,
            "top_elevations": [900.0, 1400.0],
            "support_elevations": [0.0, 500.0],
            "cell_count": 1,
        }
        # Climbing away from its lower post, the rail is highest at that
        # post's face; in its upper post, at its own end.
        self.assertAlmostEqual(handrail_top_at_post(path, 0, None, 35.0, 35.0, 70.0), 917.5)
        self.assertAlmostEqual(handrail_top_at_post(path, 1, None, 35.0, 35.0, 70.0), 1400.0)
        self.assertAlmostEqual(handrail_top_at_post(path, 1, None, 35.0, 20.0, 70.0), 1392.5)
        # A corner post need not stand at the path's end.
        self.assertAlmostEqual(
            handrail_top_at_post(path, 1, (980.0, 0.0), 35.0, 35.0, 70.0), 1400.0
        )
        self.assertAlmostEqual(
            handrail_top_at_post(path, 0, (-20.0, 0.0), 35.0, 35.0, 70.0), 907.5
        )
        level = dict(path, top_elevations=[900.0, 900.0])
        self.assertAlmostEqual(handrail_top_at_post(level, 0, None, 35.0, 35.0, 70.0), 900.0)

        # The inner side of a turn: a rail far steeper than the stair.
        stair = make_stair(
            floor_height=2280.0, flight_length=460.0, width=700.0, steps=11, stair_type="Wood"
        )
        stair.Proxy._updating = True
        try:
            stair.Nosing = 30.0
            stair.WalkingLineOffset = 300.0
            flights = resize_flights(stair, 2, width=700.0, rotations=["Right"])
            for flight, (left, right) in zip(flights, ((960.0, 260.0), (2240.0, 1540.0))):
                flight.Proxy._updating = True
                flight.LeftLength = left
                flight.RightLength = right
                for side in ("Left", "Right"):
                    setattr(flight, f"{side}StringerType", "Housed stringer")
                flight.RightHandrailEnabled = True
                flight.Proxy._updating = False
        finally:
            stair.Proxy._updating = False
        stair.Proxy.rebuild(stair)
        self.assertEqual(stair.GeometryStatus, "Balanced multi-flight stair")
        above = stair.HandrailPostAboveTopRail.Value
        members = list(stair.HandrailsGroup.Group)
        rails = [part for part in members if part.StairDesignerRole == "HandrailTopRail"]
        posts = [part for part in members if part.StairDesignerRole == "HandrailPost"]
        self.assertEqual((len(rails), len(posts)), (2, 3))
        reveals = {}
        for rail in rails:
            for post in posts:
                if rail.Shape.distToShape(post.Shape)[0] > 1e-3:
                    continue
                # The rail's top where it meets the post.
                top = max(
                    vertex.Point.z
                    for vertex in rail.Shape.Vertexes
                    if post.Shape.distToShape(vertex)[0] < 1e-6
                )
                reveals[(rail.FlightIndex, post.Label)] = post.Shape.BoundBox.ZMax - top
        self.assertEqual(len(reveals), 4)
        for key, reveal in reveals.items():
            self.assertGreaterEqual(reveal, above - 1e-6, key)
        # Each rail's lower post stands exactly that much above it, the
        # corner post taking the rail that leaves it upwards.
        for flight in (1, 2):
            self.assertAlmostEqual(
                min(reveal for (index, _label), reveal in reveals.items() if index == flight),
                above,
                places=4,
            )

    def test_rails_of_every_section_are_tenoned_into_their_posts(self):
        from stairdesigner.geometry_handrails import make_handrail_top_rail_shape
        from stairdesigner.geometry_joinery import make_handrail_joinery
        from stairdesigner.geometry_profiles import RAIL_PROFILES

        # A 50 x 40 rail entering 35 mm into two 70 mm posts, at the pitch
        # of a stair and at that of the inner side of a turn.
        for rise in (500.0, 3500.0):
            path = {
                "kind": "Linear",
                "start": (0.0, 0.0),
                "end": (1000.0, 0.0),
                "tangent": (1.0, 0.0),
                "length": 1000.0,
                "top_elevations": [900.0, 900.0 + rise],
                "support_elevations": [0.0, rise],
                "cell_count": 1,
            }
            for section in RAIL_PROFILES:
                with self.subTest(section=section, rise=rise):
                    rail = make_handrail_top_rail_shape(path, section, 50.0, 40.0, 35.0, 70.0)
                    posts = [
                        Part.makeBox(70.0, 70.0, 6000.0, FreeCAD.Vector(x - 35.0, -35.0, 0.0))
                        for x in (0.0, 1000.0)
                    ]
                    (jointed,), mortised = make_handrail_joinery([rail], posts, [])
                    self.assertTrue(jointed.isValid())
                    self.assertEqual(len(jointed.Solids), 1)
                    for post, original in zip(mortised, posts):
                        self.assertTrue(post.isValid())
                        self.assertEqual(len(post.Solids), 1)
                        self.assertLess(jointed.common(post).Volume, 1e-6)
                        # Whatever the section, with its curved faces: a
                        # tenon a third of the rail's width, as long as the
                        # rail went in, in a mortise of its own size.
                        tenon = jointed.common(original)
                        self.assertGreater(tenon.Volume, 10000.0)
                        bounds = tenon.optimalBoundingBox(False)
                        self.assertAlmostEqual(bounds.YLength, 50.0 / 3.0, places=5)
                        self.assertAlmostEqual(bounds.XLength, 35.0, places=5)
                        # To the precision of cuts along curved faces.
                        self.assertAlmostEqual(
                            original.Volume - post.Volume,
                            tenon.Volume,
                            delta=1e-4 * tenon.Volume,
                        )

    def test_helical_rails_of_every_section_stand_on_their_posts(self):
        from stairdesigner.geometry_core import _CircularProfile
        from stairdesigner.geometry_helical import _helical_profile_edge

        # A helix stays on its own axis, wherever that stands.
        profile = _CircularProfile(
            (2400.0, 1400.0), 500.0, 500.0, math.radians(-90.0), math.radians(90.0)
        )
        edge = _helical_profile_edge(profile, 500.0, 1000.0, 1700.0)
        first = edge.valueAt(edge.FirstParameter)
        last = edge.valueAt(edge.LastParameter)
        self.assertLess(first.distanceToPoint(FreeCAD.Vector(2400.0, 900.0, 1000.0)), 1e-6)
        self.assertLess(last.distanceToPoint(FreeCAD.Vector(2900.0, 1400.0, 1700.0)), 1e-6)
        middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2.0)
        self.assertAlmostEqual(math.hypot(middle.x - 2400.0, middle.y - 1400.0), 500.0, places=6)
        self.assertAlmostEqual(middle.z, 1350.0, places=6)

        stair = make_stair(
            floor_height=1800.0,
            flight_length=2400.0,
            width=900.0,
            steps=10,
            stair_type="Wood",
        )
        stair.Proxy._updating = True
        try:
            flights = resize_flights(
                stair, 2, length=1800.0, width=900.0, rotations=["Left"]
            )
            flights[1].Proxy._updating = True
            flights[1].FlightType = "Circular"
            flights[1].InnerRadius = 500.0
            flights[1].OuterRadius = 1400.0
            flights[1].Angle = 90.0
            flights[1].LeftHandrailEnabled = True
            flights[1].RightHandrailEnabled = True
            flights[1].Proxy._updating = False
        finally:
            stair.Proxy._updating = False

        def joints(section):
            stair.Proxy._updating = True
            stair.HandrailTopRailShape = section
            stair.Proxy._updating = False
            stair.Proxy.rebuild(stair, allow_structure_changes=True)
            members = list(stair.HandrailsGroup.Group)
            rails = [part for part in members if part.StairDesignerRole == "HandrailTopRail"]
            posts = [part for part in members if part.StairDesignerRole == "HandrailPost"]
            pickets = [part for part in members if part.StairDesignerRole == "HandrailPicket"]
            self.assertEqual((len(rails), len(posts)), (2, 4))
            found = []
            for rail in rails:
                shape = rail.Shape
                self.assertTrue(shape.isValid(), rail.Label)
                self.assertEqual(len(shape.Solids), 1, rail.Label)
                met = [post for post in posts if shape.distToShape(post.Shape)[0] < 1e-3]
                # Each rail runs from one post to the next.
                self.assertEqual(len(met), 2, rail.Label)
                for post in met:
                    self.assertTrue(post.Shape.isValid(), post.Label)
                    self.assertEqual(len(post.Shape.Solids), 1, post.Label)
                    self.assertLess(shape.common(post.Shape).Volume, 1e-3)
                    # What of the rail stands within the post: its tenon.
                    # The exact box, as the mortise has the rail's faces.
                    bounds = post.Shape.optimalBoundingBox(False)
                    column = Part.makeBox(
                        bounds.XLength,
                        bounds.YLength,
                        bounds.ZLength,
                        FreeCAD.Vector(bounds.XMin, bounds.YMin, bounds.ZMin),
                    )
                    found.append(shape.common(column).Volume)
                # And over its own pickets, housed in it.
                self.assertGreater(
                    sum(1 for picket in pickets if shape.distToShape(picket.Shape)[0] < 1e-3),
                    4,
                    rail.Label,
                )
            return found

        for section in ("Square", "Rounded", "Circular"):
            with self.subTest(section=section):
                tenons = joints(section)
                self.assertEqual(len(tenons), 4)
                for tenon in tenons:
                    self.assertGreater(tenon, 5000.0)

    def test_handrail_joinery_tenons_the_rail_and_houses_the_pickets(self):
        from stairdesigner.geometry_handrails import make_handrail_top_rail_shape
        from stairdesigner.geometry_joinery import make_handrail_joinery

        path = {
            "kind": "Linear",
            "start": (0.0, 0.0),
            "end": (1000.0, 0.0),
            "tangent": (1.0, 0.0),
            "length": 1000.0,
            "top_elevations": [900.0, 1400.0],
            "support_elevations": [0.0, 500.0],
            "cell_count": 1,
        }
        # A 50 x 40 rail entering 35 mm into two 70 mm posts, over two
        # 20 mm pickets standing 10 mm into it.
        rail = make_handrail_top_rail_shape(path, "Square", 50.0, 40.0, 35.0, 70.0)
        posts = [
            Part.makeBox(70.0, 70.0, 1600.0, FreeCAD.Vector(x - 35.0, -35.0, 0.0))
            for x in (0.0, 1000.0)
        ]
        plumb = 40.0 * math.hypot(1000.0, 500.0) / 1000.0
        pickets = [
            Part.makeBox(
                20.0, 20.0, 900.0 + 0.5 * x - plumb + 10.0, FreeCAD.Vector(x - 10.0, -10.0, 0.0)
            )
            for x in (330.0, 660.0)
        ]
        (jointed,), mortised = make_handrail_joinery([rail], posts, pickets)
        self.assertTrue(jointed.isValid())
        self.assertEqual(len(jointed.Solids), 1)
        for post, original in zip(mortised, posts):
            self.assertTrue(post.isValid())
            self.assertEqual(len(post.Solids), 1)
            self.assertLess(jointed.common(post).Volume, 1e-6)
            # A tenon a third of the rail's width, as long as the rail went
            # in, with a shoulder above and below it.
            tenon = jointed.common(original)
            self.assertAlmostEqual(tenon.BoundBox.YLength, 50.0 / 3.0, places=6)
            self.assertAlmostEqual(tenon.BoundBox.XLength, 35.0, places=6)
            self.assertAlmostEqual(tenon.Volume, 35.0 * 50.0 / 3.0 * plumb / 2.0, places=3)
            self.assertAlmostEqual(original.Volume - post.Volume, tenon.Volume, places=3)
        for picket in pickets:
            self.assertLess(jointed.common(picket).Volume, 1e-6)
            self.assertLess(jointed.distToShape(picket)[0], 1e-6)
        # A rail running right through a post is no end joint: left alone.
        through = Part.makeBox(70.0, 70.0, 1600.0, FreeCAD.Vector(465.0, -35.0, 0.0))
        (same,), (untouched,) = make_handrail_joinery([rail], [through], [])
        self.assertAlmostEqual(same.Volume, rail.Volume, places=6)
        self.assertAlmostEqual(untouched.Volume, through.Volume, places=6)

    def test_stair_joinery_finger_joints_boards_into_each_other(self):
        from stairdesigner.geometry_joinery import make_stair_joinery

        # A 40 mm board whose end butts the side of another 40 mm board,
        # both 250 mm high: seven courses, three of them fingers.
        incoming = Part.makeBox(1000.0, 40.0, 250.0)
        crossing = Part.makeBox(40.0, 1000.0, 250.0, FreeCAD.Vector(1000.0, -480.0, 0.0))
        (joined, housed), _posts, _steps = make_stair_joinery(
            [incoming, crossing], [], [], finger_joints=True
        )
        for shape in (joined, housed):
            self.assertTrue(shape.isValid())
            self.assertEqual(len(shape.Solids), 1)
        self.assertLess(joined.common(housed).Volume, 1e-6)
        fingers = joined.Volume - incoming.Volume
        self.assertAlmostEqual(fingers, 3.0 * 40.0 * 40.0 * 250.0 / 7.0, places=3)
        self.assertAlmostEqual(crossing.Volume - housed.Volume, fingers, places=3)
        # The fingers run right through the other board, which keeps the
        # top and the bottom of the joint.
        self.assertAlmostEqual(joined.BoundBox.XMax, 1040.0, places=6)
        course = 250.0 / 7.0
        for index in range(7):
            point = FreeCAD.Vector(1020.0, 20.0, (index + 0.5) * course)
            self.assertEqual(joined.isInside(point, 1e-6, False), index % 2 == 1, index)
            self.assertEqual(housed.isInside(point, 1e-6, False), index % 2 == 0, index)

    def test_finger_joint_type_interlocks_the_wall_boards(self):
        stair, flights = self._short_inner_side_stair("Housed stringer", handrails=False)
        self.assertEqual(stair.StringerJointType, "Mortise and tenon")
        thickness = stair.StringerThickness.Value

        def shares():
            # How much of the corner block at the flight seam each of the
            # two wall boards meeting there holds.
            left = [part for part in stair.StringersGroup.Group if part.Side == "Left"]
            first = next(part.Shape for part in left if part.SourceFlight == flights[0])
            second = max(
                (part.Shape for part in left if part.SourceFlight == flights[1]),
                key=lambda shape: shape.Volume,
            )
            for shape in (first, second):
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
            self.assertLess(first.common(second).Volume, 1e-3)
            bounds = first.BoundBox
            square = Part.makeBox(
                thickness,
                bounds.YLength,
                5000.0,
                FreeCAD.Vector(bounds.XMax - thickness, bounds.YMin, -100.0),
            )
            held = [shape.common(square).Volume for shape in (first, second)]
            return [volume / sum(held) for volume in held]

        # A stub tenon is a small part of the block; fingers share it.
        self.assertLess(min(shares()), 0.25)
        stair.StringerJointType = "Finger joint"
        self.assertGreater(min(shares()), 0.3)

    def test_stair_joinery_butts_a_board_running_past_another(self):
        from stairdesigner.geometry_joinery import make_stair_joinery

        # The second board runs 20 mm past the first one, level with it:
        # cut at the first, that end stands free beyond it.
        first = Part.makeBox(1000.0, 40.0, 200.0, FreeCAD.Vector(0.0, 20.0, 200.0))
        second = Part.makeBox(40.0, 800.0, 200.0, FreeCAD.Vector(20.0, 0.0, 200.0))
        (kept, butted), _posts, _steps = make_stair_joinery([first, second], [], [])
        self.assertEqual(len(butted.Solids), 1)
        self.assertLess(kept.common(butted).Volume, 1e-6)
        # The end beyond the first board is gone: the second one stops at
        # it, but for its tenon.
        self.assertGreater(butted.BoundBox.YMin, 20.0 + 1.0)
        # A board crossing another mid-length is no butt joint: both of
        # its halves stay.
        crossing = Part.makeBox(40.0, 800.0, 200.0, FreeCAD.Vector(480.0, -380.0, 200.0))
        (_kept, crossed), _posts, _steps = make_stair_joinery([first, crossing], [], [])
        self.assertAlmostEqual(crossed.BoundBox.YMin, -380.0, places=6)
        self.assertAlmostEqual(crossed.BoundBox.YMax, 420.0, places=6)

    def test_notched_board_keeps_its_timber_under_winder_cuts(self):
        from stairdesigner.geometry_stringer_path import notched_stringer_throat
        from stairdesigner.geometry_stringer_shapes import make_notched_stringer_shape

        # What a 250 mm board leaves under the cuts of regular 200 x 250
        # steps with 40 mm treads, square to the board and plumb.
        pitch = math.hypot(250.0, 200.0) / 250.0
        throat = notched_stringer_throat(200.0, 250.0, 40.0, 250.0)
        self.assertAlmostEqual(throat, 250.0 - 240.0 / pitch, places=9)

        def board(stations):
            sections = [
                BalancedSection(
                    center=(station, 450.0),
                    tangent=(1.0, 0.0),
                    left=(station, 900.0),
                    right=(station, 0.0),
                    station=float(index) * 250.0,
                    width=900.0,
                    flight_index=0,
                    riser_index=index + 1,
                )
                for index, station in enumerate(stations)
            ]
            shape = make_notched_stringer_shape(
                sections, 200.0, 40.0, "Left", 40.0, 250.0, 20.0, 0.0, 0.0, throat
            )
            self.assertTrue(shape.isValid())
            self.assertEqual(len(shape.Solids), 1)
            # The timber plumb under the inner corner of each cut.
            return shape, [
                (index * 200.0 - 40.0) - self._bottom_at(shape, stations[index] - 0.5, 860.0)
                for index in range(1, len(stations) - 1)
            ]

        # Along a regular flight the lower edge stays the straight line the
        # board's width sets below the nosings.
        regular, timbers = board([250.0 * index for index in range(7)])
        self.assertTrue(all(edge.Curve.TypeId == "Part::GeomLine" for edge in regular.Edges))
        for timber in timbers:
            self.assertAlmostEqual(timber, throat * pitch + 0.5 * 0.8, places=6)

        # Winders stretch two steps to 450 and 500 mm along the board: a
        # straight edge would leave some 20 mm under their cuts. The edge
        # runs under them instead, keeping the regular step's timber.
        _winding, timbers = board([0.0, 250.0, 700.0, 1200.0, 1450.0, 1700.0])
        for timber in timbers:
            self.assertGreaterEqual(timber, throat - 1e-3)
            self.assertLess(timber, 2.0 * throat)

    def test_stub_tenons_keep_their_minimum_thickness(self):
        from stairdesigner.geometry_joinery import _tenon_from_face

        # A third of the board, but never under 12 mm on a thin one.
        for board, expected in ((27.0, 12.0), (45.0, 15.0)):
            corners = [
                FreeCAD.Vector(0.0, 0.0, 0.0),
                FreeCAD.Vector(0.0, board, 0.0),
                FreeCAD.Vector(0.0, board, 250.0),
                FreeCAD.Vector(0.0, 0.0, 250.0),
            ]
            end = Part.Face(Part.makePolygon(corners + corners[:1]))
            tenon = _tenon_from_face(end, FreeCAD.Vector(1.0, 0.0, 0.0), 45.0)
            self.assertAlmostEqual(tenon.BoundBox.YLength, expected, places=6)
            self.assertAlmostEqual(tenon.BoundBox.XLength, 45.0, places=6)
            self.assertAlmostEqual(tenon.BoundBox.Center.y, board / 2.0, places=6)

    def test_stair_joinery_tenons_board_into_abutting_board(self):
        from stairdesigner.geometry_joinery import make_stair_joinery

        # A 40 mm board whose end butts the side of another 40 mm board.
        incoming = Part.makeBox(1000.0, 40.0, 250.0)
        crossing = Part.makeBox(40.0, 1000.0, 250.0, FreeCAD.Vector(1000.0, -480.0, 0.0))
        (joined, housed), posts, _steps = make_stair_joinery([incoming, crossing], [], [])
        self.assertEqual(posts, [])
        tenon = joined.Volume - incoming.Volume
        self.assertGreater(tenon, 0.0)
        self.assertAlmostEqual(crossing.Volume - housed.Volume, tenon, places=3)
        self.assertLess(joined.common(housed).Volume, 1e-6)
        self.assertLess(joined.BoundBox.XMax, 1040.0 - 1.0)

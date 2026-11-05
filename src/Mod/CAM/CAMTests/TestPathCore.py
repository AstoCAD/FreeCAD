# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2016 sliptonic
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

import math

import FreeCAD
import Path
from CAMTests.PathTestUtils import PathTestBase


class TestPathCore(PathTestBase):
    def test00(self):
        """Test Path command core functionality"""
        # create empty command
        c = Path.Command()
        self.assertIsInstance(c, Path.Command)

        # change name
        c.Name = "G1"
        self.assertEqual(c.Name, "G1")

        # Assign Parameters
        c.Parameters = {"X": 1, "Y": 0}
        self.assertEqual(c.Parameters, {"Y": 0.0, "X": 1.0})

        # change parameters
        c.Parameters = {"X": 1, "Y": 0.5}
        self.assertEqual(c.Parameters, {"Y": 0.5, "X": 1})

        # output gcode
        self.assertEqual(c.toGCode(), "G1 X1.000000 Y0.500000")

        # create and assign name in one
        c2 = Path.Command("G2")
        self.assertEqual(c2.Name, "G2")

        # Create Path and parameters in one
        c3 = Path.Command("G1", {"X": 34, "Y": 1.2})
        self.assertEqual(str(c3), "Command G1 [ X:34 Y:1.2 ]")
        c4 = Path.Command("G1X4Y5")
        self.assertEqual(str(c4), "Command G1 [ X:4 Y:5 ]")

        # use placement
        self.assertEqual(str(c3.Placement), "Placement [Pos=(34,1.2,0), Yaw-Pitch-Roll=(0,0,0)]")
        self.assertEqual(c3.toGCode(), "G1 X34.000000 Y1.200000")
        p1 = FreeCAD.Placement()
        p1.Base = FreeCAD.Vector(3, 2, 1)
        self.assertEqual(str(p1), "Placement [Pos=(3,2,1), Yaw-Pitch-Roll=(0,0,0)]")
        c5 = Path.Command("g1", p1)
        self.assertEqual(str(c5), "Command G1 [ X:3 Y:2 Z:1 ]")
        p2 = FreeCAD.Placement()
        p2.Base = FreeCAD.Vector(5, 0, 0)

        # overwrite placement
        c5.Placement = p2
        self.assertEqual(str(c5), "Command G1 [ X:5 ]")
        self.assertEqual(c5.x, 5.0)

        # overwrite individual parameters
        c5.x = 10
        self.assertEqual(c5.x, 10.0)
        c5.y = 2
        self.assertEqual(str(c5), "Command G1 [ X:10 Y:2 ]")

        # set from gcode
        c3.setFromGCode("G1X1Y0")
        self.assertEqual(str(c3), "Command G1 [ X:1 Y:0 ]")

        # set from gcode with scientific notation
        c3.setFromGCode("G1X1Y-1.2345e-06Z10")
        self.assertEqual(str(c3), "Command G1 [ X:1 Y:-1.2345e-06 Z:10 ]")

    def test01(self):
        """Test that assigning Parameters replaces the parameter set"""
        c = Path.Command("G1", {"X": 1, "Y": 2, "Z": 3})

        # keys missing from the assigned dictionary are removed
        c.Parameters = {"X": 5}
        self.assertEqual(c.Parameters, {"X": 5.0})
        self.assertEqual(c.toGCode(), "G1 X5.000000")

        # the removed parameters no longer feed the placement
        self.assertEqual(c.Placement.Base, FreeCAD.Vector(5, 0, 0))

        # an empty dictionary clears every parameter
        c.Parameters = {}
        self.assertEqual(c.Parameters, {})
        self.assertEqual(c.toGCode(), "G1")

        # keys are normalised to upper case and values to float
        c.Parameters = {"x": 1, "f": 2}
        self.assertEqual(c.Parameters, {"X": 1.0, "F": 2.0})

        # read-modify-write of a single parameter keeps the others
        params = c.Parameters
        params["Y"] = 7
        c.Parameters = params
        self.assertEqual(c.Parameters, {"X": 1.0, "F": 2.0, "Y": 7.0})

        # assignment does not empty the caller's dictionary, so the same
        # dictionary can be assigned to another command afterwards
        self.assertEqual(params, {"X": 1.0, "F": 2.0, "Y": 7.0})
        d = Path.Command("G0", {"Z": 10})
        d.Parameters = params
        self.assertEqual(d.Parameters, {"X": 1.0, "F": 2.0, "Y": 7.0})

        # a bad value leaves the existing parameters untouched
        with self.assertRaises(TypeError):
            c.Parameters = {"X": "one"}
        self.assertEqual(c.Parameters, {"X": 1.0, "F": 2.0, "Y": 7.0})
        with self.assertRaises(TypeError):
            c.Parameters = {1: 1.0}
        self.assertEqual(c.Parameters, {"X": 1.0, "F": 2.0, "Y": 7.0})

        # a replaced command round-trips through a Path
        c.Parameters = {"Z": -1}
        p = Path.Path([c])
        self.assertEqual(p.Commands[0].Parameters, {"Z": -1.0})
        self.assertEqual(p.toGCode(), "G1 Z-1.000000\n")

    def test10(self):
        """Test Path Object core functionality"""

        c1 = Path.Command("g1", {"x": 1, "y": 0})
        c2 = Path.Command("g1", {"x": 0, "y": 2})
        p = Path.Path([c1, c2])
        self.assertAlmostEqual(str(p), "Path [ size:2 length:3.2361 ]", places=4)

        self.assertEqual(str(p.Commands), "[Command G1 [ X:1 Y:0 ], Command G1 [ X:0 Y:2 ]]")
        self.assertAlmostEqual(p.Length, 3.2361, places=4)
        p.addCommands(c1)
        self.assertEqual(
            p.toGCode(),
            "G1 X1.000000 Y0.000000\nG1 X0.000000 Y2.000000\nG1 X1.000000 Y0.000000\n",
        )

        lines = """
G0X-0.5905Y-0.3937S3000M03
G0Z0.125
G1Z-0.004F3
G1X0.9842Y-0.3937F14.17
G1X0.9842Y0.433
G1X-0.5905Y0.433
G1X-0.5905Y-0.3937
G0Z0.5
"""

        output = """G0 S3000.000000 X-0.590500 Y-0.393700
M03
G0 Z0.125000
G1 F3.000000 Z-0.004000
G1 F14.170000 X0.984200 Y-0.393700
G1 X0.984200 Y0.433000
G1 X-0.590500 Y0.433000
G1 X-0.590500 Y-0.393700
G0 Z0.500000
"""

        # create a path directly form a piece of gcode.
        p = Path.Path()
        p.setFromGCode(lines)
        self.assertEqual(p.toGCode(), output)

    def test11(self):
        """Test that Path.Path(gcode) raises on badly formatted gcode (#31015)"""
        for gcode in ("G1 X", "GG", "(a) Mill side)", "G81 X1; RetractMode:'G98'"):
            with self.subTest(gcode=gcode):
                # same exception as Path.setFromGCode(), not a C++ exception escaping
                with self.assertRaises(FreeCAD.Base.BadFormatError):
                    Path.Path().setFromGCode(gcode)
                with self.assertRaises(FreeCAD.Base.BadFormatError):
                    Path.Path(gcode)
        self.assertEqual(Path.Path("G1 X1").toGCode(), "G1 X1.000000\n")

    def test12(self):
        """Test Path.Area.getRestArea with cleared areas that were not built yet"""
        import Part

        area = Path.Area()
        area.add(Part.makePlane(10, 10))
        built = Path.Area()
        built.add(Part.makePlane(5, 10))
        built.getShape()
        unbuilt = Path.Area()
        unbuilt.add(Part.makePlane(5, 10))

        # an area that was never built used to crash, it gives the same rest area as a built one
        expected = area.getRestArea([built], 1.0)
        self.assertIsNotNone(expected)
        rest = area.getRestArea([unbuilt], 1.0)
        self.assertIsNotNone(rest)
        self.assertGreater(expected.getShape().Length, 0)
        self.assertRoughly(rest.getShape().Length, expected.getShape().Length, 1e-6)
        # an empty cleared area raises like any other use of an empty area
        with self.assertRaises(ValueError):
            area.getRestArea([Path.Area()], 1.0)
        # an area of a solid with SectionCount only builds sections: it has no planar area to
        # give, as the cleared area or as the area itself
        sections = Path.Area(SectionCount=2)
        sections.add(Part.makeBox(10, 10, 10))
        with self.assertRaises(ValueError):
            area.getRestArea([sections], 1.0)
        with self.assertRaises(ValueError):
            sections.getRestArea([built], 1.0)

    def test50(self):
        """Test Path.Length calculation"""
        commands = []
        commands.append(Path.Command("G1", {"X": 1}))
        commands.append(Path.Command("G1", {"Y": 1}))
        path = Path.Path(commands)

        self.assertEqual(path.Length, 2)

    def test51(self):
        """Test Path arc length and cycle time calculations"""
        path = Path.Path(
            [
                Path.Command("G0 X2 Y0"),
                Path.Command("G3 X3 Y1 I0 J1"),
            ]
        )
        expected_length = 2 + math.pi / 2
        self.assertAlmostEqual(path.Length, expected_length, places=12)
        self.assertAlmostEqual(path.getCycleTime(1, 1, 1), expected_length, places=12)

        absolute_center_path = Path.Path(
            [
                Path.Command("G0 X2 Y0"),
                Path.Command("G90.1"),
                Path.Command("G3 X3 Y1 I2 J1"),
            ]
        )
        self.assertAlmostEqual(absolute_center_path.Length, expected_length, places=12)

    def test_collinear_radial_mismatch_bound_box(self):
        """A rounded arc endpoint still produces full-circle bounds."""
        for direction in ("G2", "G3"):
            with self.subTest(direction=direction):
                path = Path.Path(
                    [
                        Path.Command("G17"),
                        Path.Command("G90"),
                        Path.Command("G91.1"),
                        Path.Command("G0 X25 Y0 Z0"),
                        Path.Command(f"{direction} X25.001 Y0 I-5 J0"),
                    ]
                )
                bounds = path.BoundBox
                self.assertAlmostEqual(bounds.XMin, 0.0, places=6)
                self.assertAlmostEqual(bounds.XMax, 25.001, places=6)
                self.assertLess(bounds.YMin, -4.9)
                self.assertGreater(bounds.YMax, 4.9)

    def test52(self):
        """Test full circle arcs whose radius vector rounds to a nonzero angle (#32741)"""
        i = -3.690986636971033
        j = 7.094630419146597e-06
        radius = math.hypot(i, j)
        for name in ("G2", "G3"):
            with self.subTest(name=name):
                path = Path.Path(
                    [
                        Path.Command("G0", {"X": 0, "Y": 0, "Z": 0}),
                        Path.Command(name, {"I": i, "J": j, "K": 0, "X": 0, "Y": 0, "Z": 0}),
                    ]
                )
                self.assertAlmostEqual(path.Length, 2 * math.pi * radius, places=6)
                bb = path.BoundBox
                # the walker approximates the circle with segments
                self.assertGreater(bb.XLength, 1.9 * radius)
                self.assertGreater(bb.YLength, 1.9 * radius)

    def test53(self):
        """Test rebasing a closed wire whose vertices are off its curve ends (#33344)"""
        import Part

        V = FreeCAD.Vector
        gap = 1e-5
        # A square whose second edge runs backwards and is slightly short, so
        # the shared vertices are a few microns off the curve end points, as
        # happens with offset wires.
        edges = [
            Part.makeLine(V(0, 0, 0), V(10, 0, 0)),
            Part.makeLine(V(10, 10 - gap, 0), V(10 + gap, gap, 0)),
            Part.makeLine(V(10, 10, 0), V(0, 10, 0)),
            Part.makeLine(V(0, 10, 0), V(0, 0, 0)),
        ]
        for edge in edges:
            edge.fixTolerance(1e-4)
        wire = Part.Wire(edges)
        self.assertTrue(wire.isClosed())

        for orientation in (0, 1):
            for start in (V(5, -1, 0), V(11, 5, 0), V(5, 11, 0), V(-1, 5, 0)):
                with self.subTest(orientation=orientation, start=start):
                    wires = Path.sortWires([wire], start=start, orientation=orientation)[0]
                    self.assertEqual(len(wires), 1)
                    self.assertTrue(wires[0].isClosed())
                    self.assertAlmostEqual(wires[0].Length, wire.Length, places=3)

    def test54(self):
        """Test rebasing a circle keeps its direction"""
        import Part

        V = FreeCAD.Vector

        def signedArea(wire):
            points = wire.discretize(100)
            return sum(p.x * q.y - q.x * p.y for p, q in zip(points, points[1:])) / 2

        circle = Part.Wire([Part.makeCircle(5)])
        for orientation in (0, 1):
            for wire in (circle, circle.reversed()):
                # a start point on the seam does not rebase the wire
                seam = Path.sortWires([wire], start=V(10, 0, 0), orientation=orientation)[0]
                expected = signedArea(seam[0])
                for start in (V(0, 10, 0), V(-7, -7, 0)):
                    with self.subTest(orientation=orientation, area=signedArea(wire), start=start):
                        wires = Path.sortWires([wire], start=start, orientation=orientation)[0]
                        self.assertEqual(len(wires), 1)
                        self.assertTrue(wires[0].isClosed())
                        self.assertAlmostEqual(signedArea(wires[0]), expected, places=1)

    # Command (App/Command.cpp) does not try to correctly parse modal g-code.
    # (strings with just the axis, missing the "command" part).
    # As implemented, Command (setFromGCode()) skips non-alpha leading chars (unless comment).
    # So, " X1" is the Command.Name X1, not the axis X.
    # Similarly, it does not try to render a modal via toGCode(),
    # Path.Command("",{"X":1}).toGCode() gives " X1.00000".
    # Code should not rely on "modal" behavior.
    # No tests around this, therefore.

    def test_ramp_cycle_time(self):
        """
        Test that getCycleTime for a ramp move uses F feed rate, not the default
        vertical or horizontal feed rate.

        The test path starts with a G1 setting the feed, then a G0 setting the
        rapid feed, then does the ramp. The ramp should use the feed from the G1
        """

        h_feed = 600.0 / 60
        v_feed = 300.0 / 60
        rapid = 3000.0 / 60

        g1_length = 5.0
        g0_length = 5.0

        dx = 3
        dz = -4
        ramp_length = math.hypot(dx, dz)

        def check_ramp_cycle_time(feed):
            with self.subTest(feed=feed):
                path = Path.Path(
                    [
                        Path.Command("G1", {"X": g1_length, "F": feed}),
                        Path.Command("G0", {"Y": g0_length, "F": rapid}),
                        Path.Command("G1", {"X": g1_length + dx, "Z": dz, "F": feed}),
                    ]
                )
                t = path.getCycleTime(h_feed, v_feed, rapid)

                t_g1 = g1_length / feed
                t_g0 = g0_length / rapid
                t_ramp = ramp_length / feed
                t_expected = t_g1 + t_g0 + t_ramp

                self.assertAlmostEqual(t, t_expected)

        check_ramp_cycle_time(h_feed)
        check_ramp_cycle_time(v_feed)
        check_ramp_cycle_time((h_feed + v_feed) / 2)

    def test_cleared_area_plunge_retract(self):
        """A plunge followed by a retract at the same XY clears a circle the size of the tool."""
        diameter = 2
        bbox = FreeCAD.BoundBox(-10, -10, -10, 10, 10, 10)

        def area_cleared(commands):
            path = Path.Path([Path.Command(c) for c in commands])
            area = path.getClearedArea(diameter, 0, bbox)
            area.setParams(Fill=1)  # return a Face, instead of wires
            return area.getShape().Area

        plunge_gcodes = [["G0 X5 Y5 Z10", "G1 Z-1"]]  # plunge
        plunge_gcodes.append(plunge_gcodes[-1] + ["G0 Z10"])  # plunge, retract
        plunge_gcodes.append(plunge_gcodes[-1] + ["G1 Z-1"])  # plunge, retract, plunge
        areas_cleared = [area_cleared(gcode) for gcode in plunge_gcodes]

        # Each cleared area is the tool circle, oversized by getClearedArea's buffer of
        # 3 * Accuracy. Assert that the area is as expected
        accuracy = Path.Area.getDefaultParams()["Accuracy"]
        radius = diameter / 2 + 3 * accuracy
        for gcode, area in zip(plunge_gcodes, areas_cleared):
            with self.subTest(gcode=gcode):
                self.assertAlmostEqual(area, math.pi * radius**2)

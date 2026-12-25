# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2013 Yorik van Havre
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

# Unit tests for the Arch wall module

import os
import Arch
import Draft
import Part
import FreeCAD as App
from bimtests import TestArchBase
from draftutils.messages import _msg


class TestArchRoof(TestArchBase.TestArchBase):

    def testRoof(self):
        operation = "Checking Arch Roof..."
        self.printTestMessage(operation)

        r = Draft.make_rectangle(length=2, height=-1)
        r.recompute()  # required before calling Arch.makeRoof
        ro = Arch.makeRoof(r)
        self.assertTrue(ro, "Arch Roof failed")

    def testRoof81Permutations(self):
        """Create 81 roofs using a range of arguments."""
        operation = "Arch Roof testRoof81Permutations"
        self.printTestMessage(operation)

        pts = [
            App.Vector(0, 0, 0),
            App.Vector(2000, 0, 0),
            App.Vector(4000, 0, 0),
            App.Vector(4000, 4000, 0),
            App.Vector(0, 4000, 0),
        ]
        ptsMod = [App.Vector(2000, 0, 0), App.Vector(2000, -1000, 0), App.Vector(2000, 1000, 0)]
        angsMod = [[60, 60], [30, 60], [60, 30]]
        runsMod = [[500, 500], [400, 500], [500, 400]]
        overhangsMod = [[100, 100], [100, 200], [200, 100]]
        delta = 6000
        pla = App.Placement()
        for iY in range(9):
            for iX in range(9):
                pts[1] = ptsMod[iY % 3]  # to get different edge angles
                angsLst = angsMod[iY // 3] + [90, 90, 90]
                runsLst = runsMod[iX % 3] + [0, 0, 0]
                overhangsLst = overhangsMod[iX // 3] + [0, 0, 0]
                pla.Base = App.Vector(iX * delta, iY * delta, 0)
                wire = Draft.make_wire(pts, closed=True)
                wire.MakeFace = False
                wire.Placement = pla
                wire.recompute()  # required before calling Arch.makeRoof
                roof = Arch.makeRoof(wire, angles=angsLst, run=runsLst, overhang=overhangsLst)
                roof.recompute()
                self.assertFalse(roof.Shape.isNull(), "'{}' failed".format(operation))
                self.assertTrue(roof.Shape.isValid(), "'{}' failed".format(operation))

    def testRoofAllAngles90(self):
        """Create a roof with the angles of all segments set at 90 degrees.
        This corner case results in a flat roof.
        """
        operation = "Arch Roof testRoofAllAngles90"
        self.printTestMessage(operation)

        pts = [
            App.Vector(0, 0, 0),
            App.Vector(2000, 0, 0),
            App.Vector(2000, 2000, 0),
            App.Vector(0, 2000, 0),
        ]

        wire = Draft.make_wire(pts, closed=True)
        wire.MakeFace = False
        wire.recompute()  # required before calling Arch.makeRoof
        roof = Arch.makeRoof(wire, angles=[90, 90, 90, 90])
        roof.recompute()
        self.assertFalse(roof.Shape.isNull(), "'{}' failed".format(operation))
        self.assertTrue(roof.Shape.isValid(), "'{}' failed".format(operation))

    def testRoofApex(self):
        """Create a hipped roof that relies on apex calculation. The roof has
        2 triangular segments with a single apex point.
        """
        operation = "Arch Roof testRoofApex"
        self.printTestMessage(operation)

        rec = Draft.make_rectangle(length=4000, height=3000, face=False)
        rec.recompute()  # required before calling Arch.makeRoof
        roof = Arch.makeRoof(
            rec,
            angles=[30, 40, 50, 60],
            run=[2000, 0, 2000, 0],
            idrel=[-1, 0, -1, 0],
            thickness=[50.0],
            overhang=[100.0],
        )
        roof.recompute()
        self.assertFalse(roof.Shape.isNull(), "'{}' failed".format(operation))
        self.assertTrue(roof.Shape.isValid(), "'{}' failed".format(operation))

    def testRoofSingleEavePoint(self):
        """Create a roof with a single triangular segment that has a single
        eave point.
        """
        operation = "Arch Roof testRoofSingleEavePoint"
        self.printTestMessage(operation)

        pts = [
            App.Vector(0, 0, 0),
            App.Vector(2000, 0, 0),
            App.Vector(4000, 2000, 0),
            App.Vector(-2000, 2000, 0),
        ]
        wire = Draft.make_wire(pts, closed=True)
        wire.MakeFace = False
        wire.recompute()  # required before calling Arch.makeRoof
        roof = Arch.makeRoof(
            wire, angles=[45, 90, 90, 90], run=[1000, 0, 0, 0], overhang=[1000, 0, 0, 0]
        )
        roof.recompute()
        self.assertFalse(roof.Shape.isNull(), "'{}' failed".format(operation))
        self.assertTrue(roof.Shape.isValid(), "'{}' failed".format(operation))

    def test_makeRoof(self):
        """Test the makeRoof function."""
        operation = "Testing makeRoof function"
        self.printTestMessage(operation)

        roof = Arch.makeRoof(name="TestRoof")
        self.assertIsNotNone(roof, "makeRoof failed to create a roof object.")
        self.assertEqual(roof.Label, "TestRoof", "Roof label is incorrect.")

    def test_roof_subtraction(self):
        """Test the ArchRoof getSubVolume function."""
        operation = "Arch Roof subtraction (roof brep has small inaccuracies)"
        self.printTestMessage(operation)

        brep_file = os.path.join(os.path.dirname(__file__), "test_roof_subtraction.brep")
        shp = Part.Shape()
        shp.importBrep(brep_file)
        obj = Part.show(shp)
        roof = Arch.makeRoof(obj)

        points = [App.Vector(-5000, 5000, 0), App.Vector(15000, 5000, 0)]
        line = Draft.make_wire(points)
        wall = Arch.makeWall(line, height=3000)

        App.ActiveDocument.recompute()
        vol = wall.Shape.Volume
        wall.Subtractions = [roof]
        App.ActiveDocument.recompute()
        vol_new = wall.Shape.Volume
        self.assertNotEqual(vol, vol_new, "Roof sub volume is incorrect")

    def test_roof_clone_subtraction(self):
        """A clone of a roof is subtracted from a wall like the roof itself."""
        operation = "Arch Roof subtraction of a clone"
        self.printTestMessage(operation)

        wire = Draft.make_rectangle(4000, 3000)
        wire.recompute()  # required before calling Arch.makeRoof
        roof = Arch.makeRoof(wire, angles=[45.0, 45.0, 45.0, 45.0])
        line = Draft.make_wire([App.Vector(0, 1500, 0), App.Vector(4000, 1500, 0)])
        wall = Arch.makeWall(line, width=200, height=5000)
        offset = App.Vector(10000, 2000, 500)
        far_line = Draft.make_wire([point + offset for point in line.Points])
        far_wall = Arch.makeWall(far_line, width=200, height=5000)
        App.ActiveDocument.recompute()
        full_volume = wall.Shape.Volume

        clone = Draft.make_clone(roof, delta=offset)
        clone.Placement.Base = roof.Placement.Base + offset
        wall.Subtractions = [roof]
        far_wall.Subtractions = [clone]
        App.ActiveDocument.recompute()

        self.assertTrue(far_wall.isValid())
        self.assertLess(wall.Shape.Volume, full_volume * 0.9)
        self.assertAlmostEqual(far_wall.Shape.Volume / wall.Shape.Volume, 1.0, places=6)

        # So is a Draft clone of the roof, as Draft Scale makes one.
        draft_clone = Draft.make_clone(roof, delta=offset, forcedraft=True)
        draft_clone.Placement.Base = roof.Placement.Base + offset
        far_wall.Subtractions = [draft_clone]
        App.ActiveDocument.recompute()
        self.assertTrue(far_wall.isValid())
        self.assertAlmostEqual(far_wall.Shape.Volume / wall.Shape.Volume, 1.0, places=6)
        far_wall.Subtractions = [clone]
        App.ActiveDocument.removeObject(draft_clone.Name)
        App.ActiveDocument.recompute()

        # The clone keeps its shape without the original roof, and the wall can still be built.
        App.ActiveDocument.removeObject(roof.Name)
        clone.touch()
        App.ActiveDocument.recompute()
        self.assertTrue(far_wall.isValid())

    def test_roof_draft_clone_sub_volume(self):
        """The volume subtracted for a Draft clone of a roof is moved and scaled as the clone."""
        operation = "Arch Roof sub volume of moved and scaled Draft clones"
        self.printTestMessage(operation)

        wire = Draft.make_rectangle(4000, 3000)
        wire.recompute()  # required before calling Arch.makeRoof
        roof = Arch.makeRoof(wire, angles=[45.0, 45.0, 45.0, 45.0])
        roof.Placement = App.Placement(
            App.Vector(1000, 2000, 300), App.Rotation(App.Vector(0, 0, 1), 30)
        )
        box = App.ActiveDocument.addObject("Part::Box", "Box")
        box.Placement.Base = App.Vector(-9000, 0, 0)
        App.ActiveDocument.recompute()

        # Two solids that move with the roof: a part of its volume, and the space around it.
        volume = roof.Proxy.getSubVolume(roof).copy()
        volume.Placement = roof.Placement.inverse().multiply(volume.Placement)
        space = Part.makeBox(6000, 5000, 4000, App.Vector(-1000, -1000, -1000))
        inside = App.ActiveDocument.addObject("Part::Feature", "Inside")
        inside.Shape = space.common(volume)
        outside = App.ActiveDocument.addObject("Part::Feature", "Outside")
        outside.Shape = space.cut(volume)
        inside.Placement = outside.Placement = roof.Placement
        self.assertGreater(inside.Shape.Volume, 1e9)
        self.assertGreater(outside.Shape.Volume, 1e9)

        placement = App.Placement(
            App.Vector(20000, 5000, 500), App.Rotation(App.Vector(0, 0, 1), -20)
        )
        # Draft Scale makes a compound for a scale that is not uniform.
        for others, scale, compound in (
            ([], (1, 1, 1), False),
            ([], (2, 2, 2), False),
            ([], (1, 2, 0.5), False),
            ([], (1, 1, 1), True),
            ([], (1, 2, 0.5), True),
            ([box], (1, 2, 0.5), False),
        ):
            with self.subTest(others=len(others), scale=scale, compound=compound):
                shapes = []
                for source in (roof, inside, outside):
                    clone = Draft.make_clone([source, *others], forcedraft=True)
                    clone.ForceCompound = compound
                    clone.Scale = App.Vector(scale)
                    clone.Placement = placement
                    App.ActiveDocument.recompute()
                    shapes.append(clone)
                sub_volume = shapes[0].Proxy.getSubVolume(shapes[0])
                expected = shapes[1].Shape
                common = sub_volume.common(expected).Volume
                self.assertAlmostEqual(common / expected.Volume, 1.0, places=4)
                around = shapes[2].Shape.Solids[0]
                common = sub_volume.common(around).Volume
                self.assertAlmostEqual(common / around.Volume, 0.0, places=4)

# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2011 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

import math
import unittest

import FreeCAD
import Part
import Sketcher
from TestPropertyFloatNaN import restoreValueAsFromFile


class TestRevolve(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestRevolve")

    def testRevolveFace(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.Revolution = self.Doc.addObject("PartDesign::Revolution", "Revolution")
        self.Revolution.Profile = (self.Box, ["Face6"])
        self.Revolution.ReferenceAxis = (self.Doc.Y_Axis, [""])
        self.Revolution.Angle = 180.0
        self.Revolution.Reversed = 1
        self.Body.addObject(self.Revolution)
        self.Doc.recompute()
        # depending on if refinement is done we expect 8 or 10 faces
        self.assertIn(len(self.Revolution.Shape.Faces), (8, 10))

    def testGrooveFace(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.Groove = self.Doc.addObject("PartDesign::Groove", "Groove")
        self.Groove.Profile = (self.Box, ["Face6"])
        self.Groove.ReferenceAxis = (self.Doc.X_Axis, [""])
        self.Groove.Angle = 180.0
        self.Groove.Reversed = 1
        self.Body.addObject(self.Groove)
        self.Doc.recompute()
        self.assertEqual(len(self.Groove.Shape.Faces), 5)

    def _makeGrooveOnSquare(self, withCylinder):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        if withCylinder:
            cylinder = body.newObject("PartDesign::AdditiveCylinder", "Cylinder")
            cylinder.Radius = 6
            cylinder.Height = 10
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        xzPlane = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"][0]
        sketch.AttachmentSupport = (xzPlane, [""])
        sketch.MapMode = "FlatFace"
        points = [
            FreeCAD.Vector(5, 4, 0),
            FreeCAD.Vector(7, 4, 0),
            FreeCAD.Vector(7, 6, 0),
            FreeCAD.Vector(5, 6, 0),
        ]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(points[i], points[(i + 1) % 4]))
        groove = body.newObject("PartDesign::Groove", "Groove")
        groove.Profile = sketch
        groove.ReferenceAxis = (sketch, ["V_Axis"])
        groove.Angle = 360
        self.Doc.recompute()
        return groove

    def _checkSecondAxisOnPadFace(self, featureType, volume):
        # https://github.com/FreeCAD/FreeCAD/issues/24489
        # Revolving a face of the Pad about one axis attached curves and surfaces to the edges
        # of the Pad itself, and the revolution about the next axis then went wrong until the
        # Pad was rebuilt.
        body = self.Doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        # the failure depends on the order of the lines
        points = [FreeCAD.Vector(x, y, 0) for x, y in ((-5, -5), (5, -5), (5, 5), (-5, 5))]
        for start, end in zip(points, points[1:] + points[:1]):
            sketch.addGeometry(Part.LineSegment(start, end), False)
        self.Doc.recompute()
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sketch
        pad.Length = 10
        self.Doc.recompute()
        padBrep = pad.Shape.exportBrepToString()
        face = next(i for i, f in enumerate(pad.Shape.Faces, 1) if f.CenterOfMass.x > 4.99)
        edge = next(
            i
            for i, e in enumerate(pad.Shape.Edges, 1)
            if e.CenterOfMass.isEqual(FreeCAD.Vector(5, -5, 5), 1e-6)
        )

        feature = body.newObject(featureType, "Revolved")
        feature.Profile = (pad, [f"Face{face}"])
        feature.Angle = 360
        feature.ReferenceAxis = (self.Doc.Z_Axis, [""])
        self.Doc.recompute()
        feature.ReferenceAxis = (pad, [f"Edge{edge}"])
        self.Doc.recompute()

        self.assertIn("Up-to-date", feature.State)
        self.assertTrue(feature.Shape.isValid())
        self.assertAlmostEqual(feature.Shape.Volume, volume, places=4)
        self.assertEqual(pad.Shape.exportBrepToString(), padBrep)

    def testRevolutionSecondAxisOnPadFace(self):
        # a cylinder of radius 10 and the part of the Pad outside of it
        self._checkSecondAxisOnPadFace(
            "PartDesign::Revolution", 1000 * math.pi + 10 * (100 - 25 * math.pi)
        )

    def testGrooveSecondAxisOnPadFace(self):
        self._checkSecondAxisOnPadFace("PartDesign::Groove", 10 * (100 - 25 * math.pi))

    def testGrooveWithoutBaseFails(self):
        # A Groove as first feature of a Body used to give the revolved tool itself as solid
        groove = self._makeGrooveOnSquare(False)
        self.assertIn("Invalid", groove.State)
        self.assertIn("nothing to subtract", groove.getStatusString())
        # the tool is still available, e.g. for the preview
        self.assertAlmostEqual(groove.AddSubShape.Volume, 4 * 2 * math.pi * 6, places=6)

    def testGrooveWithBaseRemovesMaterial(self):
        groove = self._makeGrooveOnSquare(True)
        self.assertIn("Up-to-date", groove.State)
        self.assertAlmostEqual(
            groove.Shape.Volume, math.pi * 36 * 10 - 2 * 2 * math.pi * 5.5, places=6
        )

    def testRevolutionStartOffsetAndReference(self):
        profile = self.Doc.addObject("Sketcher::SketchObject", "Profile")
        points = [
            FreeCAD.Vector(2, 0),
            FreeCAD.Vector(3, 0),
            FreeCAD.Vector(3, 1),
            FreeCAD.Vector(2, 1),
        ]
        for start, end in zip(points, points[1:] + points[:1]):
            profile.addGeometry(Part.LineSegment(start, end), False)

        axis = self.Doc.addObject("Part::Feature", "Axis")
        axis.Shape = Part.makeLine(FreeCAD.Vector(0, -1, 0), FreeCAD.Vector(0, 2, 0))

        revolution = self.Doc.addObject("PartDesign::Revolution", "OffsetRevolution")
        revolution.Profile = profile
        revolution.ReferenceAxis = (axis, ["Edge1"])
        revolution.Angle = 30
        revolution.StartType = "Offset"
        revolution.StartOffset = 105
        self.Doc.recompute()

        direct_bounds = revolution.AddSubShape.BoundBox
        direct_values = (
            direct_bounds.XMin,
            direct_bounds.XMax,
            direct_bounds.YMin,
            direct_bounds.YMax,
            direct_bounds.ZMin,
            direct_bounds.ZMax,
        )
        self.assertLess(direct_bounds.XMax, -0.5)
        self.assertLess(direct_bounds.ZMax, -1.4)

        reference = self.Doc.addObject("Part::Feature", "StartReference")
        reference.Shape = Part.Face(
            Part.makePolygon(
                [
                    FreeCAD.Vector(0, -1, -1),
                    FreeCAD.Vector(0, 2, -1),
                    FreeCAD.Vector(0, 2, -4),
                    FreeCAD.Vector(0, -1, -4),
                    FreeCAD.Vector(0, -1, -1),
                ]
            )
        )
        revolution.StartReference = (reference, ["Face1"])
        revolution.StartType = "Reference"
        revolution.StartOffset = 15
        self.Doc.recompute()

        reference_bounds = revolution.AddSubShape.BoundBox
        reference_values = (
            reference_bounds.XMin,
            reference_bounds.XMax,
            reference_bounds.YMin,
            reference_bounds.YMax,
            reference_bounds.ZMin,
            reference_bounds.ZMax,
        )
        for actual, expected in zip(reference_values, direct_values):
            self.assertAlmostEqual(actual, expected)

    def _makeRevolved(self, typeName):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length = box.Width = box.Height = 10
        self.Doc.recompute()
        feature = body.newObject(typeName, "Feature")
        feature.Profile = (box, ["Face6"])
        feature.ReferenceAxis = (self.Doc.X_Axis if typeName == "PartDesign::Groove" else self.Doc.Y_Axis, [""])
        feature.Angle = 180
        feature.Reversed = True
        self.Doc.recompute()
        self.assertIn("Up-to-date", feature.State)
        return feature

    def testRevolutionNaNAngleFails(self):
        # NaN passed the angle checks and the revolution never finished
        revolution = self._makeRevolved("PartDesign::Revolution")
        # assigning NaN raises: it can only come from a file
        restoreValueAsFromFile(revolution, "Angle", float("nan"))
        self.Doc.recompute()
        self.assertIn("Invalid", revolution.State)

    def testGrooveNaNAngleFails(self):
        groove = self._makeRevolved("PartDesign::Groove")
        restoreValueAsFromFile(groove, "Angle", float("nan"))
        self.Doc.recompute()
        self.assertIn("Invalid", groove.State)

    def testRevolutionNaNSecondAngleFails(self):
        revolution = self._makeRevolved("PartDesign::Revolution")
        revolution.SideType = "Two sides"
        restoreValueAsFromFile(revolution, "Angle2", float("nan"))
        self.Doc.recompute()
        self.assertIn("Invalid", revolution.State)

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument("PartDesignTestRevolve")
        # print ("omit closing document for debugging")

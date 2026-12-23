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

import os
import tempfile
import unittest

import FreeCAD
import TestSketcherApp


class TestLinearPattern(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestLinearPattern")

    def makeSuppressionPattern(self):
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length = box.Width = box.Height = 10
        self.Doc.recompute()
        pattern = body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [box]
        pattern.Direction = (self.Doc.X_Axis, [""])
        pattern.Direction2 = (self.Doc.Y_Axis, [""])
        pattern.Mode = pattern.Mode2 = "Spacing"
        pattern.Offset = pattern.Offset2 = 10
        pattern.Occurrences = pattern.Occurrences2 = 3
        pattern.Spacings = pattern.Spacings2 = [-1, -1]
        self.Doc.recompute()
        return pattern

    def testSuppressionKeepsGridPosition(self):
        pattern = self.makeSuppressionPattern()
        pattern.SuppressedIndices = [5]  # (1, 2)
        pattern.Occurrences2 = 4
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [6])
        self.assertAlmostEqual(pattern.Shape.Volume, 11000)
        self.assertFalse(pattern.Shape.isInside(FreeCAD.Vector(15, 25, 5), 1e-7, True))
        self.assertTrue(pattern.Shape.isInside(FreeCAD.Vector(15, 15, 5), 1e-7, True))

        pattern.Occurrences = 1
        pattern.Occurrences2 = 2
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [])
        self.assertAlmostEqual(pattern.Shape.Volume, 2000)
        pattern.Occurrences = pattern.Occurrences2 = 3
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [5])
        self.assertAlmostEqual(pattern.Shape.Volume, 8000)

    def testCoordinateSuppressionUndoRedo(self):
        pattern = self.makeSuppressionPattern()
        self.Doc.UndoMode = 1
        self.Doc.openTransaction("Suppress instance")
        pattern.SuppressedPositions = [(1, 2)]
        self.Doc.recompute()
        self.Doc.commitTransaction()
        self.assertAlmostEqual(pattern.Shape.Volume, 8000)
        self.Doc.undo()
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedPositions, [])
        self.assertAlmostEqual(pattern.Shape.Volume, 9000)
        self.Doc.redo()
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [5])
        self.assertAlmostEqual(pattern.Shape.Volume, 8000)

        self.Doc.openTransaction("Resize pattern")
        pattern.Occurrences2 = 4
        self.Doc.recompute()
        self.Doc.commitTransaction()
        self.Doc.undo()
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [5])
        self.Doc.redo()
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [6])

    def testSuppressedIndicesOnlyProjectPositionsInsideTheGrid(self):
        pattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Occurrences = 3
        pattern.Occurrences2 = 2
        pattern.SuppressedPositions = [(0, 1), (2, 1), (-1, 0), (3, 0), (0, 2)]
        self.assertEqual(pattern.SuppressedIndices, [1, 5])
        self.assertEqual(len(pattern.SuppressedPositions), 5)

    def testOccurrencesAreClampedToMaximumPatternOccurrences(self):
        maximum = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Part").GetInt(
            "MaximumPatternOccurrences", 1000
        )
        pattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Occurrences = pattern.Occurrences2 = 1 << 30
        self.assertEqual(pattern.Occurrences, maximum)
        self.assertEqual(pattern.Occurrences2, maximum)
        self.assertEqual(len(pattern.Spacings2), maximum - 1)

    def testSuppressedOriginalInMultiTransform(self):
        pattern = self.makeSuppressionPattern()
        pattern.Occurrences2 = 1
        multi = self.Doc.Body.newObject("PartDesign::MultiTransform", "MultiTransform")
        multi.Originals = [self.Doc.Box]
        multi.Transformations = [pattern]
        self.Doc.recompute()
        pattern.SuppressedIndices = [0]
        self.Doc.recompute()
        self.assertAlmostEqual(multi.Shape.Volume, 2000)
        self.assertAlmostEqual(multi.Shape.BoundBox.XMin, 10)
        self.assertFalse(multi.Shape.isInside(FreeCAD.Vector(5, 5, 5), 1e-7, True))
        self.assertTrue(multi.Shape.isInside(FreeCAD.Vector(15, 5, 5), 1e-7, True))

        pattern.SuppressedIndices = [0, 1, 2]
        self.Doc.recompute()
        self.assertTrue(multi.Shape.isNull() or multi.Shape.Volume == 0)
        pattern.SuppressedIndices = []
        self.Doc.recompute()
        self.assertAlmostEqual(multi.Shape.Volume, 3000)

    def testSuppressionComposesAcrossHelpers(self):
        pattern = self.makeSuppressionPattern()
        pattern.Occurrences2 = 1
        multi = self.Doc.Body.newObject("PartDesign::MultiTransform", "MultiTransform")
        multi.Originals = [self.Doc.Box]
        second = self.Doc.Body.newObject("PartDesign::LinearPattern", "SecondPattern")
        second.Direction = (self.Doc.Y_Axis, [""])
        second.Mode = "Spacing"
        second.Offset = 10
        second.Occurrences = 2
        multi.Transformations = [pattern, second]
        pattern.SuppressedIndices = [0]
        self.Doc.recompute()
        self.assertAlmostEqual(multi.Shape.Volume, 4000)
        self.assertAlmostEqual(multi.Shape.BoundBox.XMin, 10)
        pattern.SuppressedIndices = [0, 1, 2]
        self.Doc.recompute()
        self.assertTrue(multi.Shape.isNull() or multi.Shape.Volume == 0)

    def testSuppressionInMultiTransform(self):
        pattern = self.makeSuppressionPattern()
        multi = self.Doc.Body.newObject("PartDesign::MultiTransform", "MultiTransform")
        multi.Originals = [self.Doc.Box]
        multi.Transformations = [pattern]
        pattern.SuppressedIndices = [5]
        self.Doc.recompute()
        self.assertAlmostEqual(multi.Shape.Volume, 8000)
        pattern.Occurrences2 = 4
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [6])
        self.assertAlmostEqual(multi.Shape.Volume, 11000)
        self.assertFalse(multi.Shape.isInside(FreeCAD.Vector(15, 25, 5), 1e-7, True))

    def testSuppressionPersistence(self):
        pattern = self.makeSuppressionPattern()
        pattern.SuppressedIndices = [5]
        pattern.Occurrences2 = 1  # Save an out-of-range suppression.
        self.Doc.recompute()
        with tempfile.TemporaryDirectory(prefix="freecad_linear_pattern_") as directory:
            path = os.path.join(directory, "pattern.FCStd")
            self.Doc.saveAs(path)
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.openDocument(path)
            pattern = self.Doc.getObject("LinearPattern")
            pattern.Occurrences2 = 4
            pattern.Spacings2 = [-1, -1, -1]
            self.Doc.recompute()
            self.assertEqual(pattern.SuppressedIndices, [6])
            self.assertAlmostEqual(pattern.Shape.Volume, 11000)

    def testSecondDirectionSpacingsStartEmpty(self):
        # The custom spacings of the second direction used to start as [0.0], also after reopening
        # a document saved with an empty list: in Spacing mode the second instance then landed on
        # the original instead of one Offset2 away.
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length = box.Width = box.Height = 10
        pattern = body.newObject("PartDesign::LinearPattern", "LinearPattern")
        self.assertEqual(pattern.Spacings2, [])
        self.assertEqual(pattern.SpacingPattern, [])
        self.assertEqual(pattern.SpacingPattern2, [])
        pattern.Originals = [box]
        pattern.Direction = (self.Doc.X_Axis, [""])
        pattern.Direction2 = (self.Doc.Y_Axis, [""])
        pattern.Mode = pattern.Mode2 = "Spacing"
        pattern.Offset = pattern.Offset2 = 20
        pattern.Occurrences = 2
        self.Doc.recompute()
        self.assertEqual(pattern.Spacings2, [])

        with tempfile.TemporaryDirectory(prefix="freecad_linear_pattern_") as directory:
            path = os.path.join(directory, "pattern.FCStd")
            self.Doc.saveAs(path)
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.openDocument(path)
            pattern = self.Doc.getObject("LinearPattern")
            self.assertEqual(pattern.Spacings2, [])
            pattern.Occurrences2 = 3
            self.Doc.recompute()
            self.assertEqual(pattern.Spacings2, [-1.0, -1.0])
            self.assertAlmostEqual(pattern.Shape.Volume, 6000)
            self.assertAlmostEqual(pattern.Shape.BoundBox.YMax, 50)

    def testFirstSpacingFollowsOffset(self):
        # With several spacings, the first one is read from SpacingPattern[0]. It kept the old
        # value when the offset changed outside of the task panel, for example by an expression.
        pattern = self.makeSuppressionPattern()
        pattern.Occurrences2 = 1
        pattern.addProperty("App::PropertyLength", "Source")
        pattern.Source = 20
        pattern.setExpression("Offset", "Source")
        pattern.SpacingPattern = [20, 40]
        self.Doc.recompute()
        self.assertAlmostEqual(pattern.Shape.BoundBox.XMax, 70)

        pattern.Source = 30
        self.Doc.recompute()
        self.assertEqual(pattern.SpacingPattern, [30, 40])
        self.assertAlmostEqual(pattern.Shape.BoundBox.XMax, 80)

        with tempfile.TemporaryDirectory(prefix="freecad_linear_pattern_") as directory:
            path = os.path.join(directory, "pattern.FCStd")
            self.Doc.saveAs(path)
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.openDocument(path)
            pattern = self.Doc.getObject("LinearPattern")
            self.assertEqual(pattern.SpacingPattern, [30, 40])
            pattern.Source = 25
            self.Doc.recompute()
            self.assertEqual(pattern.SpacingPattern, [25, 40])

        # A first spacing that was set to another value than the offset is kept.
        pattern.SpacingPattern = [15, 40]
        pattern.Source = 50
        self.Doc.recompute()
        self.assertEqual(pattern.SpacingPattern, [15, 40])
        self.assertAlmostEqual(pattern.Shape.BoundBox.XMax, 65)

        pattern.SpacingPattern2 = [10, 5]
        pattern.Offset2 = 12
        self.assertEqual(pattern.SpacingPattern2, [12, 5])

        # Undo restores the offset and leaves a list that was not changed alone
        self.Doc.UndoMode = 1
        pattern.Offset2 = 20
        pattern.SpacingPattern2 = [30, 40]
        self.Doc.openTransaction("Offset")
        pattern.Offset2 = 30
        self.Doc.commitTransaction()
        self.Doc.undo()
        self.assertEqual(pattern.SpacingPattern2, [30, 40])

    # https://github.com/FreeCAD/FreeCAD/issues/10442
    def testSymmetricLinearPatternReplicatesOnBothSides(self):
        pattern = self.makeSuppressionPattern()
        pattern.Occurrences2 = 1
        pattern.Symmetric = True
        self.Doc.recompute()
        self.assertAlmostEqual(pattern.Shape.Volume, 5000)
        self.assertAlmostEqual(pattern.Shape.BoundBox.XMin, -20)
        self.assertAlmostEqual(pattern.Shape.BoundBox.XMax, 30)

        # The length is measured on each side.
        pattern.Mode = "Extent"
        pattern.Length = 40
        self.Doc.recompute()
        self.assertAlmostEqual(pattern.Shape.Volume, 5000)
        self.assertAlmostEqual(pattern.Shape.BoundBox.XMin, -40)
        self.assertAlmostEqual(pattern.Shape.BoundBox.XMax, 50)

        pattern.Symmetric = False
        self.Doc.recompute()
        self.assertAlmostEqual(pattern.Shape.Volume, 3000)
        self.assertAlmostEqual(pattern.Shape.BoundBox.XMin, 0)

    def testSymmetricLinearPatternSuppressionUsesTheWholeGrid(self):
        pattern = self.makeSuppressionPattern()
        pattern.Symmetric2 = True
        self.Doc.recompute()
        self.assertAlmostEqual(pattern.Shape.Volume, 15000)
        self.assertAlmostEqual(pattern.Shape.BoundBox.YMin, -20)

        # Positions 3 and 4 in the second direction are the mirrored side.
        pattern.SuppressedPositions = [(1, 3)]
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [8])
        self.assertAlmostEqual(pattern.Shape.Volume, 14000)
        self.assertFalse(pattern.Shape.isInside(FreeCAD.Vector(15, -5, 5), 1e-7, True))
        self.assertTrue(pattern.Shape.isInside(FreeCAD.Vector(15, -15, 5), 1e-7, True))

        pattern.Symmetric2 = False
        self.Doc.recompute()
        self.assertEqual(pattern.SuppressedIndices, [])
        self.assertAlmostEqual(pattern.Shape.Volume, 9000)

    def testPatternOfSuppressedOriginalPassesSupportThrough(self):
        # With every original suppressed there is nothing to pattern: the result is the support.
        # It used to keep the shape of the previous recompute, with the copies of the original.
        for typeName in ("LinearPattern", "PolarPattern", "Mirrored", "MultiTransform"):
            with self.subTest(typeName=typeName):
                body = self.Doc.addObject("PartDesign::Body", "Body")
                box = body.newObject("PartDesign::AdditiveBox", "Box")
                box.Length = box.Width = 20
                box.Height = 10
                box.Placement.Base = FreeCAD.Vector(-10, -10, 0)
                cut = body.newObject("PartDesign::SubtractiveBox", "Cut")
                cut.Length = cut.Width = 2
                cut.Height = 10
                origin = {f.Role: f for f in body.Origin.OriginFeatures}
                pattern = body.newObject("PartDesign::" + typeName, typeName)
                pattern.Originals = [cut]
                if typeName == "LinearPattern":
                    pattern.Direction = (origin["X_Axis"], [""])
                    pattern.Length = 5
                    pattern.Occurrences = 2
                elif typeName == "PolarPattern":
                    pattern.Axis = (origin["Z_Axis"], [""])
                    pattern.Angle = 90
                    pattern.Occurrences = 2
                elif typeName == "Mirrored":
                    pattern.MirrorPlane = (origin["YZ_Plane"], [""])
                else:
                    helper = body.newObject("PartDesign::LinearPattern", "Helper")
                    helper.Direction = (origin["Y_Axis"], [""])
                    helper.Length = 5
                    helper.Occurrences = 2
                    pattern.Transformations = [helper]
                self.Doc.recompute()
                self.assertAlmostEqual(pattern.Shape.Volume, 3920)
                cut.Suppressed = True
                self.Doc.recompute()
                self.assertNotIn("Invalid", pattern.State)
                self.assertAlmostEqual(pattern.Shape.Volume, 4000)
                cut.Suppressed = False
                self.Doc.recompute()
                self.assertAlmostEqual(pattern.Shape.Volume, 3920)

    def testXAxisLinearPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.LinearPattern.Originals = [self.Box]
        self.LinearPattern.Direction = (self.Doc.X_Axis, [""])
        self.LinearPattern.Length = 90.0
        self.LinearPattern.Occurrences = 10
        self.LinearPattern.Refine = True
        self.Body.addObject(self.LinearPattern)
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 1e4)
        self.LinearPattern.SuppressedIndices = [0]
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 9e3)
        self.assertAlmostEqual(self.LinearPattern.Shape.BoundBox.XMin, 10.0)
        self.LinearPattern.SuppressedIndices = []
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 1e4)
        # 44 + 84 + 42 = 170.  44 - 8 = 36 / 9 = 4.  84-12 = 72 / 9 = 8.  42 - 6 = 36 / 9 = 4
        # We have the original 26 from the first shape, plus 4 more vertices, 8 more edges and
        # 4 more faces for each additional copy.  Since they have to touch ( single shape rule ),
        # We're adding 4 points to define each additional prism's new points, 8 edges makes sense,
        # and 4 faces makes sense since we're defining essentially a tube, not a box for each copy.
        # self.assertNotEqual(self.LinearPattern.Shape.ElementReverseMap["Vertex44"], "")
        # self.assertNotEqual(self.LinearPattern.Shape.ElementReverseMap["Edge84"], "")
        # self.assertNotEqual(self.LinearPattern.Shape.ElementReverseMap["Face42"], "")
        #
        # self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 170)    # TODO
        self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 26)

    def testYAxisLinearPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.LinearPattern.Originals = [self.Box]
        self.LinearPattern.Direction = (self.Doc.Y_Axis, [""])
        self.LinearPattern.Length = 90.0
        self.LinearPattern.Occurrences = 10
        self.LinearPattern.Refine = True
        self.Body.addObject(self.LinearPattern)
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 1e4)
        # self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 170)    # TODO
        self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 26)

    def testSuppressOriginalFeatureOccurrence(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.BaseBox = self.Doc.addObject("PartDesign::AdditiveBox", "BaseBox")
        self.Body.addObject(self.BaseBox)
        self.BaseBox.Length = 40.0
        self.BaseBox.Width = 10.0
        self.BaseBox.Height = 10.0

        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.0
        self.Box.Width = 10.0
        self.Box.Height = 10.0
        self.Box.Placement.Base.z = 10.0
        self.Doc.recompute()

        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.Body.addObject(self.LinearPattern)
        self.LinearPattern.Originals = [self.Box]
        self.LinearPattern.Direction = (self.Doc.X_Axis, [""])
        self.LinearPattern.Length = 20.0
        self.LinearPattern.Occurrences = 3
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 7e3)

        self.LinearPattern.SuppressedIndices = [0]
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 6e3)

    def testSuppressOriginalWholeShapeOccurrence(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.0
        self.Box.Width = 10.0
        self.Box.Height = 10.0
        self.Doc.recompute()

        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.Body.addObject(self.LinearPattern)
        self.LinearPattern.TransformMode = "Whole shape"
        self.LinearPattern.Direction = (self.Doc.X_Axis, [""])
        self.LinearPattern.Length = 20.0
        self.LinearPattern.Occurrences = 3
        self.LinearPattern.SuppressedIndices = [0]
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 2e3)
        self.assertAlmostEqual(self.LinearPattern.Shape.BoundBox.XMin, 10.0)

    def testSuppressOriginalSubtractiveOccurrence(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.BaseBox = self.Doc.addObject("PartDesign::AdditiveBox", "BaseBox")
        self.Body.addObject(self.BaseBox)
        self.BaseBox.Length = 40.0
        self.BaseBox.Width = 10.0
        self.BaseBox.Height = 10.0

        self.Box = self.Doc.addObject("PartDesign::SubtractiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.0
        self.Box.Width = 10.0
        self.Box.Height = 5.0
        self.Box.Placement.Base.z = 5.0
        self.Doc.recompute()

        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.Body.addObject(self.LinearPattern)
        self.LinearPattern.Originals = [self.Box]
        self.LinearPattern.Direction = (self.Doc.X_Axis, [""])
        self.LinearPattern.Length = 20.0
        self.LinearPattern.Occurrences = 3
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 2.5e3)

        self.LinearPattern.SuppressedIndices = [0]
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 3e3)

    def testZAxisLinearPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Box.Length = 10.00
        self.Box.Width = 10.00
        self.Box.Height = 10.00
        self.Doc.recompute()
        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.LinearPattern.Originals = [self.Box]
        self.LinearPattern.Direction = (self.Doc.Z_Axis, [""])
        self.LinearPattern.Length = 90.0
        self.LinearPattern.Occurrences = 10
        self.LinearPattern.Refine = True
        self.Body.addObject(self.LinearPattern)
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 1e4)
        # self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 170)    # TODO
        self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 26)

    def testNormalSketchAxisLinearPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "SketchPad")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 10
        self.Doc.recompute()
        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.LinearPattern.Originals = [self.Pad]
        self.LinearPattern.Direction = (self.PadSketch, ["N_Axis"])
        self.LinearPattern.Length = 90.0
        self.LinearPattern.Occurrences = 10
        self.LinearPattern.Refine = True
        self.Body.addObject(self.LinearPattern)
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 1e4)
        # self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 170)    # TODO
        self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 26)

    def testVerticalSketchAxisLinearPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "SketchPad")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 10
        self.Doc.recompute()
        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.LinearPattern.Originals = [self.Pad]
        self.LinearPattern.Direction = (self.PadSketch, ["V_Axis"])
        self.LinearPattern.Length = 90.0
        self.LinearPattern.Occurrences = 10
        self.LinearPattern.Refine = True
        self.Body.addObject(self.LinearPattern)
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 1e4)
        # self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 170)    # TODO
        self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 26)

    def testHorizontalSketchAxisLinearPattern(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "SketchPad")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (0, 0), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 10
        self.Doc.recompute()
        self.LinearPattern = self.Doc.addObject("PartDesign::LinearPattern", "LinearPattern")
        self.LinearPattern.Originals = [self.Pad]
        self.LinearPattern.Direction = (self.PadSketch, ["H_Axis"])
        self.LinearPattern.Length = 90.0
        self.LinearPattern.Occurrences = 10
        self.LinearPattern.Refine = True
        self.Body.addObject(self.LinearPattern)
        self.Doc.recompute()
        self.assertAlmostEqual(self.LinearPattern.Shape.Volume, 1e4)
        # self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 170)    # TODO
        # self.assertEqual(len(self.LinearPattern.Shape.ElementReverseMap), 170)
        self.assertEqual(self.LinearPattern.Shape.ElementMapSize, 26)

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument(self.Doc.Name)
        # print ("omit closing document for debugging")

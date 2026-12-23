# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import tempfile
import unittest

import FreeCAD
import Part
import TestSketcherApp

App = FreeCAD


class TestBaseFeature(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestBaseFeature")

    def testBodyBaseFeatureInitializesPlacement(self):
        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        box.Placement.Base = App.Vector(120, 0, 0)

        body = self.Doc.addObject("PartDesign::Body", "Body")
        # Body.BaseFeature initializes the internal FeatureBase from current global placements.
        body.Placement.Base = App.Vector(100, 0, 0)
        body.BaseFeature = box
        self.Doc.recompute()

        base = body.Group[0]
        self.assertEqual(base.TypeId, "PartDesign::FeatureBase")
        self.assertFalse(base.UseLegacyBaseFeaturePlacement)
        self.assertAlmostEqual(base.Placement.Base.x, 20)
        self.assertAlmostEqual(body.Shape.BoundBox.XMin, 120)
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, 130)

    def testBodyBaseFeatureInitializesGlobalPlacement(self):
        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        box.Placement.Base = App.Vector(125, 0, 0)

        container = self.Doc.addObject("App::Part", "Part")
        container.Placement.Base = App.Vector(100, 0, 0)
        body = self.Doc.addObject("PartDesign::Body", "Body")
        container.addObject(body)
        body.Placement.Base = App.Vector(20, 0, 0)

        body.BaseFeature = box
        self.Doc.recompute()

        base = body.Group[0]
        self.assertEqual(base.TypeId, "PartDesign::FeatureBase")
        self.assertFalse(base.UseLegacyBaseFeaturePlacement)
        self.assertAlmostEqual(base.Placement.Base.x, 5)
        self.assertAlmostEqual(body.Shape.BoundBox.XMin, 25)
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, 35)

    def testBodyBaseFeaturePreservesPlacementInsideSamePart(self):
        container = self.Doc.addObject("App::Part", "Part")
        container.Placement.Base = App.Vector(100, 0, 0)

        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        container.addObject(box)
        box.Placement.Base = App.Vector(25, 0, 0)

        body = self.Doc.addObject("PartDesign::Body", "Body")
        container.addObject(body)
        body.Placement.Base = App.Vector(20, 0, 0)

        body.BaseFeature = box
        self.Doc.recompute()

        base = body.Group[0]
        self.assertEqual(base.TypeId, "PartDesign::FeatureBase")
        self.assertFalse(base.UseLegacyBaseFeaturePlacement)
        self.assertAlmostEqual(base.Placement.Base.x, 5)
        self.assertAlmostEqual(body.Shape.BoundBox.XMin, 25)
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, 35)

    def testBodyBaseFeaturePreservesPlacementAcrossParts(self):
        source_part = self.Doc.addObject("App::Part", "SourcePart")
        source_part.Placement.Base = App.Vector(100, 0, 0)
        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        source_part.addObject(box)
        box.Placement.Base = App.Vector(25, 0, 0)

        target_part = self.Doc.addObject("App::Part", "TargetPart")
        target_part.Placement.Base = App.Vector(200, 0, 0)
        body = self.Doc.addObject("PartDesign::Body", "Body")
        target_part.addObject(body)
        body.Placement.Base = App.Vector(20, 0, 0)
        body.BaseFeature = box
        self.Doc.recompute()

        base = body.Group[0]
        self.assertIs(body.BaseFeature, box)
        self.assertAlmostEqual(base.Placement.Base.x, -95)
        self.assertAlmostEqual(body.Shape.BoundBox.XMin, -75)
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, -65)

    def testBodyBaseFeaturePreservesPlacementFromPartToDocumentRoot(self):
        source_part = self.Doc.addObject("App::Part", "SourcePart")
        source_part.Placement.Base = App.Vector(100, 0, 0)
        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        source_part.addObject(box)
        box.Placement.Base = App.Vector(25, 0, 0)

        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.Placement.Base = App.Vector(20, 0, 0)
        body.BaseFeature = box
        self.Doc.recompute()

        base = body.Group[0]
        self.assertIs(body.BaseFeature, box)
        self.assertAlmostEqual(base.Placement.Base.x, 105)
        self.assertAlmostEqual(body.Shape.BoundBox.XMin, 125)
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, 135)

    def testBodyBaseFeatureAcceptsLinkedShape(self):
        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        link = self.Doc.addObject("App::Link", "Link")
        link.LinkedObject = box

        body = self.Doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = link
        self.Doc.recompute()

        self.assertIs(body.BaseFeature, link)
        self.assertAlmostEqual(body.Shape.BoundBox.XMin, 0)
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, 10)

        box.Length = 20
        self.Doc.recompute()
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, 20)

    def testFeatureBasePlacementControlsExternalBaseFeature(self):
        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        box.Placement.Base = App.Vector(20, 0, 0)

        body = self.Doc.addObject("PartDesign::Body", "Body")
        base = self.Doc.addObject("PartDesign::FeatureBase", "BaseFeature")
        body.addObject(base)
        base.BaseFeature = box
        base.Placement.Base = App.Vector(5, 0, 0)
        self.assertFalse(base.UseLegacyBaseFeaturePlacement)
        self.Doc.recompute()

        self.assertAlmostEqual(body.Shape.BoundBox.XMin, 5)
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, 15)

    def testFeatureBaseLegacyPlacementKeepsOldBehavior(self):
        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        box.Placement.Base = App.Vector(20, 0, 0)

        body = self.Doc.addObject("PartDesign::Body", "Body")
        base = self.Doc.addObject("PartDesign::FeatureBase", "BaseFeature")
        body.addObject(base)
        base.UseLegacyBaseFeaturePlacement = True
        base.BaseFeature = box
        self.Doc.recompute()

        self.assertAlmostEqual(body.Shape.BoundBox.XMin, 0)
        self.assertAlmostEqual(body.Shape.BoundBox.XMax, 10)

    def testFeatureBaseDoesNotBakeSourceBodyPlacement(self):
        source_body = self.Doc.addObject("PartDesign::Body", "SourceBody")
        source_body.Placement.Base = App.Vector(50, 0, 0)
        box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 1
        source_body.addObject(box)
        self.Doc.recompute()

        clone_body = self.Doc.addObject("PartDesign::Body", "CloneBody")
        base = self.Doc.addObject("PartDesign::FeatureBase", "BaseFeature")
        clone_body.addObject(base)
        base.BaseFeature = source_body
        base.Placement.Base = App.Vector(5, 0, 0)
        self.Doc.recompute()

        self.assertAlmostEqual(clone_body.Shape.BoundBox.XMin, 5)
        self.assertAlmostEqual(clone_body.Shape.BoundBox.XMax, 15)

    def testBodyCloneCanSwitchToTipFeatureWithoutTransform(self):
        source_body = self.Doc.addObject("PartDesign::Body", "SourceBody")
        sketch = source_body.newObject("Sketcher::SketchObject", "RevolutionSketch")
        TestSketcherApp.CreateRectangleSketch(sketch, (9, 0), (10, 5))
        self.Doc.recompute()

        revolution = source_body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = sketch
        revolution.ReferenceAxis = (sketch, ["V_Axis"])
        revolution.Angle = 180
        self.Doc.recompute()

        clone_body = self.Doc.addObject("PartDesign::Body", "CloneBody")
        base = self.Doc.addObject("PartDesign::FeatureBase", "BaseFeature")
        clone_body.addObject(base)
        base.BaseFeature = source_body
        base.Placement.Base = App.Vector(20, 0, 0)
        self.Doc.recompute()

        initial_box = clone_body.Shape.BoundBox
        initial_bounds = (
            initial_box.XMin,
            initial_box.XMax,
            initial_box.YMin,
            initial_box.YMax,
            initial_box.ZMin,
            initial_box.ZMax,
        )

        base.BaseFeature = revolution
        self.Doc.recompute()

        changed_box = clone_body.Shape.BoundBox
        changed_bounds = (
            changed_box.XMin,
            changed_box.XMax,
            changed_box.YMin,
            changed_box.YMax,
            changed_box.ZMin,
            changed_box.ZMax,
        )
        for changed, initial in zip(changed_bounds, initial_bounds):
            self.assertAlmostEqual(changed, initial)

    def testFeatureBasePlacementControlsChangedPartDesignBaseFeature(self):
        def make_pad(body, name, x):
            sketch = body.newObject("Sketcher::SketchObject", f"{name}Sketch")
            TestSketcherApp.CreateRectangleSketch(sketch, (x, 0), (2, 10))
            self.Doc.recompute()

            pad = body.newObject("PartDesign::Pad", name)
            pad.Profile = sketch
            pad.Length = 1
            self.Doc.recompute()
            return pad

        source_body = self.Doc.addObject("PartDesign::Body", "SourceBody")
        box = make_pad(source_body, "Box", 0)

        moved_body = self.Doc.addObject("PartDesign::Body", "MovedBody")
        moved = make_pad(moved_body, "MovedBox", 5)

        clone_body = self.Doc.addObject("PartDesign::Body", "CloneBody")
        base = self.Doc.addObject("PartDesign::FeatureBase", "BaseFeature")
        clone_body.addObject(base)
        base.BaseFeature = box
        base.Placement.Base = App.Vector(20, 0, 0)
        self.Doc.recompute()

        self.assertAlmostEqual(clone_body.Shape.BoundBox.XMin, 20)
        self.assertAlmostEqual(clone_body.Shape.BoundBox.XMax, 22)

        base.BaseFeature = moved
        self.Doc.recompute()

        self.assertAlmostEqual(base.Placement.Base.x, 20)
        self.assertAlmostEqual(clone_body.Shape.BoundBox.XMin, 25)
        self.assertAlmostEqual(clone_body.Shape.BoundBox.XMax, 27)
        self.assertAlmostEqual(clone_body.Shape.BoundBox.YMin, 0)
        self.assertAlmostEqual(clone_body.Shape.BoundBox.YMax, 10)

    def testCopyOfPlacedFeatureIsWhereTheFeatureIs(self):
        # The placement of a feature inside a body was applied twice to its copy
        def corners(shape):
            box = shape.BoundBox
            return [box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax]

        def check(shape, expected):
            for value, wanted in zip(corners(shape), corners(expected)):
                self.assertAlmostEqual(value, wanted, places=5)

        turn = App.Rotation(App.Vector(0, 0, 1), 90)
        for placement in (
            App.Placement(),
            App.Placement(App.Vector(20, 0, 0), App.Rotation()),
            App.Placement(App.Vector(20, 5, 1), turn),
        ):
            for body_placement in (App.Placement(), App.Placement(App.Vector(0, 100, 0), turn)):
                with self.subTest(placement=placement, body_placement=body_placement):
                    body = self.Doc.addObject("PartDesign::Body", "SourceBody")
                    body.Placement = body_placement
                    source = body.newObject("PartDesign::AdditiveBox", "Box")
                    source.Placement = placement
                    self.Doc.recompute()
                    in_place = source.Shape.transformed(body_placement.toMatrix())

                    # As PartDesign_Clone does: the copy starts at the placement of the feature
                    clone_body = self.Doc.addObject("PartDesign::Body", "CloneBody")
                    clone = self.Doc.addObject("PartDesign::FeatureBase", "Clone")
                    clone_body.Group = [clone]
                    clone_body.Tip = clone
                    clone.BaseFeature = source
                    clone.Placement = source.Placement

                    based = self.Doc.addObject("PartDesign::Body", "BasedBody")
                    based.BaseFeature = source
                    moved = self.Doc.addObject("PartDesign::Body", "MovedBody")
                    moved.Placement = App.Placement(App.Vector(3, 4, 5), turn)
                    moved.BaseFeature = source
                    self.Doc.recompute()

                    check(clone.Shape, source.Shape)
                    check(clone_body.Shape, source.Shape)
                    check(based.Shape, in_place)
                    check(moved.Shape, in_place)

                    # The placement of the copy alone moves it
                    clone.Placement.Base += App.Vector(0, 0, 7)
                    self.Doc.recompute()
                    self.assertAlmostEqual(
                        clone_body.Shape.BoundBox.ZMin, source.Shape.BoundBox.ZMin + 7
                    )

    def makeCopyOfPlacedBox(self):
        body = self.Doc.addObject("PartDesign::Body", "SourceBody")
        source = body.newObject("PartDesign::AdditiveBox", "Box")
        source.Length = 10
        source.Placement.Base = App.Vector(20, 0, 0)
        self.Doc.recompute()
        clone_body = self.Doc.addObject("PartDesign::Body", "CloneBody")
        clone = self.Doc.addObject("PartDesign::FeatureBase", "Clone")
        clone_body.Group = [clone]
        clone_body.Tip = clone
        clone.BaseFeature = source
        clone.Placement = source.Placement
        self.Doc.recompute()
        return source, clone, clone_body

    def testCopyStaysWhenItsSourceIsMovedLater(self):
        # The copy has a placement of its own: it follows the shape of its source, not its place
        source, clone, clone_body = self.makeCopyOfPlacedBox()
        based = self.Doc.addObject("PartDesign::Body", "BasedBody")
        based.BaseFeature = source
        self.Doc.recompute()

        source.Placement.Base = App.Vector(50, 0, 0)
        source.Length = 15
        self.Doc.recompute()

        self.assertAlmostEqual(source.Shape.BoundBox.XMin, 50)
        for copy in (clone, clone_body, based):
            with self.subTest(copy=copy.Name):
                self.assertAlmostEqual(copy.Shape.BoundBox.XMin, 20)
                self.assertAlmostEqual(copy.Shape.BoundBox.XMax, 35)

    def testSavedCopyInTheWrongPlaceIsCorrected(self):
        source, clone, clone_body = self.makeCopyOfPlacedBox()
        # What a file holds in which the placement was applied twice: once in the geometry
        clone.Shape = Part.makeBox(10, 10, 10, App.Vector(20, 0, 0))
        clone.Placement = source.Placement
        for obj in self.Doc.Objects:
            obj.purgeTouched()
        self.assertAlmostEqual(clone.Shape.BoundBox.XMin, 40)

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "PartDesignTestSavedCopy.FCStd")
            self.Doc.saveCopy(path)
            saved = FreeCAD.openDocument(path)
            try:
                # Neither opening nor a refresh without a change moves it, the next recompute
                # of the copy itself does: when marked for it, or when its source changes
                saved.recompute()
                self.assertAlmostEqual(saved.Clone.Shape.BoundBox.XMin, 40)
                saved.Clone.touch()
                saved.recompute()
                self.assertAlmostEqual(saved.Clone.Shape.BoundBox.XMin, 20)
                self.assertAlmostEqual(saved.CloneBody.Shape.BoundBox.XMin, 20)
                self.assertAlmostEqual(saved.Clone.Placement.Base.x, 20)
            finally:
                FreeCAD.closeDocument(saved.Name)

    def tearDown(self):
        if hasattr(App, "KeepTestDoc") and App.KeepTestDoc:
            return
        FreeCAD.closeDocument("PartDesignTestBaseFeature")

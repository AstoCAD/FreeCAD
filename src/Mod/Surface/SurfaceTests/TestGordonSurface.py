# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Surface


class TestGordonSurface(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("CurveNetworkTest")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def curve(self, points):
        obj = self.doc.addObject("Surface::FreehandBSpline", "Curve")
        obj.Points = [App.Vector(*p) for p in points]
        self.doc.recompute()
        self.assertTrue(obj.isValid(), obj.getStatusString())
        return obj

    def network(self, curved=True):
        def z(x, y):
            return (0.03 * x * x + 0.07 * x * y - 0.02 * y * y) if curved else 0

        profiles, guides = [], []
        # Interpolation parameters deliberately differ between curves.
        for y in (0, 4, 10):
            profiles.append(self.curve([(x, y, z(x, y)) for x in (0, 2, 6, 10)]))
        for x in (0, 6, 10):
            guides.append(self.curve([(x, y, z(x, y)) for y in (0, 4, 8, 10)]))
        surface = self.doc.addObject("Surface::GordonSurface", "Gordon")
        surface.Profiles = [(p, [""]) for p in profiles]
        surface.Guides = [(g, [""]) for g in guides]
        surface.Tolerance = 0.01
        self.doc.recompute()
        return profiles, guides, surface

    def assertNetwork(self, surface, profiles, guides):
        self.assertTrue(surface.isValid(), surface.getStatusString())
        self.assertEqual(len(surface.Shape.Faces), 1)
        self.assertTrue(surface.Shape.isValid())
        self.assertLessEqual(surface.ApproximationError, surface.Tolerance)
        for curve in profiles + guides:
            for point in curve.Shape.discretize(35):
                self.assertLessEqual(
                    surface.Shape.distToShape(Part.Vertex(point))[0], surface.Tolerance * 1.1
                )

    def test_planar_gordon(self):
        profiles, guides, surface = self.network(False)
        self.assertNetwork(surface, profiles, guides)
        self.assertAlmostEqual(surface.Shape.Area, 100, places=5)

    def test_curved_gordon(self):
        profiles, guides, surface = self.network()
        self.assertNetwork(surface, profiles, guides)

    def test_unordered_network(self):
        profiles, guides, surface = self.network(False)
        surface.Profiles = [(profiles[i], [""]) for i in (1, 2, 0)]
        surface.Guides = [(guides[i], [""]) for i in (2, 0, 1)]
        self.doc.recompute()
        self.assertNetwork(surface, profiles, guides)

    def test_reversed_network_and_subedges(self):
        profiles, guides, surface = self.network(False)
        for obj in (profiles[1], guides[2]):
            obj.Points = list(reversed(obj.Points))
        surface.Profiles = [(obj, ["Edge1"]) for obj in profiles]
        surface.Guides = [(obj, ["Edge1"]) for obj in guides]
        self.doc.recompute()
        self.assertNetwork(surface, profiles, guides)

    def test_missing_intersection_and_recovery(self):
        profiles, guides, surface = self.network(False)
        guides[1].Placement.Base = App.Vector(0, 0, 10)
        self.doc.recompute()
        self.assertFalse(surface.isValid())
        self.assertTrue(surface.Shape.isNull())
        guides[1].Placement.Base = App.Vector()
        self.doc.recompute()
        self.assertNetwork(surface, profiles, guides)

    def test_network_in_placed_part(self):
        """The surface lies on the curves, whatever Part contains the curves or the surface."""
        rotated = App.Placement(App.Vector(100, -20, 5), App.Rotation(App.Vector(1, 2, 3), 40))
        other = App.Placement(App.Vector(-30, 8, 2), App.Rotation(App.Vector(1, 1, 0), 70))
        shifted = App.Placement(App.Vector(100, 0, 0), App.Rotation())
        for index, frame in enumerate((App.Placement(), shifted, rotated)):
            for location in ("root", "same", "other"):
                with self.subTest(frame=index, location=location):
                    profiles, guides, surface = self.network()
                    part = self.doc.addObject("App::Part", "Part")
                    part.Placement = frame
                    for curve in profiles + guides:
                        part.addObject(curve)
                    target = App.Placement()
                    if location == "same":
                        part.addObject(surface)
                        target = frame
                    elif location == "other":
                        container = self.doc.addObject("App::Part", "Container")
                        container.Placement = target = other
                        container.addObject(surface)
                    self.doc.recompute()
                    self.assertTrue(surface.isValid(), surface.getStatusString())
                    toSurface = target.inverse() * frame
                    for curve in profiles + guides:
                        for point in curve.Shape.discretize(9):
                            vertex = Part.Vertex(toSurface.multVec(point))
                            self.assertLessEqual(
                                surface.Shape.distToShape(vertex)[0], surface.Tolerance * 1.1
                            )

    def test_repeated_curve_in_placed_part(self):
        """A curve used twice is still recognized in a placed Part."""
        profiles, guides, surface = self.network(False)
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = App.Vector(100, 0, 0)
        for curve in profiles + guides:
            part.addObject(curve)
        surface.Profiles = [(curve, ["Edge1"]) for curve in profiles + profiles[:1]]
        self.doc.recompute()
        self.assertFalse(surface.isValid())
        self.assertIn("more than once", surface.getStatusString())

    def test_flip_and_save_restore(self):
        profiles, guides, surface = self.network(False)
        normal = surface.Shape.Faces[0].normalAt(0.5, 0.5)
        surface.FlipNormal = True
        self.doc.recompute()
        self.assertLess(normal.dot(surface.Shape.Faces[0].normalAt(0.5, 0.5)), -0.99)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "Network.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            self.doc.Gordon.touch()
            self.doc.recompute()
            self.assertTrue(self.doc.Gordon.isValid(), self.doc.Gordon.getStatusString())
            self.assertEqual(len(self.doc.Gordon.Shape.Faces), 1)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("CurveNetworkTest")

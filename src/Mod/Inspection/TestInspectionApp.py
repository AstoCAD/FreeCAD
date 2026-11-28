# SPDX-License-Identifier: LGPL-2.1-or-later

"""App-level regression tests for the Inspection module."""

import unittest

import FreeCAD as App
import Inspection  # noqa: F401  (registers Inspection::Feature)
import Mesh
import Points


class TestInspectionFeature(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TestInspectionApp")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def test_mesh_and_points_inspection_finishes(self):
        """Mesh/points inspection runs multithreaded; it used to hang without a GUI."""
        mesh = self.doc.addObject("Mesh::Feature", "Mesh")
        mesh.Mesh = Mesh.createBox(1, 1, 1)
        pts = self.doc.addObject("Points::Feature", "Points")
        pts.Points = Points.Points([App.Vector(0.5, 0.5, 0.5)])
        insp = self.doc.addObject("Inspection::Feature", "Inspection")
        insp.SearchRadius = 0.05

        insp.Actual = mesh
        insp.Nominals = [mesh]
        self.doc.recompute()
        self.assertTrue(insp.isValid())
        self.assertEqual(len(insp.Distances), mesh.Mesh.CountPoints)
        for dist in insp.Distances:
            self.assertAlmostEqual(dist, 0.0, places=5)

        insp.Actual = pts
        insp.Nominals = [mesh, pts]
        self.doc.recompute()
        self.assertTrue(insp.isValid())
        self.assertEqual(len(insp.Distances), 1)

    def test_points_outside_mesh_grid_on_every_side(self):
        """A point beyond the +X side of the mesh search grid used to get no distance."""
        mesh = self.doc.addObject("Mesh::Feature", "Mesh")
        # fine facets: the outer grid slabs (the grid is padded by 0.5) stay empty
        mesh.Mesh = Mesh.createSphere(1.0, 100)
        bb = mesh.Mesh.BoundBox
        c = bb.Center
        d = 0.7
        cand = [
            App.Vector(bb.XMin - d, c.y, c.z),
            App.Vector(bb.XMax + d, c.y, c.z),
            App.Vector(c.x, bb.YMin - d, c.z),
            App.Vector(c.x, bb.YMax + d, c.z),
            App.Vector(c.x, c.y, bb.ZMin - d),
            App.Vector(c.x, c.y, bb.ZMax + d),
        ]
        pts = self.doc.addObject("Points::Feature", "Points")
        pts.Points = Points.Points(cand)
        insp = self.doc.addObject("Inspection::Feature", "Inspection")
        insp.SearchRadius = 1.0
        insp.Actual = pts
        insp.Nominals = [mesh]
        self.doc.recompute()
        self.assertTrue(insp.isValid())
        self.assertEqual(len(insp.Distances), len(cand))
        for dist in insp.Distances:
            self.assertAlmostEqual(dist, d, places=3)

    def test_nominal_mesh_with_huge_coordinates(self):
        """A facet with a huge coordinate used to be written outside the nominal mesh grid."""
        mesh = self.doc.addObject("Mesh::Feature", "Mesh")
        # one grid cell along Z: the float rounding gives the cell count as index of 3e31
        mesh.Mesh = Mesh.Mesh([[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 3.0e31)]])
        pts = self.doc.addObject("Points::Feature", "Points")
        pts.Points = Points.Points([App.Vector(0.1, 0, 0.1), App.Vector(0.2, 0, 0.2)])
        insp = self.doc.addObject("Inspection::Feature", "Inspection")
        insp.SearchRadius = 1.0
        insp.Actual = pts
        insp.Nominals = [mesh]
        self.doc.recompute()
        self.assertTrue(insp.isValid())
        self.assertEqual(len(insp.Distances), 2)

    def test_nominal_points_in_neighbour_grid_elements(self):
        """The nearest nominal point used to be searched only in the grid element of the point."""
        nominal = self.doc.addObject("Points::Feature", "Nominal")
        nominal.Points = Points.Points([App.Vector(x, 0, 0) for x in range(0, 101, 10)])
        cand = [App.Vector(5, 0, 0), App.Vector(9.99, 0, 0), App.Vector(-3, 0, 0)]
        expected = [5.0, 0.01, 3.0]
        actual = self.doc.addObject("Points::Feature", "Actual")
        actual.Points = Points.Points(cand)
        insp = self.doc.addObject("Inspection::Feature", "Inspection")
        insp.SearchRadius = 6.0
        insp.Actual = actual
        insp.Nominals = [nominal]
        self.doc.recompute()
        self.assertTrue(insp.isValid())
        self.assertEqual(len(insp.Distances), len(cand))
        for dist, exp in zip(insp.Distances, expected):
            self.assertAlmostEqual(dist, exp, places=3)

        # beyond the search radius the distance is still not inspected
        insp.SearchRadius = 4.0
        self.doc.recompute()
        self.assertGreater(insp.Distances[0], 1e30)
        self.assertAlmostEqual(insp.Distances[2], 3.0, places=3)

    def test_nominal_points_with_large_search_radius(self):
        """The search grows up to a large radius and still finds the nearest nominal point."""
        nom = [App.Vector(x, 0, 0) for x in range(101)]
        nom += [App.Vector(50, 40, 0), App.Vector(0, 0, 25)]
        nominal = self.doc.addObject("Points::Feature", "Nominal")
        nominal.Points = Points.Points(nom)
        cand = [
            App.Vector(10.3, 0.2, 0),  # next to the nominal points
            App.Vector(50.5, 30, 0),  # many grid elements away from any nominal point
            App.Vector(50, 39, 0),  # nearer to an isolated nominal point
            App.Vector(-20, 0, 0),  # outside the grid of the nominal points
            App.Vector(0, 0, 13),  # between two nominal points
        ]
        actual = self.doc.addObject("Points::Feature", "Actual")
        actual.Points = Points.Points(cand)
        insp = self.doc.addObject("Inspection::Feature", "Inspection")
        insp.SearchRadius = 1000.0
        insp.Actual = actual
        insp.Nominals = [nominal]
        self.doc.recompute()
        self.assertTrue(insp.isValid())
        self.assertEqual(len(insp.Distances), len(cand))
        for dist, pnt in zip(insp.Distances, cand):
            expected = min((pnt - n).Length for n in nom)
            self.assertAlmostEqual(dist, expected, places=3)

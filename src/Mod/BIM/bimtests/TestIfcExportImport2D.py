# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   Copyright (c) 2026 FreeCAD Developers                                 *
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************

import itertools
import math
import os
import shutil
import tempfile
import unittest

import Draft
import FreeCAD as App
import Part
from bimtests import TestArchBase

# The IFC importer and exporter need ifcopenshell, which is an optional dependency
try:
    import ifcopenshell

    from importers import exportIFC
    from nativeifc import ifc_import

    _HAS_IFCOPENSHELL = True
except ImportError:
    _HAS_IFCOPENSHELL = False


@unittest.skipUnless(_HAS_IFCOPENSHELL, "ifcopenshell not available")
class TestIfcExportImport2D(TestArchBase.TestArchBase):
    """
    Unit test to check the export and import of 2D geometry.
    Currently only straight and circular edges are supported.
    """

    def setUp(self):
        super().setUp()
        self.test_dir = tempfile.mkdtemp()
        self.test_filename = os.path.join(self.test_dir, "TestIFCExportImport2D.ifc")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)
        super().tearDown()

    def test_export_import(self):

        # Create 4 Draft objects:
        cir = Draft.make_circle(50)
        arc = Draft.make_circle(60, startangle=0, endangle=90)
        rec_1 = Draft.make_rectangle(60, 40)
        rec_2 = Draft.make_rectangle(80, 60)
        rec_2.FilletRadius = 10
        self.document.recompute()

        # Export:
        exportIFC.export([cir, arc, rec_1, rec_2], self.test_filename)

        # Import:
        ifc_import.insert(
            self.test_filename,
            self.document.Name,
            strategy=2,  # All individual IFC objects.
            shapemode=0,  # Load the shape.
            switchwb=None,  # Document unlocked.
            silent=True,
            singledoc=False,
        )

        # Verify import:
        # We check the number of edges, not their curve.

        # Expected number of edges for the imported 2D objects:
        # 1 circle:              1
        # 1 arc:                 1
        # 1 rectangle:           4
        # 1 filleted rectangle:  8 +
        # --------------------------
        # TOTAL:                14

        # 2D geometry is exported as "IfcAnnotation". We filter for that
        # to exclude old objects and the BIM containers (project and building)
        # created by the exporter:
        objs = Draft.getObjectsOfType(self.document.Objects, "IfcAnnotation")
        total_edges = sum(len(obj.Shape.Edges) for obj in objs)
        self.assertEqual(total_edges, 14)

    def test_single_closed_edge(self):
        """An ellipse or a closed spline keeps its form in the annotations of an IFC file."""
        from importers import importIFC, importIFCHelper

        points = [App.Vector(0, 0, 0), App.Vector(1000, 0, 0), App.Vector(1000, 1000, 0)]
        ellipse = Draft.make_ellipse(900, 400, face=False)
        spline = Draft.make_bspline(points, closed=True, face=False)
        self.document.recompute()
        exportIFC.export([ellipse, spline], self.test_filename)

        preferences = importIFCHelper.getPreferences()
        preferences["MULTICORE"] = 0
        target = App.newDocument("IfcSingleClosedEdge")
        try:
            importIFC.insert(self.test_filename, target.Name, preferences=preferences)
            shapes = [
                obj.Shape
                for obj in target.Objects
                if obj.isDerivedFrom("Part::Feature") and obj.Label.startswith("Annotation")
            ]
            self.assertEqual(len(shapes), 2)
            for shape, source in zip(shapes, (ellipse, spline)):
                self.assertLess(abs(shape.Length / source.Shape.Length - 1), 0.01)
        finally:
            App.closeDocument(target.Name)
            App.setActiveDocument(self.document.Name)

        # Older versions wrote a single point for such a curve: it is skipped, not the file.
        line = Draft.make_line(App.Vector(0, 0, 0), App.Vector(500, 0, 0))
        self.document.recompute()
        exportIFC.export([ellipse, line], self.test_filename)
        model = ifcopenshell.open(self.test_filename)
        curve_set = model.by_type("IfcGeometricCurveSet")[0]
        for curve in curve_set.Elements:
            curve.Points.CoordList = curve.Points.CoordList[:1]
        point = model.createIfcCartesianPoint((0.0, 0.0, 0.0))
        curve_set.Elements = [*curve_set.Elements, model.createIfcPolyline([point])]
        target = App.newDocument("IfcSinglePoint")
        try:
            importIFC.insert(model, target.Name, preferences=preferences)
            lengths = [
                obj.Shape.Length
                for obj in target.Objects
                if obj.isDerivedFrom("Part::Feature") and obj.Shape.Edges
            ]
            self.assertEqual(len(lengths), 1)
            self.assertAlmostEqual(lengths[0], 500)
        finally:
            App.closeDocument(target.Name)
            App.setActiveDocument(self.document.Name)

    def test_trimmed_circles(self):
        """An arc can be trimmed by points, or by angles in degrees or radians, and the
        directions of its position are optional."""
        from importers import importIFCHelper

        for radians in (None, False, True):
            model = ifcopenshell.file(schema="IFC4")
            if radians is not None:
                unit = model.createIfcSIUnit(None, "PLANEANGLEUNIT", None, "RADIAN")
                if not radians:
                    factor = model.createIfcMeasureWithUnit(
                        model.createIfcPlaneAngleMeasure(math.radians(1)), unit
                    )
                    exponents = model.createIfcDimensionalExponents(0, 0, 0, 0, 0, 0, 0)
                    unit = model.createIfcConversionBasedUnit(
                        exponents, "PLANEANGLEUNIT", "DEGREE", factor
                    )
                model.createIfcUnitAssignment([unit])
            for dimension, turned, by_points in itertools.product((2, 3), (0, 1), (0, 1)):
                with self.subTest(
                    radians=radians, dimension=dimension, turned=turned, by_points=by_points
                ):
                    center = model.createIfcCartesianPoint((1.0, 2.0, 0.0)[:dimension])
                    direction = None
                    if turned:
                        direction = model.createIfcDirection((0.0, 1.0, 0.0)[:dimension])
                    if dimension == 2:
                        position = model.createIfcAxis2Placement2D(center, direction)
                    else:
                        position = model.createIfcAxis2Placement3D(center, None, direction)
                    # an arc of 30 degrees that starts at the reference direction
                    angles = (0, 30)
                    if by_points:
                        trims = []
                        for angle in angles:
                            angle = math.radians(angle + 90 * turned)
                            point = (1 + 5 * math.cos(angle), 2 + 5 * math.sin(angle), 0.0)
                            trims.append([model.createIfcCartesianPoint(point[:dimension])])
                    else:
                        trims = [
                            [model.createIfcParameterValue(math.radians(a) if radians else a)]
                            for a in angles
                        ]
                    arc = model.createIfcTrimmedCurve(
                        model.createIfcCircle(position, 5.0),
                        *trims,
                        True,
                        "CARTESIAN" if by_points else "PARAMETER",
                    )
                    edges = importIFCHelper.get2DShape(arc, 1)
                    self.assertEqual(len(edges), 1)
                    self.assertAlmostEqual(edges[0].Length, 5 * math.radians(30), places=6)
                    middle = math.radians(15 + 90 * turned)
                    point = App.Vector(1 + 5 * math.cos(middle), 2 + 5 * math.sin(middle), 0)
                    self.assertLess(edges[0].distToShape(Part.Vertex(point))[0], 1e-6)

    def test_arc_in_file_with_radians(self):
        """An arc that is added to a file gets its angles in the unit of that file."""
        from importers import exportIFCHelper, importIFCHelper

        shape = Part.makeCircle(5, App.Vector(1, 2, 0), App.Vector(0, 0, 1), 20, 110)
        for unit, length in ((None, 90), ("RADIAN", math.radians(90))):
            with self.subTest(unit=unit):
                model = ifcopenshell.file(schema="IFC2X3")
                if unit:
                    model.createIfcUnitAssignment(
                        [model.createIfcSIUnit(None, "PLANEANGLEUNIT", None, unit)]
                    )
                exportIFC.ifcbin = exportIFCHelper.recycler(model, template=False)
                curve = exportIFC.createCurveWithArcs(model, shape)
                self.assertAlmostEqual(exportIFC.getCurveLength(curve), length, places=6)
                edges = importIFCHelper.get2DShape(curve.Segments[0].ParentCurve, 1)
                self.assertEqual(len(edges), 1)
                self.assertAlmostEqual(edges[0].Length, shape.Length, places=6)
                middle = shape.valueAt((shape.FirstParameter + shape.LastParameter) / 2)
                self.assertLess(edges[0].distToShape(Part.Vertex(middle))[0], 1e-6)

    def test_curved_edges(self):
        """Edges that are no arc keep their form alone and beside other edges."""
        from importers import importIFC, importIFCHelper

        ellipse = Part.Ellipse(App.Vector(0, 0, 0), 900, 400)
        spline = Part.BSplineCurve()
        spline.interpolate([App.Vector(0, 0, 0), App.Vector(500, 900, 0), App.Vector(900, 0, 0)])
        shapes = {
            "Ellipse": ellipse.toShape(),
            "Spline": spline.toShape(),
            "HalfEllipse": Part.Wire(
                [
                    ellipse.toShape(0, math.pi),
                    Part.makeLine(App.Vector(-900, 0, 0), App.Vector(900, 0, 0)),
                ]
            ),
            # The arc is exported as a circle around -Z.
            "SplineAndArc": Part.Wire(
                [
                    spline.toShape(),
                    Part.makeCircle(450, App.Vector(450, 0, 0), App.Vector(0, 0, 1), 180, 360),
                ]
            ),
            "VerticalArc": Part.makeCircle(
                450, App.Vector(450, 0, 0), App.Vector(0, 1, 0), 30, 120
            ),
        }
        preferences = importIFCHelper.getPreferences()
        preferences["MULTICORE"] = 0
        for name, shape in shapes.items():
            obj = self.document.addObject("Part::Feature", name)
            obj.Shape = shape
            for schema in ("IFC4", "IFC2X3"):
                with self.subTest(name=name, schema=schema):
                    export_preferences = exportIFC.getPreferences()
                    export_preferences["SCHEMA"] = schema
                    exportIFC.export([obj], self.test_filename, preferences=export_preferences)
                    target = App.newDocument("IfcCurvedEdges")
                    try:
                        importIFC.insert(self.test_filename, target.Name, preferences=preferences)
                        edges = [
                            edge
                            for o in target.Objects
                            if o.isDerivedFrom("Part::Feature") and not o.Shape.isNull()
                            for edge in o.Shape.Edges
                        ]
                        imported = Part.makeCompound(edges)
                    finally:
                        App.closeDocument(target.Name)
                        App.setActiveDocument(self.document.Name)
                    length = sum(edge.Length for edge in edges)
                    expected = sum(edge.Length for edge in shape.Edges)
                    self.assertAlmostEqual(length / expected, 1.0, delta=0.002)
                    box = imported.optimalBoundingBox()
                    expected = shape.optimalBoundingBox()
                    self.assertLess(box.Center.distanceToPoint(expected.Center), 2)
                    self.assertAlmostEqual(box.DiagonalLength, expected.DiagonalLength, delta=2)

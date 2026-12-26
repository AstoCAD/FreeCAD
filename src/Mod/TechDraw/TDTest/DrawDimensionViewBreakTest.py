# SPDX-License-Identifier: LGPL-2.1-or-later
"""Projected distance dimensions across the breaks of a view.

A view break removes material from the drawing, but a distance dimension
across it must still give the model length, as it does for a broken view
built from break objects. With a view break the dimension gave the shortened
drawing length instead: 70 instead of 100 for a 100 long box with 40 removed
and a gap of 10.
"""

import math
import time
import unittest

import FreeCAD as App
import Part
import TechDraw
from PySide import QtCore

from .TechDrawTestUtilities import createPageWithSVGTemplate


class DrawDimensionViewBreakTest(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TDDimensionViewBreak")
        self.addCleanup(lambda: App.closeDocument(self.doc.Name))
        self.page = createPageWithSVGTemplate(self.doc)
        self.box = self.doc.addObject("Part::Box", "Box")
        self.box.Length = 100
        self.box.Width = 20
        self.box.Height = 10

    def brokenView(self, rotation, gap=10, source=None):
        view = self.doc.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(view)
        view.Source = [source or self.box]
        view.Direction = App.Vector(0, 0, 1)
        view.XDirection = App.Vector(1, 0, 0)
        view.ScaleType = "Custom"
        view.Scale = 2
        view.Rotation = rotation
        viewBreak = self.doc.addObject("TechDraw::DrawViewBreak", "Break")
        viewBreak.StartPoint = App.Vector(30, 0, 0)
        viewBreak.EndPoint = App.Vector(70, 0, 0)
        viewBreak.Direction = App.Vector(1, 0, 0)
        viewBreak.Gap = gap
        view.Breaks = [viewBreak]
        # both pieces are drawn: the break is applied
        self.recomputeView(view, 8 if gap and not source else None)
        return view

    def recomputeView(self, view, vertexCount):
        """Recompute and wait for the projection, with vertexCount visible vertices if given."""
        self.doc.recompute()
        deadline = time.monotonic() + 10
        while not view.isProjectionReady() or vertexCount not in (
            None,
            len(view.getVisibleVertexes()),
        ):
            self.assertLess(time.monotonic(), deadline, "projection did not finish")
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(20, loop.quit)
            loop.exec_()

    def farthestVertices(self, view):
        """Opposite corners of the box, one on each side of the break."""
        vertices = view.getVisibleVertexes()
        pairs = [(i, j) for i in range(len(vertices)) for j in range(i + 1, len(vertices))]
        return max(pairs, key=lambda pair: (vertices[pair[0]] - vertices[pair[1]]).Length)

    def dimension(self, view, kind, vertices):
        dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dimension")
        self.page.addView(dim)
        dim.Type = kind
        dim.MeasureType = "Projected"
        dim.References2D = [(view, "Vertex%d" % vertices[0]), (view, "Vertex%d" % vertices[1])]
        self.doc.recompute()
        self.assertIn("Up-to-date", dim.State)
        return dim.getRawValue()

    def testDistanceAcrossBreak(self):
        diagonal = math.hypot(100, 20)
        for rotation in (0, 30):
            with self.subTest(rotation=rotation):
                view = self.brokenView(rotation)
                vertices = self.farthestVertices(view)
                self.assertAlmostEqual(self.dimension(view, "Distance", vertices), diagonal, places=6)

    def testDistanceXAcrossBreak(self):
        view = self.brokenView(0)
        vertices = self.farthestVertices(view)
        self.assertAlmostEqual(self.dimension(view, "DistanceX", vertices), 100, places=6)
        self.assertAlmostEqual(self.dimension(view, "DistanceY", vertices), 20, places=6)

    def test3dReferenceAcrossBreak(self):
        """A dimension of a model edge across the break gives the length of the edge.

        It gave 130, and its ends were drawn where the edge is without the break.
        """
        edge = next(
            index
            for index, candidate in enumerate(self.box.Shape.Edges, 1)
            if candidate.BoundBox.XLength > 99 and candidate.BoundBox.ZMin > 9
        )
        for rotation in (0, 30):
            with self.subTest(rotation=rotation):
                view = self.brokenView(rotation)
                dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dimension")
                self.page.addView(dim)
                dim.Type = "Distance"
                dim.MeasureType = "Projected"
                dim.References2D = [(view, "")]
                dim.References3D = [(self.box, "Edge%d" % edge)]
                self.doc.recompute()
                self.assertAlmostEqual(dim.getRawValue(), 100, places=6)
                # 100 long, 40 removed, a gap of 10, scale 2
                first, second = dim.getLinearPoints()
                self.assertAlmostEqual((first - second).Length, 140, places=6)

    def test3dAngleAcrossBreak(self):
        """The angle of a sloped model edge across the break is the one of the model."""
        points = [App.Vector(*p) for p in ((0, 0, 0), (100, 0, 0), (0, 50, 0), (0, 0, 0))]
        wedge = self.doc.addObject("Part::Feature", "Wedge")
        wedge.Shape = Part.Face(Part.makePolygon(points)).extrude(App.Vector(0, 0, 10))
        edges = []
        for length in (100, math.hypot(100, 50)):
            edges.append(
                next(
                    index
                    for index, edge in enumerate(wedge.Shape.Edges, 1)
                    if abs(edge.Length - length) < 1e-6 and edge.BoundBox.ZMin > 9
                )
            )
        view = self.brokenView(0)
        view.Source = [wedge]
        self.recomputeView(view, 7)
        dim = self.doc.addObject("TechDraw::DrawViewDimension", "Dimension")
        self.page.addView(dim)
        dim.Type = "Angle"
        dim.MeasureType = "Projected"
        dim.References2D = [(view, "")]
        dim.References3D = [(wedge, "Edge%d" % index) for index in edges]
        self.doc.recompute()
        self.assertAlmostEqual(dim.getRawValue(), math.degrees(math.atan2(50, 100)), places=6)

    def testDistanceToBreakEdge(self):
        """A vertex at the cut edge of the moved piece maps back to the end of the break.

        With a gap small against the removed length (800 removed, gap 10) the mapping
        back to the model gave 453.18 instead of 100 for the left end to that edge.
        """
        self.box.Length = 1000
        view = self.doc.addObject("TechDraw::DrawViewPart", "View")
        self.page.addView(view)
        view.Source = [self.box]
        view.Direction = App.Vector(0, 0, 1)
        view.XDirection = App.Vector(1, 0, 0)
        view.ScaleType = "Custom"
        view.Scale = 1
        viewBreak = self.doc.addObject("TechDraw::DrawViewBreak", "Break")
        viewBreak.StartPoint = App.Vector(100, 0, 0)
        viewBreak.EndPoint = App.Vector(900, 0, 0)
        viewBreak.Direction = App.Vector(1, 0, 0)
        viewBreak.Gap = 10
        view.Breaks = [viewBreak]
        self.recomputeView(view, 8)

        # the vertices of the lower edge, from left to right: left end, the two cut
        # edges, right end
        vertices = view.getVisibleVertexes()
        lowest = min(vertex.y for vertex in vertices)
        row = sorted(
            (index for index, vertex in enumerate(vertices) if abs(vertex.y - lowest) < 1e-6),
            key=lambda index: vertices[index].x,
        )
        self.assertEqual(len(row), 4)
        leftEnd, lowCut, highCut, rightEnd = row
        self.assertAlmostEqual(self.dimension(view, "DistanceX", (leftEnd, lowCut)), 100, places=6)
        self.assertAlmostEqual(self.dimension(view, "DistanceX", (lowCut, rightEnd)), 900, places=6)
        self.assertAlmostEqual(self.dimension(view, "DistanceX", (highCut, rightEnd)), 100, places=6)

    def drawn(self, view, x, y, height=20):
        """The place of a model point in the geometry of a view with the break from 30 to 70."""
        gap = view.Breaks[0].Gap.Value
        x += (40 - gap) * min(max((70 - x) / 40, 0), 1)
        point = App.Vector(x - (140 - gap) / 2, y - height / 2, 0) * view.Scale
        point = App.Rotation(App.Vector(0, 0, 1), view.Rotation).multVec(point)
        return App.Vector(point.x, -point.y, 0)

    def assertPoint(self, actual, expected):
        self.assertLess((actual - expected).Length, 1e-5, "%s is not %s" % (actual, expected))

    def vertexAt(self, view, x, y, height=20):
        """The name of the drawn vertex of a model point."""
        place = self.drawn(view, x, y, height)
        for index in range(len(view.getVisibleVertexes())):
            point = view.getVertexByIndex(index).Point * view.Scale
            if (App.Vector(point.x, -point.y, 0) - place).Length < 1e-5:
                return "Vertex%d" % index
        self.fail("no vertex at %s" % place)

    def edgeAt(self, view, start, end, height=20):
        """The name of the drawn edge between two model points."""
        middle = (self.drawn(view, *start, height) + self.drawn(view, *end, height)) / 2
        for index in range(len(view.getVisibleEdges())):
            point = view.getEdgeByIndex(index).CenterOfMass * view.Scale
            if (App.Vector(point.x, -point.y, 0) - middle).Length < 1e-5:
                return "Edge%d" % index
        self.fail("no edge at %s" % middle)

    def modelSub(self, feature, kind, *points):
        """The name of the edge or vertex of the feature that has just these end points."""
        shapes = {"Edge": feature.Shape.Edges, "Vertex": feature.Shape.Vertexes}[kind]
        for index, shape in enumerate(shapes, 1):
            ends = [vertex.Point for vertex in shape.Vertexes]
            if len(ends) == len(points) and all(
                any((end - App.Vector(*point)).Length < 1e-6 for end in ends) for point in points
            ):
                return "%s%d" % (kind, index)
        self.fail("no %s at %s" % (kind, points))

    def addDimension(self, view, kind, names=("",), model=(), typeId="DrawViewDimension"):
        """A projected dimension of drawn elements, or of elements of the model."""
        dim = self.doc.addObject("TechDraw::" + typeId, "Dimension")
        self.page.addView(dim)
        dim.Type = kind
        dim.MeasureType = "Projected"
        dim.References2D = [(view, name) for name in names]
        if model:
            dim.References3D = model
        if typeId == "DrawViewDimExtent":
            dim.Source = [(view, name) for name in names]
            dim.DirExtent = {"DistanceX": 0, "DistanceY": 1}[kind]
        self.doc.recompute()
        self.assertIn("Up-to-date", dim.State)
        return dim

    def wedge(self):
        """A triangular plate: the right angle in the origin, 100 along X, 50 along Y."""
        points = [App.Vector(*p) for p in ((0, 0, 0), (100, 0, 0), (0, 50, 0), (0, 0, 0))]
        wedge = self.doc.addObject("Part::Feature", "Wedge")
        wedge.Shape = Part.Face(Part.makePolygon(points)).extrude(App.Vector(0, 0, 10))
        return wedge

    def point(self, x, y):
        """A reference to a point object on top of the box."""
        point = self.doc.addObject("Part::Vertex", "Point")
        point.X, point.Y, point.Z = x, y, 10
        return (point, "Vertex1")

    def views(self, source=None):
        for rotation in (0, 30):
            for gap in (10, 0):
                yield self.brokenView(rotation, gap, source)

    def testExtent(self):
        """An extent dimension gives the extent of the model, not of the shortened drawing."""
        model = [(self.box, "Edge%d" % index) for index in range(1, 13)]
        for view in self.views():
            angle = math.radians(view.Rotation)
            sizes = {
                "DistanceX": 100 * math.cos(angle) + 20 * math.sin(angle),
                "DistanceY": 100 * math.sin(angle) + 20 * math.cos(angle),
            }
            for kind, size in sizes.items():
                for references in ((), model):
                    with self.subTest(kind=kind, model=bool(references)):
                        dim = self.addDimension(
                            view, kind, model=references, typeId="DrawViewDimExtent"
                        )
                        self.assertAlmostEqual(dim.getRawValue(), size, places=5)
                        # the ends are drawn on the drawing
                        ends = [point.x if kind == "DistanceX" else point.y
                                for point in dim.getLinearPoints()]
                        drawn = [point.x if kind == "DistanceX" else point.y
                                 for point in view.getVisibleVertexes()]
                        self.assertAlmostEqual(min(ends), min(drawn), places=5)
                        self.assertAlmostEqual(max(ends), max(drawn), places=5)

    def testExtentOfOnePiece(self):
        """The extent of an edge that ends at the break, also without a gap."""
        for gap in (10, 0):
            with self.subTest(gap=gap):
                view = self.brokenView(0, gap)
                for ends in (((0, 0), (30, 0)), ((70, 0), (100, 0))):
                    name = self.edgeAt(view, *ends)
                    for typeId in ("DrawViewDimExtent", "DrawViewDimension"):
                        dim = self.addDimension(view, "DistanceX", (name,), typeId=typeId)
                        self.assertAlmostEqual(dim.getRawValue(), 30, places=5)

    def testLandmark(self):
        """A landmark dimension across the break gives the distance of its points."""
        points = [self.point(0, 0), self.point(100, 20)]
        for view in self.views():
            dim = self.addDimension(view, "Distance", model=points, typeId="LandmarkDimension")
            self.assertAlmostEqual(dim.getRawValue(), math.hypot(100, 20), places=5)
            first, second = sorted(dim.getLinearPoints(), key=lambda point: point.x)
            self.assertPoint(first, self.drawn(view, 0, 0))
            self.assertPoint(second, self.drawn(view, 100, 20))

    def testLandmarkFollowsRotation(self):
        """In a rotated view a landmark dimension agrees with one of model points, with and
        without a break."""
        points = [self.point(0, 0), self.point(100, 20)]
        for broken in (True, False):
            view = self.brokenView(30)
            if not broken:
                view.Breaks = []
                self.recomputeView(view, 4)
            for kind in ("Distance", "DistanceX", "DistanceY"):
                with self.subTest(broken=broken, kind=kind):
                    dims = [
                        self.addDimension(view, kind, model=points, typeId=typeId)
                        for typeId in ("DrawViewDimension", "LandmarkDimension")
                    ]
                    self.assertAlmostEqual(dims[0].getRawValue(), dims[1].getRawValue(), places=5)
                    for ends in zip(*(dim.getLinearPoints() for dim in dims)):
                        self.assertPoint(*ends)

    def testPointInRemovedPart(self):
        """A model point that the break removed is drawn in the gap, and measured where it is."""
        points = [self.point(0, 0), self.point(50, 20)]
        for view in self.views():
            for typeId in ("DrawViewDimension", "LandmarkDimension"):
                dim = self.addDimension(view, "Distance", model=points, typeId=typeId)
                self.assertAlmostEqual(dim.getRawValue(), math.hypot(50, 20), places=5)
                first, second = sorted(dim.getLinearPoints(), key=lambda point: point.x)
                self.assertPoint(first, self.drawn(view, 0, 0))
                self.assertPoint(second, self.drawn(view, 50, 20))

    def testOtherBreaks(self):
        """Two breaks, and a break along Y: the values are those of the model."""
        x, y = App.Vector(1, 0, 0), App.Vector(0, 1, 0)
        model = [(self.box, "Edge%d" % index) for index in range(1, 13)]
        points = [self.point(0, 0), self.point(100, 20)]
        for breaks, drawn in (
            # direction, start, end, gap
            (((x, 20, 40, 5), (x, 60, 80, 0)), (65, 20)),
            (((y, 5, 15, 2),), (100, 12)),
            (((x, 30, 70, 10), (y, 5, 15, 0)), (70, 10)),
        ):
            with self.subTest(breaks=len(breaks), drawn=drawn):
                view = self.brokenView(0)
                self.doc.removeObject(view.Breaks[0].Name)
                view.Breaks = []
                items = []
                for direction, start, end, gap in breaks:
                    item = self.doc.addObject("TechDraw::DrawViewBreak", "Break")
                    item.StartPoint, item.EndPoint = direction * start, direction * end
                    item.Direction = direction
                    item.Gap = gap
                    items.append(item)
                view.Breaks = items
                self.recomputeView(view, None)
                for kind, size, length in zip(("DistanceX", "DistanceY"), (100, 20), drawn):
                    for typeId, references in (
                        ("DrawViewDimExtent", ()),
                        ("DrawViewDimExtent", model),
                        ("DrawViewDimension", points),
                        ("LandmarkDimension", points),
                    ):
                        dim = self.addDimension(view, kind, model=references, typeId=typeId)
                        self.assertAlmostEqual(dim.getRawValue(), size, places=5)
                        first, second = dim.getLinearPoints()
                        ends = second - first
                        self.assertAlmostEqual(
                            abs(ends.x if kind == "DistanceX" else ends.y), 2 * length, places=5
                        )

    def testAngleOfThreePoints(self):
        """An angle between points on both sides of the break is the one of the model."""
        corners = ((100, 0), (0, 0), (100, 20))
        for view in self.views():
            model = [(self.box, self.modelSub(self.box, "Vertex", (*p, 10))) for p in corners]
            for dim in (
                self.addDimension(view, "Angle3Pt", [self.vertexAt(view, *p) for p in corners]),
                self.addDimension(view, "Angle3Pt", model=model),
            ):
                self.assertAlmostEqual(
                    dim.getRawValue(), math.degrees(math.atan2(20, 100)), places=5
                )
                for actual, corner in zip(dim.getAnglePoints(), (corners[0], corners[2], corners[1])):
                    self.assertPoint(actual, self.drawn(view, *corner))

    def testAngleOfModelEdges(self):
        """The legs of an angle are drawn on the drawn edges, in the direction of the model."""
        wedge = self.wedge()
        bottom, left, slope = (
            [(wedge, self.modelSub(wedge, "Edge", *((*p, 10) for p in ends)))]
            for ends in (((0, 0), (100, 0)), ((0, 0), (0, 50)), ((100, 0), (0, 50)))
        )
        for view in self.views(wedge):
            for vertex, model, angle in (
                ((100, 0), bottom + slope, math.degrees(math.atan2(50, 100))),
                ((0, 50), left + slope, math.degrees(math.atan2(100, 50))),
                ((0, 0), left + bottom, 90),
            ):
                dim = self.addDimension(view, "Angle", model=model)
                self.assertAlmostEqual(dim.getRawValue(), angle, places=5)
                first, second, apex = dim.getAnglePoints()
                self.assertPoint(apex, self.drawn(view, *vertex, 50))
                self.assertAlmostEqual(
                    math.degrees((first - apex).getAngle(second - apex)), angle, places=5
                )

    def testAngleOfDrawnEdges(self):
        """Edges on both sides of the break, whose lines meet elsewhere once they are moved.

        The angle was the supplement: the far end of the steep edge changed.
        """
        plate = self.doc.addObject("Part::Feature", "Plate")
        steep = Part.makeLine((20, 40, 0), (28, 0, 0))
        flat = Part.makeLine((72, 10, 0), (100, 0, 0))
        plate.Shape = Part.makeCompound([steep, flat, Part.makeLine((0, 0, 0), (100, 0, 0))])
        angle = math.degrees(App.Vector(8, -40, 0).getAngle(App.Vector(28, -10, 0)))
        for view in self.views(plate):
            names = (
                self.edgeAt(view, (20, 40), (28, 0), 40),
                self.edgeAt(view, (72, 10), (100, 0), 40),
            )
            dim = self.addDimension(view, "Angle", names)
            first, second, apex = dim.getAnglePoints()
            drawn = math.degrees((first - apex).getAngle(second - apex))
            self.assertAlmostEqual(drawn, dim.getRawValue(), places=5)
            self.assertAlmostEqual(dim.getRawValue(), angle, places=5)

    def testVertexToSlopedEdge(self):
        """The foot of a vertex on an edge beyond the break is the one of the model."""
        wedge = self.wedge()
        for view in self.views(wedge):
            names = (
                self.edgeAt(view, (70, 15), (100, 0), 50),
                self.vertexAt(view, 0, 0, 50),
            )
            dim = self.addDimension(view, "Distance", names)
            self.assertAlmostEqual(
                dim.getRawValue(), 100 * 50 / math.hypot(100, 50), places=5
            )

    def testArcAndArea(self):
        """The dimension of an arc or a face of the model is drawn on it."""
        self.doc.recompute()
        boss = Part.makeBox(10, 10, 5, App.Vector(2, 5, 10))
        hole = Part.makeCylinder(4, 10, App.Vector(20, 10, 0))
        half = Part.makeCylinder(6, 10, App.Vector(85, 8, 0), App.Vector(0, 0, 1), 180)
        plate = self.doc.addObject("Part::Feature", "Plate")
        plate.Shape = self.box.Shape.cut(half).cut(hole).fuse(boss)
        circles = {}
        for index, edge in enumerate(plate.Shape.Edges, 1):
            if hasattr(edge.Curve, "Radius") and edge.BoundBox.ZMin > 9:
                circles[edge.Curve.Radius] = "Edge%d" % index
        self.assertEqual(sorted(circles), [4, 6])
        face = next(
            index for index, item in enumerate(plate.Shape.Faces, 1) if item.BoundBox.ZMin > 14
        )
        for view in self.views(plate):
            for radius, center in ((4, (20, 10)), (6, (85, 8))):
                for kind, factor in (("Radius", 1), ("Diameter", 2)):
                    dim = self.addDimension(view, kind, model=[(plate, circles[radius])])
                    self.assertAlmostEqual(dim.getRawValue(), radius * factor, places=6)
                    self.assertPoint(dim.getArcPoints()[0], self.drawn(view, *center))
            dim = self.addDimension(view, "Area", model=[(plate, "Face%d" % face)])
            self.assertAlmostEqual(dim.getRawValue(), 100, places=5)
            self.assertPoint(dim.getAreaPoints()[0], self.drawn(view, 7, 10))

    def testCosmeticsOfModelPoints(self):
        """A cosmetic point or line given in the model is made where the view draws it."""
        for view in self.views():
            back = App.Rotation(App.Vector(0, 0, 1), -view.Rotation)

            def canonical(x, y):
                point = self.drawn(view, x, y) / view.Scale
                return back.multVec(App.Vector(point.x, -point.y, 0))

            view.makeCosmeticVertex3d(App.Vector(0, 0, 10))
            self.assertPoint(view.CosmeticVertexes[-1].Point, canonical(0, 0))
            tag = view.makeCosmeticLine3D(App.Vector(0, 0, 10), App.Vector(100, 20, 10))
            line = view.getCosmeticEdge(tag)
            self.assertPoint(line.Start, canonical(0, 0))
            self.assertPoint(line.End, canonical(100, 20))

            known = {item.Name for item in self.doc.Objects}
            TechDraw.makeDistanceDim3d(
                view, "Distance", App.Vector(0, 0, 10), App.Vector(100, 20, 10)
            )
            self.doc.recompute()
            (dim,) = (
                item
                for item in self.doc.Objects
                if item.Name not in known and item.isDerivedFrom("TechDraw::DrawViewDimension")
            )
            self.assertAlmostEqual(dim.getRawValue(), math.hypot(100, 20), places=5)

    def testModelReferenceInBreakObjectView(self):
        """The same in a view of the older kind, whose breaks are sketches."""
        sketch = self.doc.addObject("Sketcher::SketchObject", "BreakSketch")
        for x in (30, 70):
            sketch.addGeometry(Part.LineSegment(App.Vector(x, -5, 0), App.Vector(x, 25, 0)))
        view = self.doc.addObject("TechDraw::DrawBrokenView", "BrokenView")
        self.page.addView(view)
        view.Source = [self.box]
        view.Direction = App.Vector(0, 0, 1)
        view.XDirection = App.Vector(1, 0, 0)
        view.ScaleType = "Custom"
        view.Scale = 2
        view.Breaks = [sketch]
        view.Gap = 10
        self.recomputeView(view, 8)
        corners = ((100, 0), (0, 0), (100, 20))
        vertices = view.getVisibleVertexes()
        names = [
            "Vertex%d" % min(
                range(len(vertices)), key=lambda i: x * vertices[i].x + y * vertices[i].y
            )
            for x, y in ((-1, -0.1), (1, -0.1), (-1, 0.1))
        ]
        angle = math.degrees(math.atan2(20, 100))
        self.assertAlmostEqual(
            self.addDimension(view, "Angle3Pt", names).getRawValue(), angle, places=5
        )
        ends = [(self.box, self.modelSub(self.box, "Vertex", (*p, 10))) for p in corners[1:]]
        self.assertAlmostEqual(
            self.addDimension(view, "DistanceX", model=ends).getRawValue(), 100, places=5
        )
        for typeId, model in (
            ("LandmarkDimension", [self.point(0, 0), self.point(100, 20)]),
            ("DrawViewDimExtent", ()),
            ("DrawViewDimExtent", [(self.box, "Edge%d" % index) for index in range(1, 13)]),
        ):
            with self.subTest(typeId=typeId, model=bool(model)):
                dim = self.addDimension(view, "DistanceX", model=model, typeId=typeId)
                self.assertAlmostEqual(dim.getRawValue(), 100, places=5)

    def testSuppressedBreak(self):
        """Without an applied break the drawing length is the model length."""
        view = self.brokenView(0)
        view.Breaks[0].Suppressed = True
        self.recomputeView(view, 4)
        vertices = self.farthestVertices(view)
        self.assertAlmostEqual(self.dimension(view, "DistanceX", vertices), 100, places=6)


if __name__ == "__main__":
    unittest.main()

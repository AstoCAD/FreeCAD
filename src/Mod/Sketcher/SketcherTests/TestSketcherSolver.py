# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2011 Juergen Riegel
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
import os, re, tempfile, unittest, zipfile
import FreeCAD, Part, Sketcher
from Part import Precision

App = FreeCAD

xy_normal = FreeCAD.Vector(0, 0, 1)


def vec(x, y):
    """Shorthand to create a vector in the XY-plane"""
    return FreeCAD.Vector(x, y, 0)


def signedDistanceToLine(line, point):
    """Distance from point to line, positive when the point is counter-clockwise from the line"""
    start = line.StartPoint
    delta = line.EndPoint - start
    return (delta.x * (point.y - start.y) - delta.y * (point.x - start.x)) / delta.Length


def makeDocumentLookLegacy(path):
    """Rewrite an FCStd in place so that its sketches look like they predate signed constraints.

    Strips every constraint Orientation attribute and the whole ExternalGeo property, which is
    exactly what a document saved by FreeCAD 0.21 and earlier looks like.
    """
    archive = zipfile.ZipFile(path)
    members = {name: archive.read(name) for name in archive.namelist()}
    archive.close()

    document = members["Document.xml"].decode("utf-8")
    document = re.sub(
        r"<Constrain [^>]*/>",
        lambda m: re.sub(r'\s*Orientation="\d+"', "", m.group(0)),
        document,
    )

    def dropExternalGeo(match):
        body, removed = re.subn(
            r'[ \t]*<Property name="ExternalGeo" .*?</Property>\n',
            "",
            match.group("body"),
            flags=re.DOTALL,
        )
        count = int(match.group("count")) - removed
        return '<Properties Count="%d"%s>%s</Properties>' % (count, match.group("rest"), body)

    document = re.sub(
        r'<Properties Count="(?P<count>\d+)"(?P<rest>[^>]*)>(?P<body>.*?)</Properties>',
        dropExternalGeo,
        document,
        flags=re.DOTALL,
    )

    members["Document.xml"] = document.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as rewritten:
        for name, data in members.items():
            rewritten.writestr(name, data)


def CreateRectangleSketch(SketchFeature, corner, lengths):
    hmin, hmax = corner[0], corner[0] + lengths[0]
    vmin, vmax = corner[1], corner[1] + lengths[1]

    # add the geometry and grab the count offset
    i = int(SketchFeature.GeometryCount)
    SketchFeature.addGeometry(
        Part.LineSegment(FreeCAD.Vector(hmin, vmax), FreeCAD.Vector(hmax, vmax, 0))
    )
    SketchFeature.addGeometry(
        Part.LineSegment(FreeCAD.Vector(hmax, vmax, 0), FreeCAD.Vector(hmax, vmin, 0))
    )
    SketchFeature.addGeometry(
        Part.LineSegment(FreeCAD.Vector(hmax, vmin, 0), FreeCAD.Vector(hmin, vmin, 0))
    )
    SketchFeature.addGeometry(
        Part.LineSegment(FreeCAD.Vector(hmin, vmin, 0), FreeCAD.Vector(hmin, vmax, 0))
    )

    # add the rectangular constraints
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", i + 0, 2, i + 1, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", i + 1, 2, i + 2, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", i + 2, 2, i + 3, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", i + 3, 2, i + 0, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Horizontal", i + 0))
    SketchFeature.addConstraint(Sketcher.Constraint("Horizontal", i + 2))
    SketchFeature.addConstraint(Sketcher.Constraint("Vertical", i + 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Vertical", i + 3))

    # Fix the bottom left corner of the rectangle
    SketchFeature.addConstraint(Sketcher.Constraint("DistanceX", i + 2, 2, corner[0]))
    SketchFeature.addConstraint(Sketcher.Constraint("DistanceY", i + 2, 2, corner[1]))

    # add dimensions
    if lengths[0] == lengths[1]:
        SketchFeature.addConstraint(Sketcher.Constraint("Equal", i + 2, i + 3))
        SketchFeature.addConstraint(Sketcher.Constraint("Distance", i + 0, hmax - hmin))
    else:
        SketchFeature.addConstraint(Sketcher.Constraint("Distance", i + 1, vmax - vmin))
        SketchFeature.addConstraint(Sketcher.Constraint("Distance", i + 0, hmax - hmin))


def CreateCircleSketch(SketchFeature, center, radius):
    i = int(SketchFeature.GeometryCount)
    SketchFeature.addGeometry(Part.Circle(App.Vector(*center), App.Vector(0, 0, 1), radius), False)
    SketchFeature.addConstraint(Sketcher.Constraint("Radius", i, radius))
    SketchFeature.addConstraint(Sketcher.Constraint("DistanceX", i, 3, center[0]))
    SketchFeature.addConstraint(Sketcher.Constraint("DistanceY", i, 3, center[1]))


def CreateBoxSketchSet(SketchFeature):
    SketchFeature.addGeometry(
        Part.LineSegment(
            FreeCAD.Vector(-99.230339, 36.960674, 0),
            FreeCAD.Vector(69.432587, 36.960674, 0),
        )
    )
    SketchFeature.addGeometry(
        Part.LineSegment(
            FreeCAD.Vector(69.432587, 36.960674, 0),
            FreeCAD.Vector(69.432587, -53.196629, 0),
        )
    )
    SketchFeature.addGeometry(
        Part.LineSegment(
            FreeCAD.Vector(69.432587, -53.196629, 0),
            FreeCAD.Vector(-99.230339, -53.196629, 0),
        )
    )
    SketchFeature.addGeometry(
        Part.LineSegment(
            FreeCAD.Vector(-99.230339, -53.196629, 0),
            FreeCAD.Vector(-99.230339, 36.960674, 0),
        )
    )
    # add the constraints
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Horizontal", 0))
    SketchFeature.addConstraint(Sketcher.Constraint("Horizontal", 2))
    SketchFeature.addConstraint(Sketcher.Constraint("Vertical", 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Vertical", 3))
    # add dimensions
    SketchFeature.addConstraint(Sketcher.Constraint("Distance", 1, 81.370787))
    SketchFeature.addConstraint(Sketcher.Constraint("Distance", 0, 187.573036))


def CreateSlotPlateSet(SketchFeature):
    SketchFeature.addGeometry(
        Part.LineSegment(
            App.Vector(60.029362, -30.279360, 0), App.Vector(-120.376335, -30.279360, 0)
        )
    )
    SketchFeature.addConstraint(Sketcher.Constraint("Horizontal", 0))
    SketchFeature.addGeometry(
        Part.LineSegment(
            App.Vector(-120.376335, -30.279360, 0), App.Vector(-70.193062, 38.113884, 0)
        )
    )
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
    SketchFeature.addGeometry(
        Part.LineSegment(App.Vector(-70.193062, 38.113884, 0), App.Vector(60.241116, 37.478645, 0))
    )
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Horizontal", 2))
    SketchFeature.addGeometry(
        Part.ArcOfCircle(
            Part.Circle(App.Vector(60.039921, 3.811391, 0), App.Vector(0, 0, 1), 35.127132),
            -1.403763,
            1.419522,
        )
    )
    SketchFeature.addConstraint(Sketcher.Constraint("Tangent", 2, 2, 3, 2))
    SketchFeature.addConstraint(Sketcher.Constraint("Tangent", 0, 1, 3, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Angle", 0, 2, 1, 1, 0.947837))
    SketchFeature.addConstraint(Sketcher.Constraint("Distance", 0, 184.127425))
    SketchFeature.setDatum(7, 200.000000)
    SketchFeature.addConstraint(Sketcher.Constraint("Radius", 3, 38.424808))
    SketchFeature.setDatum(8, 40.000000)
    SketchFeature.setDatum(6, 0.872665)
    SketchFeature.addConstraint(Sketcher.Constraint("DistanceX", 0, 2, 0.0))
    SketchFeature.setDatum(9, 0.000000)
    SketchFeature.moveGeometry(0, 2, App.Vector(-0.007829, -33.376450, 0))
    SketchFeature.moveGeometry(0, 2, App.Vector(-0.738149, -10.493386, 0))
    SketchFeature.moveGeometry(0, 2, App.Vector(-0.007829, 2.165328, 0))
    SketchFeature.addConstraint(Sketcher.Constraint("DistanceY", 0, 2, 2.165328))
    SketchFeature.setDatum(10, 0.000000)


def CreateSlotPlateInnerSet(SketchFeature):
    SketchFeature.addGeometry(
        Part.Circle(App.Vector(195.055893, 39.562252, 0), App.Vector(0, 0, 1), 29.846098)
    )
    SketchFeature.addGeometry(
        Part.LineSegment(App.Vector(150.319031, 13.449363, 0), App.Vector(36.700474, 13.139774, 0))
    )
    SketchFeature.addConstraint(Sketcher.Constraint("Horizontal", 5))
    SketchFeature.addGeometry(
        Part.LineSegment(App.Vector(36.700474, 13.139774, 0), App.Vector(77.566010, 63.292927, 0))
    )
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 5, 2, 6, 1))
    SketchFeature.addGeometry(
        Part.LineSegment(App.Vector(77.566010, 63.292927, 0), App.Vector(148.151917, 63.602505, 0))
    )
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 6, 2, 7, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Horizontal", 7))
    SketchFeature.addConstraint(Sketcher.Constraint("Parallel", 1, 6))
    SketchFeature.addGeometry(
        Part.ArcOfCircle(
            Part.Circle(App.Vector(192.422913, 38.216347, 0), App.Vector(0, 0, 1), 45.315174),
            2.635158,
            3.602228,
        )
    )
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 7, 2, 8, 1))
    SketchFeature.addConstraint(Sketcher.Constraint("Coincident", 8, 2, 5, 1))


def CreateThreeLinesWithCommonPoint(SketchFeature):
    SketchFeature.addGeometry(
        Part.LineSegment(
            App.Vector(-55.965607, -9.864289, 0), App.Vector(-55.600571, -9.387639, 0)
        ),
        False,
    )
    SketchFeature.addGeometry(
        Part.LineSegment(
            App.Vector(-55.735817, -9.067246, 0), App.Vector(-55.600571, -9.387639, 0)
        ),
        False,
    )
    SketchFeature.addGeometry(
        Part.LineSegment(
            App.Vector(-55.600571, -9.387639, 0), App.Vector(-55.058266, -9.677831, 0)
        ),
        False,
    )


# ---------------------------------------------------------------------------
# define the test cases to test the FreeCAD Sketcher module
# ---------------------------------------------------------------------------


class TestSketcherSolver(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("SketchSolverTest")

    def testBoxCase(self):
        self.Box = self.Doc.addObject("Sketcher::SketchObject", "SketchBox")
        CreateBoxSketchSet(self.Box)
        self.Doc.recompute()
        # moving a point of the sketch
        self.Box.moveGeometry(0, 2, App.Vector(88.342697, 28.174158, 0))
        # fully constrain
        self.Box.addConstraint(Sketcher.Constraint("DistanceX", 1, 2, 90.0))
        self.Box.addConstraint(Sketcher.Constraint("DistanceY", 1, 2, -50.0))
        self.Doc.recompute()

    def testSlotCase(self):
        self.Slot = self.Doc.addObject("Sketcher::SketchObject", "SketchSlot")
        CreateSlotPlateSet(self.Slot)
        self.Doc.recompute()
        # test if all edges created
        self.assertTrue(len(self.Slot.Shape.Edges) == 4)
        CreateSlotPlateInnerSet(self.Slot)
        self.Doc.recompute()
        self.assertTrue(len(self.Slot.Shape.Edges) == 9)

    def testIssue3245(self):
        self.Doc2 = FreeCAD.newDocument("Issue3245")
        self.Doc2.addObject("Sketcher::SketchObject", "Sketch")
        self.Doc2.Sketch.Placement = App.Placement(
            App.Vector(0.000000, 0.000000, 0.000000),
            App.Rotation(0.000000, 0.000000, 0.000000, 1.000000),
        )
        self.Doc2.Sketch.MapMode = "Deactivated"
        self.Doc2.Sketch.addGeometry(
            Part.LineSegment(
                App.Vector(-1.195999, 56.041161, 0), App.Vector(60.654316, 56.382877, 0)
            ),
            False,
        )
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("PointOnObject", 0, 1, -2))
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.Doc2.Sketch.addGeometry(
            Part.LineSegment(
                App.Vector(0.512583, 32.121155, 0), App.Vector(60.654316, 31.779440, 0)
            ),
            False,
        )
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("Horizontal", 1))
        self.Doc2.Sketch.addGeometry(
            Part.LineSegment(
                App.Vector(0.170867, 13.326859, 0), App.Vector(61.679455, 13.326859, 0)
            ),
            False,
        )
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("PointOnObject", 2, 1, -2))
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("Horizontal", 2))
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("PointOnObject", 1, 1, -2))
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 60.654316))
        self.Doc2.Sketch.setExpression("Constraints[6]", "60")
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("DistanceX", 1, 1, 1, 2, 60.654316))
        self.Doc2.Sketch.setExpression("Constraints[7]", "65")
        self.Doc2.Sketch.addConstraint(Sketcher.Constraint("DistanceX", 2, 1, 2, 2, 61.679455))
        self.Doc2.Sketch.setExpression("Constraints[8]", "70")
        self.Doc2.recompute()
        self.Doc2.Sketch.delGeometry(2)
        values = d = {key: value for (key, value) in self.Doc2.Sketch.ExpressionEngine}
        self.assertTrue(values["Constraints[4]"] == "60")
        self.assertTrue(values["Constraints[5]"] == "65")
        FreeCAD.closeDocument("Issue3245")

    def testIssue3245_2(self):
        self.Doc2 = FreeCAD.newDocument("Issue3245")
        ActiveSketch = self.Doc2.addObject("Sketcher::SketchObject", "Sketch")
        ActiveSketch.Placement = App.Placement(
            App.Vector(0.000000, 0.000000, 0.000000),
            App.Rotation(0.000000, 0.000000, 0.000000, 1.000000),
        )
        ActiveSketch.MapMode = "Deactivated"
        geoList = []
        geoList.append(
            Part.LineSegment(
                App.Vector(-23.574591, 42.399727, 0),
                App.Vector(81.949776, 42.399727, 0),
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(81.949776, 42.399727, 0),
                App.Vector(81.949776, -19.256901, 0),
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(81.949776, -19.256901, 0),
                App.Vector(-23.574591, -19.256901, 0),
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(-23.574591, -19.256901, 0),
                App.Vector(-23.574591, 42.399727, 0),
            )
        )
        ActiveSketch.addGeometry(geoList, False)
        conList = []
        conList.append(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        conList.append(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        conList.append(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
        conList.append(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
        conList.append(Sketcher.Constraint("Horizontal", 0))
        conList.append(Sketcher.Constraint("Horizontal", 2))
        conList.append(Sketcher.Constraint("Vertical", 1))
        conList.append(Sketcher.Constraint("Vertical", 3))
        ActiveSketch.addConstraint(conList)
        ActiveSketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 105.524367))
        ActiveSketch.setExpression("Constraints[8]", "10 + 10")
        ActiveSketch.addConstraint(Sketcher.Constraint("DistanceY", 3, 1, 3, 2, 61.656628))
        ActiveSketch.setDatum(9, App.Units.Quantity("5.000000 mm"))
        ActiveSketch.delConstraint(8)
        values = d = {key: value for (key, value) in self.Doc2.Sketch.ExpressionEngine}
        self.Doc2.recompute()
        self.assertTrue(len(values) == 0)
        FreeCAD.closeDocument("Issue3245")

    def testPointGeometryExtension(self):
        """Reading point geometry must preserve extensions and return a copy (#15545)."""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        sketch.addGeometry(Part.Point(vec(1, 2)))
        geometry = sketch.Geometry
        geometry[0].setExtension(Part.GeometryStringExtension("point-uuid", "uuid"))
        tag = geometry[0].Tag
        sketch.Geometry = geometry
        self.Doc.recompute()

        point = sketch.Geometry[0]
        self.assertTrue(point.hasExtensionOfName("uuid"))
        self.assertEqual(point.getExtensionOfName("uuid").Value, "point-uuid")
        self.assertEqual(point.Tag, tag)
        self.assertEqual((point.X, point.Y, point.Z), (1, 2, 0))

        point.X = 10
        point.deleteExtensionOfName("uuid")
        unchanged = sketch.Geometry[0]
        self.assertEqual(unchanged.X, 1)
        self.assertEqual(unchanged.getExtensionOfName("uuid").Value, "point-uuid")

    def testBlockConstraintEllipse(self):
        self.Doc3 = FreeCAD.newDocument("BlockConstraintTests")
        ActiveSketch = self.Doc3.addObject("Sketcher::SketchObject", "Sketch")
        ActiveSketch.Placement = App.Placement(
            App.Vector(0.000000, 0.000000, 0.000000),
            App.Rotation(0.000000, 0.000000, 0.000000, 1.000000),
        )
        ActiveSketch.MapMode = "Deactivated"
        ActiveSketch.addGeometry(
            Part.Ellipse(
                App.Vector(-19.129438, 14.345055, 0),
                App.Vector(-33.806261, 12.085921, 0),
                App.Vector(-30.689360, 7.107538, 0),
            ),
            False,
        )
        ActiveSketch.solve()
        ActiveSketch.exposeInternalGeometry(0)
        ActiveSketch.solve()
        ActiveSketch.moveGeometry(0, 0, App.Vector(-26.266434, 14.345055, 0), 0)
        ActiveSketch.solve()
        ActiveSketch.addConstraint(Sketcher.Constraint("Block", 0))  # Block the Ellipse in place
        ActiveSketch.addConstraint(
            Sketcher.Constraint("Block", 1)
        )  # Block the major axis in place (on purpose)
        status = ActiveSketch.solve()
        self.assertTrue(status == 0)  # no redundants/conflicts/convergence issues
        ActiveSketch.addConstraint(
            Sketcher.Constraint("Distance", 1, 27.277350)
        )  # Length of major axis
        ActiveSketch.setDriving(
            6, True
        )  # ensure length is driving (because pre-existing block constraint on major axis)
        ActiveSketch.setDatum(6, App.Units.Quantity("28.000000 mm"))
        status = ActiveSketch.solve()
        self.assertTrue(status == 0)  # no redundants/conflicts/convergence issues
        ActiveSketch.addConstraint(
            Sketcher.Constraint("Distance", 2, 11.747233)
        )  # Length of minor axis
        ActiveSketch.setDatum(7, App.Units.Quantity("15.000000 mm"))
        ActiveSketch.solve()
        self.assertTrue(status == 0)  # no redundants/conflicts/convergence issues
        ActiveSketch.addConstraint(Sketcher.Constraint("Block", 2))
        ActiveSketch.solve()
        self.assertTrue(status == 0)  # no redundants/conflicts/convergence issues
        ActiveSketch.addConstraint(
            Sketcher.Constraint("Horizontal", 1)
        )  # Make major axis horizontal (together with horizontal and length driving constraints)
        ActiveSketch.solve()
        self.assertTrue(status == 0)  # no redundants/conflicts/convergence issues
        ActiveSketch.addConstraint(
            Sketcher.Constraint("DistanceX", 0, 3, -1, 1, 27.655024)
        )  # Locate Ellipse center
        ActiveSketch.addConstraint(Sketcher.Constraint("DistanceY", 0, 3, -1, 1, -20.877021))
        ActiveSketch.setDatum(10, App.Units.Quantity("25.000000 mm"))
        ActiveSketch.setDatum(11, App.Units.Quantity("-20.000000 mm"))
        ActiveSketch.solve()
        self.assertTrue(status == 0)  # no redundants/conflicts/convergence issues
        FreeCAD.closeDocument(self.Doc3.Name)

    def testMissingVerticalHorizontalConstraints(self):
        """Validation must not duplicate existing constraints (issue #21396)."""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        sketch.addGeometry(
            [
                Part.LineSegment(vec(0, 0), vec(10, 0)),
                Part.LineSegment(vec(20, 0), vec(20, 10)),
            ]
        )
        sketch.addConstraint(
            [
                Sketcher.Constraint("Horizontal", 0),
                Sketcher.Constraint("Vertical", 1),
            ]
        )
        self.assertEqual(sketch.detectMissingVerticalHorizontalConstraints(0.1), 0)
        sketch.makeMissingVerticalHorizontal(False)
        self.assertEqual(sketch.ConstraintCount, 2)
        self.assertEqual(sketch.solve(), 0)

        sketch.delConstraint(1)
        sketch.delConstraint(0)
        self.assertEqual(sketch.detectMissingVerticalHorizontalConstraints(0.1), 2)
        sketch.makeMissingVerticalHorizontal(False)
        self.assertEqual(sketch.ConstraintCount, 2)
        self.assertEqual(sketch.solve(), 0)
        self.assertEqual(sketch.detectMissingVerticalHorizontalConstraints(0.1), 0)

        sketch.setActive(0, False)
        self.assertEqual(sketch.detectMissingVerticalHorizontalConstraints(0.1), 1)
        sketch.makeMissingVerticalHorizontal(False)
        self.assertEqual(sketch.ConstraintCount, 3)
        self.assertEqual(sketch.solve(), 0)
        self.assertEqual(sketch.detectMissingVerticalHorizontalConstraints(0.1), 0)

    def testThreeLinesWithCoincidences_1(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        CreateThreeLinesWithCommonPoint(sketch)
        sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 0, 2))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 2, 1, 0, 2))
        self.assertEqual(sketch.detectMissingPointOnPointConstraints(0.0001), 0)

    # Same as in testThreeLinesWithCoincidences_1 but set the constraints on
    # different lines
    def testThreeLinesWithCoincidences_2(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        CreateThreeLinesWithCommonPoint(sketch)
        sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 0, 2))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 2, 1, 1, 2))
        self.assertEqual(sketch.detectMissingPointOnPointConstraints(0.0001), 0)

    def testCircleToLineDistance_Driving_Passant(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        radius = 20
        circle = Part.Circle(vec(0, 0), xy_normal, radius)
        line = Part.LineSegment(vec(-radius, 2 * radius), vec(radius, 2 * radius))
        c_idx = sketch.addGeometry(circle)
        l_idx = sketch.addGeometry(line)
        # use a positive distance, other than the initial distance of the line
        wanted_distance = radius / 2
        sketch.addConstraint(Sketcher.Constraint("Distance", c_idx, l_idx, wanted_distance))
        self.assertSuccessfulSolve(sketch)
        c_shape = sketch.Geometry[c_idx].toShape()
        l_shape = sketch.Geometry[l_idx].toShape()
        self.assertShapeDistance(c_shape, l_shape, wanted_distance)

    @unittest.skip("Support for secants still under discussion, see comments in PR 9044")
    def testCircleToLineDistance_Driving_Secant(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        radius = 20
        c_idx = sketch.addGeometry(Part.Circle(vec(0, 0), xy_normal, radius))
        l_idx = sketch.addGeometry(
            Part.LineSegment(vec(-radius, 2 * radius), vec(radius, 2 * radius))
        )
        # use a negative distance to tell "line is within the circle"
        wanted_distance = -radius / 2
        sketch.addConstraint(Sketcher.Constraint("Distance", c_idx, l_idx, wanted_distance))
        self.assertSuccessfulSolve(sketch)
        c_shape = sketch.Geometry[c_idx].toShape()
        l_shape = sketch.Geometry[l_idx].toShape()
        self.assertShapeDistance(c_shape, l_shape, 0)  # secant intersects circle, thus no distance

    def testCircleToLineDistance_Reference_Secant(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        radius = 20
        c_idx = sketch.addGeometry(Part.Circle(vec(0, 0), xy_normal, radius))
        l_idx = sketch.addGeometry(
            Part.LineSegment(vec(-radius, radius / 2), vec(radius, radius / 2))
        )
        # The block constraints are required to ensure the geometry does not move.
        # Without this, the solver may find another valid solution than what we assert.
        sketch.addConstraint(
            [Sketcher.Constraint("Block", c_idx), Sketcher.Constraint("Block", l_idx)]
        )
        expected_distance = radius / 2  # note that we don't set this in the constraint below!
        # TODO: addConstraint(constraint) triggers a solve (for good reasons) however, this way
        # one cannot add non-driving constraints. In contrast, addConstraint(list(constraint))
        # does not solve automatically, thus we use this "overload".
        # Much nicer would be an addConstraint(constraint, isReference=False), like addGeometry
        dist_idx = sketch.addConstraint([Sketcher.Constraint("Distance", c_idx, l_idx, 0)])[0]
        sketch.setDriving(dist_idx, False)
        self.assertSuccessfulSolve(sketch)
        actual_distance = sketch.Constraints[dist_idx].Value
        self.assertAlmostEqual(
            expected_distance,
            actual_distance,
            delta=Precision.confusion(),
            msg="Reference constraint did not return the expected distance.",
        )

    def testCircleToLineDistance_Legacy_Negative(self):
        # TestSketcherApp.TestSketcherSolver.testCircleToLineDistance_Legacy_Negative
        # compare a driving negative distance to an expected positive reference one
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        radius = 20
        c_idx = sketch.addGeometry(Part.Circle(vec(0, 0), xy_normal, radius))
        l_idx = sketch.addGeometry(
            Part.LineSegment(vec(-radius, radius / 2), vec(radius, radius / 2))
        )
        sketch.addConstraint(
            [Sketcher.Constraint("Block", c_idx), Sketcher.Constraint("Block", l_idx)]
        )
        expected_distance = radius / 2
        ref_idx = sketch.addConstraint(
            [
                Sketcher.Constraint("Distance", c_idx, l_idx, -expected_distance),
                Sketcher.Constraint("Distance", c_idx, l_idx, 0),
            ]
        )[1]
        sketch.setDriving(ref_idx, False)
        self.assertSuccessfulSolve(sketch)
        actual_distance = sketch.Constraints[ref_idx].Value
        self.assertAlmostEqual(
            expected_distance,
            actual_distance,
            delta=Precision.confusion(),
            msg="Negative length constraint did not return the expected distance.",
        )

    def testCircleToLineDistanceOriented(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        radius = 20

        c_idx = sketch.addGeometry(Part.Circle(vec(0, 0), xy_normal, radius))
        l_left_ext = sketch.addGeometry(
            Part.LineSegment(vec(-2 * radius, -20), vec(-2 * radius, 20))
        )
        l_left_int = sketch.addGeometry(
            Part.LineSegment(vec(-0.5 * radius, -20), vec(-0.5 * radius, 20))
        )
        l_right_ext = sketch.addGeometry(
            Part.LineSegment(vec(2 * radius, -20), vec(2 * radius, 20))
        )
        l_right_int = sketch.addGeometry(
            Part.LineSegment(vec(0.5 * radius, -20), vec(0.5 * radius, 20))
        )

        radius_idx = sketch.addConstraint(
            [
                Sketcher.Constraint("Coincident", c_idx, 3, -1, 1),  # constrain circle to origin
                Sketcher.Constraint("Vertical", l_left_ext),
                Sketcher.Constraint("Vertical", l_left_int),
                Sketcher.Constraint("Vertical", l_right_ext),
                Sketcher.Constraint("Vertical", l_right_int),
                Sketcher.Constraint("Distance", c_idx, l_left_ext, 0.25 * radius),
                Sketcher.Constraint("Distance", c_idx, l_left_int, 0.25 * radius),
                Sketcher.Constraint("Distance", c_idx, l_right_ext, 0.25 * radius),
                Sketcher.Constraint("Distance", c_idx, l_right_int, 0.25 * radius),
                Sketcher.Constraint("Radius", c_idx, radius),
            ]
        )[-1]

        self.assertSuccessfulSolve(sketch)

        self.assertLess(sketch.Geometry[l_left_ext].StartPoint.x, -radius)
        self.assertLess(sketch.Geometry[l_left_int].StartPoint.x, 0)
        self.assertGreater(sketch.Geometry[l_left_int].StartPoint.x, -radius)

        self.assertGreater(sketch.Geometry[l_right_ext].StartPoint.x, radius)
        self.assertGreater(sketch.Geometry[l_right_int].StartPoint.x, 0)
        self.assertLess(sketch.Geometry[l_right_int].StartPoint.x, radius)

        # Try to flip the sketch
        radius = 200.0
        sketch.setDatum(radius_idx, App.Units.Quantity("{} mm".format(radius)))

        self.assertSuccessfulSolve(sketch)

        self.assertLess(sketch.Geometry[l_left_ext].StartPoint.x, -radius)
        self.assertLess(sketch.Geometry[l_left_int].StartPoint.x, 0)
        self.assertGreater(sketch.Geometry[l_left_int].StartPoint.x, -radius)

        self.assertGreater(sketch.Geometry[l_right_ext].StartPoint.x, radius)
        self.assertGreater(sketch.Geometry[l_right_int].StartPoint.x, 0)
        self.assertLess(sketch.Geometry[l_right_int].StartPoint.x, radius)

    def testPointToLineDistanceSigned(self):
        # Test the signed p2l constraint by trying to flip the sketch
        # with a big constraint datum change

        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")

        lv_idx = sketch.addGeometry(Part.LineSegment(vec(0, -25), vec(0, 0)))
        lh_idx = sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(25, 0)))
        ln_idx = sketch.addGeometry(Part.LineSegment(vec(0, -25), vec(25, 0)))
        pt_idx = sketch.addGeometry(Part.Point(vec(20, -20)))

        linepose_idx = sketch.addConstraint(
            [
                Sketcher.Constraint("PointOnObject", lv_idx, 1, -2),
                Sketcher.Constraint("Coincident", lv_idx, 2, -1, 1),
                Sketcher.Constraint("Coincident", lh_idx, 1, lv_idx, 2),
                Sketcher.Constraint("PointOnObject", lh_idx, 2, -1),
                Sketcher.Constraint("Coincident", ln_idx, 1, lv_idx, 1),
                Sketcher.Constraint("Coincident", ln_idx, 2, lh_idx, 2),
                Sketcher.Constraint("Equal", lv_idx, lh_idx),
                Sketcher.Constraint("DistanceX", lh_idx, 1, lh_idx, 2, 25.0),
                Sketcher.Constraint("Distance", pt_idx, 1, ln_idx, 5.0),
            ]
        )[7]

        self.assertSuccessfulSolve(sketch)

        sketch.setDatum(linepose_idx, App.Units.Quantity("100.000000 mm"))

        self.assertSuccessfulSolve(sketch)

        A = sketch.Geometry[pt_idx]
        ln = sketch.Geometry[ln_idx]
        B = ln.StartPoint
        C = ln.EndPoint

        ccw = B.x * C.y - B.y * C.x - A.X * C.y + A.Y * C.x + A.X * B.y - A.Y * B.x > 0.0

        self.assertEqual(ccw, False)

    def testCircleToCircleDistanceOriented(self):
        # Make a set of two circles a small and a big
        # the small is fully contained in the big
        # add a distance between the small and the big
        # then set the small's diameter to a big value
        # it should remain smaller
        # tests concentric and non concentric and both distance orders (small-big, big-small)

        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")

        sm1_idx = sketch.addGeometry(
            Part.Circle(App.Vector(-27.105705, 20.597332, 0.000000), xy_normal, 9.964653)
        )
        bg1_idx = sketch.addGeometry(
            Part.Circle(App.Vector(-27.105705, 20.597332, 0.000000), xy_normal, 19.924598)
        )

        sm2_idx = sketch.addGeometry(
            Part.Circle(App.Vector(-21.745829, -21.056572, 0.000000), xy_normal, 9.019634)
        )
        bg2_idx = sketch.addGeometry(
            Part.Circle(App.Vector(-27.871407, -22.434828, 0.000000), xy_normal, 18.524801)
        )

        sm3_idx = sketch.addGeometry(
            Part.Circle(App.Vector(27.565046, 20.750475, 0.000000), xy_normal, 12.809815)
        )
        bg3_idx = sketch.addGeometry(
            Part.Circle(App.Vector(27.565046, 20.750475, 0.000000), xy_normal, 22.553629)
        )

        sm4_idx = sketch.addGeometry(
            Part.Circle(App.Vector(20.980043, -21.822269, 0.000000), xy_normal, 10.010452)
        )
        bg4_idx = sketch.addGeometry(
            Part.Circle(App.Vector(29.249569, -24.272499, 0.000000), xy_normal, 22.875263)
        )

        sm_diam = sketch.addConstraint(
            [
                Sketcher.Constraint("Coincident", bg1_idx, 3, sm1_idx, 3),
                Sketcher.Constraint("Coincident", sm3_idx, 3, bg3_idx, 3),
                Sketcher.Constraint("Equal", sm1_idx, sm2_idx),
                Sketcher.Constraint("Equal", sm2_idx, sm3_idx),
                Sketcher.Constraint("Equal", sm3_idx, sm4_idx),
                Sketcher.Constraint("Diameter", sm1_idx, 20.0),
                Sketcher.Constraint("Distance", sm2_idx, bg2_idx, 3.0),
                Sketcher.Constraint("Distance", sm4_idx, bg4_idx, 4.0),
                Sketcher.Constraint("Distance", bg3_idx, sm3_idx, 5.0),
                Sketcher.Constraint("Distance", bg1_idx, sm1_idx, 6.0),
            ]
        )[5]

        self.assertSuccessfulSolve(sketch)

        # Change the small radiuses by a big amount

        sketch.setDatum(sm_diam, App.Units.Quantity("100.00 mm"))

        self.assertSuccessfulSolve(sketch)

        sm1 = sketch.Geometry[sm1_idx]
        bg1 = sketch.Geometry[bg1_idx]

        sm2 = sketch.Geometry[sm2_idx]
        bg2 = sketch.Geometry[bg2_idx]

        sm3 = sketch.Geometry[sm3_idx]
        bg3 = sketch.Geometry[bg3_idx]

        sm4 = sketch.Geometry[sm4_idx]
        bg4 = sketch.Geometry[bg4_idx]

        self.assertGreater(bg1.Radius, sm1.Radius)
        self.assertGreater(bg2.Radius, sm2.Radius)
        self.assertGreater(bg3.Radius, sm3.Radius)
        self.assertGreater(bg4.Radius, sm4.Radius)

    def testCircleLineTangentOriented(self):
        # Test to ratchet issue https://github.com/FreeCAD/FreeCAD/issues/29007

        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        arc_q1_idx = sketch.addGeometry(
            Part.ArcOfCircle(
                Part.Circle(App.Vector(25, 25, 0), App.Vector(0, 0, 1), 10),
                -1.403763,
                1.419522,
            )
        )
        arc_q2_idx = sketch.addGeometry(
            Part.ArcOfCircle(
                Part.Circle(App.Vector(-25, 25, 0), App.Vector(0, 0, 1), 10),
                -1.403763,
                1.419522,
            )
        )
        circle_q3_idx = sketch.addGeometry(Part.Circle(App.Vector(-25.0, -25.0), xy_normal, 10))
        circle_q4_idx = sketch.addGeometry(Part.Circle(App.Vector(25.0, -25.0), xy_normal, 10))

        sketch.addConstraint(
            [
                Sketcher.Constraint("Tangent", arc_q1_idx, -2),  # with vertical axis
                Sketcher.Constraint("Tangent", arc_q2_idx, -2),  # with vertical axis
                Sketcher.Constraint("Tangent", circle_q3_idx, -1),  # with horizontal axis
                Sketcher.Constraint("Tangent", circle_q4_idx, -1),  # with horizontal axis
            ]
        )

        self.assertSuccessfulSolve(sketch)

        # should still be in q1
        self.assertGreater(sketch.Geometry[arc_q1_idx].Location.x, 0)
        self.assertGreater(sketch.Geometry[arc_q1_idx].Location.y, 0)

        # should still be in q2
        self.assertLess(sketch.Geometry[arc_q2_idx].Location.x, 0)
        self.assertGreater(sketch.Geometry[arc_q2_idx].Location.y, 0)

        # should still be in q3
        self.assertLess(sketch.Geometry[circle_q3_idx].Location.x, 0)
        self.assertLess(sketch.Geometry[circle_q3_idx].Location.y, 0)

        # should still be in q4
        self.assertGreater(sketch.Geometry[circle_q4_idx].Location.x, 0)
        self.assertLess(sketch.Geometry[circle_q4_idx].Location.y, 0)

    def buildSketchOnProjectedEdge(self):
        """Attach a sketch to the top face of a box and dimension a circle against a borrowed edge.

        Returns the sketch, the index of a borrowed edge that projects to a line segment, and the
        index of the circle constrained against it. The circle sits on the counter-clockwise side
        of that line, which is the side an unsigned constraint gets mirrored away from.

        The borrowed edge is chosen to run through the sketch origin, so that reversing the sketch
        plane turns the projection around without also displacing it. That keeps the circle's
        stored position a valid solution afterwards, and therefore keeps "the sketch must not move"
        a meaningful thing to assert.
        """
        box = self.Doc.addObject("Part::Box", "Box")
        box.Length = 20
        box.Width = 20
        box.Height = 5
        self.Doc.recompute()

        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = [(box, "Face6")]
        sketch.MapMode = "FlatFace"
        self.Doc.recompute()

        # Edges perpendicular to the sketch plane project to points, so look for one that comes
        # back as a line segment through the sketch origin.
        external_index = None
        for number in range(1, 13):
            sketch.addExternal("Box", "Edge%d" % number)
            self.Doc.recompute()
            projected = sketch.ExternalGeo[-1]
            if isinstance(projected, Part.LineSegment) and projected.StartPoint.Length < 1e-7:
                external_index = len(sketch.ExternalGeo) - 1
                break
            sketch.delExternal(len(sketch.ExternalGeometry) - 1)
            self.Doc.recompute()
        self.assertIsNotNone(external_index, "no box edge projected to a line through the origin")
        # Anything the two sketch axes already occupy would resolve without a rebuilt projection.
        self.assertGreaterEqual(external_index, 2)

        # Put the circle on the counter-clockwise side of the borrowed edge, whichever way round
        # that edge happened to project. A constraint left unsigned defaults to the clockwise side,
        # so a circle that started clockwise would be unaffected and prove nothing.
        line = sketch.ExternalGeo[external_index]
        direction = line.EndPoint - line.StartPoint
        direction.normalize()
        outward = FreeCAD.Vector(-direction.y, direction.x, 0)
        centre = (line.StartPoint + line.EndPoint) * 0.5 + outward * 5.0

        external_geo_id = -external_index - 1
        circle = sketch.addGeometry(Part.Circle(centre, xy_normal, 2), False)
        sketch.addConstraint(Sketcher.Constraint("Radius", circle, 2.0))
        sketch.addConstraint(Sketcher.Constraint("Distance", circle, 3, external_geo_id, 5.0))
        self.Doc.recompute()
        self.assertSuccessfulSolve(sketch)

        self.assertAlmostEqual(
            signedDistanceToLine(
                sketch.ExternalGeo[external_index], sketch.Geometry[circle].Center
            ),
            5.0,
            delta=Precision.confusion(),
            msg="the circle is meant to sit 5 mm counter-clockwise of the borrowed edge",
        )

        return sketch, external_index, circle

    def testLegacyExternalGeometryOrientationMigration(self):
        # A document written before signed constraints existed stores neither a constraint
        # Orientation nor an ExternalGeo property. The orientation then has to be recovered from
        # the geometry in the file, which is only possible once the projected external geometry
        # has been rebuilt. Deriving it any earlier leaves the constraint unsigned, the solver
        # reads that as clockwise, and every such sketch that sat on the counter-clockwise side is
        # silently mirrored on load.
        sketch, external_index, circle = self.buildSketchOnProjectedEdge()
        expected = App.Vector(sketch.Geometry[circle].Center)

        # Name the file after the document so that reopening it keeps the name tearDown expects.
        path = os.path.join(tempfile.mkdtemp(), self.Doc.Name + ".FCStd")
        self.Doc.saveAs(path)
        FreeCAD.closeDocument(self.Doc.Name)
        makeDocumentLookLegacy(path)

        self.Doc = FreeCAD.openDocument(path)
        self.Doc.recompute()
        sketch = self.Doc.getObject("Sketch")
        self.assertSuccessfulSolve(sketch)
        self.assertVectorAlmostEqual(sketch.Geometry[circle].Center, expected)

    def _flagSetters(self):
        return (
            ("SketchGeometryExtension", Sketcher.SketchGeometryExtension(),
             "setGeometryMode", "testGeometryMode", ("Blocked", "Construction")),
            ("ExternalGeometryExtension", Sketcher.ExternalGeometryExtension(),
             "setFlag", "testFlag", ("Defining", "Frozen", "Detached", "Missing", "Sync")),
            ("ExternalGeometryFacade",
             Sketcher.ExternalGeometryFacade(Part.LineSegment(vec(2, 3), vec(7, 8))),
             "setFlag", "testFlag", ("Defining", "Frozen", "Detached", "Missing", "Sync")),
            ("GeometryFacade",
             Sketcher.GeometryFacade(Part.LineSegment(vec(2, 3), vec(7, 8))),
             "setGeometryMode", "testGeometryMode", ("Blocked", "Construction")),
        )

    def testFlagSetterValidArguments(self):
        for name, target, setter_name, getter_name, flags in self._flagSetters():
            setter = getattr(target, setter_name)
            getter = getattr(target, getter_name)
            for flag in flags:
                with self.subTest(wrapper=name, flag=flag):
                    self.assertIsNone(setter(flag, True))
                    self.assertIs(getter(flag), True)
                    self.assertIsNone(setter(flag, False))
                    self.assertIs(getter(flag), False)
                    self.assertIsNone(setter(flag))
                    self.assertIs(getter(flag), True)
                    self.assertIsNone(setter(flag, False))
                    self.assertIs(getter(flag), False)

    def testFlagSetterRejectsInvalidArguments(self):
        for name, target, setter_name, getter_name, flags in self._flagSetters():
            setter = getattr(target, setter_name)
            getter = getattr(target, getter_name)
            for index, flag in enumerate(flags):
                setter(flag, index == 0)
                self.assertIs(getter(flag), index == 0)
            before = {flag: getter(flag) for flag in flags}
            for case, arguments in (
                ("MissingFlag", ()),
                ("WrongBooleanType", (flags[0], 0)),
            ):
                with self.subTest(wrapper=name, case=case):
                    error = None
                    try:
                        setter(*arguments)
                    except Exception as caught:
                        error = caught
                    self.assertEqual({flag: getter(flag) for flag in flags}, before)
                    self.assertIs(type(error), TypeError,
                                  "Invalid arguments must report the intended TypeError")

    def testSymmetricKeepsConstraintOnTheMirroredSide(self):
        # Mirroring reverses handedness, so a copied signed constraint has to be re-derived from
        # the mirrored geometry. Carrying the original side over pins the copy to the wrong side
        # of the mirrored line.
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        line = sketch.addGeometry(Part.LineSegment(vec(3, -10), vec(3, 10)), False)
        circle = sketch.addGeometry(Part.Circle(vec(-2, 0), xy_normal, 5), False)
        sketch.addConstraint(Sketcher.Constraint("Distance", circle, 3, line, 5.0))
        self.Doc.recompute()
        self.assertSuccessfulSolve(sketch)

        before = signedDistanceToLine(sketch.Geometry[line], sketch.Geometry[circle].Center)

        # Mirror about the sketch vertical axis.
        sketch.addSymmetric([line, circle], -2)
        self.Doc.recompute()
        self.assertSuccessfulSolve(sketch)

        after = signedDistanceToLine(sketch.Geometry[2], sketch.Geometry[3].Center)
        self.assertAlmostEqual(after, -before, delta=Precision.confusion())

    def testSymmetricPythonCanCreatePersistentConstraints(self):
        # Issue #31606: Python must be able to request the same dependent
        # symmetry as the interactive symmetry tool.
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        source = sketch.addGeometry(Part.LineSegment(vec(2, 1), vec(3, 4)), False)
        mirrored = sketch.addSymmetric([source], -2, 0, True)
        self.Doc.recompute()

        self.assertEqual(len(mirrored), 1)
        self.assertEqual(sum(c.Type == "Symmetric" for c in sketch.Constraints), 2)
        self.assertSuccessfulSolve(sketch)

        sketch.moveGeometry(source, 1, vec(5, 2), 0)
        self.Doc.recompute()
        self.assertSuccessfulSolve(sketch)
        original = sketch.Geometry[source].StartPoint
        copy = sketch.Geometry[mirrored[0]].StartPoint
        self.assertVectorAlmostEqual(original, vec(5, 2))
        self.assertVectorAlmostEqual(copy, vec(-original.x, original.y))

    def testSymmetricPythonKeepsIndependentCopyByDefault(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        source = sketch.addGeometry(Part.LineSegment(vec(2, 1), vec(3, 4)), False)
        mirrored = sketch.addSymmetric([source], -2)
        self.Doc.recompute()

        self.assertEqual(len(mirrored), 1)
        self.assertEqual(sketch.ConstraintCount, 0)
        self.assertVectorAlmostEqual(sketch.Geometry[mirrored[0]].StartPoint, vec(-2, 1))

    def testSymmetricPythonCanExplicitlyDisablePersistentConstraints(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        source = sketch.addGeometry(Part.LineSegment(vec(2, 1), vec(3, 4)), False)
        mirrored = sketch.addSymmetric([source], -2, 0, False)
        self.Doc.recompute()

        self.assertEqual(len(mirrored), 1)
        self.assertEqual(sketch.ConstraintCount, 0)
        self.assertVectorAlmostEqual(sketch.Geometry[mirrored[0]].StartPoint, vec(-2, 1))

    def testAddCopyReturnsCopiedGeometryIds(self):
        displacement = vec(20, 30)
        for name, count, selected, clone in (
            ("Single", 1, [0], False),
            ("Multiple", 2, [0, 1], False),
            ("Subset", 2, [1], False),
            ("All", 2, [], False),
            ("Clone", 2, [0, 1], True),
        ):
            with self.subTest(case=name):
                sketch = self.Doc.addObject("Sketcher::SketchObject", "Copy" + name)
                segments = [(vec(1, 2), vec(11, 2)), (vec(15, 4), vec(15, 9))][:count]
                for index, (start, end) in enumerate(segments):
                    sketch.addGeometry(Part.LineSegment(start, end), False)
                    kind = "Horizontal" if index == 0 else "Vertical"
                    sketch.addConstraint(Sketcher.Constraint(kind, index))
                self.Doc.recompute()
                self.assertSuccessfulSolve(sketch)
                constraints_before = [
                    (c.Type, c.First, c.Value, c.Name, c.Driving) for c in sketch.Constraints
                ]
                copied_sources = selected or list(range(count))
                expected_ids = tuple(range(count, count + len(copied_sources)))

                copied = sketch.addCopy(selected, displacement, clone)
                self.Doc.recompute()
                self.assertSuccessfulSolve(sketch)

                self.assertEqual(sketch.GeometryCount, count + len(copied_sources) + 1)
                self.assertEqual(sketch.ConstraintCount, count + len(copied_sources) + 4)
                self.assertEqual(
                    [(c.Type, c.First, c.Value, c.Name, c.Driving)
                     for c in sketch.Constraints[:count]],
                    constraints_before,
                )
                for index, (start, end) in enumerate(segments):
                    self.assertVectorAlmostEqual(sketch.Geometry[index].StartPoint, start)
                    self.assertVectorAlmostEqual(sketch.Geometry[index].EndPoint, end)
                    self.assertFalse(sketch.getConstruction(index))
                for index, original in zip(expected_ids, copied_sources):
                    start, end = segments[original]
                    self.assertVectorAlmostEqual(
                        sketch.Geometry[index].StartPoint, start + displacement
                    )
                    self.assertVectorAlmostEqual(
                        sketch.Geometry[index].EndPoint, end + displacement
                    )
                    self.assertFalse(sketch.getConstruction(index))
                self.assertTrue(sketch.getConstruction(sketch.GeometryCount - 1))

                self.assertEqual(copied, expected_ids)
                for index, original in zip(copied, copied_sources):
                    self.assertFalse(sketch.getConstruction(index))
                    self.assertVectorAlmostEqual(
                        sketch.Geometry[index].StartPoint, segments[original][0] + displacement
                    )
                    self.assertVectorAlmostEqual(
                        sketch.Geometry[index].EndPoint, segments[original][1] + displacement
                    )

    def testAddCopyFailureLeavesSketchUnchanged(self):
        sketch = self.Doc.addObject("Sketcher::SketchObject", "FailedCopy")
        rejected = (IndexError, TypeError, ValueError)
        with self.assertRaises(rejected):
            sketch.addCopy([], vec(20, 30))
        self.assertEqual(sketch.GeometryCount, 0)
        self.assertEqual(sketch.ConstraintCount, 0)

        sketch.addGeometry(Part.LineSegment(vec(1, 2), vec(11, 2)), False)
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.Doc.recompute()
        for selected in ([1], [0, 1]):
            with self.subTest(selection=selected):
                with self.assertRaises(rejected):
                    sketch.addCopy(selected, vec(20, 30))
                self.assertEqual(sketch.GeometryCount, 1)
                self.assertEqual(sketch.ConstraintCount, 1)
                self.assertVectorAlmostEqual(sketch.Geometry[0].StartPoint, vec(1, 2))
                self.assertVectorAlmostEqual(sketch.Geometry[0].EndPoint, vec(11, 2))
                self.assertFalse(sketch.getConstruction(0))
                self.assertEqual((sketch.Constraints[0].Type, sketch.Constraints[0].First),
                                 ("Horizontal", 0))
                self.assertSuccessfulSolve(sketch)

    def testCopyAndSymmetryReturnIdsExcludeFilteredInternalGeometry(self):
        for operation in ("Copy", "Symmetry"):
            with self.subTest(operation=operation):
                sketch = self.Doc.addObject("Sketcher::SketchObject", operation + "FilteredAxis")
                ellipse = sketch.addGeometry(Part.Ellipse(vec(30, 20), 6, 3), False)
                sketch.exposeInternalGeometry(ellipse)
                self.Doc.recompute()
                self.assertSuccessfulSolve(sketch)
                axes = [
                    c.First for c in sketch.Constraints
                    if c.Type == "InternalAlignment" and c.Second == ellipse
                    and isinstance(sketch.Geometry[c.First], Part.LineSegment)
                ]
                self.assertEqual(len(set(axes)), 2)
                self.assertTrue(all(sketch.getConstruction(index) for index in axes))
                line = sketch.addGeometry(Part.LineSegment(vec(2, 3), vec(7, 8)), False)
                selected = [line, axes[0]]
                self.assertNotIn(ellipse, selected)
                self.Doc.recompute()
                self.assertSuccessfulSolve(sketch)

                originals = list(sketch.Geometry)
                construction = [sketch.getConstruction(i) for i in range(len(originals))]

                def constraints():
                    return [
                        (repr(c), c.Type, c.First, c.FirstPos, c.Second, c.SecondPos,
                         c.Third, c.ThirdPos, c.Value, c.Name, c.Driving, c.IsActive,
                         c.InVirtualSpace)
                        for c in sketch.Constraints
                    ]

                constraints_before = constraints()
                copied_id = len(originals)
                if operation == "Copy":
                    returned = sketch.addCopy(selected, vec(20, 30))
                    expected_start, expected_end = vec(22, 33), vec(27, 38)
                    expected_geometry_count = copied_id + 2  # Copy plus displacement helper.
                    expected_constraint_count = len(constraints_before) + 4
                else:
                    # Reflect about HAxis without creating persistent symmetry constraints.
                    returned = sketch.addSymmetric(selected, -1, 0, False)
                    expected_start, expected_end = vec(2, -3), vec(7, -8)
                    expected_geometry_count = copied_id + 1
                    expected_constraint_count = len(constraints_before)
                self.Doc.recompute()
                self.assertSuccessfulSolve(sketch)

                self.assertEqual(sketch.GeometryCount, expected_geometry_count)
                self.assertEqual(sketch.ConstraintCount, expected_constraint_count)
                self.assertEqual(constraints()[:len(constraints_before)], constraints_before)
                for index, original in enumerate(originals):
                    actual = sketch.Geometry[index]
                    self.assertIsInstance(actual, type(original))
                    actual_vertices = actual.toShape().Vertexes
                    original_vertices = original.toShape().Vertexes
                    self.assertEqual(len(actual_vertices), len(original_vertices))
                    for actual_vertex, original_vertex in zip(actual_vertices, original_vertices):
                        self.assertVectorAlmostEqual(actual_vertex.Point, original_vertex.Point)
                    if isinstance(original, Part.Ellipse):
                        self.assertVectorAlmostEqual(actual.Center, original.Center)
                        self.assertVectorAlmostEqual(actual.Axis, original.Axis)
                        self.assertAlmostEqual(actual.MajorRadius, original.MajorRadius)
                        self.assertAlmostEqual(actual.MinorRadius, original.MinorRadius)
                    self.assertEqual(sketch.getConstruction(index), construction[index])
                actual_copy = sketch.Geometry[copied_id]
                self.assertIsInstance(actual_copy, Part.LineSegment)
                self.assertVectorAlmostEqual(actual_copy.StartPoint, expected_start)
                self.assertVectorAlmostEqual(actual_copy.EndPoint, expected_end)
                self.assertFalse(sketch.getConstruction(copied_id))
                if operation == "Copy":
                    helper = sketch.Geometry[copied_id + 1]
                    self.assertIsInstance(helper, Part.LineSegment)
                    self.assertTrue(sketch.getConstruction(copied_id + 1))
                    self.assertVectorAlmostEqual(helper.StartPoint, originals[line].StartPoint)
                    self.assertVectorAlmostEqual(helper.EndPoint, expected_start)

                self.assertEqual(returned, (copied_id,))

    def testCopyKeepsThreeGeometryConstraints(self):
        # addCopy inverted the lookup of the third geometry: a constraint whose three
        # geometries were all copied was dropped, while one whose third geometry was not
        # copied got the map's end() iterator dereferenced as its Third index.
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        line = sketch.addGeometry(Part.LineSegment(vec(-5, 1), vec(5, 1)), False)
        point = sketch.addGeometry(Part.Point(FreeCAD.Vector(0, 1, 0)), False)
        sketch.addConstraint(Sketcher.Constraint("Symmetric", line, 1, line, 2, point, 1))
        self.Doc.recompute()

        sketch.addCopy([line, point], FreeCAD.Vector(0, 10, 0), False)
        self.Doc.recompute()
        symmetric = [
            (c.First, c.Second, c.Third) for c in sketch.Constraints if c.Type == "Symmetric"
        ]
        self.assertEqual(symmetric, [(line, line, point), (2, 2, 3)])
        self.assertSuccessfulSolve(sketch)

        partial = self.Doc.addObject("Sketcher::SketchObject", "Partial")
        line = partial.addGeometry(Part.LineSegment(vec(-5, 1), vec(5, 1)), False)
        point = partial.addGeometry(Part.Point(FreeCAD.Vector(0, 1, 0)), False)
        partial.addConstraint(Sketcher.Constraint("Symmetric", line, 1, line, 2, point, 1))
        self.Doc.recompute()

        # The point is not copied, so the symmetry cannot be carried over to the copy.
        partial.addCopy([line], FreeCAD.Vector(0, 10, 0), False)
        self.Doc.recompute()
        symmetric = [
            (c.First, c.Second, c.Third) for c in partial.Constraints if c.Type == "Symmetric"
        ]
        self.assertEqual(symmetric, [(line, line, point)])
        self.assertSuccessfulSolve(partial)

    def testPythonCommandsReplayGeometry(self):
        source = self.Doc.addObject("Sketcher::SketchObject", "Source")
        source.addGeometry(Part.LineSegment(vec(2, 1), vec(3, 4)), False)
        source.addConstraint(Sketcher.Constraint("Block", 0))
        self.Doc.recompute()

        target = self.Doc.addObject("Sketcher::SketchObject", "Target")
        scope = {"App": App, "Part": Part, "Sketcher": Sketcher, "ActiveSketch": target}
        for command in source.toPythonCommands():
            exec(command, scope)
        self.Doc.recompute()

        self.assertEqual(target.GeometryCount, source.GeometryCount)
        self.assertEqual(target.ConstraintCount, source.ConstraintCount)
        self.assertSuccessfulSolve(target)

        self.assertVectorAlmostEqual(target.Geometry[0].StartPoint, source.Geometry[0].StartPoint)
        self.assertVectorAlmostEqual(target.Geometry[0].EndPoint, source.Geometry[0].EndPoint)

    def testPythonCommandsReplayExistingInternalGeometry(self):
        source = self.Doc.addObject("Sketcher::SketchObject", "Source")
        ellipse = source.addGeometry(Part.Ellipse(vec(0, 0), 5, 3), False)
        source.exposeInternalGeometry(ellipse)
        self.Doc.recompute()
        self.assertGreater(source.GeometryCount, 1)

        target = self.Doc.addObject("Sketcher::SketchObject", "Target")
        scope = {"App": App, "Part": Part, "Sketcher": Sketcher, "ActiveSketch": target}
        for command in source.toPythonCommands():
            exec(command, scope)
        self.Doc.recompute()

        self.assertEqual(target.GeometryCount, source.GeometryCount)
        self.assertEqual(target.ConstraintCount, source.ConstraintCount)
        self.assertSuccessfulSolve(target)

        for index, (actual, expected) in enumerate(zip(target.Geometry, source.Geometry)):
            self.assertEqual(type(actual), type(expected))
            self.assertEqual(target.getConstruction(index), source.getConstruction(index))
            if isinstance(expected, Part.Point):
                self.assertVectorAlmostEqual(
                    App.Vector(actual.X, actual.Y, actual.Z),
                    App.Vector(expected.X, expected.Y, expected.Z),
                )
            else:
                for parameter in (0.0, 0.5, 1.0):
                    self.assertVectorAlmostEqual(actual.value(parameter), expected.value(parameter))
        for actual, expected in zip(target.Constraints, source.Constraints):
            self.assertEqual(actual.Type, expected.Type)
            self.assertEqual(actual.First, expected.First)
            self.assertEqual(actual.Second, expected.Second)

    def testReversedExternalGeometryLeavesSketchInPlace(self):
        # A signed constraint records the side of a line relative to the line direction. Reversing
        # the sketch plane reverses the direction the borrowed edge projects in, so the recorded
        # side has to be re-derived or the geometry gets dragged across the line.
        sketch, external_index, circle = self.buildSketchOnProjectedEdge()
        expected = App.Vector(sketch.Geometry[circle].Center)
        before = App.Vector(sketch.ExternalGeo[external_index].EndPoint)

        sketch.AttachmentOffset = App.Placement(
            App.Vector(0, 0, 0), App.Rotation(App.Vector(1, 0, 0), 180)
        )
        self.Doc.recompute()
        self.assertSuccessfulSolve(sketch)

        # The projection has to have turned around for this test to be exercising anything.
        after = sketch.ExternalGeo[external_index].EndPoint
        self.assertLess(after.dot(before), 0, "the borrowed edge did not reverse")
        self.assertVectorAlmostEqual(sketch.Geometry[circle].Center, expected)

    def testRemovedExternalGeometryReference(self):
        if "BUILD_PART_DESIGN" in FreeCAD.__cmake__:
            body = self.Doc.addObject("PartDesign::Body", "Body")
            sketch = body.newObject("Sketcher::SketchObject", "Sketch")
            CreateRectangleSketch(sketch, (0, 0), (30, 30))
            pad = body.newObject("PartDesign::Pad", "Pad")
            pad.Profile = sketch
            sketch1 = body.newObject("Sketcher::SketchObject", "Sketch1")
            CreateCircleSketch(sketch1, (15, 15), 0.25)
            self.Doc.recompute()
            self.assertEqual(len(pad.Shape.Edges), 12)

            hole = self.Doc.addObject("PartDesign::Hole", "Hole")
            hole.Refine = True
            hole.Reversed = True
            body.addObject(hole)
            hole.Profile = sketch1
            hole.DrillPointAngle = 118.000000
            hole.Diameter = 6.000000
            hole.TaperedAngle = 90.000000
            hole.Tapered = 0
            hole.Depth = 8.000000
            hole.Threaded = 1
            hole.ModelThread = 0
            hole.ThreadDepthType = 0
            hole.ThreadType = 1
            hole.ThreadSize = 16
            hole.ThreadClass = 0
            hole.ThreadDirection = 0
            hole.HoleCutType = 0
            hole.DepthType = 0
            hole.DrillPoint = 1
            hole.DrillForDepth = 0
            self.Doc.recompute()
            # 15 edges if it's passthrough-flat 17 if DrillPoint = 1
            self.assertEqual(len(hole.Shape.Edges), 17)

            hole.ModelThread = 1
            sketch2 = body.newObject("Sketcher::SketchObject", "Sketch2")
            CreateRectangleSketch(sketch2, (0, 0), (3, 3))
            self.Doc.recompute()
            self.assertGreater(len(hole.Shape.Edges), 17)
            # 77 edges for basic profile
            self.assertEqual(len(hole.Shape.Edges), 77)

            # Edges in the thread should disappear when we stop modeling thread
            thread_edge = next(
                i
                for i, edge in enumerate(hole.Shape.Edges, 1)
                if isinstance(edge.Curve, Part.BSplineCurve)
            )
            sketch2.addExternal("Hole", f"Edge{thread_edge}")
            hole.ModelThread = 0
            hole.Refine = 1
            self.Doc.recompute()
            self.assertEqual(len(hole.Shape.Edges), 17)
            self.assertEqual(len(sketch2.ExternalGeometry), 0)

    def testSaveLoadWithExternalGeometryReference(self):
        if "BUILD_PART_DESIGN" in FreeCAD.__cmake__:
            # Arrange
            body = self.Doc.addObject("PartDesign::Body", "Body")
            sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
            CreateRectangleSketch(sketch, (0, 0), (30, 30))
            pad = self.Doc.addObject("PartDesign::Pad", "Pad")
            pad.Profile = sketch
            sketch1 = self.Doc.addObject("Sketcher::SketchObject", "Sketch1")
            body.addObject(sketch)
            body.addObject(pad)
            body.addObject(sketch1)
            self.Doc.recompute()
            sketch1.addExternal("Pad", "Edge12")
            self.Doc.recompute()

            # Act: Try changing sketch before the save
            sketch = self.Doc.getObject("Sketch")
            g1 = sketch.Constraints[11].First
            d1 = sketch.Constraints[11].Value
            sketch.delConstraint(11)
            sketch.addConstraint(Sketcher.Constraint("Distance", g1, d1 - 1.0))
            self.Doc.recompute()

            # Act: Save and reload the file
            filename = tempfile.gettempdir() + os.sep + self.Doc.Name + ".FCStd"
            self.Doc.saveAs(filename)
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.openDocument(filename)
            pad = self.Doc.getObject("Pad")
            sketch1 = self.Doc.getObject("Sketch1")
            self.Doc.recompute()

            # Act:  change sketch after restore ( trigger missing references if there is a bug )
            sketch = self.Doc.getObject("Sketch")
            g1 = sketch.Constraints[11].First
            d1 = sketch.Constraints[11].Value
            sketch.delConstraint(11)
            sketch.addConstraint(Sketcher.Constraint("Distance", g1, d1 - 1.0))
            self.Doc.recompute()

            # Assert
            self.assertEqual(pad.Shape.ElementMapSize, 30)
            self.assertIn("Edge12", pad.Shape.ElementReverseMap)
            self.assertIn((pad, ("Edge12",)), sketch1.ExternalGeometry)  # Not "?Edge12"

    def testTNPExternalGeometryStored(self):
        # Arrange
        if "BUILD_PART_DESIGN" in FreeCAD.__cmake__:
            import xml.etree.ElementTree as ET

            sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
            CreateRectangleSketch(sketch, (0, 0), (30, 30))
            sketch1 = self.Doc.addObject("Sketcher::SketchObject", "Sketch1")
            pad = self.Doc.addObject("PartDesign::Pad", "Pad")
            pad.Profile = sketch
            self.Doc.recompute()
            sketch1.addExternal("Pad", "Edge12")
            self.Doc.recompute()
            # Act
            root = ET.fromstring("<all>" + sketch1.Content + "</all>")
            # Can't use != in an xpath because it wasn't added until python 3.10.
            # "*/*[@name='ExternalGeo']//*/[@type='Sketcher::ExternalGeometryExtension']/[@Ref!='']"
            extRefs = root.findall(
                "*/*[@name='ExternalGeo']//*/[@type='Sketcher::ExternalGeometryExtension']/[@Ref='']"
            )
            extRefsAll = root.findall(
                "*/*[@name='ExternalGeo']//*/[@type='Sketcher::ExternalGeometryExtension']/[@Ref]"
            )
            # Assert
            self.assertEqual(len(extRefs), 2)
            self.assertEqual(len(extRefsAll), 3)
            self.assertEqual(root.tag, "all")
            # Act
            filename = tempfile.gettempdir() + os.sep + self.Doc.Name + ".FCStd"
            self.Doc.saveAs(filename)
            FreeCAD.closeDocument(self.Doc.Name)
            self.Doc = FreeCAD.openDocument(filename)
            # Assert
            root = ET.fromstring("<all>" + self.Doc.getObject("Sketch1").Content + "</all>")
            extRefs = root.findall(
                "*/*[@name='ExternalGeo']//*/[@type='Sketcher::ExternalGeometryExtension']/[@Ref='']"
            )
            extRefsAll = root.findall(
                "*/*[@name='ExternalGeo']//*/[@type='Sketcher::ExternalGeometryExtension']/[@Ref]"
            )
            self.assertEqual(len(extRefs), 2)
            self.assertEqual(len(extRefsAll), 3)
            self.assertEqual(root.tag, "all")
            # Act to change the constraint
            sketch = self.Doc.getObject("Sketch")
            g1 = sketch.Constraints[11].First
            d1 = sketch.Constraints[11].Value
            sketch.delConstraint(11)
            sketch.addConstraint(Sketcher.Constraint("Distance", g1, d1 - 1.0))
            self.Doc.recompute()
            # Assert
            root = ET.fromstring("<all>" + self.Doc.getObject("Sketch1").Content + "</all>")
            extRefs = root.findall(
                "*/*[@name='ExternalGeo']//*/[@type='Sketcher::ExternalGeometryExtension']/[@Ref='']"
            )
            extRefsAll = root.findall(
                "*/*[@name='ExternalGeo']//*/[@type='Sketcher::ExternalGeometryExtension']/[@Ref]"
            )
            self.assertEqual(len(extRefs), 2)
            self.assertEqual(len(extRefsAll), 3)
            self.assertEqual(root.tag, "all")

    def makeExternalConstructionSketch(self):
        source = self.Doc.addObject("Sketcher::SketchObject", "ConstructionSource")
        source.addGeometry(Part.Circle(vec(0, 0), xy_normal, 5), False)
        sketch = self.Doc.addObject("Sketcher::SketchObject", "ConstructionTarget")
        sketch.addGeometry(Part.LineSegment(vec(20, 0), vec(30, 0)), False)
        self.Doc.recompute()
        sketch.addExternal(source.Name, "Edge1")
        self.Doc.recompute()
        self.assertEqual(sketch.GeometryCount, 1)
        self.assertEqual(len(sketch.ExternalGeo), 3)
        self.assertFalse(sketch.getConstruction(0))
        self.assertTrue(sketch.getConstruction(-3))
        self.assertEqual(len(sketch.Shape.Edges), 1)
        return sketch

    def testExternalConstructionSetGetAndShape(self):
        """Construction queries agree with external geometry's shape membership."""
        sketch = self.makeExternalConstructionSketch()
        for construction in (False, True, False):
            with self.subTest(construction=construction):
                sketch.setConstruction(-3, construction)
                self.Doc.recompute()
                self.assertEqual(len(sketch.Shape.Edges), 1 if construction else 2)
                self.assertEqual(sketch.getConstruction(-3), construction)
                self.assertFalse(sketch.getConstruction(0))
                self.assertEqual(sketch.GeometryCount, 1)

    def testExternalConstructionToggleAndShape(self):
        sketch = self.makeExternalConstructionSketch()
        for construction in (False, True, False):
            with self.subTest(construction=construction):
                sketch.toggleConstruction(-3)
                self.Doc.recompute()
                self.assertEqual(len(sketch.Shape.Edges), 1 if construction else 2)
                self.assertEqual(sketch.getConstruction(-3), construction)
                self.assertFalse(sketch.getConstruction(0))

    def testConstructionInternalAndReservedAxes(self):
        sketch = self.makeExternalConstructionSketch()
        for construction in (True, False, True):
            sketch.setConstruction(0, construction)
            self.Doc.recompute()
            self.assertEqual(sketch.getConstruction(0), construction)
            self.assertEqual(len(sketch.Shape.Edges), 0 if construction else 1)
            self.assertTrue(sketch.getConstruction(-3))
            for axis in (-1, -2):
                self.assertTrue(sketch.getConstruction(axis))
                with self.assertRaises(ValueError):
                    sketch.setConstruction(axis, False)
                self.assertTrue(sketch.getConstruction(axis))

    def testConstructionOutOfRangeIndices(self):
        sketch = self.makeExternalConstructionSketch()
        for index in (1, 100, -4, -100, -2000):
            with self.subTest(index=index):
                with self.assertRaises(ValueError):
                    sketch.getConstruction(index)
        self.assertEqual(sketch.GeometryCount, 1)
        self.assertEqual(len(sketch.Shape.Edges), 1)
        self.assertFalse(sketch.getConstruction(0))
        self.assertTrue(sketch.getConstruction(-3))

    def testConstructionToggleTNP(self):
        """Bug 15484"""
        if "BUILD_PART_DESIGN" in FreeCAD.__cmake__:
            # Arrange
            import xml.etree.ElementTree as ET

            body = self.Doc.addObject("PartDesign::Body", "Body")
            sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
            CreateRectangleSketch(sketch, (0, 0), (30, 30))
            # Add zigsag geo as construction lines
            i = sketch.GeometryCount
            sketch.addGeometry(
                Part.LineSegment(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(-10, 10, 0)), True
            )
            sketch.addGeometry(
                Part.LineSegment(FreeCAD.Vector(-10, 10, 0), FreeCAD.Vector(-5, 20, 0)), True
            )
            sketch.addGeometry(
                Part.LineSegment(FreeCAD.Vector(-5, 20, 0), FreeCAD.Vector(-10, 25, 0)), True
            )
            sketch.addGeometry(
                Part.LineSegment(FreeCAD.Vector(-10, 25, 0), FreeCAD.Vector(0, 30, 0)), True
            )
            sketch.addConstraint(Sketcher.Constraint("Coincident", i + 0, 2, i + 1, 1))
            sketch.addConstraint(Sketcher.Constraint("Coincident", i + 1, 2, i + 2, 1))
            sketch.addConstraint(Sketcher.Constraint("Coincident", i + 2, 2, i + 3, 1))
            sketch.addConstraint(Sketcher.Constraint("Coincident", i + 3, 2, 0, 1))
            sketch.addConstraint(Sketcher.Constraint("Coincident", i + 0, 1, 2, 2))

            pad = self.Doc.addObject("PartDesign::Pad", "Pad")
            pad.Profile = sketch
            body.addObject(sketch)
            body.addObject(pad)
            self.Doc.recompute()
            sketch1 = self.Doc.addObject("Sketcher::SketchObject", "Sketch1")
            sketch1.AttachmentSupport = (pad, ("Face6"))
            sketch1.MapMode = "FlatFace"
            self.Doc.recompute()

            CreateCircleSketch(sketch1, (2, 2, 0), 1)
            CreateCircleSketch(sketch1, (6, 2, 0), 1)
            body.addObject(sketch1)
            self.Doc.recompute()
            # Act toggle construction lines on in sketch; pad now has 9 instead of 6 faces.
            sketch.setConstruction(4, False)
            sketch.setConstruction(5, False)
            sketch.setConstruction(6, False)
            sketch.setConstruction(7, False)
            sketch.setConstruction(3, True)
            self.Doc.recompute()
            # Assert
            # AttachmentSupport is a list of (object,(subobject list)) with 1 entry.  Get the
            # first and only subobject name in second part of that first tuple and see that it moved
            # from the Face6 we set above.
            self.assertEqual(sketch1.AttachmentSupport[0][1][0], "Face9")
            self.assertIn("Face6", pad.Shape.ElementReverseMap)  # different Face6 exists

    # TODO other tests:
    #  getHigherElement

    def checkPerpendicularSplineProjection(self, direction, placement=None, parallel=False,
                                          reverse=False, verify_alignment=False):
        placement = placement or App.Placement()
        source = self.Doc.addObject("Part::Feature", "Source")
        origin = App.Vector(3, 7, 0)
        values = ((-10, 0), (-5, 10), (5, 10), (10, 0))
        if parallel:
            local = [origin + App.Vector(t, height, 0) for t, height in values]
        else:
            local = [origin + direction * t + App.Vector(0, 0, height)
                     for t, height in values]
        if reverse:
            local.reverse()
        poles = [placement.multVec(p) for p in local]
        spline = Part.BSplineCurve()
        spline.buildFromPolesMultsKnots(poles, [4, 4], [0, 1], False, 3)
        source.Shape = spline.toShape()
        self.assertTrue(source.Shape.isValid())
        self.assertEqual(len(source.Shape.Edges), 1)
        if reverse:
            forward = Part.BSplineCurve()
            forward.buildFromPolesMultsKnots(list(reversed(poles)), [4, 4], [0, 1], False, 3)
            normal = source.Shape.findPlane().Axis
            forward_normal = forward.toShape().findPlane().Axis
            self.assertAlmostEqual(abs(normal.dot(forward_normal)), 1, places=6)
        if verify_alignment:
            normal = source.Shape.findPlane().Axis
            local_normal = placement.Rotation.inverted().multVec(normal)
            self.assertAlmostEqual(local_normal.dot(direction), 0, places=6)
            self.assertAlmostEqual(local_normal.z, 0, places=6)
        sketch = self.Doc.addObject("Sketcher::SketchObject", "Projection")
        sketch.Placement = placement
        sketch.addExternal(source.Name, "Edge1")
        self.Doc.recompute()
        self.assertEqual(len(sketch.ExternalGeo), 3)
        projected = sketch.ExternalGeo[2]
        if parallel:
            self.assertIsInstance(projected, Part.BSplineCurve)
            actual = projected.getPoles()
            self.assertEqual(len(actual), len(local))
            for point, expected in zip(actual, local):
                self.assertLess((point - expected).Length, 1e-6)
            return
        self.assertIsInstance(projected, Part.LineSegment,
                              "A perpendicular planar spline must project to a nonzero line")
        self.assertAlmostEqual((projected.EndPoint - projected.StartPoint).Length, 20, places=6)
        expected = [origin - direction * 10, origin + direction * 10]
        actual = [projected.StartPoint, projected.EndPoint]
        # Edge orientation is independent of the segment's geometric locus.
        error = min(max((actual[0] - expected[0]).Length, (actual[1] - expected[1]).Length),
                    max((actual[1] - expected[0]).Length, (actual[0] - expected[1]).Length))
        self.assertLess(error, 1e-6)


    def testPerpendicularSplineHorizontalProjectionControl(self):
        self.checkPerpendicularSplineProjection(App.Vector(1, 0, 0))


    def testPerpendicularSplineVerticalProjection(self):
        self.checkPerpendicularSplineProjection(App.Vector(0, 1, 0))


    def testPerpendicularSplinePositiveObliqueProjection(self):
        a = math.sqrt(0.5)
        self.checkPerpendicularSplineProjection(App.Vector(a, a, 0))


    def testPerpendicularSplineNegativeObliqueProjection(self):
        a = math.sqrt(0.5)
        self.checkPerpendicularSplineProjection(App.Vector(a, -a, 0))


    def testPerpendicularSplinePlacedVerticalProjection(self):
        placement = App.Placement(App.Vector(13, -8, 21),
                                  App.Rotation(App.Vector(1, 2, 3), 41))
        self.checkPerpendicularSplineProjection(App.Vector(0, 1, 0), placement)


    def testPerpendicularSplineParallelSplineControl(self):
        self.checkPerpendicularSplineProjection(App.Vector(1, 0, 0), parallel=True)

    def testPerpendicularSplineReversedPositiveObliqueProjection(self):
        a = math.sqrt(0.5)
        self.checkPerpendicularSplineProjection(App.Vector(a, a, 0), reverse=True)

    def testPerpendicularSplineReversedNegativeObliqueProjection(self):
        a = math.sqrt(0.5)
        self.checkPerpendicularSplineProjection(App.Vector(a, -a, 0), reverse=True)


    def testPerpendicularSplinePlacedPositiveObliqueProjection(self):
        a = math.sqrt(0.5)
        placement = App.Placement(App.Vector(), App.Rotation(App.Vector(0, 0, 1), 180))
        self.checkPerpendicularSplineProjection(App.Vector(a, a, 0), placement,
                                               verify_alignment=True)

    def testPerpendicularSplinePlacedNegativeObliqueProjection(self):
        a = math.sqrt(0.5)
        placement = App.Placement(App.Vector(), App.Rotation(App.Vector(0, 0, 1), 180))
        self.checkPerpendicularSplineProjection(App.Vector(a, -a, 0), placement,
                                               verify_alignment=True)

    def testInvalidIndicesAreRejected(self):
        """Out-of-range geometry and constraint indices raise instead of crashing"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchInvalidIndices")
        sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(10, 0)))
        sketch.addGeometry(Part.LineSegment(vec(0, 5), vec(10, 5)))
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        undef = -2000  # GeoEnum::GeoUndef
        # Not OSError: Windows reports an access violation as OSError
        rejected = (IndexError, TypeError, ValueError)

        for index in (-1, 1, 50):
            with self.assertRaises(rejected, msg="renameConstraint(%d)" % index):
                sketch.renameConstraint(index, "name")
            with self.assertRaises(rejected, msg="toggleDriving(%d)" % index):
                sketch.toggleDriving(index)
        for refGeoId in (undef, -50, 2, 50):
            with self.assertRaises(rejected, msg="addSymmetric ref %d" % refGeoId):
                sketch.addSymmetric([0], refGeoId)
        for geoId in (undef, -50, 2, 50):
            with self.assertRaises(rejected, msg="addSymmetric geo %d" % geoId):
                sketch.addSymmetric([geoId], 1)
            with self.assertRaises(rejected, msg="addCopy geo %d" % geoId):
                sketch.addCopy([geoId], vec(1, 0))
        for geoId in (undef, -2, -1, 2):
            with self.assertRaises(rejected, msg="addMove geo %d" % geoId):
                sketch.addMove([geoId], vec(1, 0))

        # The sketch is untouched and the valid operations still work
        self.assertEqual(sketch.GeometryCount, 2)
        self.assertEqual(len(sketch.Constraints), 1)
        self.assertEqual(sketch.addSymmetric([0], 1), (2,))
        self.assertEqual(len(sketch.addCopy([0], vec(0, 20))), 1)
        self.assertGreater(sketch.GeometryCount, 3)
        sketch.addMove([0], vec(1, 0))
        self.assertAlmostEqual(sketch.Geometry[0].StartPoint.x, 1.0)
        sketch.toggleDriving(0)
        self.assertFalse(sketch.Constraints[0].Driving)
        sketch.renameConstraint(0, "Width")
        self.assertEqual(sketch.Constraints[0].Name, "Width")

    def testDelConstraintsRepeatedIndex(self):
        """A repeated index deletes its constraint once instead of erasing past the end"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchDelConstraintsTwice")
        sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(10, 0)))
        sketch.addGeometry(Part.LineSegment(vec(0, 5), vec(10, 6)))
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        sketch.addConstraint(Sketcher.Constraint("Parallel", 0, 1))
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        sketch.delConstraints([1, 1])
        self.assertEqual([c.Type for c in sketch.Constraints], ["Horizontal", "Distance"])
        sketch.delConstraints([1, 1, 1])
        self.assertEqual([c.Type for c in sketch.Constraints], ["Horizontal"])
        with self.assertRaises(ValueError):
            sketch.delConstraints([1, 1])
        self.assertEqual(len(sketch.Constraints), 1)

    def testSplitRejectsPoint(self):
        """Splitting a point raises instead of dereferencing a missing curve"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchSplitPoint")
        sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(10, 0)))
        sketch.addGeometry(Part.Point(vec(3, 3)))
        with self.assertRaises(ValueError):
            sketch.split(1, vec(3, 3))
        self.assertEqual(sketch.GeometryCount, 2)
        sketch.split(0, vec(4, 0))
        self.assertEqual(sketch.GeometryCount, 3)

    def testMoveGeometryRejectsNonFiniteTarget(self):
        """An infinite or NaN target is rejected instead of reaching the solver"""
        nonFinite = (
            FreeCAD.Vector(float("inf"), 0, 0),
            FreeCAD.Vector(float("nan"), 0, 0),
            FreeCAD.Vector(0, float("-inf"), 0),
        )
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchMoveNonFinite")
        sketch.addGeometry(Part.Circle(vec(0, 0), FreeCAD.Vector(0, 0, 1), 3))
        self.assertSuccessfulSolve(sketch)
        for target in nonFinite:
            with self.assertRaises(ValueError, msg=str(target)):
                sketch.moveGeometry(0, 3, target, False)
            with self.assertRaises(ValueError, msg=str(target)):
                sketch.moveGeometries([(0, 3)], target, False)
            self.assertVectorAlmostEqual(sketch.Geometry[0].Center, vec(0, 0))
        # NaN parameters for a hyperbola used to crash the solver
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchMoveNonFiniteHyperbola")
        sketch.addGeometry(Part.ArcOfHyperbola(Part.Hyperbola(vec(8, -8), 4, 2), -1, 1))
        circle = Part.Circle(vec(0, -16), FreeCAD.Vector(0, 0, 1), 4)
        sketch.addGeometry(Part.ArcOfCircle(circle, 1, 3.5))
        self.assertSuccessfulSolve(sketch)
        with self.assertRaises(ValueError):
            sketch.moveGeometry(0, 1, FreeCAD.Vector(float("inf"), 1e12, 0), False)
        sketch.moveGeometry(1, 3, vec(1, -15), False)
        self.assertVectorAlmostEqual(sketch.Geometry[1].Center, vec(1, -15))

    def testMoveGeometryAfterUnsolvedChanges(self):
        """Moving after adding geometry without a solve keeps the new geometry"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchMoveStaleSolver")
        sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(5, 1)))
        self.assertSuccessfulSolve(sketch)
        sketch.addGeometry(Part.LineSegment(vec(0, 5), vec(1, 9)))
        sketch.moveGeometry(0, 2, vec(6, 2), False)
        self.assertEqual(sketch.GeometryCount, 2)
        self.assertVectorAlmostEqual(sketch.Geometry[0].EndPoint, vec(6, 2))
        self.assertVectorAlmostEqual(sketch.Geometry[1].EndPoint, vec(1, 9))
        # addCopy also adds constraints on the copy; losing the copy left them
        # pointing at missing geometry (calculateConstraintError then crashed)
        sketch.addCopy([0], vec(0, 20), False)
        self.assertEqual(sketch.GeometryCount, 4)
        sketch.moveGeometry(0, 2, vec(7, 2), False)
        self.assertEqual(sketch.GeometryCount, 4)
        self.assertVectorAlmostEqual(sketch.Geometry[0].EndPoint, vec(7, 2))
        for index, constraint in enumerate(sketch.Constraints):
            self.assertLess(constraint.First, sketch.GeometryCount)
            self.assertLess(constraint.Second, sketch.GeometryCount)
            error = sketch.calculateConstraintError(index)
            # calculateConstraintError gives NaN for a one-line Angle (unrelated to this fix)
            if constraint.Type != "Angle":
                self.assertAlmostEqual(error, 0.0, delta=1e-6)

    def testMoveGeometryAfterUnsolvedReplacement(self):
        """Moving after changes that keep the geometry count uses the current sketch"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchMoveReplaced")
        sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(5, 1)))
        self.assertSuccessfulSolve(sketch)
        # one line removed, another added: the solver still has the removed one
        sketch.addGeometry(Part.LineSegment(vec(0, 10), vec(3, 14)))
        sketch.delGeometry(0)
        sketch.moveGeometry(0, 2, vec(4, 15), False)
        self.assertEqual(sketch.GeometryCount, 1)
        self.assertVectorAlmostEqual(sketch.Geometry[0].StartPoint, vec(0, 10))
        self.assertVectorAlmostEqual(sketch.Geometry[0].EndPoint, vec(4, 15))
        # a removed constraint must not hold the moved geometry any more
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.assertSuccessfulSolve(sketch)
        sketch.delConstraint(0)
        start = App.Vector(sketch.Geometry[0].StartPoint)
        sketch.moveGeometry(0, 2, vec(9, 30), False)
        self.assertVectorAlmostEqual(sketch.Geometry[0].StartPoint, start)
        self.assertVectorAlmostEqual(sketch.Geometry[0].EndPoint, vec(9, 30))

    def testToggleConstructionUndefinedGeoId(self):
        """toggleConstruction(GeoUndef) raises instead of reading past the external list"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchToggleUndef")
        sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(10, 0)))
        with self.assertRaises(ValueError):
            sketch.toggleConstruction(-2000)  # GeoEnum::GeoUndef
        self.assertFalse(sketch.getConstruction(0))
        sketch.toggleConstruction(0)
        self.assertTrue(sketch.getConstruction(0))

    def testBlockedArcKeepsTangentLinesFree(self):
        """Geometry connected to blocked geometry keeps its freedom (#19105)"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchBlockedArc")
        arc = sketch.addGeometry(
            Part.ArcOfCircle(Part.Circle(vec(0, 0), xy_normal, 10), 0, math.pi / 2)
        )
        l1 = sketch.addGeometry(Part.LineSegment(vec(0, 10), vec(-20, 10)))
        l2 = sketch.addGeometry(Part.LineSegment(vec(-20, 10), vec(-20, -10)))
        l3 = sketch.addGeometry(Part.LineSegment(vec(10, 0), vec(10, -10)))
        sketch.addConstraint(
            [
                Sketcher.Constraint("Block", arc),
                Sketcher.Constraint("Tangent", arc, 2, l1, 1),
                Sketcher.Constraint("Coincident", l1, 2, l2, 1),
                Sketcher.Constraint("Tangent", arc, 1, l3, 1),
            ]
        )
        self.assertSuccessfulSolve(sketch)
        self.assertEqual(sketch.RedundantConstraints, [])
        self.assertEqual(sketch.ConflictingConstraints, [])
        self.assertEqual(sketch.DoF, 4)  # the lengths of l1 and l3, the end point of l2
        sketch.moveGeometry(l1, 2, vec(-30, 10), False)
        sketch.moveGeometry(l3, 2, vec(10, -30), False)
        sketch.moveGeometry(l2, 2, vec(-25, -20), False)
        self.assertSuccessfulSolve(sketch)
        self.assertVectorAlmostEqual(sketch.Geometry[l1].StartPoint, vec(0, 10))
        self.assertVectorAlmostEqual(sketch.Geometry[l1].EndPoint, vec(-30, 10))
        self.assertVectorAlmostEqual(sketch.Geometry[l2].StartPoint, vec(-30, 10))
        self.assertVectorAlmostEqual(sketch.Geometry[l2].EndPoint, vec(-25, -20))
        self.assertVectorAlmostEqual(sketch.Geometry[l3].StartPoint, vec(10, 0))
        self.assertVectorAlmostEqual(sketch.Geometry[l3].EndPoint, vec(10, -30))
        self.assertVectorAlmostEqual(sketch.Geometry[arc].StartPoint, vec(10, 0))
        self.assertVectorAlmostEqual(sketch.Geometry[arc].EndPoint, vec(0, 10))

        # tangent to the edge of the arc
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchBlockedArcEdge")
        arc = sketch.addGeometry(
            Part.ArcOfCircle(Part.Circle(vec(0, 0), xy_normal, 10), 0, math.pi / 2)
        )
        line = sketch.addGeometry(Part.LineSegment(vec(-5, 10), vec(20, 10)))
        sketch.addConstraint(
            [Sketcher.Constraint("Block", arc), Sketcher.Constraint("Tangent", arc, line)]
        )
        self.assertSuccessfulSolve(sketch)
        self.assertEqual(sketch.RedundantConstraints, [])
        self.assertEqual(sketch.DoF, 3)
        sketch.moveGeometry(line, 2, vec(30, 10), False)
        self.assertSuccessfulSolve(sketch)
        self.assertVectorAlmostEqual(sketch.Geometry[line].EndPoint, vec(30, 10))
        self.assertVectorAlmostEqual(sketch.Geometry[arc].StartPoint, vec(10, 0))
        self.assertVectorAlmostEqual(sketch.Geometry[arc].EndPoint, vec(0, 10))

    def testBlockedGeometryKeepsItsOtherConstraints(self):
        """A Block constraint removes the degrees of freedom the other constraints leave to the
        geometry: it does not make these constraints redundant, so they still drive it"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchBlockedLine")
        l0 = sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(10, 0)))
        l1 = sketch.addGeometry(Part.LineSegment(vec(10, 0), vec(15, 8)))
        distance = sketch.addConstraint(
            [
                Sketcher.Constraint("Block", l0),
                Sketcher.Constraint("Distance", l0, 10.0),
                Sketcher.Constraint("Coincident", l0, 2, l1, 1),
            ]
        )[1]
        self.assertSuccessfulSolve(sketch)
        self.assertEqual(sketch.RedundantConstraints, [])
        self.assertEqual(sketch.DoF, 2)  # the end point of l1
        sketch.autoRemoveRedundants()
        self.assertEqual(len(sketch.Constraints), 3)
        sketch.setDatum(distance, App.Units.Quantity("12 mm"))
        self.assertSuccessfulSolve(sketch)
        self.assertAlmostEqual(sketch.Geometry[l0].length(), 12)
        self.assertEqual(sketch.RedundantConstraints, [])
        sketch.moveGeometry(l1, 2, vec(20, 10), False)
        self.assertSuccessfulSolve(sketch)
        self.assertVectorAlmostEqual(sketch.Geometry[l1].EndPoint, vec(20, 10))
        self.assertVectorAlmostEqual(sketch.Geometry[l1].StartPoint, sketch.Geometry[l0].EndPoint)
        self.assertAlmostEqual(sketch.Geometry[l0].length(), 12)

        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchBlockedArcRadius")
        arc = sketch.addGeometry(
            Part.ArcOfCircle(Part.Circle(vec(0, 0), xy_normal, 10), 0, math.pi / 2)
        )
        line = sketch.addGeometry(Part.LineSegment(vec(0, 10), vec(-20, 10)))
        radius = sketch.addConstraint(
            [
                Sketcher.Constraint("Block", arc),
                Sketcher.Constraint("Radius", arc, 10.0),
                Sketcher.Constraint("Tangent", arc, 2, line, 1),
            ]
        )[1]
        self.assertSuccessfulSolve(sketch)
        self.assertEqual(sketch.RedundantConstraints, [])
        self.assertEqual(sketch.DoF, 1)  # the length of the line
        sketch.moveGeometry(line, 2, vec(-30, 10), False)
        self.assertSuccessfulSolve(sketch)
        self.assertVectorAlmostEqual(sketch.Geometry[line].EndPoint, vec(-30, 10))
        self.assertVectorAlmostEqual(sketch.Geometry[arc].EndPoint, vec(0, 10))
        sketch.setDatum(radius, App.Units.Quantity("12 mm"))
        self.assertSuccessfulSolve(sketch)
        self.assertAlmostEqual(sketch.Geometry[arc].Radius, 12)
        self.assertEqual(sketch.RedundantConstraints, [])

        # blocked geometry next to fully blocked internally aligned geometry
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchBlockedMixed")
        l0 = sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(10, 0)))
        l1 = sketch.addGeometry(Part.LineSegment(vec(10, 0), vec(10, 10)))
        ellipse = sketch.addGeometry(Part.Ellipse(vec(50, 0), vec(40, 5), vec(40, 0)))
        sketch.solve()
        sketch.exposeInternalGeometry(ellipse)
        sketch.addConstraint(
            [
                Sketcher.Constraint("Block", l0),
                Sketcher.Constraint("Coincident", l0, 2, l1, 1),
                Sketcher.Constraint("Perpendicular", l0, l1),
                Sketcher.Constraint("Block", ellipse),
            ]
        )
        self.assertSuccessfulSolve(sketch)
        self.assertEqual(sketch.RedundantConstraints, [])
        self.assertEqual(sketch.DoF, 1)  # the length of l1
        sketch.moveGeometry(l1, 2, vec(10, 25), False)
        self.assertSuccessfulSolve(sketch)
        self.assertVectorAlmostEqual(sketch.Geometry[l1].EndPoint, vec(10, 25))
        self.assertVectorAlmostEqual(sketch.Geometry[l0].StartPoint, vec(0, 0))
        self.assertVectorAlmostEqual(sketch.Geometry[l0].EndPoint, vec(10, 0))
        self.assertVectorAlmostEqual(sketch.Geometry[ellipse].Location, vec(40, 0))
        self.assertAlmostEqual(sketch.Geometry[ellipse].MajorRadius, 10)
        self.assertAlmostEqual(sketch.Geometry[ellipse].MinorRadius, 5)

    def testBlockOnAxisDoesNotCrash(self):
        """A Block constraint on an axis has no geometry to block and is rejected"""
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchBlockAxis")
        sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(10, 0)))
        for axis in (-1, -2):
            with self.assertRaises(IndexError):
                sketch.addConstraint(Sketcher.Constraint("Block", axis))
            with self.assertRaises(IndexError):
                sketch.addConstraint([Sketcher.Constraint("Block", axis)])
        self.assertEqual(len(sketch.Constraints), 0)
        # a Block on sketch geometry still blocks it
        block = sketch.addConstraint(Sketcher.Constraint("Block", 0))
        self.assertSuccessfulSolve(sketch)
        self.assertTrue(sketch.FullyConstrained)
        sketch.delConstraint(block)
        # delConstraint does not update the solver: solve before moving
        self.assertSuccessfulSolve(sketch)
        sketch.moveGeometry(0, 2, vec(12, 3), False)
        self.assertVectorAlmostEqual(sketch.Geometry[0].EndPoint, vec(12, 3))

    def testDelExternalKeepsLinkTypes(self):
        """ExternalTypes loses the same entries as ExternalGeometry"""
        box = self.Doc.addObject("Part::Box", "BoxExternalTypes")
        box.Placement.Base = FreeCAD.Vector(0, 0, -5)
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchExternalTypes")
        self.Doc.recompute()
        sketch.addExternal(box.Name, "Edge2", False, False)  # projection
        sketch.addExternal(box.Name, "Face1", False, True)  # intersection
        self.Doc.recompute()
        self.assertEqual(list(sketch.ExternalTypes), [0, 1])
        sketch.delExternal(0)
        self.assertEqual(len(sketch.ExternalGeometry), 1)
        self.assertEqual(list(sketch.ExternalTypes), [1])
        self.Doc.recompute()
        self.assertEqual(list(sketch.ExternalTypes), [1])
        # the remaining link is still an intersection after the rebuild
        self.assertEqual(len(sketch.ExternalGeo), 3)

    def testRemovedLinkedObjectKeepsLinkTypes(self):
        """ExternalTypes follows ExternalGeometry when a linked object is deleted"""
        box1 = self.Doc.addObject("Part::Box", "BoxRemovedTypes1")
        box1.Placement.Base = FreeCAD.Vector(0, 0, -5)
        box2 = self.Doc.addObject("Part::Box", "BoxRemovedTypes2")
        box2.Placement.Base = FreeCAD.Vector(20, 0, -5)
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchRemovedTypes")
        self.Doc.recompute()
        sketch.addExternal(box1.Name, "Edge2", False, False)  # projection
        sketch.addExternal(box2.Name, "Face1", False, True)  # intersection
        self.Doc.recompute()
        self.assertEqual(list(sketch.ExternalTypes), [0, 1])
        self.Doc.removeObject(box1.Name)
        links = [(obj.Name, sub) for obj, subs in sketch.ExternalGeometry for sub in subs]
        self.assertEqual(links, [("BoxRemovedTypes2", "Face1")])
        self.assertEqual(list(sketch.ExternalTypes), [1])
        self.Doc.recompute()
        self.assertEqual(list(sketch.ExternalTypes), [1])

    def testDroppedLinkKeepsLinkTypes(self):
        """ExternalTypes follows ExternalGeometry when the rebuild drops a link"""
        box1 = self.Doc.addObject("Part::Box", "BoxDroppedTypes1")
        box1.Placement.Base = FreeCAD.Vector(0, 0, -5)
        box2 = self.Doc.addObject("Part::Box", "BoxDroppedTypes2")
        box2.Placement.Base = FreeCAD.Vector(20, 0, -5)
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SketchDroppedTypes")
        self.Doc.recompute()
        sketch.addExternal(box1.Name, "Face1", False, True)  # intersection
        sketch.addExternal(box2.Name, "Edge2", False, False)  # projection
        self.Doc.recompute()
        self.assertEqual(list(sketch.ExternalTypes), [1, 0])
        # the face no longer crosses the sketch plane: its intersection is empty
        box1.Placement.Base = FreeCAD.Vector(0, 0, 20)
        self.Doc.recompute()
        links = [(obj.Name, sub) for obj, subs in sketch.ExternalGeometry for sub in subs]
        self.assertEqual(links, [("BoxDroppedTypes2", "Edge2")])
        self.assertEqual(list(sketch.ExternalTypes), [0])

    def testSetDatumErrorMessages(self):
        # https://github.com/FreeCAD/FreeCAD/issues/26506
        sketch = self.Doc.addObject("Sketcher::SketchObject", "SetDatumMessages")
        sketch.addGeometry(Part.LineSegment(vec(0, 0), vec(10, 0)), False)
        sketch.addGeometry(Part.Circle(vec(30, 0), App.Vector(0, 0, 1), 5), False)
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        distance = sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        radius = sketch.addConstraint(Sketcher.Constraint("Radius", 1, 5.0))
        self.Doc.recompute()

        # A sketch with redundant constraints does not take a new datum, and this is not
        # reported as an error (https://github.com/FreeCAD/FreeCAD/issues/32264).
        sketch.setDatum(distance, App.Units.Quantity("20 mm"))
        self.assertAlmostEqual(sketch.getDatum(distance).Value, 10.0)

        # The checks on the value itself keep their own messages.
        with self.assertRaises(ValueError) as context:
            sketch.setDatum(radius, -1.0)
        self.assertIn("Negative datum values are not valid", str(context.exception))
        with self.assertRaises(ValueError) as context:
            sketch.setDatum(radius, 0.0)
        self.assertIn("Zero is not a valid datum", str(context.exception))
        with self.assertRaises(ValueError) as context:
            sketch.setDatum(42, 1.0)
        self.assertIn("Invalid constraint index", str(context.exception))

        # A positive radius on an over-constrained sketch used to be rejected
        # as "Negative datum values are not valid".
        sketch2 = self.Doc.addObject("Sketcher::SketchObject", "SetDatumOverconstrained")
        circle = sketch2.addGeometry(Part.Circle(vec(0, 0), App.Vector(0, 0, 1), 20), False)
        point = sketch2.addGeometry(Part.Point(vec(20, 0)), False)
        sketch2.addConstraint(Sketcher.Constraint("Coincident", circle, 3, -1, 1))
        sketch2.addConstraint(Sketcher.Constraint("DistanceX", -1, 1, point, 1, 20.0))
        sketch2.addConstraint(Sketcher.Constraint("DistanceY", -1, 1, point, 1, 0.0))
        sketch2.addConstraint(Sketcher.Constraint("PointOnObject", point, 1, circle))
        radius2 = sketch2.addConstraint(Sketcher.Constraint("Radius", circle, 20.0))
        self.Doc.recompute()
        with self.assertRaises(ValueError) as context:
            sketch2.setDatum(radius2, 5.0)
        message = str(context.exception)
        self.assertNotIn("Negative", message)
        self.assertIn("Cannot set the datum", message)

    def _checkEndpointAngleToBSpline(self, constraintType, curve, bsplineFirst):
        # A Tangent/Perpendicular between an end of a curve and an end of a B-spline must work
        # whichever of the two is given first.
        sketch = self.Doc.addObject("Sketcher::SketchObject", "EndpointAngleBSpline")
        if curve == "line":
            other = sketch.addGeometry(Part.LineSegment(vec(-8, 0), vec(-3, 2)))
        else:
            other = sketch.addGeometry(
                Part.ArcOfCircle(Part.Circle(vec(-6, 0), App.Vector(0, 0, 1), 3), 0.2, 1.4)
            )
        spline = Part.BSplineCurve()
        spline.buildFromPoles([vec(4, 3), vec(6, 6), vec(8, 2), vec(10, 5)], False, 3)
        bspline = sketch.addGeometry(spline)
        if bsplineFirst:
            sketch.addConstraint(Sketcher.Constraint(constraintType, bspline, 1, other, 2))
        else:
            sketch.addConstraint(Sketcher.Constraint(constraintType, other, 2, bspline, 1))
        self.assertSuccessfulSolve(sketch)
        self.assertEqual(sketch.ConflictingConstraints, [])
        self.assertVectorAlmostEqual(sketch.getPoint(other, 2), sketch.getPoint(bspline, 1))
        otherEdge = sketch.Geometry[other].toShape()
        splineEdge = sketch.Geometry[bspline].toShape()
        t1 = otherEdge.tangentAt(otherEdge.LastParameter)
        t2 = splineEdge.tangentAt(splineEdge.FirstParameter)
        if constraintType == "Tangent":
            self.assertAlmostEqual(t1.cross(t2).Length, 0.0, places=6)
        else:
            self.assertAlmostEqual(t1.dot(t2), 0.0, places=6)

    def testEndpointTangentLineToBSpline(self):
        self._checkEndpointAngleToBSpline("Tangent", "line", bsplineFirst=False)

    def testEndpointTangentArcToBSpline(self):
        self._checkEndpointAngleToBSpline("Tangent", "arc", bsplineFirst=False)

    def testEndpointPerpendicularLineToBSpline(self):
        self._checkEndpointAngleToBSpline("Perpendicular", "line", bsplineFirst=False)

    def testEndpointTangentBSplineToLine(self):
        self._checkEndpointAngleToBSpline("Tangent", "line", bsplineFirst=True)

    def testEndpointTangentBSplineToArc(self):
        self._checkEndpointAngleToBSpline("Tangent", "arc", bsplineFirst=True)

    def assertSuccessfulSolve(self, sketch, msg=None):
        status = sketch.solve()
        # TODO: can we get the solver's messages somehow to improve the message?
        self.assertTrue(status == 0, msg=msg or "solver didn't converge")

    def assertVectorAlmostEqual(self, actual, expected, msg=None):
        for axis in ("x", "y", "z"):
            self.assertAlmostEqual(
                getattr(actual, axis),
                getattr(expected, axis),
                delta=Precision.confusion(),
                msg=msg or "expected %s but got %s" % (expected, actual),
            )

    def assertShapeDistance(self, shape1, shape2, expected_distance, msg=None):
        distance, _, _ = shape1.distToShape(shape2)
        self.assertAlmostEqual(
            distance,
            expected_distance,
            delta=Precision.confusion(),
            msg=msg or "The given shapes are not spaced by the expected distance.",
        )

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument("SketchSolverTest")
        # print ("omit closing document for debugging")

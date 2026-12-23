// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <numbers>

#include <BRepAdaptor_Surface.hxx>
#include <BRepAlgoAPI_BuilderAlgo.hxx>
#include <BRepAlgoAPI_Fuse.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepGProp.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <BRepPrimAPI_MakeCylinder.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <GProp_GProps.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_Curve.hxx>
#include <Precision.hxx>
#include <TColStd_Array1OfInteger.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <TColgp_Array1OfPnt.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Edge.hxx>
#include <gp.hxx>
#include <gp_Ax2.hxx>
#include <gp_Pnt.hxx>
#include <gp_Pnt2d.hxx>

#include <Mod/Part/App/modelRefine.h>

namespace
{

double volumeOf(const TopoDS_Shape& shape)
{
    GProp_GProps props;
    BRepGProp::VolumeProperties(shape, props);
    return props.Mass();
}

TopoDS_Shape refine(const TopoDS_Shape& shape)
{
    Part::BRepBuilderAPI_RefineModel mkRefine(shape);
    return mkRefine.Shape();
}

/// A cylinder fused with a box flush to its top, so refine has a coplanar pair to merge.
///
/// Without a merge FaceUniter::process returns before it ever reaches BRepLib_FuseEdges,
/// and nothing below can happen.
TopoDS_Shape cylinderWithCoplanarBox()
{
    const TopoDS_Shape cylinder = BRepPrimAPI_MakeCylinder(5.0, 10.0).Shape();
    const TopoDS_Shape box = BRepPrimAPI_MakeBox(gp_Pnt(-3.0, 3.0, 6.0), 6.0, 5.0, 4.0).Shape();
    return BRepAlgoAPI_Fuse(cylinder, box).Shape();
}

/// <shape> with <point> imprinted onto it, splitting whichever edge it lands on.
TopoDS_Shape imprintVertex(const TopoDS_Shape& shape, const gp_Pnt& point)
{
    TopTools_ListOfShape arguments;
    arguments.Append(shape);
    arguments.Append(BRepBuilderAPI_MakeVertex(point).Shape());

    BRepAlgoAPI_BuilderAlgo builder;
    builder.SetArguments(arguments);
    builder.SetNonDestructive(Standard_True);
    builder.Build();

    for (TopExp_Explorer xp(builder.Shape(), TopAbs_SOLID); xp.More(); xp.Next()) {
        return xp.Current();
    }
    return {};
}

/// Half a cylinder made of two parts, one on top of the other. A straight edge at (<radius>, 0)
/// is a B-spline whose points are not all at the same distance from the axis, like in an
/// approximation.
TopoDS_Shape halfCylinderWithSplineEdge(double radius, double height)
{
    const gp_Ax2 lower(gp_Pnt(0.0, 0.0, 0.0), gp::DZ(), gp::DX());
    const gp_Ax2 upper(gp_Pnt(0.0, 0.0, height), gp::DZ(), gp::DX());
    const TopoDS_Shape shape
        = BRepAlgoAPI_Fuse(
              BRepPrimAPI_MakeCylinder(lower, radius, height, std::numbers::pi).Shape(),
              BRepPrimAPI_MakeCylinder(upper, radius, height, std::numbers::pi).Shape()
        )
              .Shape();

    constexpr int numPoles = 11;
    constexpr double deviation = 1e-9;
    for (TopExp_Explorer xp(shape, TopAbs_EDGE); xp.More(); xp.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(xp.Current());
        double first {};
        double last {};
        const Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, first, last);
        if (curve.IsNull()) {
            continue;
        }
        const gp_Pnt start = curve->Value(first);
        const gp_Pnt end = curve->Value(last);
        const gp_Pnt2d corner(radius, 0.0);
        if (corner.Distance(gp_Pnt2d(start.X(), start.Y())) > Precision::Confusion()
            || corner.Distance(gp_Pnt2d(end.X(), end.Y())) > Precision::Confusion()) {
            continue;
        }

        TColgp_Array1OfPnt poles(1, numPoles);
        TColStd_Array1OfReal knots(1, numPoles);
        TColStd_Array1OfInteger multiplicities(1, numPoles);
        multiplicities.Init(1);
        multiplicities.SetValue(1, 2);
        multiplicities.SetValue(numPoles, 2);
        for (int i = 1; i <= numPoles; ++i) {
            const double t = static_cast<double>(i - 1) / (numPoles - 1);
            const double x = i % 2 == 0 ? radius + deviation : radius;
            poles.SetValue(i, gp_Pnt(x, 0.0, start.Z() + t * (end.Z() - start.Z())));
            knots.SetValue(i, first + t * (last - first));
        }
        // Only the 3D curve changes, the vertices and the curves on the faces stay
        const Handle(Geom_Curve) spline = new Geom_BSplineCurve(poles, knots, multiplicities, 1);
        BRep_Builder().UpdateEdge(edge, spline, Precision::Confusion());
        return shape;
    }
    return {};
}

int countCylindricalFaces(const TopoDS_Shape& shape)
{
    int count = 0;
    for (TopExp_Explorer xp(shape, TopAbs_FACE); xp.More(); xp.Next()) {
        if (BRepAdaptor_Surface(TopoDS::Face(xp.Current())).GetType() == GeomAbs_Cylinder) {
            ++count;
        }
    }
    return count;
}

}  // namespace

class ModelRefineTest: public ::testing::Test
{
protected:
    /// The cylinder's seam runs up +X at y = 0, so this point lands on it two thirds up.
    /// The vertex subdivides the seam while belonging to nothing else - 2 edges, 1 face.
    static constexpr double seamX = 5.0;
    static constexpr double seamZ = 6.0;
};

TEST_F(ModelRefineTest, testRefineKeepsASolidValidWhenAVertexSplitsASeam)
{
    // Arrange
    const TopoDS_Shape solid = imprintVertex(cylinderWithCoplanarBox(), gp_Pnt(seamX, 0.0, seamZ));
    ASSERT_FALSE(solid.IsNull());
    ASSERT_TRUE(BRepCheck_Analyzer(solid).IsValid());

    // Act
    const TopoDS_Shape refined = refine(solid);

    // Assert - BRepLib_FuseEdges rejoins the two seam halves into one edge, but the face
    // walks its seam twice and needs a pcurve for each pass
    EXPECT_TRUE(BRepCheck_Analyzer(refined).IsValid());
}

TEST_F(ModelRefineTest, testRefinePreservesVolumeWhenAVertexSplitsASeam)
{
    // Refine only merges faces lying on the same surface, so volume is an invariant.
    const TopoDS_Shape solid = imprintVertex(cylinderWithCoplanarBox(), gp_Pnt(seamX, 0.0, seamZ));
    ASSERT_FALSE(solid.IsNull());

    EXPECT_NEAR(volumeOf(refine(solid)), volumeOf(solid), 1e-6);
}

TEST_F(ModelRefineTest, testRefineLeavesNoEmptyFaceWhenAVertexSplitsASeam)
{
    const TopoDS_Shape solid = imprintVertex(cylinderWithCoplanarBox(), gp_Pnt(seamX, 0.0, seamZ));
    ASSERT_FALSE(solid.IsNull());

    for (TopExp_Explorer xp(refine(solid), TopAbs_FACE); xp.More(); xp.Next()) {
        GProp_GProps props;
        BRepGProp::SurfaceProperties(xp.Current(), props);
        EXPECT_GT(props.Mass(), 0.0);
    }
}

TEST_F(ModelRefineTest, testRefineIsUnharmedByAVertexOffTheSeam)
{
    // The control: same construction, same imprint, only the angle differs. It is what
    // makes the tests above point at the seam rather than at imprinting in general.
    const TopoDS_Shape solid = imprintVertex(cylinderWithCoplanarBox(), gp_Pnt(0.0, seamX, seamZ));
    ASSERT_FALSE(solid.IsNull());

    const TopoDS_Shape refined = refine(solid);

    EXPECT_TRUE(BRepCheck_Analyzer(refined).IsValid());
    EXPECT_NEAR(volumeOf(refined), volumeOf(solid), 1e-6);
}

TEST_F(ModelRefineTest, testRefineMergesCylinderFacesWithAStraightSplineEdge)
{
    // https://github.com/FreeCAD/FreeCAD/issues/26815
    const TopoDS_Shape shape = halfCylinderWithSplineEdge(5.0, 10.0);
    ASSERT_FALSE(shape.IsNull());
    ASSERT_TRUE(BRepCheck_Analyzer(shape).IsValid());
    ASSERT_EQ(countCylindricalFaces(shape), 2);

    TopoDS_Shape refined;
    ASSERT_NO_THROW(refined = refine(shape));

    EXPECT_EQ(countCylindricalFaces(refined), 1);
    EXPECT_TRUE(BRepCheck_Analyzer(refined).IsValid());
    EXPECT_NEAR(volumeOf(refined), volumeOf(shape), 1e-4);
}

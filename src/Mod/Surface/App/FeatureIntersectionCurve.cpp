// SPDX-License-Identifier: LGPL-2.1-or-later

#include <algorithm>
#include <cstring>

#include <BRepAlgoAPI_Section.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepLib_FindSurface.hxx>
#include <Bnd_Box.hxx>
#include <Geom_Plane.hxx>
#include <IntAna_QuadQuadGeo.hxx>
#include <Precision.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <gp_Pln.hxx>
#include <gp_Trsf.hxx>

#include <Base/Exception.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/TopoShapeOpCode.h>

#include "FeatureIntersectionCurve.h"
#include "GroupLocations.h"

using namespace Surface;

PROPERTY_SOURCE(Surface::IntersectionCurve, Part::Feature)

IntersectionCurve::IntersectionCurve()
{
    ADD_PROPERTY_TYPE(Curve1, (nullptr), "Intersection", App::Prop_None, "First shape or subelement");
    ADD_PROPERTY_TYPE(Curve2, (nullptr), "Intersection", App::Prop_None, "Second shape or subelement");
    ADD_PROPERTY_TYPE(
        Mode,
        (0L),
        "Intersection",
        App::Prop_None,
        "Automatic extrudes two whole curve profiles and otherwise intersects shapes directly; "
        "Direct intersects the input geometry; ExtrudedProfiles extrudes two curve profiles"
    );
    static const char* modes[] = {"Automatic", "Direct", "ExtrudedProfiles", nullptr};
    Mode.setEnums(modes);
    ADD_PROPERTY_TYPE(
        Direction1,
        (0.0, 0.0, 0.0),
        "Intersection",
        App::Prop_None,
        "First extrusion direction in the coordinates of the Part or Body containing this curve, "
        "or in document coordinates without one; zero uses the profile normal"
    );
    ADD_PROPERTY_TYPE(
        Direction2,
        (0.0, 0.0, 0.0),
        "Intersection",
        App::Prop_None,
        "Second extrusion direction in the coordinates of the Part or Body containing this curve, "
        "or in document coordinates without one; zero uses the profile normal"
    );
    Curve1.setScope(App::LinkScope::Global);
    Curve2.setScope(App::LinkScope::Global);
    ADD_PROPERTY_TYPE(
        InputGroupPlacements,
        (Base::Placement()),
        "Intersection",
        App::PropertyType(App::Prop_Output | App::Prop_Hidden | App::Prop_ReadOnly),
        "Placements of the groups of the inputs at the last calculation"
    );
    InputGroupPlacements.setValues(std::vector<Base::Placement>());
}

short IntersectionCurve::mustExecute() const
{
    if (Curve1.isTouched() || Curve2.isTouched() || Mode.isTouched() || Direction1.isTouched()
        || Direction2.isTouched()
        || haveGroupsMoved(
            this,
            {Curve1.getValue(), Curve2.getValue()},
            InputGroupPlacements.getValues()
        )) {
        return 1;
    }
    return Part::Feature::mustExecute();
}

void IntersectionCurve::handleChangedPropertyType(
    Base::XMLReader& reader,
    const char* typeName,
    App::Property* prop
)
{
    if ((prop == &Curve1 || prop == &Curve2) && std::strcmp(typeName, "App::PropertyLink") == 0) {
        App::PropertyLink oldLink;
        oldLink.setContainer(this);
        oldLink.Restore(reader);
        static_cast<App::PropertyLinkSub*>(prop)->setValue(oldLink.getValue());
    }
    else {
        Part::Feature::handleChangedPropertyType(reader, typeName, prop);
    }
}

namespace
{
const char* subName(const App::PropertyLinkSub& link)
{
    const auto& subs = link.getSubValues();
    if (subs.size() > 1) {
        throw Base::ValueError("Each input must reference one whole shape or one subelement.");
    }
    return subs.empty() ? nullptr : subs.front().c_str();
}

Part::TopoShape inputShape(const App::PropertyLinkSub& link, const TopLoc_Location& location)
{
    auto shape = Part::Feature::getTopoShape(
        link.getValue(),
        Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
            | Part::ShapeOption::NeedSubElement | Part::ShapeOption::DontSimplifyCompound,
        subName(link)
    );
    if (shape.isNull()
        || (!shape.hasSubShape(TopAbs_VERTEX) && !shape.hasSubShape(TopAbs_EDGE)
            && !shape.hasSubShape(TopAbs_FACE))) {
        throw Base::ValueError("Select nonempty shapes or subelements.");
    }
    shape.move(location);
    return shape;
}

bool isProfile(const Part::TopoShape& shape)
{
    return shape.hasSubShape(TopAbs_EDGE) && shape.hasSubShape(TopAbs_VERTEX)
        && !shape.hasSubShape(TopAbs_FACE);
}

bool unboundedPlane(const Part::TopoShape& shape, gp_Pln& plane)
{
    if (shape.getShape().ShapeType() != TopAbs_FACE) {
        return false;
    }
    BRepAdaptor_Surface surface(TopoDS::Face(shape.getShape()));
    if (surface.GetType() != GeomAbs_Plane || !Precision::IsInfinite(surface.FirstUParameter())
        || !Precision::IsInfinite(surface.LastUParameter())
        || !Precision::IsInfinite(surface.FirstVParameter())
        || !Precision::IsInfinite(surface.LastVParameter())) {
        return false;
    }
    plane = surface.Plane();
    return true;
}

gp_Vec extrusionDirection(
    const App::PropertyLinkSub& link,
    const TopLoc_Location& location,
    const Part::TopoShape& profile,
    const App::PropertyVector& property
)
{
    auto direction = property.getValue();
    if (direction.Length() <= Precision::Confusion()) {
        Base::Matrix4D matrix;
        App::DocumentObject* owner = nullptr;
        Part::Feature::getShape(
            link.getValue(),
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
                | Part::ShapeOption::NeedSubElement,
            subName(link),
            &matrix,
            &owner
        );
        if (owner && owner->isDerivedFrom<Part::Part2DObject>()) {
            Base::Rotation(matrix).multVec(Base::Vector3d(0, 0, 1), direction);
            // The matrix has the placement of the object only, the profile is already moved.
            const auto normal = gp_Vec(direction.x, direction.y, direction.z)
                                    .Transformed(location.Transformation());
            direction = Base::Vector3d(normal.X(), normal.Y(), normal.Z());
        }
        else {
            BRepLib_FindSurface plane(profile.getShape(), -1, true);
            if (!plane.Found()) {
                throw Base::ValueError(
                    "Cannot determine an extrusion direction; set Direction1 or Direction2."
                );
            }
            // A plane reused from the edges' curves on surface is given without its location.
            const auto normal = Handle(Geom_Plane)::DownCast(plane.Surface())
                                    ->Pln()
                                    .Axis()
                                    .Direction()
                                    .Transformed(plane.Location().Transformation());
            direction = Base::Vector3d(normal.X(), normal.Y(), normal.Z());
        }
    }
    gp_Vec result(direction.x, direction.y, direction.z);
    if (result.Magnitude() <= Precision::Confusion()) {
        throw Base::ValueError(
            "Cannot determine an extrusion direction; set Direction1 or Direction2."
        );
    }
    return result.Normalized();
}

Part::TopoShape extrude(const Part::TopoShape& profile, const gp_Vec& direction, double extent)
{
    gp_Trsf shift;
    shift.SetTranslation(direction * -extent);
    Part::TopoShape shifted;
    shifted.makeElementTransform(profile, shift);
    return shifted.makeElementPrism(direction * (extent + extent));
}

bool isWholeObject(const App::PropertyLinkSub& link)
{
    const char* name = subName(link);
    return !name || !*name;
}

// Replace both profiles by extrusions long enough to contain their whole intersection.
void extrudeProfiles(
    Part::TopoShape& first,
    const gp_Vec& direction1,
    Part::TopoShape& second,
    const gp_Vec& direction2
)
{
    const double sine = direction1.Crossed(direction2).Magnitude();
    if (sine <= Precision::Angular()) {
        throw Base::ValueError("The extrusion directions must not be parallel.");
    }
    Bnd_Box bounds;
    BRepBndLib::Add(first.getShape(), bounds);
    BRepBndLib::Add(second.getShape(), bounds);
    // For p + t*d1 = q + u*d2, |t| and |u| <= |q-p| / sin(angle).
    constexpr double toleranceMargin = 10.0;
    const double extent = (std::max(bounds.CornerMin().Distance(bounds.CornerMax()), 1.0) / sine)
        + (toleranceMargin * Precision::Confusion());
    first = extrude(first, direction1, extent);
    second = extrude(second, direction2, extent);
}

Part::TopoShape intersect(const Part::TopoShape& first, const Part::TopoShape& second)
{
    Part::TopoShape result;
    gp_Pln plane1, plane2;
    if (unboundedPlane(first, plane1) && unboundedPlane(second, plane2)) {
        // The Boolean section algorithm can return an empty result for two infinite faces.
        IntAna_QuadQuadGeo intersection(plane1, plane2, Precision::Angular(), Precision::Confusion());
        if (!intersection.IsDone() || intersection.TypeInter() != IntAna_Line) {
            throw Base::ValueError("The planes do not intersect in a unique line.");
        }
        BRepBuilderAPI_MakeEdge edge(intersection.Line(1));
        result.makeElementShape(edge, {first, second}, Part::OpCodes::Section);
    }
    else {
        BRepAlgoAPI_Section section;
        section.Init1(first.getShape());
        section.Init2(second.getShape());
        section.Approximation(true);
        section.Build();
        if (!section.IsDone()) {
            throw Base::ValueError("The intersection calculation failed.");
        }
        result.makeElementShape(section, {first, second}, Part::OpCodes::Section);
    }
    if (!result.hasSubShape(TopAbs_VERTEX) && !result.hasSubShape(TopAbs_EDGE)) {
        throw Base::ValueError("The inputs do not intersect.");
    }
    return result;
}

// Join the intersection edges into wires, keeping disconnected wires and isolated points.
Part::TopoShape joinIntersection(const Part::TopoShape& result)
{
    // Unbounded plane intersections have no endpoint vertices and cannot be joined into wires.
    const auto edges = result.getSubTopoShapes(TopAbs_EDGE);
    const bool boundedEdges = std::all_of(edges.begin(), edges.end(), [](const auto& edge) {
        return edge.hasSubShape(TopAbs_VERTEX);
    });
    if (edges.empty() || !boundedEdges) {
        return result;
    }
    std::vector<Part::TopoShape> pieces {result.makeElementWires()};
    for (TopExp_Explorer vertex(result.getShape(), TopAbs_VERTEX, TopAbs_EDGE); vertex.More();
         vertex.Next()) {
        pieces.push_back(result.getSubTopoShape(TopAbs_VERTEX, result.findShape(vertex.Current())));
    }
    if (pieces.size() == 1) {
        return pieces.front();
    }
    Part::TopoShape compound;
    compound.makeElementCompound(pieces);
    return compound;
}
}  // namespace

App::DocumentObjectExecReturn* IntersectionCurve::execute()
{
    // Clear a previous result so a failed recompute cannot display an obsolete curve.
    Shape.setValue(TopoDS_Shape());
    try {
        if (!Curve1.getValue() || !Curve2.getValue()) {
            throw Base::ValueError("Two shapes or subelements are required.");
        }
        InputGroupPlacements.setValues(
            groupPlacements(this, {Curve1.getValue(), Curve2.getValue()})
        );
        GroupLocations locations(this);
        const auto location1 = locations.of(Curve1.getValue());
        const auto location2 = locations.of(Curve2.getValue());
        auto first = inputShape(Curve1, location1);
        auto second = inputShape(Curve2, location2);
        if (first.getShape().IsSame(second.getShape())) {
            throw Base::ValueError("Two different shapes or subelements are required.");
        }
        const bool profiles = isProfile(first) && isProfile(second);
        if (Mode.getValue() == 2 && !profiles) {
            throw Base::ValueError("ExtrudedProfiles requires two curves containing no faces.");
        }
        const bool wholeProfiles = profiles && isWholeObject(Curve1) && isWholeObject(Curve2);
        if ((Mode.getValue() == 0 && wholeProfiles) || Mode.getValue() == 2) {
            extrudeProfiles(
                first,
                extrusionDirection(Curve1, location1, first, Direction1),
                second,
                extrusionDirection(Curve2, location2, second, Direction2)
            );
        }
        Shape.setValue(joinIntersection(intersect(first, second)));
        return StdReturn;
    }
    catch (const Standard_Failure& error) {
        return new App::DocumentObjectExecReturn(error.GetMessageString());
    }
    catch (const Base::Exception& error) {
        return new App::DocumentObjectExecReturn(error.what());
    }
}

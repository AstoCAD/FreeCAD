// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2002 Jürgen Riegel <juergen.riegel@web.de>              *
 *   Copyright (c) 2013 Luke Parry <l.parry@warwick.ac.uk>                 *
 *   Copyright (c) 2016 WandererFan <wandererfan@gmail.com>                *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/

//===========================================================================
// DrawViewPart overview
//===========================================================================
//
// 1) get the shapes from the source objects
// 2) center, scale and rotate the shapes
// 3) project the shape using the OCC HLR algorithms
// 4) add cosmetic and other objects that don't participate in hlr
// 5) find the closed regions (faces) in the edges returned by hlr
// everything else is mostly providing services to other objects, such as the
// actual drawing routines in Gui


#include <algorithm>
#include <limits>
#include <vector>

#include <BOPAlgo_Builder.hxx>
#include <BRepAlgo_NormalProjection.hxx>
#include <BRepAlgoAPI_Cut.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepBndLib.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBuilderAPI_Copy.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeWire.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRepTools.hxx>
#include <BRepTools_WireExplorer.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BRepPrimAPI_MakeHalfSpace.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <Bnd_Box.hxx>
#include <HLRAlgo_Projector.hxx>
#include <QtConcurrentRun>
#include <ShapeAnalysis.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Shape.hxx>
#include <TopoDS_Vertex.hxx>
#include <TopoDS_Wire.hxx>
#include <gp_Ax2.hxx>
#include <gp_Ax3.hxx>
#include <gp_Dir.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt.hxx>
#include <gp_Vec.hxx>
#include <Geom_BSplineCurve.hxx>
#include <GeomAPI_Interpolate.hxx>
#include <GeomAbs_SurfaceType.hxx>
#include <Precision.hxx>
#include <Standard_Failure.hxx>
#include <TColgp_HArray1OfPnt.hxx>
#include <sstream>
#include <cstring>


#include <App/Document.h>
#include <Base/BoundBox.h>
#include <Base/Console.h>
#include <Base/Converter.h>
#include <Base/Exception.h>
#include <Base/Parameter.h>
#include <Base/Tools.h>
#include <Mod/Part/App/PartPyCXX.h>
#include <Mod/Part/App/TopoShape.h>

#include "Cosmetic.h"
#include "CenterLine.h"
#include "DrawGeomHatch.h"
#include "DrawHatch.h"
#include "DrawPage.h"
#include "DrawProjectSplit.h"
#include "DrawUtil.h"
#include "DrawViewBalloon.h"
#include "DrawViewDetail.h"
#include "DrawViewDimension.h"
#include <App/FeaturePythonPyImp.h>
#include "DrawViewPart.h"
#include "DrawViewBreak.h"
#include "DrawViewBrokenOutSection.h"
#include "DrawViewPartPy.h"// generated from DrawViewPartPy.xml
#include "DrawViewSection.h"
#include "EdgeWalker.h"
#include "Geometry.h"
#include "GeometryObject.h"
#include "ShapeExtractor.h"
#include "Preferences.h"
#include "ShapeUtils.h"

using namespace TechDraw;
using DU = DrawUtil;

PROPERTY_SOURCE_WITH_EXTENSIONS(TechDraw::DrawViewPart, TechDraw::DrawView)

const char* DrawViewPart::DisplayStyleEnums[] = {
    "All Edges",
    "Hidden Edges",
    "Visible Edges",
    "Shaded with Edges",
    "Shaded",
    nullptr
};

namespace
{

constexpr double defaultBreakGap = 10.0;

struct ViewBreakDefinition
{
    DrawViewBreak* object{nullptr};
    Base::Vector3d first;
    Base::Vector3d second;
    Base::Vector3d direction;
    double low{0.0};
    double high{0.0};
    double gap{defaultBreakGap};
    DrawViewPart::BreakType type{DrawViewPart::BreakType::ZIGZAG};
};

std::vector<ViewBreakDefinition> viewBreakDefinitions(const DrawViewPart& view)
{
    std::vector<ViewBreakDefinition> result;
    if (!view.supportsViewBreaks()) {
        return result;
    }
    const auto& objects = view.Breaks.getValues();
    result.reserve(objects.size());
    for (auto* object : objects) {
        auto* viewBreak = freecad_cast<DrawViewBreak*>(object);
        if (!viewBreak || viewBreak->Suppressed.getValue()) {
            continue;
        }
        ViewBreakDefinition item;
        item.object = viewBreak;
        item.first = viewBreak->StartPoint.getValue();
        item.second = viewBreak->EndPoint.getValue();
        item.direction = viewBreak->Direction.getValue();
        if (item.direction.Sqr() <= std::numeric_limits<double>::epsilon()) {
            continue;
        }
        item.direction.Normalize();
        const double firstLimit = item.first.Dot(item.direction);
        const double secondLimit = item.second.Dot(item.direction);
        item.low = std::min(firstLimit, secondLimit);
        item.high = std::max(firstLimit, secondLimit);
        if (item.high - item.low <= EWTOLERANCE) {
            continue;
        }
        item.gap = std::max(0.0, viewBreak->Gap.getValue());
        const long type = viewBreak->BreakType.getValue();
        if (type >= static_cast<long>(DrawViewPart::BreakType::NONE)
            && type <= static_cast<long>(DrawViewPart::BreakType::SINUSOID)) {
            item.type = static_cast<DrawViewPart::BreakType>(type);
        }
        result.push_back(item);
    }
    return result;
}

TopoDS_Shape makeHalfSpace(const Base::Vector3d& planePoint,
                           const Base::Vector3d& planeNormal,
                           const Base::Vector3d& pointInSpace)
{
    gp_Pln plane(Base::convertTo<gp_Pnt>(planePoint),
                 Base::convertTo<gp_Dir>(planeNormal));
    BRepBuilderAPI_MakeFace face(plane);
    BRepPrimAPI_MakeHalfSpace halfSpace(
        face.Face(), Base::convertTo<gp_Pnt>(pointInSpace));
    return halfSpace.Solid();
}

TopoDS_Shape applyCut(const TopoDS_Shape& input,
                      const ViewBreakDefinition& item)
{
    const Base::Vector3d lowPoint =
        item.first.Dot(item.direction) <= item.second.Dot(item.direction)
        ? item.first : item.second;
    const Base::Vector3d highPoint =
        item.first.Dot(item.direction) <= item.second.Dot(item.direction)
        ? item.second : item.first;
    const Base::Vector3d insideHigh =
        lowPoint + item.direction * ((item.high - item.low) * 0.5);
    const Base::Vector3d insideLow =
        highPoint - item.direction * ((item.high - item.low) * 0.5);

    BRepAlgoAPI_Cut lowCut(
        input, makeHalfSpace(lowPoint, item.direction, insideHigh));
    if (!lowCut.IsDone() || lowCut.Shape().IsNull()) {
        return {};
    }
    BRepAlgoAPI_Cut highCut(
        input, makeHalfSpace(highPoint, item.direction * -1.0, insideLow));
    if (!highCut.IsDone() || highCut.Shape().IsNull()) {
        return {};
    }

    BRep_Builder builder;
    TopoDS_Compound result;
    builder.MakeCompound(result);
    builder.Add(result, lowCut.Shape());
    builder.Add(result, highCut.Shape());
    return result;
}

void appendPieces(const TopoDS_Shape& shape,
                  TopAbs_ShapeEnum wanted,
                  TopAbs_ShapeEnum avoid,
                  std::vector<TopoDS_Shape>& result)
{
    TopExp_Explorer explorer(shape, wanted, avoid);
    for (; explorer.More(); explorer.Next()) {
        result.push_back(explorer.Current());
    }
}

std::vector<TopoDS_Shape> breakPieces(const TopoDS_Shape& shape)
{
    std::vector<TopoDS_Shape> result;
    appendPieces(shape, TopAbs_SOLID, TopAbs_SHAPE, result);
    appendPieces(shape, TopAbs_SHELL, TopAbs_SOLID, result);
    appendPieces(shape, TopAbs_FACE, TopAbs_SHELL, result);
    appendPieces(shape, TopAbs_WIRE, TopAbs_FACE, result);
    appendPieces(shape, TopAbs_EDGE, TopAbs_WIRE, result);
    return result;
}

std::pair<double, double> limitsAlong(const TopoDS_Shape& shape,
                                      const Base::Vector3d& direction)
{
    double low = std::numeric_limits<double>::max();
    double high = std::numeric_limits<double>::lowest();
    TopExp_Explorer vertices(shape, TopAbs_VERTEX);
    for (; vertices.More(); vertices.Next()) {
        const gp_Pnt point = BRep_Tool::Pnt(TopoDS::Vertex(vertices.Current()));
        const double value =
            Base::convertTo<Base::Vector3d>(point).Dot(direction);
        low = std::min(low, value);
        high = std::max(high, value);
    }
    return {low, high};
}

//! the extent of shape along direction, taken from its geometry rather than from
//! its vertices: a curved face can reach beyond every vertex, as the front of a
//! cylinder seen from its side or of a sphere does
std::pair<double, double> extentAlong(const TopoDS_Shape& shape,
                                      const Base::Vector3d& direction)
{
    gp_Trsf toDirectionAxes;
    toDirectionAxes.SetTransformation(
        gp_Ax3(gp_Pnt(0.0, 0.0, 0.0), Base::convertTo<gp_Dir>(direction)));
    const TopoDS_Shape moved =
        BRepBuilderAPI_Transform(shape, toDirectionAxes, false).Shape();

    Bnd_Box box;
    box.SetGap(0.0);
    constexpr bool useTriangulation{false};
    BRepBndLib::AddOptimal(moved, box, useTriangulation, false);
    if (box.IsVoid()) {
        return {std::numeric_limits<double>::max(), std::numeric_limits<double>::lowest()};
    }
    double xMin = 0.0;
    double yMin = 0.0;
    double zMin = 0.0;
    double xMax = 0.0;
    double yMax = 0.0;
    double zMax = 0.0;
    box.Get(xMin, yMin, zMin, xMax, yMax, zMax);
    return {zMin, zMax};
}

Base::Vector3d breakShift(const Base::Vector3d& point,
                          const std::vector<ViewBreakDefinition>& breaks)
{
    Base::Vector3d result;
    for (const auto& item : breaks) {
        const double removed = item.high - item.low;
        const double netRemoved = removed - item.gap;
        const double coordinate = point.Dot(item.direction);
        double factor = 0.0;
        if (coordinate <= item.low) {
            factor = 1.0;
        }
        else if (coordinate < item.high) {
            factor = (item.high - coordinate) / removed;
        }
        result += item.direction * (netRemoved * factor);
    }
    return result;
}

//! the shift along item.direction that breakShift gives to a point for this break, from the
//! point's coordinate along item.direction once shifted: the exact inverse of one break
double inverseBreakShift(double shiftedCoordinate, const ViewBreakDefinition& item)
{
    const double removed = item.high - item.low;
    const double netRemoved = removed - item.gap;
    // without a gap both ends are drawn at one place: it is the high end, whatever the rounding
    const double seam = item.gap > Precision::Confusion() ? 0.0 : Precision::Confusion();
    if (shiftedCoordinate >= item.high - seam) {
        // at or beyond the high end: not moved
        return 0.0;
    }
    if (shiftedCoordinate <= item.high - item.gap) {
        // at or before the low end: moved by the whole net removed length
        return netRemoved;
    }
    // inside the gap (so the gap is not null): the removed length is spread over the gap
    const double coordinate =
        item.high + (shiftedCoordinate - item.high) * removed / item.gap;
    return shiftedCoordinate - coordinate;
}

//! Names of the objects of type T that the link list `links` of `view` lists and that belong to
//! the view alone: objects of the view's document that no other view lists in its own `links`
//! (a view pasted without its dependencies shares them).
template<typename T>
std::vector<std::string> objectsOwnedByView(const DrawViewPart& view,
                                            App::PropertyLinkList DrawViewPart::*links)
{
    std::vector<std::string> names;
    for (auto* object : (view.*links).getValues()) {
        auto* owned = freecad_cast<T*>(object);
        if (!owned || !owned->isAttachedToDocument()
            || owned->getDocument() != view.getDocument()) {
            continue;
        }
        const auto listedByOtherView = [&view, links, object](App::DocumentObject* user) {
            auto* other = freecad_cast<DrawViewPart*>(user);
            if (!other || other == &view) {
                return false;
            }
            const auto& otherLinks = (other->*links).getValues();
            return std::ranges::find(otherLinks, object) != otherLinks.end();
        };
        if (!std::ranges::any_of(owned->getInList(), listedByOtherView)) {
            names.emplace_back(owned->getNameInDocument());
        }
    }
    return names;
}

} // namespace

DrawViewPart::DrawViewPart()
    : geometryObject(nullptr),
      m_tempGeometryObject(nullptr),
      m_handleFaces(false),
      nowUnsetting(false),
      m_waitingForFaces(false),
      m_waitingForHlr(false)
{
    static const char* group = "Projection";
    static const char* sgroup = "HLR Parameters";
    static const char* breakGroup = "Broken View";

    CosmeticExtension::initExtension(this);

    //properties that affect Geometry
    ADD_PROPERTY_TYPE(Source, (nullptr), group, App::Prop_None, "3D Shape to view");
    Source.setScope(App::LinkScope::Global);
    Source.setAllowExternal(true);
    ADD_PROPERTY_TYPE(XSource, (nullptr), group, App::Prop_None, "External 3D Shape to view");

    ADD_PROPERTY_TYPE(Direction, (0.0, -1.0, 0.0), group, App::Prop_None,
                      "Projection Plane normal. View direction for the projection plane");
    ADD_PROPERTY_TYPE(XDirection, (1.0, 0.0, 0.0), group, App::Prop_None,
                      "Projection Plane X Axis in R3. Rotates/Mirrors View");
    ADD_PROPERTY_TYPE(Perspective, (false), group, App::Prop_None,
                      "Perspective(true) or Orthographic(false) projection");
    ADD_PROPERTY_TYPE(Focus, (Preferences::getPreferenceGroup("General")->GetFloat("FocusDistance", 100.0)),
                    group, App::Prop_None, "Perspective view focus distance");

    //properties that control HLR algo
    ADD_PROPERTY_TYPE(CoarseView, (Preferences::getPreferenceGroup("General")->GetBool("CoarseView", false)),
        sgroup, App::Prop_None, "Coarse View on/off");
    ADD_PROPERTY_TYPE(SmoothVisible, (Preferences::getPreferenceGroup("HLR")->GetBool("SmoothViz", true)),
        sgroup, App::Prop_None, "Show Visible Smooth lines");
    ADD_PROPERTY_TYPE(SeamVisible, (Preferences::getPreferenceGroup("HLR")->GetBool("SeamViz", false)),
        sgroup, App::Prop_None,
                      "Show Visible Seam lines");
    ADD_PROPERTY_TYPE(IsoVisible, (Preferences::getPreferenceGroup("HLR")->GetBool("IsoViz", false)),
        sgroup, App::Prop_None, "Show Visible Iso u, v lines");
    ADD_PROPERTY_TYPE(HardHidden, (Preferences::getPreferenceGroup("HLR")->GetBool("HardHid", false)),
        sgroup, static_cast<App::PropertyType>(App::Prop_Hidden | App::Prop_ReadOnly),
        "Compatibility property controlled by DisplayStyle");
    DisplayStyle.setEnums(DisplayStyleEnums);
    ADD_PROPERTY_TYPE(
        DisplayStyle,
        (HardHidden.getValue() ? static_cast<long>(ViewDisplayStyle::HiddenEdges)
                               : static_cast<long>(ViewDisplayStyle::VisibleEdges)),
        group,
        App::Prop_None,
        "Controls whether the view shows all, hidden, visible, or shaded geometry");
    ADD_PROPERTY_TYPE(SmoothHidden, (Preferences::getPreferenceGroup("HLR")->GetBool("SmoothHid", false)),
        sgroup, App::Prop_None, "Show Hidden Smooth lines");
    ADD_PROPERTY_TYPE(SeamHidden, (Preferences::getPreferenceGroup("HLR")->GetBool("SeamHid", false)),
        sgroup, App::Prop_None, "Show Hidden Seam lines");
    ADD_PROPERTY_TYPE(IsoHidden, (Preferences::getPreferenceGroup("HLR")->GetBool("IsoHid", false)),
        sgroup, App::Prop_None, "Show Hidden Iso u, v lines");
    ADD_PROPERTY_TYPE(IsoCount, (Preferences::getPreferenceGroup("HLR")->GetBool("IsoCount", 0)),
        sgroup, App::Prop_None, "Number of iso parameters lines");

    ADD_PROPERTY_TYPE(ScrubCount, (Preferences::scrubCount()), sgroup, App::Prop_None,
                      "The number of times FreeCAD should try to clean the HLR result.");

    ADD_PROPERTY_TYPE(Breaks, (nullptr), breakGroup, App::Prop_None,
                      "Break objects owned by this view.");
    Breaks.setScope(App::LinkScope::Global);
    Breaks.setAllowExternal(true);
    ADD_PROPERTY_TYPE(BrokenOutSections, (nullptr), "Broken-out Section", App::Prop_None,
                      "Broken-out section objects owned by this view.");
    BrokenOutSections.setScope(App::LinkScope::Global);
    BrokenOutSections.setAllowExternal(true);

    //initialize bbox to non-garbage
    bbox = Base::BoundBox3d(Base::Vector3d(0.0, 0.0, 0.0), 0.0);
}

DrawViewPart::~DrawViewPart()
{
    // The HLR worker only uses copies so it reads no properties of this view 
    if (m_hlrFuture.isRunning()) {
        Base::Console().message("{} is abandoning a running HLR\n", Label.getValue());
    }
    if (m_faceFuture.isRunning()) {
        Base::Console().message("{} is waiting for face finding to finish\n", Label.getValue());
        try {
            m_faceFuture.waitForFinished();
        }
        catch (...) {
        }
    }
    removeAllReferencesFromGeom();
}

ViewDisplayStyle DrawViewPart::getDisplayStyle() const
{
    return static_cast<ViewDisplayStyle>(DisplayStyle.getValue());
}

bool DrawViewPart::hasShadedDisplay() const
{
    auto style = getDisplayStyle();
    return style == ViewDisplayStyle::ShadedWithEdges || style == ViewDisplayStyle::Shaded;
}

bool DrawViewPart::showsVisibleEdges() const
{
    return getDisplayStyle() != ViewDisplayStyle::Shaded;
}

bool DrawViewPart::hiddenEdgesAreSolid() const
{
    return getDisplayStyle() == ViewDisplayStyle::AllEdges;
}

//! returns a compound of all the shapes from the DocumentObjects in the Source &
//!  XSource property lists
TopoDS_Shape DrawViewPart::getSourceShape(bool fuse, bool allow2d) const
{
//    Base::Console().message("DVP::getSourceShape()\n");
    const std::vector<App::DocumentObject*>& links = getAllSources();
    if (links.empty()) {
        return {};
    }
    if (fuse) {
        return ShapeExtractor::getShapesFused(links);
    }
    return ShapeExtractor::getShapes(links, allow2d);
}

//! deliver a shape appropriate for making a detail view based on this view
//! TODO: why does dvp do the thinking for detail, but section picks its own
//! version of the shape?  Should we have a getShapeForSection?
TopoDS_Shape DrawViewPart::getShapeForDetail() const
{
    return ShapeUtils::rotateShape(getSourceShape(false), getProjectionCS(), Rotation.getValue());
}

//! combine the regular links and xlinks into a single list
std::vector<App::DocumentObject*> DrawViewPart::getAllSources() const
{
    //    Base::Console().message("DVP::getAllSources()\n");
    std::vector<App::DocumentObject*> links = Source.getValues();
    std::vector<App::DocumentObject*> xLinks = XSource.getValues();

    std::vector<App::DocumentObject*> result = links;
    if (!xLinks.empty()) {
        result.insert(result.end(), xLinks.begin(), xLinks.end());
    }
    return result;
}

std::size_t DrawViewPart::getBreakCount() const
{
    return viewBreakDefinitions(*this).size();
}

DrawViewBreak* DrawViewPart::getBreakObject(std::size_t index) const
{
    const auto definitions = viewBreakDefinitions(*this);
    return index < definitions.size() ? definitions[index].object : nullptr;
}

DrawViewBreak* DrawViewPart::addBreak(
    const Base::Vector3d& firstPoint,
    const Base::Vector3d& secondPoint,
    const Base::Vector3d& direction,
    double gap,
    BreakType lineType
)
{
    App::Document* document = getDocument();
    if (!document || !supportsViewBreaks()) {
        return nullptr;
    }

    auto* viewBreak = document->addObject<DrawViewBreak>("Break");
    viewBreak->StartPoint.setValue(firstPoint);
    viewBreak->EndPoint.setValue(secondPoint);
    viewBreak->Direction.setValue(direction);
    viewBreak->Gap.setValue(std::max(0.0, gap));
    viewBreak->BreakType.setValue(static_cast<long>(lineType));

    auto breaks = Breaks.getValues();
    breaks.push_back(viewBreak);
    Breaks.setValues(breaks);
    return viewBreak;
}

DrawViewBrokenOutSection* DrawViewPart::addBrokenOutSection(
    const std::vector<Base::Vector3d>& outline,
    double depth)
{
    App::Document* document = getDocument();
    if (!document || !supportsBrokenOutSections() || outline.size() < 3) {
        return nullptr;
    }

    auto* section = document->addObject<DrawViewBrokenOutSection>("BrokenOutSection");
    section->Outline.setValues(outline);
    section->Depth.setValue(std::max(0.0, depth));
    auto sections = BrokenOutSections.getValues();
    sections.push_back(section);
    BrokenOutSections.setValues(sections);
    return section;
}

bool DrawViewPart::removeBrokenOutSection(std::size_t index)
{
    const auto sections = BrokenOutSections.getValues();
    App::Document* document = getDocument();
    if (!document || index >= sections.size() || !sections[index]) {
        return false;
    }
    document->removeObject(sections[index]->getNameInDocument());
    return true;
}

TopoDS_Shape DrawViewPart::applyBrokenOutSections(const TopoDS_Shape& shape)
{
    TopoDS_Shape result = shape;
    m_brokenOutSectionPlanes.clear();
    Base::Vector3d viewDirection = Direction.getValue();
    if (result.IsNull() || viewDirection.Sqr() <= std::numeric_limits<double>::epsilon()) {
        return result;
    }
    viewDirection.Normalize();

    const auto shapeLimits = extentAlong(shape, viewDirection);
    if (shapeLimits.second == std::numeric_limits<double>::lowest()) {
        return result;
    }
    const double front = shapeLimits.second;
    const double margin = std::max(1.0, shapeLimits.second - shapeLimits.first) * 0.01;

    for (auto* object : BrokenOutSections.getValues()) {
        auto* section = freecad_cast<DrawViewBrokenOutSection*>(object);
        if (!section || section->Suppressed.getValue()) {
            continue;
        }
        const auto points = section->Outline.getValues();
        const double depth = section->Depth.getValue();
        if (points.size() < 3 || depth <= EWTOLERANCE) {
            continue;
        }

        Handle(TColgp_HArray1OfPnt) interpolationPoints =
            new TColgp_HArray1OfPnt(1, static_cast<Standard_Integer>(points.size()));
        for (size_t index = 0; index < points.size(); ++index) {
            const Base::Vector3d& point = points[index];
            const double shift = front + margin - point.Dot(viewDirection);
            interpolationPoints->SetValue(
                static_cast<Standard_Integer>(index + 1),
                Base::convertTo<gp_Pnt>(point + viewDirection * shift));
        }

        Handle(Geom_BSplineCurve) outlineCurve;
        try {
            // the constructor already throws for coincident consecutive points
            GeomAPI_Interpolate interpolate(interpolationPoints, true, Precision::Confusion());
            interpolate.Perform();
            if (interpolate.IsDone()) {
                outlineCurve = interpolate.Curve();
            }
        }
        catch (const Standard_Failure&) {
            Base::Console().warning("{}: failed to interpolate broken-out section outline.\n",
                                    getNameInDocument());
            continue;
        }
        if (outlineCurve.IsNull()) {
            continue;
        }

        BRepBuilderAPI_MakeEdge edge(outlineCurve);
        if (!edge.IsDone()) {
            continue;
        }
        BRepBuilderAPI_MakeWire wire(edge.Edge());
        if (!wire.IsDone()) {
            continue;
        }
        BRepBuilderAPI_MakeFace face(wire.Wire());
        if (!face.IsDone()) {
            continue;
        }
        const gp_Vec extrusion = Base::convertTo<gp_Vec>(
            viewDirection * -(depth + margin));
        BRepPrimAPI_MakePrism prism(face.Face(), extrusion, false, true);
        if (!prism.IsDone()) {
            continue;
        }
        BRepAlgoAPI_Cut cut(result, prism.Shape());
        if (cut.IsDone() && !cut.Shape().IsNull()) {
            result = cut.Shape();
            m_brokenOutSectionPlanes.push_back(front - depth);
        }
        else {
            Base::Console().warning("{}: failed to apply a broken-out section.\n",
                                    getNameInDocument());
        }
    }
    return result;
}

void DrawViewPart::updateBrokenOutSectionFaces(const TopoDS_Shape& shape)
{
    m_brokenOutSectionFaces.clear();
    if (shape.IsNull() || m_brokenOutSectionPlanes.empty()) {
        return;
    }

    Base::Vector3d viewDirection = Direction.getValue();
    if (viewDirection.Sqr() <= std::numeric_limits<double>::epsilon()) {
        return;
    }
    viewDirection.Normalize();

    BRep_Builder builder;
    TopoDS_Compound cutFaces;
    builder.MakeCompound(cutFaces);
    for (TopExp_Explorer explorer(shape, TopAbs_FACE); explorer.More(); explorer.Next()) {
        const TopoDS_Face& face = TopoDS::Face(explorer.Current());
        BRepAdaptor_Surface surface(face);
        if (surface.GetType() != GeomAbs_Plane) {
            continue;
        }
        const gp_Pln plane = surface.Plane();
        if (!plane.Axis().Direction().IsParallel(
                Base::convertTo<gp_Dir>(viewDirection), Precision::Angular())) {
            continue;
        }
        const double position =
            Base::convertTo<Base::Vector3d>(plane.Location()).Dot(viewDirection);
        const bool isCutFace = std::any_of(
            m_brokenOutSectionPlanes.begin(),
            m_brokenOutSectionPlanes.end(),
            [position](double candidate) {
                return std::abs(position - candidate) <= 10.0 * Precision::Confusion();
            });
        if (isCutFace) {
            builder.Add(cutFaces, face);
        }
    }

    if (cutFaces.IsNull()) {
        return;
    }
    // The cut changes the shape centroid.  Keep the generated section faces
    // in the same stable view coordinate system as the stored outline and HLR.
    const Base::Vector3d centroid = m_breakResultCentroid;
    TopoDS_Shape displayFaces = ShapeUtils::moveShape(cutFaces, centroid * -1.0);
    displayFaces = ShapeUtils::scaleShape(displayFaces, getScale());
    if (!DrawUtil::fpCompare(Rotation.getValue(), 0.0)) {
        displayFaces = ShapeUtils::rotateShape(
            displayFaces, getProjectionCS(), Rotation.getValue());
    }

    // These faces are parallel to the drawing plane, so a coordinate-system
    // transform is an exact projection.  Running each boundary edge through
    // HLR can omit or split the trimmed B-spline edge; the remaining open wire
    // is then implicitly closed with a straight chord by QPainter.
    gp_Trsf toProjection;
    toProjection.SetTransformation(getProjectionCS());
    displayFaces = BRepBuilderAPI_Transform(displayFaces, toProjection, true).Shape();
    displayFaces = ShapeUtils::invertGeometry(displayFaces);

    for (TopExp_Explorer faceExplorer(displayFaces, TopAbs_FACE);
         faceExplorer.More(); faceExplorer.Next()) {
        auto tdFace = std::make_shared<TechDraw::Face>();
        const TopoDS_Face& face = TopoDS::Face(faceExplorer.Current());
        for (TopExp_Explorer wireExplorer(face, TopAbs_WIRE);
             wireExplorer.More(); wireExplorer.Next()) {
            const TopoDS_Wire& wire = TopoDS::Wire(wireExplorer.Current());
            auto* tdWire = new TechDraw::Wire();
            // Preserve the topological wire order.  Rebuilding a wire from an
            // unordered projected compound can manufacture the long straight
            // chords seen in broken-out section hatches.
            for (BRepTools_WireExplorer edgeExplorer(wire);
                 edgeExplorer.More(); edgeExplorer.Next()) {
                const TopoDS_Edge edge = edgeExplorer.Current();
                BRepAdaptor_Curve adaptor(edge);
                // Do not let BaseGeom::baseFactory simplify a trimmed cutter
                // B-spline to Generic.  Generic has no polygon here and falls
                // back to the two endpoints, replacing the curved breakout
                // boundary with a straight chord.
                BaseGeomPtr geometry = adaptor.GetType() == GeomAbs_BSplineCurve
                    ? std::make_shared<TechDraw::BSpline>(edge)
                    : BaseGeom::baseFactory(edge);
                if (geometry) {
                    tdWire->geoms.push_back(geometry);
                }
            }
            if (tdWire->geoms.empty()) {
                delete tdWire;
            }
            else {
                tdFace->wires.push_back(tdWire);
            }
        }
        if (!tdFace->wires.empty()) {
            m_brokenOutSectionFaces.push_back(std::move(tdFace));
        }
    }
}

DrawViewPart::BreakType DrawViewPart::getBreakType(std::size_t index) const
{
    const auto definitions = viewBreakDefinitions(*this);
    if (index >= definitions.size()) {
        return BreakType::ZIGZAG;
    }
    return definitions[index].type;
}

double DrawViewPart::getBreakGap(std::size_t index) const
{
    const auto definitions = viewBreakDefinitions(*this);
    return index < definitions.size() ? definitions[index].gap : defaultBreakGap;
}

void DrawViewPart::setBreakSourceCentroid(const Base::Vector3d& centroid)
{
    m_breakSourceCentroid = centroid;
    m_breakResultCentroid = centroid;
    m_viewBreaksApplied = false;
}

TopoDS_Shape DrawViewPart::applyViewBreaks(const TopoDS_Shape& shape)
{
    const auto breaks = viewBreakDefinitions(*this);
    if (breaks.empty()) {
        m_breakResultCentroid = m_breakSourceCentroid;
        return shape;
    }

    TopoDS_Shape cutShape = shape;
    for (const auto& item : breaks) {
        const TopoDS_Shape previous = cutShape;
        cutShape = applyCut(cutShape, item);
        if (cutShape.IsNull()) {
            Base::Console().warning("{}: failed to apply an interactive break.\n", getNameInDocument());
            cutShape = previous;
        }
    }

    const auto pieces = breakPieces(cutShape);
    if (pieces.empty()) {
        return shape;
    }

    BRep_Builder builder;
    TopoDS_Compound result;
    builder.MakeCompound(result);
    for (const auto& piece : pieces) {
        Base::Vector3d shift;
        for (const auto& item : breaks) {
            const auto limits = limitsAlong(piece, item.direction);
            if (limits.first != std::numeric_limits<double>::max()
                && limits.second <= item.low + EWTOLERANCE) {
                shift += item.direction * ((item.high - item.low) - item.gap);
            }
        }
        builder.Add(result, ShapeUtils::moveShape(piece, shift));
    }

    m_breakResultCentroid = Base::convertTo<Base::Vector3d>(
        ShapeUtils::findCentroid(result, getProjectionCS())
    );
    m_viewBreaksApplied = true;
    return result;
}

std::pair<Base::Vector3d, Base::Vector3d> DrawViewPart::getBreakLinePoints(std::size_t index) const
{
    const auto breaks = viewBreakDefinitions(*this);
    if (index >= breaks.size()) {
        return {Base::Vector3d(), Base::Vector3d()};
    }
    const gp_Ax2 axes = getRotatedCS(m_breakResultCentroid);
    const Base::Vector3d xAxis = Base::convertTo<Base::Vector3d>(axes.XDirection());
    const Base::Vector3d yAxis = Base::convertTo<Base::Vector3d>(axes.YDirection());
    auto project = [&](const Base::Vector3d& point) {
        const Base::Vector3d compressed = point + breakShift(point, breaks);
        const Base::Vector3d relative = compressed - m_breakResultCentroid;
        return Base::Vector3d(relative.Dot(xAxis) * getScale(), relative.Dot(yAxis) * getScale(), 0.0);
    };
    return {project(breaks[index].first), project(breaks[index].second)};
}

Base::Vector3d DrawViewPart::getBreakLineDirection(std::size_t index) const
{
    const auto breaks = viewBreakDefinitions(*this);
    if (index >= breaks.size()) {
        return Base::Vector3d();
    }
    const gp_Ax2 axes = getRotatedCS(m_breakResultCentroid);
    const Base::Vector3d xAxis = Base::convertTo<Base::Vector3d>(axes.XDirection());
    const Base::Vector3d yAxis = Base::convertTo<Base::Vector3d>(axes.YDirection());
    const double normalX = breaks[index].direction.Dot(xAxis);
    const double normalY = breaks[index].direction.Dot(yAxis);
    Base::Vector3d tangent(-normalY, normalX, 0.0);
    if (tangent.Sqr() > std::numeric_limits<double>::epsilon()) {
        tangent.Normalize();
    }
    return tangent;
}

Base::Vector3d DrawViewPart::mapPointFromBrokenView(const Base::Vector3d& point2d) const
{
    const gp_Ax2 axes = getRotatedCS(m_breakResultCentroid);
    const Base::Vector3d xAxis = Base::convertTo<Base::Vector3d>(axes.XDirection());
    const Base::Vector3d yAxis = Base::convertTo<Base::Vector3d>(axes.YDirection());
    const Base::Vector3d compressed = m_breakResultCentroid + xAxis * point2d.x + yAxis * point2d.y;
    const auto breaks = viewBreakDefinitions(*this);
    // Each break moves a point along its own direction by an amount that depends only on the
    // point's coordinate along that direction (breakShift). Undo each break exactly, knowing
    // the shifts of the others, until the shifts settle: a single break, or breaks with
    // perpendicular directions, settle in one pass. A plain fixed-point iteration on
    // breakShift converges too slowly near a break whose gap is small against the removed
    // length, and maps points there far from their model position.
    std::vector<double> shifts(breaks.size(), 0.0);
    for (int iteration = 0; iteration < 64; ++iteration) {
        bool settled = true;
        for (std::size_t index = 0; index < breaks.size(); ++index) {
            const auto& item = breaks[index];
            double shiftedCoordinate = compressed.Dot(item.direction);
            for (std::size_t other = 0; other < breaks.size(); ++other) {
                if (other != index) {
                    shiftedCoordinate -=
                        shifts[other] * breaks[other].direction.Dot(item.direction);
                }
            }
            const double shift = inverseBreakShift(shiftedCoordinate, item);
            if (std::abs(shift - shifts[index]) > 1.0e-9) {
                settled = false;
            }
            shifts[index] = shift;
        }
        if (settled) {
            break;
        }
    }

    Base::Vector3d result = compressed;
    for (std::size_t index = 0; index < breaks.size(); ++index) {
        result -= breaks[index].direction * shifts[index];
    }
    return result;
}

Base::Vector3d DrawViewPart::mapPointToBrokenView(const Base::Vector3d& point3d) const
{
    const auto breaks = viewBreakDefinitions(*this);
    const Base::Vector3d compressed = point3d + breakShift(point3d, breaks);
    const gp_Ax2 axes = getRotatedCS(m_breakResultCentroid);
    const Base::Vector3d relative = compressed - m_breakResultCentroid;
    return Base::Vector3d(
        relative.Dot(Base::convertTo<Base::Vector3d>(axes.XDirection())) * getScale(),
        relative.Dot(Base::convertTo<Base::Vector3d>(axes.YDirection())) * getScale(),
        0.0);
}

Base::Vector3d DrawViewPart::getDrawnCentroid() const
{
    return m_viewBreaksApplied ? m_breakResultCentroid : getCurrentCentroid();
}

Base::Vector3d DrawViewPart::moveByBreaks(const Base::Vector3d& point3d) const
{
    if (!m_viewBreaksApplied) {
        return point3d;
    }
    return point3d + breakShift(point3d, viewBreakDefinitions(*this));
}

TopoDS_Shape DrawViewPart::moveByBreaks(const TopoDS_Shape& profile) const
{
    if (!m_viewBreaksApplied || profile.IsNull()) {
        return profile;
    }

    const auto breaks = viewBreakDefinitions(*this);
    BRep_Builder builder;
    TopoDS_Compound result;
    builder.MakeCompound(result);
    auto addLine = [&](const Base::Vector3d& start, const Base::Vector3d& end) {
        if (!start.IsEqual(end, EWTOLERANCE)) {
            builder.Add(result, BRepBuilderAPI_MakeEdge(Base::convertTo<gp_Pnt>(start),
                                                        Base::convertTo<gp_Pnt>(end)).Edge());
        }
    };

    for (TopExp_Explorer edges(profile, TopAbs_EDGE); edges.More(); edges.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges.Current());
        BRepAdaptor_Curve curve(edge);
        const auto start = Base::convertTo<Base::Vector3d>(curve.Value(curve.FirstParameter()));
        const auto end = Base::convertTo<Base::Vector3d>(curve.Value(curve.LastParameter()));
        // the parts of the edge, from 0 at its start to 1 at its end
        std::vector<double> parts{0.0, 1.0};
        if (curve.GetType() == GeomAbs_Line) {
            for (const auto& item : breaks) {
                const double along = (end - start).Dot(item.direction);
                const double across = ((end - start) - item.direction * along).Length();
                if (std::abs(along) <= EWTOLERANCE || across <= EWTOLERANCE) {
                    // a line across the break stays straight
                    continue;
                }
                for (const double limit : {item.low, item.high}) {
                    const double part = (limit - start.Dot(item.direction)) / along;
                    if (part > 0.0 && part < 1.0) {
                        parts.push_back(part);
                    }
                }
            }
            std::sort(parts.begin(), parts.end());
        }
        else {
            constexpr int CurveParts{32};
            parts.pop_back();
            for (int index = 1; index <= CurveParts; ++index) {
                parts.push_back(static_cast<double>(index) / CurveParts);
            }
        }

        std::vector<Base::Vector3d> moved;
        const Base::Vector3d shift = moveByBreaks(start) - start;
        bool rigid{true};
        for (const double part : parts) {
            const double parameter = curve.FirstParameter()
                + (curve.LastParameter() - curve.FirstParameter()) * part;
            const auto point = Base::convertTo<Base::Vector3d>(curve.Value(parameter));
            moved.push_back(moveByBreaks(point));
            rigid = rigid && (moved.back() - point).IsEqual(shift, EWTOLERANCE);
        }
        if (rigid) {
            builder.Add(result, ShapeUtils::moveShape(edge, shift));
            continue;
        }
        // the edge reaches across a break: it is drawn between its moved points
        for (std::size_t index = 1; index < moved.size(); ++index) {
            addLine(moved[index - 1], moved[index]);
        }
    }
    return result;
}

bool DrawViewPart::isRemovedByBreaks(const Base::Vector3d& point3d) const
{
    if (!m_viewBreaksApplied) {
        return false;
    }
    const auto breaks = viewBreakDefinitions(*this);
    return std::any_of(breaks.begin(), breaks.end(), [&point3d](const auto& item) {
        const double coordinate = point3d.Dot(item.direction);
        return coordinate > item.low + EWTOLERANCE && coordinate < item.high - EWTOLERANCE;
    });
}

Base::Vector3d DrawViewPart::mapToDrawnPlace(const Base::Vector3d& point2d) const
{
    if (!m_viewBreaksApplied) {
        return point2d;
    }
    const gp_Ax2 axes = getRotatedCS();
    const Base::Vector3d unscaled = DU::invertY(point2d) / getScale();
    return DU::invertY(mapPointToBrokenView(
        m_breakSourceCentroid
        + Base::convertTo<Base::Vector3d>(axes.XDirection()) * unscaled.x
        + Base::convertTo<Base::Vector3d>(axes.YDirection()) * unscaled.y));
}

Base::Vector3d DrawViewPart::mapFromDrawnPlace(const Base::Vector3d& point2d) const
{
    if (!m_viewBreaksApplied) {
        return point2d;
    }
    const gp_Ax2 axes = getRotatedCS();
    const Base::Vector3d relative =
        mapPointFromBrokenView(DU::invertY(point2d) / getScale()) - m_breakSourceCentroid;
    return DU::invertY(Base::Vector3d(
        relative.Dot(Base::convertTo<Base::Vector3d>(axes.XDirection())) * getScale(),
        relative.Dot(Base::convertTo<Base::Vector3d>(axes.YDirection())) * getScale(),
        0.0));
}

TopoDS_Edge DrawViewPart::edgeWithoutBreaks(const TechDraw::BaseGeomPtr& geom) const
{
    if (!m_viewBreaksApplied) {
        return geom->getOCCEdge();
    }
    if (geom->source() != SourceType::GEOMETRY && geom->getGeomType() == GeomType::GENERIC) {
        // a cosmetic line can reach across a break
        const Base::Vector3d start = mapFromDrawnPlace(geom->getStartPoint());
        const Base::Vector3d end = mapFromDrawnPlace(geom->getEndPoint());
        if (!start.IsEqual(end, EWTOLERANCE)) {
            return BRepBuilderAPI_MakeEdge(Base::convertTo<gp_Pnt>(start),
                                           Base::convertTo<gp_Pnt>(end)).Edge();
        }
    }
    // a drawn edge of the model lies on one piece and moves with it
    const Base::Vector3d middle = geom->getMidPoint();
    return TopoDS::Edge(
        ShapeUtils::moveShape(geom->getOCCEdge(), mapFromDrawnPlace(middle) - middle));
}

//! pick vertex objects out of the Source properties and
//! add them directly to the geometry without going through HLR
void DrawViewPart::addPoints()
{
//    Base::Console().message("DVP::addPoints()\n");
    // get all the 2d shapes in the sources, then pick through them for vertices.
    std::vector<TopoDS_Shape> shapesAll = ShapeExtractor::getShapes2d(getAllSources());
    for (auto& shape : shapesAll) {
        if (shape.ShapeType() == TopAbs_VERTEX) {
            gp_Pnt gp = BRep_Tool::Pnt(TopoDS::Vertex(shape));
            Base::Vector3d vp(gp.X(), gp.Y(), gp.Z());
            vp = vp - m_saveCentroid;
            //need to offset the point to match the big projection
            Base::Vector3d projected = projectPoint(vp * getScale());
            TechDraw::VertexPtr v1(std::make_shared<TechDraw::Vertex>(projected));
            if (geometryObject) {
                geometryObject->addVertex(v1);
            }
        }
    }
}

App::DocumentObjectExecReturn* DrawViewPart::execute()
{
    // Base::Console().message("DVP::execute() - {}\n", getNameInDocument());
    if (!keepUpdated()) {
        return DrawView::execute();
    }

    if (waitingForHlr()) {
        return DrawView::execute();
    }

    TopoDS_Shape shape = getSourceShape();
    if (shape.IsNull()) {
        Base::Console().message("DVP::execute - {} - Source shape is Null.\n", getNameInDocument());
        return DrawView::execute();
    }

    //make sure the XDirection property is valid. Mostly for older models.
    if (!checkXDirection()) {
        Base::Vector3d newX = getXDirection();
        XDirection.setValue(newX);
        XDirection.purgeTouched();//don't trigger updates!
    }

    setBreakSourceCentroid(Base::convertTo<Base::Vector3d>(
        ShapeUtils::findCentroid(shape, getProjectionCS())));
    m_brokenOutSectionPlanes.clear();
    m_brokenOutSectionFaces.clear();
    if (!BrokenOutSections.getValues().empty()) {
        BRepBuilderAPI_Copy copy(shape);
        shape = applyBrokenOutSections(copy.Shape());
    }
    if (getBreakCount() > 0) {
        BRepBuilderAPI_Copy copy(shape);
        shape = applyViewBreaks(copy.Shape());
    }
    updateBrokenOutSectionFaces(shape);
    partExec(shape);

    return DrawView::execute();
}

short DrawViewPart::mustExecute() const
{
    if (isRestoring()) {
        return TechDraw::DrawView::mustExecute();
    }

    if (Direction.isTouched() || Source.isTouched() || XSource.isTouched()
        || Perspective.isTouched() || Focus.isTouched() || Rotation.isTouched()
        || DisplayStyle.isTouched()
        || SmoothVisible.isTouched() || SeamVisible.isTouched() || IsoVisible.isTouched()
        || HardHidden.isTouched() || SmoothHidden.isTouched() || SeamHidden.isTouched()
        || IsoHidden.isTouched() || IsoCount.isTouched() || CoarseView.isTouched()
        || CosmeticVertexes.isTouched() || CosmeticEdges.isTouched() || CenterLines.isTouched()
        || Breaks.isTouched() || BrokenOutSections.isTouched()) {
        return 1;
    }

    return TechDraw::DrawView::mustExecute();
}

void DrawViewPart::onChanged(const App::Property* prop)
{
    if (!m_syncingDisplayStyle && (prop == &DisplayStyle || prop == &HardHidden)) {
        const Base::StateLocker guard(m_syncingDisplayStyle);
        const auto style = getDisplayStyle();
        const bool showHardHidden =
            style == ViewDisplayStyle::AllEdges || style == ViewDisplayStyle::HiddenEdges;
        if (prop == &DisplayStyle) {
            if (HardHidden.getValue() != showHardHidden) {
                HardHidden.setValue(showHardHidden);
            }
        }
        else if (HardHidden.getValue() && !showHardHidden) {
            DisplayStyle.setValue(static_cast<long>(ViewDisplayStyle::HiddenEdges));
        }
        else if (!HardHidden.getValue() && showHardHidden) {
            DisplayStyle.setValue(static_cast<long>(ViewDisplayStyle::VisibleEdges));
        }
    }

    // If the user has set PropertyVector Direction to zero, set it along the default value instead (Front View).
    // Otherwise bad things will happen because there'll be a normalization for direction calculations later.
    Base::Vector3d dir = Direction.getValue();
    if (DrawUtil::fpCompare(dir.Length(), 0.0)) {
        Base::Console().warning("{} Direction is null. Using (0, -1, 0).\n", Label.getValue());
        Direction.setValue(Base::Vector3d(0.0, -1.0, 0.0));
    }
    Base::Vector3d xdir = XDirection.getValue();
    if (DrawUtil::fpCompare(xdir.Length(), 0.0)) {
        Base::Console().warning("{} XDirection is null. Using (1, 0, 0).\n", Label.getValue());
        XDirection.setValue(Base::Vector3d(1.0, 0.0, 0.0));
    }

    DrawView::onChanged(prop);
}

void DrawViewPart::partExec(TopoDS_Shape& shape)
{
    if (waitingForHlr()) {
        //finish what we are already doing before starting a new cycle
        return;
    }

    //we need to keep using the old geometryObject until the new one is fully populated
    m_tempGeometryObject = makeGeometryForShape(shape);
    if (CoarseView.getValue() ||
        !DU::isGuiUp()) {
        onHlrFinished();//poly algo and console mode do not run in separate thread, so we need to invoke
                        //the post hlr processing manually
    }
}

//! true if postHlrTasks() started another projection, with another scale. That one does the rest
//! of the work, or has done it already.
bool DrawViewPart::isProjectedAgain(const GeometryObjectPtr& finishedGeometry) const
{
    return geometryObject != finishedGeometry || waitingForHlr();
}

//! repeat the projection of the shape prepared by partExec() after a change of the scale
void DrawViewPart::rescaleExec()
{
    // m_saveShape is already centred. Centring it again would lose the original centroid, and
    // would move a broken or broken-out view, which is centred on a stored centroid.
    if (!m_brokenOutSectionPlanes.empty()) {
        updateBrokenOutSectionFaces(ShapeUtils::moveShape(m_saveShape, m_saveCentroid));
    }
    m_tempGeometryObject = buildGeometryObject(getShapeForGeometryBuild(), getProjectionCS());
    if (CoarseView.getValue() || !DU::isGuiUp()) {
        onHlrFinished();
    }
}

//! prepare the shape for HLR processing by centering, scaling and rotating it
GeometryObjectPtr DrawViewPart::makeGeometryForShape(const TopoDS_Shape& shape)
{
    // if we use the passed reference directly, the centering doesn't work.  Maybe the underlying OCC TShape
    // isn't modified?  using a copy works and the referenced shape (from getSourceShape in execute())
    // isn't used for anything anyway.
    bool copyGeometry = true;
    bool copyMesh = false;
    BRepBuilderAPI_Copy copier(shape, copyGeometry, copyMesh);
    TopoDS_Shape localShape = copier.Shape();

    gp_Pnt gCentroid = ShapeUtils::findCentroid(localShape, getProjectionCS());
    if (m_viewBreaksApplied || !m_brokenOutSectionPlanes.empty()) {
        // Broken and broken-out views intentionally alter the projected shape.
        // Recentring on that result would move the view underneath the tools'
        // stored coordinates, so use the stable centroid established in execute().
        // Only DrawViewPart::execute() applies them and sets that centroid; a view
        // with its own execute(), such as DrawBrokenView, keeps its own centring.
        gCentroid = Base::convertTo<gp_Pnt>(m_breakResultCentroid);
    }
    m_saveCentroid = Base::convertTo<Base::Vector3d>(gCentroid);
    m_saveShape = ShapeUtils::centerShape(localShape, m_saveCentroid);

    return buildGeometryObject(getShapeForGeometryBuild(), getProjectionCS());
}

//! Return the shape modified by scaling and rotating
TopoDS_Shape DrawViewPart::scaleAndRotate(const TopoDS_Shape& input) const
{
    TopoDS_Shape result = ShapeUtils::scaleShape(input, getScale());
    if (!DrawUtil::fpCompare(Rotation.getValue(), 0.0)) {
        result = ShapeUtils::rotateShape(result, getProjectionCS(), Rotation.getValue());//conventional rotation
    }
    //    BRepTools::Write(inOutShape, "DVPScaled.brep");            //debug

    return result;
}

TopoDS_Shape DrawViewPart::getShapeForGeometryBuild() const
{
    return scaleAndRotate(m_saveShape);
}

//! create a geometry object and trigger the HLR process in another thread
TechDraw::GeometryObjectPtr DrawViewPart::buildGeometryObject(const TopoDS_Shape& shape,
                                                              const gp_Ax2& viewAxis)
{
    // a section or detail view removed while its cut task ran is kept by the undo
    // transaction and gets here when the task finishes, without a name in a document
    const char* name = getNameInDocument();
    TechDraw::GeometryObjectPtr go(
        std::make_shared<TechDraw::GeometryObject>(name ? name : "", this));
    go->setIsoCount(IsoCount.getValue());
    go->isPerspective(Perspective.getValue());
    go->setFocus(Focus.getValue());
    go->usePolygonHLR(CoarseView.getValue());
    go->setScrubCount(ScrubCount.getValue());

    // take a snapshot of the edge selection on GUI thread because the HLR worker can outlive this view
    GeometryObject::EdgeSelection selection;
    selection.smoothVisible = SmoothVisible.getValue();
    selection.seamVisible = SeamVisible.getValue();
    selection.isoVisible = IsoVisible.getValue();
    selection.hardHidden = HardHidden.getValue();
    selection.smoothHidden = SmoothHidden.getValue();
    selection.seamHidden = SeamHidden.getValue();
    selection.isoHidden = IsoHidden.getValue();
    go->setEdgeSelection(selection);

    if (CoarseView.getValue()) {
        //the polygon approximation HLR process runs quickly, so doesn't need to be in a
        //separate thread
        go->projectShapeWithPolygonAlgo(shape, viewAxis);
        return go;
    }

    if (!DU::isGuiUp()) {
        // if the Gui is not running (actual the event loop), we cannot use the separate thread,
        // since we will never be notified of thread completion.
        go->projectShape(shape, viewAxis);
        return go;
    }

    //projectShape (the HLR process) runs in a separate thread since it can take a long time
    //note that &m_hlrWatcher in the third parameter is not strictly required, but using the
    //4 parameter signature instead of the 3 parameter signature prevents clazy warning:
    //https://github.com/KDE/clazy/blob/1.11/docs/checks/README-connect-3arg-lambda.md
    connectHlrWatcher = QObject::connect(&m_hlrWatcher, &QFutureWatcherBase::finished,
                                         &m_hlrWatcher, [this] { this->onHlrFinished(); });

    // We create a lambda closure to hold a copy of go, shape and viewAxis.
    // This is important because those variables might be local to the calling
    // function and might get destructed before the parallel processing finishes.
    auto lambda = [go, shape, viewAxis]{go->projectShape(shape, viewAxis);};
    m_hlrFuture = QtConcurrent::run(std::move(lambda));
    m_hlrWatcher.setFuture(m_hlrFuture);
    waitingForHlr(true);

    return go;
}

//! continue processing after hlr thread completes
void DrawViewPart::onHlrFinished()
{
    //the faces of the old GeometryObject may still be searched, in another thread
    if (m_faceFuture.isRunning()) {
        try {
            m_faceFuture.waitForFinished();
        }
        catch (...) {
        }
    }

    //now that the new GeometryObject is fully populated, we can replace the old one
    if (m_tempGeometryObject) {
        geometryObject = m_tempGeometryObject;//replace with new
        m_tempGeometryObject = nullptr;       //superfluous?
    }
    if (!geometryObject) {
        throw Base::RuntimeError("DrawViewPart has lost its geometry object");
    }

    if (!hasGeometry() && !allowsEmptyGeometry()) {
        Base::Console().error("TechDraw did not retrieve any geometry for {}/{}\n",
                              getNameInDocument(), Label.getValue());
    }

    //the last hlr related task is to make a bbox of the results
    bbox = geometryObject->calcBoundingBox();

    waitingForHlr(false);
    QObject::disconnect(connectHlrWatcher);
    showProgressMessage(getNameInDocument(), "has finished finding hidden lines");

    const GeometryObjectPtr finishedGeometry = geometryObject;
    postHlrTasks();//application level tasks that depend on HLR/GO being complete
    if (isProjectedAgain(finishedGeometry)) {
        return;
    }

    //start face finding in a separate thread.  We don't find faces when using the polygon
    //HLR method.

    if (handleFaces() && !DU::isGuiUp()) {
        extractFaces();
        onFacesFinished();
        return;
    }

    if (handleFaces() && !CoarseView.getValue()) {
        try {
            //note that &m_faceWatcher in the third parameter is not strictly required, but using the
            //4 parameter signature instead of the 3 parameter signature prevents clazy warning:
            //https://github.com/KDE/clazy/blob/1.11/docs/checks/README-connect-3arg-lambda.md
            QObject::disconnect(connectFaceWatcher);
            connectFaceWatcher =
                QObject::connect(&m_faceWatcher, &QFutureWatcherBase::finished, &m_faceWatcher,
                                 [this] { this->onFacesFinished(); });

            auto lambda = [this]{this->extractFaces();};
            m_faceFuture = QtConcurrent::run(std::move(lambda));
            m_faceWatcher.setFuture(m_faceFuture);
            waitingForFaces(true);
        }
        catch (Standard_Failure& e) {
            waitingForFaces(false);
            Base::Console().error("DVP::partExec - {} - extractFaces failed - {} **\n",
                                  getNameInDocument(), e.GetMessageString());
            throw Base::RuntimeError("DVP::onHlrFinished - error extracting faces");
        }
    }
}

//! run any tasks that need to been done after geometry is available
void DrawViewPart::postHlrTasks()
{
    //add geometry that doesn't come from HLR
    addCosmeticVertexesToGeom();
    addCosmeticEdgesToGeom();
    addReferencesToGeom();
    addPoints();

    //balloons need to be recomputed here because their
    //references will be invalid until the geometry exists
    std::vector<TechDraw::DrawViewBalloon*> balloonsAll = getBalloons();
    for (auto& balloon : balloonsAll) {
        balloon->recomputeFeature();
    }
    // Dimensions need to be recomputed now if face finding is not going to take place.
    if (!handleFaces() || CoarseView.getValue()) {
        std::vector<TechDraw::DrawViewDimension*> dimsAll = getDimensions();
        for (auto& dim : dimsAll) {
            dim->recomputeFeature();
        }
    }

    // rescale if view doesn't fit on page
    if (ScaleType.isValue("Automatic") && !checkFit()) {
        double newScale = autoScale();
        // projecting again with the same scale would give the same result, without end
        if (!DrawUtil::fpCompare(newScale, getScale())) {
            Scale.setValue(newScale);
            rescaleExec();
        }
    }

    overrideKeepUpdated(false);

    requestPaint();
}

// Run any tasks that need to be done after faces are available
void DrawViewPart::postFaceExtractionTasks()
{
    // Some centerlines depend on faces so we could not add CL geometry before now
    addCenterLinesToGeom();

    // Dimensions need to be recomputed because their references will be invalid
    //  until all the geometry (including centerlines dependent on faces) exists.
    std::vector<TechDraw::DrawViewDimension*> dimsAll = getDimensions();
    for (auto& dim : dimsAll) {
        dim->recomputeFeature();
    }

    requestPaint();
}


//! make faces from the edge geometry
void DrawViewPart::extractFaces()
{
    if (!geometryObject) {
        //geometry is in flux, can not make faces right now
        return;
    }

    showProgressMessage(getNameInDocument(), "is extracting faces");

    const std::vector<TechDraw::BaseGeomPtr>& goEdges =
        geometryObject->getVisibleFaceEdges(SmoothVisible.getValue(), SeamVisible.getValue());

    if (goEdges.empty()) {
        //        Base::Console().message("DVP::extractFaces - {} - no face edges available!\n", getNameInDocument());    //debug
        return;
    }

    switch (Preferences::faceFinderVersion()) {
        case FaceFinderVersion::v0_17:
            findFacesV0_17(goEdges);
            break;
        case FaceFinderVersion::v0_21:
            findFacesV0_21(goEdges);
            break;
        case FaceFinderVersion::v26_3:
            findFacesV26_3(goEdges);
            break;
        default:
            Base::Console().warning("DVP::extractFaces - Unsupported algorithm id {}\n",
                                    static_cast<int>(Preferences::faceFinderVersion()));
            return;
    }
}

void DrawViewPart::findFacesV26_3(const std::vector<BaseGeomPtr> &goEdges)
{
    geometryObject->clearFaceGeom();

    // Run the General Fuse algorithm on unbounded planar face and use our edges to split it into smaller faces
    BOPAlgo_Builder builder;
    builder.SetFuzzyValue(FUZZYADJUST*EWTOLERANCE);
    builder.SetNonDestructive(Standard_True); // Do not modify any edges passed as arguments
    builder.SetGlue(BOPAlgo_GlueOff);         // No gluing needed as all intersections are real
    builder.SetCheckInverted(Standard_False); // No solids in the input list
    builder.SetUseOBB(Standard_True);         // Use oriented bound boxes
    builder.SetRunParallel(Standard_True);    // Speed up the process, if possible

    builder.AddArgument(BRepBuilderAPI_MakeFace(gp_Pln()));
    for (auto edge : goEdges) {
        builder.AddArgument(edge->getOCCEdge());
    }

    builder.Perform();
    if (builder.HasErrors()) {
        Standard_SStream errStream;
        builder.DumpErrors(errStream);
        const std::string &errStr = errStream.str();
        Base::Console().error("FaceFinder v26.3: OCC General Fuse algorithm failed with error(s):\n{}\n", errStr);
        return;
    }
    if (builder.HasWarnings()) {
        Standard_SStream warnStream;
        builder.DumpWarnings(warnStream);
        const std::string &warnStr = warnStream.str();
        Base::Console().warning("FaceFinder v26.3: OCC General Fuse algorithm raised warning(s):\n{}\n", warnStr);
    }

    // Go through the resulting faces while discarding the hole-in-plane face and the really tiny ones
    const TopoDS_Shape& resultShape = builder.Shape();
    if (resultShape.IsNull()) {
        Base::Console().warning("FaceFinder v26.3: OCC General Fuse resulting shape is null\n");
        return;
    }

    constexpr double minimumArea = 0.000001; // Arbitrary throwaway face area, taken from Face Finder v0.21
    gp_Pnt2d infinityPoint(Precision::Infinite(), Precision::Infinite());
    BRepClass_FaceClassifier classifier;
    std::vector<TopoDS_Face> faces;

    for (TopExp_Explorer explorer(resultShape, TopAbs_FACE); explorer.More(); explorer.Next()) {
        TopoDS_Face face = TopoDS::Face(explorer.Current());

        classifier.Perform(face, infinityPoint, Precision::Confusion());
        if (classifier.State() == TopAbs_IN) {
            // Infinity point is a part of this face, i.e. this is the hole-in-plane face
            continue;
        }

        TopoDS_Wire outerWire = ShapeAnalysis::OuterWire(face);
        double faceArea = ShapeAnalysis::ContourArea(outerWire);
        if (faceArea <= minimumArea) {
            // This face is just too small, we will not include it in the result
            continue;
        }

        faces.push_back(face);
    }

    for (unsigned int i = 0; i < faces.size(); ++i) {
        geometryObject->addFaceGeom(std::make_shared<Face>(faces[i]));
    }

    const std::vector<FacePtr>& faceGeoms = geometryObject->getFaceGeometry();
    if (identifyVoids()) {
        assignFaceRepresentations(faceGeoms, faces);
    }

    // Report possible face representation problems, were there any
    for (unsigned int i = 0; i < faceGeoms.size(); ++i) {
        if (faceGeoms[i]->getRepresentation() == FaceRepresentation::Failed) {
            Base::Console().warning("FaceFinder v26.3: Failed to determine how to display face {}.Face{}\n",
                                    getNameInDocument(), i);
        }
    }
}

// use the revised face finder algo
void DrawViewPart::findFacesV0_21(const std::vector<BaseGeomPtr> &goEdges)
{
    std::vector<TopoDS_Edge> closedEdges;
    std::vector<TopoDS_Edge> cleanEdges = DrawProjectSplit::scrubEdges(goEdges, closedEdges);

    if (cleanEdges.empty() && closedEdges.empty()) {
        //how does this happen?  something wrong somewhere
        //            Base::Console().message("DVP::findFacesNew - no clean or closed wires\n");    //debug
        return;
    }

    //use EdgeWalker to make wires from edges
    EdgeWalker eWalker;
    std::vector<TopoDS_Wire> sortedWires;
    try {
        if (!cleanEdges.empty()) {
            sortedWires = eWalker.execute(cleanEdges, true);//include outer wire
        }
    }
    catch (Base::Exception& e) {
        throw Base::RuntimeError(e.what());
    }

    if (geometryObject) {
        geometryObject->clearFaceGeom();
    }

    std::vector<TopoDS_Wire> closedWires;
    for (auto& edge : closedEdges) {
        BRepBuilderAPI_MakeWire mkWire(edge);
        TopoDS_Wire wire = mkWire.Wire();
        closedWires.push_back(wire);
    }
    if (!closedWires.empty()) {
        sortedWires.insert(sortedWires.end(), closedWires.begin(), closedWires.end());
        //inserting the closedWires that did not go through EdgeWalker into
        //sortedWires ruins EdgeWalker's sort by size, so we have to do it again.
        sortedWires = eWalker.sortWiresBySize(sortedWires);
    }

    if (sortedWires.empty()) {
        Base::Console().warning(
            "DVP::findFacesNew - {} - Cannot make faces from projected edges\n",
            getNameInDocument());
    }
    else {
        constexpr double minWireArea = 0.000001;//arbitrary very small face size
        auto itWire = sortedWires.begin();
        for (; itWire != sortedWires.end(); itWire++) {
            if (!BRep_Tool::IsClosed(*itWire)) {
                continue;//can not make a face from open wire
            }

            double area = ShapeAnalysis::ContourArea(*itWire);
            if (area <= minWireArea) {
                continue;//can not make a face from wire with no area
            }

            TechDraw::FacePtr face(std::make_shared<TechDraw::Face>());
            const TopoDS_Wire& wire = (*itWire);
            face->wires.push_back(new TechDraw::Wire(wire));
            if (geometryObject) {
                geometryObject->addFaceGeom(face);
            }
        }
    }
}

// original face finding method.  This is retained only to produce the same face geometry in older
// documents.
void DrawViewPart::findFacesV0_17(const std::vector<BaseGeomPtr> &goEdges)
{
    //make a copy of the input edges so the loose tolerances of face finding are
    //not applied to the real edge geometry.  See TopoDS_Shape::TShape().
    std::vector<TopoDS_Edge> copyEdges;
    bool copyGeometry = true;
    bool copyMesh = false;
    for (const auto& e : goEdges) {
        BRepBuilderAPI_Copy copier(e->getOCCEdge(), copyGeometry, copyMesh);
        copyEdges.push_back(TopoDS::Edge(copier.Shape()));
    }
    std::vector<TopoDS_Edge> nonZero;
    for (auto& e : copyEdges) {//drop any zero edges (shouldn't be any by now!!!)
        if (!DrawUtil::isZeroEdge(e)) {
            nonZero.push_back(e);
        }
    }

    //HLR algo does not provide all edge intersections for edge endpoints.
    //need to split long edges touched by Vertex of another edge
    std::vector<splitPoint> splits;
    std::vector<TopoDS_Edge>::iterator itOuter = nonZero.begin();
    int iOuter = 0;
    for (; itOuter != nonZero.end(); ++itOuter, iOuter++) {//*** itOuter != nonZero.end() - 1
        TopoDS_Vertex v1 = TopExp::FirstVertex((*itOuter));
        TopoDS_Vertex v2 = TopExp::LastVertex((*itOuter));
        Bnd_Box sOuter;
        BRepBndLib::AddOptimal(*itOuter, sOuter);
        sOuter.SetGap(0.1);
        if (sOuter.IsVoid()) {
            continue;
        }
        if (DrawUtil::isZeroEdge(*itOuter)) {
            continue;                   //skip zero length edges. shouldn't happen ;)
        }
        int iInner = 0;
        std::vector<TopoDS_Edge>::iterator itInner = nonZero.begin();//***sb itOuter + 1;
        for (; itInner != nonZero.end(); ++itInner, iInner++) {
            if (iInner == iOuter) {
                continue;
            }
            if (DrawUtil::isZeroEdge((*itInner))) {
                continue;//skip zero length edges. shouldn't happen ;)
            }

            Bnd_Box sInner;
            BRepBndLib::AddOptimal(*itInner, sInner);
            sInner.SetGap(0.1);
            if (sInner.IsVoid()) {
                continue;
            }
            if (sOuter.IsOut(sInner)) {//bboxes of edges don't intersect, don't bother
                continue;
            }

            double param = -1;
            if (DrawProjectSplit::isOnEdge((*itInner), v1, param, false)) {
                gp_Pnt pnt1 = BRep_Tool::Pnt(v1);
                splitPoint s1;
                s1.i = iInner;
                s1.v = Base::Vector3d(pnt1.X(), pnt1.Y(), pnt1.Z());
                s1.param = param;
                splits.push_back(s1);
            }
            if (DrawProjectSplit::isOnEdge((*itInner), v2, param, false)) {
                gp_Pnt pnt2 = BRep_Tool::Pnt(v2);
                splitPoint s2;
                s2.i = iInner;
                s2.v = Base::Vector3d(pnt2.X(), pnt2.Y(), pnt2.Z());
                s2.param = param;
                splits.push_back(s2);
            }
        }//inner loop
    }    //outer loop

    std::vector<splitPoint> sorted = DrawProjectSplit::sortSplits(splits, true);
    auto last = std::unique(sorted.begin(), sorted.end(),
                            DrawProjectSplit::splitEqual);//duplicates to back
    sorted.erase(last, sorted.end());                     //remove dupl splits
    std::vector<TopoDS_Edge> newEdges = DrawProjectSplit::splitEdges(nonZero, sorted);

    if (newEdges.empty()) {
        return;
    }

    newEdges = DrawProjectSplit::removeDuplicateEdges(newEdges);

    if (geometryObject) {
        geometryObject->clearFaceGeom();
    }

    //find all the wires in the pile of faceEdges
    std::vector<TopoDS_Wire> sortedWires;
    EdgeWalker eWalker;
    sortedWires = eWalker.execute(newEdges);
    if (sortedWires.empty()) {
        Base::Console().warning(
            "DVP::findFacesOld - {} -Cannott make faces from projected edges\n",
            getNameInDocument());
        return;
    }
    else {
        std::vector<TopoDS_Wire>::iterator itWire = sortedWires.begin();
        for (; itWire != sortedWires.end(); itWire++) {
            //version 1: 1 wire/face - no voids in face
            TechDraw::FacePtr f(std::make_shared<TechDraw::Face>());
            const TopoDS_Wire& wire = (*itWire);
            TechDraw::Wire* w = new TechDraw::Wire(wire);
            f->wires.push_back(w);
            if (geometryObject) {
                geometryObject->addFaceGeom(f);
            }
        }
    }
}

//continue processing after extractFaces thread completes
void DrawViewPart::onFacesFinished()
{
    //    Base::Console().message("DVP::onFacesFinished() - {}\n", getNameInDocument());
    waitingForFaces(false);
    QObject::disconnect(connectFaceWatcher);
    showProgressMessage(getNameInDocument(), "has finished extracting faces");

    // Now we can recompute Dimensions and do other tasks possibly depending on Face extraction
    postFaceExtractionTasks();

    requestPaint();
}

void DrawViewPart::assignFaceRepresentations(const std::vector<TechDraw::FacePtr>& faces,
                                             const std::vector<TopoDS_Face>& occFaces)
{
    showProgressMessage(getNameInDocument(), "is identifying faces representing voids");

    // Take the very same projector and shape used for HLR when building the geometry
    HLRAlgo_Projector projector = geometryObject->getProjector(getProjectionCS());
    TopoDS_Shape shape = getShapeForGeometryBuild();

    // Collect all 3D faces of the source shape we have projected
    std::vector<TopoDS_Face> shapeFaces;
    for (TopExp_Explorer explorer(shape, TopAbs_FACE); explorer.More(); explorer.Next()) {
        shapeFaces.push_back(TopoDS::Face(explorer.Current()));
    }

    // Collect all unmarked 2D faces into a new vector
    std::vector<TopoDS_Face> unmarkedFaces;
    for (unsigned int i = 0; i < faces.size(); ++i) {
        if (faces[i]->getRepresentation() == FaceRepresentation::Common) {
            unmarkedFaces.push_back(occFaces[i]);
        }
    }

    // Attempt to map the drawing faces to shape faces and then mark the geometry faces accordingly
    auto mapping = ShapeUtils::mapImageFacesToModelFaces(unmarkedFaces, shapeFaces, projector, false);
    unsigned int j = 0;
    for (unsigned int i = 0; i < faces.size(); ++i) {
        if (faces[i]->getRepresentation() == FaceRepresentation::Common) {
            auto it = mapping.find(j);
            if (it == mapping.end()) {
                // 2D faces with no 3D face assigned are the voids
                faces[i]->setRepresentation(FaceRepresentation::Hollow);
            }
            else {
                // The faces in the result were either mapped or flagged as problematic
                faces[i]->setRepresentation(it->second < 0 ? FaceRepresentation::Failed : FaceRepresentation::Opaque);
            }
            j++;
        }
    }
}

//! returns the position of the first visible vertex within snap radius of newAnchorPoint.  newAnchorPoint
//! should be unscaled in conventional coordinates.  if no suitable vertex is found, newAnchorPoint
//! is returned. the result is unscaled and inverted?
Base::Vector3d DrawViewPart::snapHighlightToVertex(Base::Vector3d newAnchorPoint,
                                                   double radius) const
{
    if (!Preferences::snapDetailHighlights()) {
        return newAnchorPoint;
    }

    double snapRadius = radius * Preferences::detailSnapRadius();
    double dvpScale = getScale();
    std::vector<Base::Vector3d> vertexPoints;
    auto vertsAll = getVertexGeometry();
    double nearDistance{std::numeric_limits<double>::max()};
    Base::Vector3d nearPoint{newAnchorPoint};
    for (auto& vert: vertsAll) {
        if (vert->getHlrVisible()) {
            Base::Vector3d vertPointUnscaled = DU::invertY(vert->point()) / dvpScale;
            double distanceToVertex = (vertPointUnscaled - newAnchorPoint).Length();
            if (distanceToVertex < snapRadius &&
                distanceToVertex < nearDistance) {
                nearDistance = distanceToVertex;
                nearPoint = vertPointUnscaled;
            }
        }
    }
    return nearPoint;
}


//retrieve all the face hatches associated with this dvp
std::vector<TechDraw::DrawHatch*> DrawViewPart::getHatches() const
{
    std::vector<TechDraw::DrawHatch*> result;
    std::vector<App::DocumentObject*> children = getInList();
    for (auto& child : children) {
        if (child->isDerivedFrom<DrawHatch>() && !child->isRemoving()) {
            TechDraw::DrawHatch* hatch = static_cast<TechDraw::DrawHatch*>(child);
            // the InList has one entry per link: list a hatch linking here twice only once
            if (std::find(result.begin(), result.end(), hatch) == result.end()) {
                result.push_back(hatch);
            }
        }
    }
    return result;
}

//retrieve all the geometric hatches associated with this dvp
std::vector<TechDraw::DrawGeomHatch*> DrawViewPart::getGeomHatches() const
{
    std::vector<TechDraw::DrawGeomHatch*> result;
    std::vector<App::DocumentObject*> children = getInList();
    for (auto& child : children) {
        if (child->isDerivedFrom<DrawGeomHatch>()
            && !child->isRemoving()) {
            TechDraw::DrawGeomHatch* geom = static_cast<TechDraw::DrawGeomHatch*>(child);
            // the InList has one entry per link: list a hatch linking here twice only once,
            // keeping the creation order, which is the painting order
            if (std::find(result.begin(), result.end(), geom) == result.end()) {
                result.push_back(geom);
            }
        }
    }
    return result;
}

//return *unique* list of Dimensions which reference this DVP
//if the dimension has two references to this dvp, it will appear twice in
//the inlist
std::vector<TechDraw::DrawViewDimension*> DrawViewPart::getDimensions() const
{
    std::vector<TechDraw::DrawViewDimension*> result;
    std::vector<App::DocumentObject*> children = getInList();
    std::sort(children.begin(), children.end(), std::less<>());
    std::vector<App::DocumentObject*>::iterator newEnd =
        std::unique(children.begin(), children.end());
    for (std::vector<App::DocumentObject*>::iterator it = children.begin(); it != newEnd; ++it) {
        if ((*it)->isDerivedFrom<DrawViewDimension>()) {
            TechDraw::DrawViewDimension* dim = static_cast<TechDraw::DrawViewDimension*>(*it);
            result.push_back(dim);
        }
    }
    return result;
}

std::vector<TechDraw::DrawViewBalloon*> DrawViewPart::getBalloons() const
{
    std::vector<TechDraw::DrawViewBalloon*> result;
    std::vector<App::DocumentObject*> children = getInList();
    std::sort(children.begin(), children.end(), std::less<>());
    std::vector<App::DocumentObject*>::iterator newEnd =
        std::unique(children.begin(), children.end());
    for (std::vector<App::DocumentObject*>::iterator it = children.begin(); it != newEnd; ++it) {
        if ((*it)->isDerivedFrom<DrawViewBalloon>()) {
            TechDraw::DrawViewBalloon* balloon = static_cast<TechDraw::DrawViewBalloon*>(*it);
            result.push_back(balloon);
        }
    }
    return result;
}

const std::vector<TechDraw::VertexPtr> DrawViewPart::getVertexGeometry() const
{
    if (geometryObject) {
        return geometryObject->getVertexGeometry();
    }
    return std::vector<TechDraw::VertexPtr>();
}


//! TechDraw vertex names run from 0 to n-1
TechDraw::VertexPtr DrawViewPart::getVertex(std::string vertexName) const
{
    // Base::Console().message("DVP::getVertex({})\n", vertexName);
    auto vertexIndex = DrawUtil::getIndexFromName(vertexName);
    auto vertex = getProjVertexByIndex(vertexIndex);
    return vertex;
}

//! returns existing BaseGeom of 2D Edge
//! TechDraw edge names run from 0 to n-1
TechDraw::BaseGeomPtr DrawViewPart::getEdge(std::string edgeName) const
{
    const std::vector<TechDraw::BaseGeomPtr>& geoms = getEdgeGeometry();
    if (geoms.empty()) {
        //should not happen
        return nullptr;
    }
    size_t iEdge = DrawUtil::getIndexFromName(edgeName);
    if ((unsigned)iEdge >= geoms.size()) {
        return nullptr;
    }
    return geoms.at(iEdge);
}

App::DocumentObject* DrawViewPart::getSubObject(const char* subname,
                                                PyObject** pyObj,
                                                Base::Matrix4D* mat,
                                                bool transform,
                                                int depth) const
{
    while (subname && *subname == '.') {
        ++subname;
    }

    if (!subname || std::strncmp(subname, "Edge", 4) != 0 || !subname[4]) {
        return DrawView::getSubObject(subname, pyObj, mat, transform, depth);
    }

    try {
        const auto edge = getEdge(subname);
        if (!edge) {
            // No such edge (yet): still return the view, leaving pyObj unset, as any
            // document object does for an element it lacks. Callers such as the
            // selection dereference the object they get back.
            return DrawView::getSubObject(subname, pyObj, mat, transform, depth);
        }
        if (pyObj) {
            // GeometryObject stores projected edges in the same inverted-Y
            // coordinate system used by the Qt page. Sketcher uses a
            // conventional right-handed XY plane, so convert the edge before
            // removing the view's presentation rotation and scale.
            TopoDS_Shape localEdge = ShapeUtils::fromQt(edge->getOCCEdge());
            const gp_Ax2 localAxes;
            if (!DrawUtil::fpCompare(Rotation.getValue(), 0.0)) {
                localEdge =
                    ShapeUtils::rotateShape(localEdge, localAxes, -Rotation.getValue());
            }
            const double viewScale = getScale();
            if (!DrawUtil::fpCompare(viewScale, 1.0) && viewScale > Precision::Confusion()) {
                localEdge = ShapeUtils::scaleShape(localEdge, 1.0 / viewScale);
            }
            Part::TopoShape shape(localEdge, getID(), getDocument()->getStringHasher());
            *pyObj = Py::new_reference_to(Part::shape2pyshape(shape));
        }
        return const_cast<DrawViewPart*>(this);
    }
    catch (const Base::Exception&) {
        return DrawView::getSubObject(subname, pyObj, mat, transform, depth);
    }
}


//! returns existing 2d Face
//! TechDraw face names run from 0 to n-1
TechDraw::FacePtr DrawViewPart::getFace(std::string faceName) const
{
    const std::vector<TechDraw::FacePtr>& faces = getFaceGeometry();
    if (faces.empty()) {
        //should not happen
        return nullptr;
    }
    size_t iFace = DrawUtil::getIndexFromName(faceName);
    if (iFace >= faces.size()) {
        return nullptr;
    }
    return faces.at(iFace);
}


const std::vector<TechDraw::FacePtr> DrawViewPart::getFaceGeometry() const
{
    std::vector<TechDraw::FacePtr> result;
    if (waitingForFaces() || !geometryObject) {
        return std::vector<TechDraw::FacePtr>();
    }
    return geometryObject->getFaceGeometry();
}

const BaseGeomPtrVector DrawViewPart::getEdgeGeometry() const
{
    if (geometryObject) {
        return geometryObject->getEdgeGeometry();
    }
    return BaseGeomPtrVector();
}

//! returns existing BaseGeom of 2D Edge(idx)
TechDraw::BaseGeomPtr DrawViewPart::getGeomByIndex(int idx) const
{
    const std::vector<TechDraw::BaseGeomPtr>& geoms = getEdgeGeometry();
    if (geoms.empty()) {
        return nullptr;
    }
    if (idx >= (int)geoms.size()) {
        return nullptr;
    }
    return geoms.at(idx);
}

//! returns existing geometry of 2D Vertex(idx)
TechDraw::VertexPtr DrawViewPart::getProjVertexByIndex(int idx) const
{
    const std::vector<TechDraw::VertexPtr>& geoms = getVertexGeometry();
    if (geoms.empty()) {
       return nullptr;
    }
    if ((unsigned)idx >= geoms.size()) {
        return nullptr;
    }
    return geoms.at(idx);
}

TechDraw::VertexPtr DrawViewPart::getProjVertexByCosTag(std::string cosTag)
{
    std::vector<TechDraw::VertexPtr> gVerts = getVertexGeometry();
    if (gVerts.empty()) {
        return nullptr;
    }

    for (auto& gv : gVerts) {
        if (gv->getCosmeticTag() == cosTag) {
            return gv;
        }
    }
    return nullptr;
}


//! returns existing geometry of 2D Face(idx)
std::vector<TechDraw::BaseGeomPtr> DrawViewPart::getFaceEdgesByIndex(int idx) const
{
    std::vector<TechDraw::BaseGeomPtr> result;
    const std::vector<TechDraw::FacePtr>& faces = getFaceGeometry();
    if (idx < (int)faces.size()) {
        TechDraw::FacePtr projFace = faces.at(idx);
        for (auto& w : projFace->wires) {
            for (auto& g : w->geoms) {
                if (g->getCosmetic()) {
                    //if g is cosmetic, we should skip it
                    continue;
                }
                else {
                    result.push_back(g);
                }
            }
        }
    }
    return result;
}

std::vector<TopoDS_Wire> DrawViewPart::getWireForFace(int idx) const
{
    std::vector<TopoDS_Wire> result;
    std::vector<TopoDS_Edge> edges;
    const std::vector<TechDraw::FacePtr>& faces = getFaceGeometry();
    TechDraw::FacePtr ourFace = faces.at(idx);
    for (auto& w : ourFace->wires) {
        edges.clear();
        for (auto& g : w->geoms) {
            edges.push_back(g->getOCCEdge());
        }
        TopoDS_Wire occwire = EdgeWalker::makeCleanWire(edges);
        result.push_back(occwire);
    }

    return result;
}

Base::BoundBox3d DrawViewPart::getBoundingBox() const { return bbox; }

double DrawViewPart::getBoxX() const
{
    Base::BoundBox3d bbx = getBoundingBox();//bbox is already scaled & centered!
    return (bbx.MaxX - bbx.MinX);
}

double DrawViewPart::getBoxY() const
{
    Base::BoundBox3d bbx = getBoundingBox();
    return (bbx.MaxY - bbx.MinY);
}

QRectF DrawViewPart::getRect() const
{
    //    Base::Console().message("DVP::getRect() - {}\n", getNameInDocument());
    double x = getBoxX();
    double y = getBoxY();
    return QRectF(0.0, 0.0, x, y);
}

//returns a compound of all the visible projected edges
TopoDS_Shape DrawViewPart::getEdgeCompound() const
{
    BRep_Builder builder;
    TopoDS_Compound result;
    builder.MakeCompound(result);
    if (geometryObject) {
        if (!geometryObject->getVisHard().IsNull()) {
            builder.Add(result, geometryObject->getVisHard());
        }
        if (!geometryObject->getVisOutline().IsNull()) {
            builder.Add(result, geometryObject->getVisOutline());
        }
        if (!geometryObject->getVisSeam().IsNull()) {
            builder.Add(result, geometryObject->getVisSeam());
        }
        if (!geometryObject->getVisSmooth().IsNull()) {
            builder.Add(result, geometryObject->getVisSmooth());
        }
    }
    //check for empty compound
    if (!result.IsNull() && TopoDS_Iterator(result).More()) {
        return result;
    }
    return TopoDS_Shape();
}

// returns the (unscaled) bounds of the visible lines along the alignment vector.
// alignment vector is already projected onto our CS, so only has X,Y components
// used in calculating the length of a section line
std::pair<double, double>
DrawViewPart::getBoundsAlongVector(Base::Vector3d alignmentVector)
{
    double alignmentAngle = atan2(alignmentVector.y, alignmentVector.x) * -1.0;
    gp_Ax2 OXYZ;//shape has already been projected and we will rotate around Z
    if (getEdgeCompound().IsNull()) {
        return {-0.5, 0.5};
    }
    TopoDS_Shape rotatedShape = ShapeUtils::rotateShape(
        getEdgeCompound(), OXYZ, Base::toDegrees(alignmentAngle));
    Bnd_Box shapeBox;
    shapeBox.SetGap(0.0);
    BRepBndLib::AddOptimal(rotatedShape, shapeBox);
    double xMin = 0, xMax = 0, yMin = 0, yMax = 0, zMin = 0, zMax = 0;
    shapeBox.Get(xMin, yMin, zMin, xMax, yMax, zMax);
    return {xMin / getScale(), xMax / getScale()};
}

// returns the (unscaled) size of the visible lines along the alignment vector.
double DrawViewPart::getSizeAlongVector(Base::Vector3d alignmentVector)
{
    const auto bounds = getBoundsAlongVector(alignmentVector);
    return bounds.second - bounds.first;
}

//used to project a pt (ex SectionOrigin) onto paper plane
Base::Vector3d DrawViewPart::projectPoint(const Base::Vector3d& pt, bool invert) const
{
    //    Base::Console().message("DVP::projectPoint({}, {}\n",
    //                            DrawUtil::formatVector(pt), invert);
    Base::Vector3d stdOrg(0.0, 0.0, 0.0);
    gp_Ax2 viewAxis = getProjectionCS(stdOrg);
    gp_Pnt gPt(pt.x, pt.y, pt.z);

    HLRAlgo_Projector projector(viewAxis);
    gp_Pnt2d prjPnt;
    projector.Project(gPt, prjPnt);
    Base::Vector3d result(prjPnt.X(), prjPnt.Y(), 0.0);
    if (invert) {
        result = DrawUtil::invertY(result);
    }
    return result;
}

//project an edge onto the paper plane
BaseGeomPtr DrawViewPart::projectEdge(const TopoDS_Edge& e) const
{
    Base::Vector3d stdOrg(0.0, 0.0, 0.0);
    gp_Ax2 viewAxis = getProjectionCS(stdOrg);

    gp_Pln plane(viewAxis);
    TopoDS_Face paper = BRepBuilderAPI_MakeFace(plane);
    BRepAlgo_NormalProjection projector(paper);
    projector.Add(e);
    projector.Build();
    TopoDS_Shape s = projector.Projection();
    return BaseGeom::baseFactory(TopoDS::Edge(s));
}

bool DrawViewPart::waitingForResult() const
{
    if (waitingForHlr() || waitingForFaces()) {
        return true;
    }
    return false;
}

bool DrawViewPart::hasGeometry() const
{
    if (!geometryObject) {
        return false;
    }

    const std::vector<TechDraw::VertexPtr>& verts = getVertexGeometry();
    const std::vector<TechDraw::BaseGeomPtr>& edges = getEdgeGeometry();

    return !(verts.empty() && edges.empty());
}

//convert a vector in local XY coords into a coordinate system in global
//coordinates aligned to the vector.
//Note that this CS may not have the ideal XDirection for the derived view
//(likely a DrawViewSection) and the user may need to adjust the XDirection
//in the derived view.
gp_Ax2 DrawViewPart::localVectorToCS(const Base::Vector3d localUnit) const
{
    //    Base::Console().message("DVP::localVectorToCS({})\n", DU::formatVector((localUnit)));
    double angle = atan2(localUnit.y, localUnit.x);//radians
    gp_Ax1 rotateAxisDir(gp_Pnt(0.0, 0.0, 0.0), getProjectionCS().Direction());
    gp_Vec gOldX = getProjectionCS().XDirection();
    gp_Vec gNewDirection = gOldX.Rotated(rotateAxisDir, angle);
    gp_Vec gNewY = getProjectionCS().Direction();
    gp_Vec gNewX = (gNewDirection.Crossed(gNewY).Reversed());
    if (gNewX.IsParallel(gOldX, EWTOLERANCE)) {
        //if the X directions are parallel, the view is rotating around X, so
        //we should use the original X to prevent unwanted mirroring.
        //There might be a better choice of tolerance than EWTOLERANCE
        gNewX = gOldX;
    }

    return {gp_Pnt(0.0, 0.0, 0.0), gp_Dir(gNewDirection), gp_Dir(gNewX)};
}


Base::Vector3d DrawViewPart::localVectorToDirection(const Base::Vector3d localUnit) const
{
    //    Base::Console().message("DVP::localVectorToDirection() - localUnit: {}\n", DrawUtil::formatVector(localUnit));
    gp_Ax2 cs = localVectorToCS(localUnit);
    return Base::convertTo<Base::Vector3d>(cs.Direction());
}

gp_Ax2 DrawViewPart::getProjectionCS(const Base::Vector3d pt) const
{
    //    Base::Console().message("DVP::getProjectionCS() - {} - {}\n", getNameInDocument(), Label.getValue());
    Base::Vector3d direction = Direction.getValue();
    gp_Dir gDir(direction.x, direction.y, direction.z);
    Base::Vector3d xDir = getXDirection();
    gp_Dir gXDir(xDir.x, xDir.y, xDir.z);
    gp_Pnt gOrg(pt.x, pt.y, pt.z);
    gp_Ax2 viewAxis(gOrg, gDir);
    try {
        viewAxis = gp_Ax2(gOrg, gDir, gXDir);
    }
    catch (...) {
        Base::Console().warning("DVP - {} - failed to create projection CS\n", getNameInDocument());
    }
    return viewAxis;
}

gp_Ax2 DrawViewPart::getRotatedCS(const Base::Vector3d basePoint) const
{
    //    Base::Console().message("DVP::getRotatedCS() - {} - {}\n", getNameInDocument(), Label.getValue());
    gp_Ax2 unrotated = getProjectionCS(basePoint);
    gp_Ax1 rotationAxis(Base::convertTo<gp_Pnt>(basePoint), unrotated.Direction());
    double angleRad = Base::toRadians(Rotation.getValue());
    gp_Ax2 rotated = unrotated.Rotated(rotationAxis, -angleRad);
    return rotated;
}

gp_Ax2 DrawViewPart::getViewAxis(const Base::Vector3d& pt, const Base::Vector3d& direction,
                                 const bool flip) const
{
    (void)direction;
    (void)flip;
    Base::Console().message("DVP::getViewAxis - deprecated. Use getProjectionCS.\n");
    return getProjectionCS(pt);
}

//TODO: make saveShape a property

Base::Vector3d DrawViewPart::getOriginalCentroid() const { return m_saveCentroid; }

Base::Vector3d DrawViewPart::getCurrentCentroid() const
{
    TopoDS_Shape shape = getSourceShape();
    if (shape.IsNull()) {
        return Base::Vector3d(0.0, 0.0, 0.0);
    }
    gp_Ax2 cs = getProjectionCS();
    gp_Pnt gCenter = ShapeUtils::findCentroid(shape, cs);
    return Base::convertTo<Base::Vector3d>(gCenter);
}

std::vector<DrawViewSection*> DrawViewPart::getSectionRefs() const
{
    std::vector<DrawViewSection*> result;
    std::vector<App::DocumentObject*> inObjs = getInList();
    for (auto& o : inObjs) {
        if (o->isDerivedFrom<DrawViewSection>()) {
            // expressions can add extra links to this DVP so we keep only
            // objects that are BaseViews
            auto section = static_cast<TechDraw::DrawViewSection*>(o);
            auto base = section->BaseView.getValue();
            if (base == this) {
                result.push_back(section);
            }
        }
    }
    return result;
}

std::vector<DrawViewDetail*> DrawViewPart::getDetailRefs() const
{
    std::vector<DrawViewDetail*> result;
    std::vector<App::DocumentObject*> inObjs = getInList();
    for (auto& o : inObjs) {
        if (o->isDerivedFrom<DrawViewDetail>() &&
            !o->isRemoving() ) {
            // expressions can add extra links to this DVP so we keep only
            // objects that are BaseViews
            auto detail = static_cast<TechDraw::DrawViewDetail*>(o);
            auto base = detail->BaseView.getValue();
            if (base == this) {
                result.push_back(detail);
            }

        }
    }
    return result;
}

const BaseGeomPtrVector DrawViewPart::getVisibleFaceEdges() const
{
    if (!geometryObject) {
        return {};
    }
    return geometryObject->getVisibleFaceEdges(SmoothVisible.getValue(), SeamVisible.getValue());
}

bool DrawViewPart::handleFaces()
{
    return Preferences::getPreferenceGroup("General")->GetBool("HandleFaces", true);
}

bool DrawViewPart::identifyVoids()
{
    return Preferences::getPreferenceGroup("General")->GetBool("IdentifyVoids", true);
}

//! remove features that are useless without this DVP
//! hatches, geomhatches, dimensions, ...
void DrawViewPart::unsetupObject()
{
//    Base::Console().message("DVP::unsetupObject()\n");
    nowUnsetting = true;
    App::Document* doc = getDocument();
    std::string docName = doc->getName();

    // Remove the View's Hatches from document
    std::vector<TechDraw::DrawHatch*> hatches = getHatches();
    std::vector<TechDraw::DrawHatch*>::iterator it = hatches.begin();
    for (; it != hatches.end(); it++) {
        std::string viewName = (*it)->getNameInDocument();
        Base::Interpreter().runStringArg("App.getDocument(\"%s\").removeObject(\"%s\")",
                                         docName.c_str(), viewName.c_str());
    }

    // Remove the View's GeomHatches from document
    std::vector<TechDraw::DrawGeomHatch*> gHatches = getGeomHatches();
    std::vector<TechDraw::DrawGeomHatch*>::iterator it2 = gHatches.begin();
    for (; it2 != gHatches.end(); it2++) {
        std::string viewName = (*it2)->getNameInDocument();
        Base::Interpreter().runStringArg("App.getDocument(\"%s\").removeObject(\"%s\")",
                                         docName.c_str(), viewName.c_str());
    }

    // Remove Dimensions which reference this DVP
    // must use page->removeObject first
    TechDraw::DrawPage* page = findParentPage();
    if (page) {
        std::vector<TechDraw::DrawViewDimension*> dims = getDimensions();
        std::vector<TechDraw::DrawViewDimension*>::iterator it3 = dims.begin();
        for (; it3 != dims.end(); it3++) {
            page->removeView(*it3);
            const char* name = (*it3)->getNameInDocument();
            if (name) {
                Base::Interpreter().runStringArg("App.getDocument(\"%s\").removeObject(\"%s\")",
                                                 docName.c_str(), name);
            }
        }
    }

    // Remove Balloons which reference this DVP
    // must use page->removeObject first
    page = findParentPage();
    if (page) {
        std::vector<TechDraw::DrawViewBalloon*> balloons = getBalloons();
        std::vector<TechDraw::DrawViewBalloon*>::iterator it3 = balloons.begin();
        for (; it3 != balloons.end(); it3++) {
            page->removeView(*it3);
            const char* name = (*it3)->getNameInDocument();
            if (name) {
                Base::Interpreter().runStringArg("App.getDocument(\"%s\").removeObject(\"%s\")",
                                                 docName.c_str(), name);
            }
        }
    }

    // Remove the View's break and broken-out section objects. Breaks also holds the model
    // objects (sketches, edges) that a DrawBrokenView uses as break definitions: those are not
    // owned by the view. A break or section that another view also lists stays with that view.
    // Removing them changes Breaks and BrokenOutSections, so collect the names first.
    auto ownedNames = objectsOwnedByView<DrawViewBreak>(*this, &DrawViewPart::Breaks);
    const auto sectionNames =
        objectsOwnedByView<DrawViewBrokenOutSection>(*this, &DrawViewPart::BrokenOutSections);
    ownedNames.insert(ownedNames.end(), sectionNames.begin(), sectionNames.end());
    for (const auto& name : ownedNames) {
        if (doc->getObject(name.c_str())) {
            doc->removeObject(name.c_str());
        }
    }
}

bool DrawViewPart::checkXDirection() const
{
    //    Base::Console().message("DVP::checkXDirection()\n");
    Base::Vector3d xDir = XDirection.getValue();
    if (DrawUtil::fpCompare(xDir.Length(), 0.0)) {
        return false;
    }
    return true;
}

Base::Vector3d DrawViewPart::getXDirection() const
{
    //    Base::Console().message("DVP::getXDirection() - {}\n", Label.getValue());
    Base::Vector3d result(1.0, 0.0, 0.0);//default X
    App::Property* prop = getPropertyByName("XDirection");
    if (prop) {//have an XDirection property
        Base::Vector3d propVal = XDirection.getValue();
        if (DrawUtil::fpCompare(propVal.Length(), 0.0)) {//but it has no value
            Base::Vector3d dir = Direction.getValue();   //make a sensible default
            Base::Vector3d org(0.0, 0.0, 0.0);
            result = getLegacyX(org, dir);
        } else {
            result = propVal;	//normal case.  XDirection is set.
        }
    }
    else {                                        //no Property.  can this happen?
        Base::Vector3d dir = Direction.getValue();//make a sensible default
        Base::Vector3d org(0.0, 0.0, 0.0);
        result = getLegacyX(org, dir);
    }
    return result;
}


void DrawViewPart::rotate(const RotationMotion& motion)
{
    std::pair<Base::Vector3d, Base::Vector3d> newDirs;
    if (motion == RotationMotion::Right)
        newDirs = getDirsFromFront(ProjDirection::Left);// Front -> Right -> Rear -> Left -> Front
    else if (motion == RotationMotion::Left)
        newDirs = getDirsFromFront(ProjDirection::Right);// Front -> Left -> Rear -> Right -> Front
    else if (motion == RotationMotion::Up)
        newDirs = getDirsFromFront(ProjDirection::Bottom);// Front -> Top -> Rear -> Bottom -> Front
    else if (motion == RotationMotion::Down)
        newDirs = getDirsFromFront(ProjDirection::Top);// Front -> Bottom -> Rear -> Top -> Front

    Direction.setValue(newDirs.first);
    XDirection.setValue(newDirs.second);
    recompute();
}

void DrawViewPart::spin(const SpinDirection& spindirection)
{
    double angle;
    if (spindirection == SpinDirection::CW)
        angle = std::numbers::pi / 2.0;// Top -> Right -> Bottom -> Left -> Top
    if (spindirection == SpinDirection::CCW)
        angle = -std::numbers::pi / 2.0;// Top -> Left -> Bottom -> Right -> Top

    spin(angle);
}

void DrawViewPart::spin(double angle)
{
    Base::Vector3d org(0.0, 0.0, 0.0);
    Base::Vector3d curRot = getXDirection();
    Base::Vector3d curDir = Direction.getValue();
    Base::Vector3d newRot = DrawUtil::vecRotate(curRot, angle, curDir, org);

    XDirection.setValue(newRot);
    recompute();
}

std::pair<Base::Vector3d, Base::Vector3d> DrawViewPart::getDirsFromFront(ProjDirection viewType)
{
    //    Base::Console().message("DVP::getDirsFromFront({})\n", viewType);
    std::pair<Base::Vector3d, Base::Vector3d> result;

    Base::Vector3d projDir, rotVec;

    Base::Vector3d org(0.0, 0.0, 0.0);
    gp_Ax2 anchorCS = getProjectionCS(org);
    gp_Pnt gOrg(0.0, 0.0, 0.0);
    gp_Dir gDir = anchorCS.Direction();
    gp_Dir gXDir = anchorCS.XDirection();
    gp_Dir gYDir = anchorCS.YDirection();
    gp_Ax1 gUpAxis(gOrg, gYDir);
    gp_Ax2 newCS;

    double angle = std::numbers::pi / 2.0;//90*

    if (viewType == ProjDirection::Right) {
        newCS = anchorCS.Rotated(gUpAxis, angle);
        projDir = dir2vec(newCS.Direction());
        rotVec = dir2vec(newCS.XDirection());
    }
    else if (viewType == ProjDirection::Left) {
        newCS = anchorCS.Rotated(gUpAxis, -angle);
        projDir = dir2vec(newCS.Direction());
        rotVec = dir2vec(newCS.XDirection());
    }
    else if (viewType == ProjDirection::Top) {
        projDir = dir2vec(gYDir);
        rotVec = dir2vec(gXDir);
    }
    else if (viewType == ProjDirection::Bottom) {
        projDir = dir2vec(gYDir.Reversed());
        rotVec = dir2vec(gXDir);
    }
    else if (viewType == ProjDirection::Rear) {
        projDir = dir2vec(gDir.Reversed());
        rotVec = dir2vec(gXDir.Reversed());
    }
    else if (viewType == ProjDirection::FrontTopLeft) {
        gp_Dir newDir = gp_Dir(gp_Vec(gDir) - gp_Vec(gXDir) + gp_Vec(gYDir));
        projDir = dir2vec(newDir);
        gp_Dir newXDir = gp_Dir(gp_Vec(gXDir) + gp_Vec(gDir));
        rotVec = dir2vec(newXDir);
    }
    else if (viewType == ProjDirection::FrontTopRight) {
        gp_Dir newDir = gp_Dir(gp_Vec(gDir) + gp_Vec(gXDir) + gp_Vec(gYDir));
        projDir = dir2vec(newDir);
        gp_Dir newXDir = gp_Dir(gp_Vec(gXDir) - gp_Vec(gDir));
        rotVec = dir2vec(newXDir);
    }
    else if (viewType == ProjDirection::FrontBottomLeft) {
        gp_Dir newDir = gp_Dir(gp_Vec(gDir) - gp_Vec(gXDir) - gp_Vec(gYDir));
        projDir = dir2vec(newDir);
        gp_Dir newXDir = gp_Dir(gp_Vec(gXDir) + gp_Vec(gDir));
        rotVec = dir2vec(newXDir);
    }
    else if (viewType == ProjDirection::FrontBottomRight) {
        gp_Dir newDir = gp_Dir(gp_Vec(gDir) + gp_Vec(gXDir) - gp_Vec(gYDir));
        projDir = dir2vec(newDir);
        gp_Dir newXDir = gp_Dir(gp_Vec(gXDir) - gp_Vec(gDir));
        rotVec = dir2vec(newXDir);
    }

    return std::make_pair(projDir, rotVec);
}

Base::Vector3d DrawViewPart::dir2vec(gp_Dir d)
{
    return Base::Vector3d(d.X(), d.Y(), d.Z());
}

Base::Vector3d DrawViewPart::getLegacyX(const Base::Vector3d& pt, const Base::Vector3d& axis,
                                        const bool flip) const
{
    gp_Ax2 viewAxis = ShapeUtils::legacyViewAxis1(pt, axis, flip);
    gp_Dir gXDir = viewAxis.XDirection();
    return Base::Vector3d(gXDir.X(), gXDir.Y(), gXDir.Z());
}

// reference dimensions & their vertices
// these routines may be obsolete

void DrawViewPart::updateReferenceVert(std::string tag, Base::Vector3d loc2d)
{
    for (auto& v : m_referenceVerts) {
        if (v->getTagAsString() == tag) {
            v->point(loc2d);
            break;
        }
    }
}

void DrawViewPart::addReferencesToGeom()
{
    std::vector<TechDraw::VertexPtr> gVerts = getVertexGeometry();
    gVerts.insert(gVerts.end(), m_referenceVerts.begin(), m_referenceVerts.end());
    getGeometryObject()->setVertexGeometry(gVerts);
}

//add a vertex that is not part of the geometry, but is used by
//ex. LandmarkDimension as a reference
std::string DrawViewPart::addReferenceVertex(Base::Vector3d v)
{
    std::string refTag;
    Base::Vector3d scaledV = v;
    TechDraw::VertexPtr ref(std::make_shared<TechDraw::Vertex>(scaledV));
    ref->isReference(true);
    refTag = ref->getTagAsString();
    m_referenceVerts.push_back(ref);
    return refTag;
}

void DrawViewPart::removeReferenceVertex(std::string tag)
{
    std::vector<TechDraw::VertexPtr> newRefVerts;
    for (auto& v : m_referenceVerts) {
        if (v->getTagAsString() != tag) {
            newRefVerts.push_back(v);
        }
        else {
            //            delete v;  //??? who deletes v?
        }
    }
    m_referenceVerts = newRefVerts;
    resetReferenceVerts();
}

//! remove reference vertexes from the view geometry
void DrawViewPart::removeAllReferencesFromGeom()
{
    //    Base::Console().message("DVP::removeAllReferencesFromGeom()\n");
    if (!m_referenceVerts.empty()) {
        std::vector<TechDraw::VertexPtr> gVerts = getVertexGeometry();
        std::vector<TechDraw::VertexPtr> newVerts;
        for (auto& gv : gVerts) {
            if (!gv->isReference()) {
                newVerts.push_back(gv);
            }
        }
        getGeometryObject()->setVertexGeometry(newVerts);
    }
}

void DrawViewPart::resetReferenceVerts()
{
    //    Base::Console().message("DVP::resetReferenceVerts() {}\n", getNameInDocument());
    removeAllReferencesFromGeom();
    addReferencesToGeom();
}

void DrawViewPart::handleChangedPropertyType(Base::XMLReader &reader, const char * TypeName, App::Property * prop)
{
    if (prop == &Direction) {
        // Direction was PropertyVector, then briefly PropertyDirection, now back to PropertyVector
        App::PropertyDirection tmp;
        if (tmp.getTypeId().getName() == TypeName) {
            tmp.setContainer(this);
            tmp.Restore(reader);
            auto tmpValue = tmp.getValue();
            Direction.setValue(tmpValue);
        }
        return;
    }

    if (prop == &XDirection) {
        // XDirection was PropertyVector, then briefly PropertyDirection, now back to PropertyVector
        App::PropertyDirection tmp;
        if (tmp.getTypeId().getName() == TypeName) {
            tmp.setContainer(this);
            tmp.Restore(reader);
            auto tmpValue = tmp.getValue();
            XDirection.setValue(tmpValue);
        }
        return;
    }

    DrawView::handleChangedPropertyType(reader, TypeName, prop);
}

// true if owner->element is a cosmetic vertex
bool DrawViewPart::isCosmeticVertex(const std::string& element)
{
    auto vertexIndex = DrawUtil::getIndexFromName(element);
    auto vertex = getProjVertexByIndex(vertexIndex);
    if (vertex) {
        return vertex->getCosmetic();
    }
    return false;
}

// true if owner->element is a cosmetic edge
bool DrawViewPart::isCosmeticEdge(const std::string& element)
{
    auto edge = getEdge(element);
    if (edge && edge->source() == SourceType::COSMETICEDGE && edge->getCosmetic()) {
        return true;
    }
    return false;
}

// true if owner->element is a center line
bool DrawViewPart::isCenterLine(const std::string& element)
{
    auto edge = getEdge(element);
    if (edge && edge->source() == SourceType::CENTERLINE && edge->getCosmetic()) {
        return true;
    }
    return false;
}

// debugging ----------------------------------------------------------------------------

void DrawViewPart::dumpVerts(std::string text)
{
    if (!geometryObject) {
        Base::Console().message("no verts to dump yet\n");
        return;
    }
    std::vector<TechDraw::VertexPtr> gVerts = getVertexGeometry();
    Base::Console().message("{} - dumping {} vertGeoms\n", text, gVerts.size());
    for (auto& gv : gVerts) {
        gv->dump();
    }
}

void DrawViewPart::dumpCosVerts(std::string text)
{
    std::vector<TechDraw::CosmeticVertex*> cVerts = CosmeticVertexes.getValues();
    Base::Console().message("{} - dumping {} CosmeticVertexes\n", text, cVerts.size());
    for (auto& cv : cVerts) {
        cv->dump("a CV");
    }
}

void DrawViewPart::dumpCosEdges(std::string text)
{
    std::vector<TechDraw::CosmeticEdge*> cEdges = CosmeticEdges.getValues();
    Base::Console().message("{} - dumping {} CosmeticEdge\n", text, cEdges.size());
    for (auto& ce : cEdges) {
        ce->dump("a CE");
    }
}

PyObject* DrawViewPart::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new DrawViewPartPy(this), true);
    }
    return Py::new_reference_to(PythonObject);
}

// Python Drawing feature ---------------------------------------------------------

namespace App
{
/// @cond DOXERR
PROPERTY_SOURCE_TEMPLATE(TechDraw::DrawViewPartPython, TechDraw::DrawViewPart)
template<> const char* TechDraw::DrawViewPartPython::getViewProviderName() const
{
    return "TechDrawGui::ViewProviderViewPart";
}
template<>
PyObject* TechDraw::DrawViewPartPython::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::asObject(new FeaturePythonPyT<TechDraw::DrawViewPartPy>(this));
    }
    return Py::new_reference_to(PythonObject);
}
/// @endcond

// explicit template instantiation
template class TechDrawExport FeaturePythonT<TechDraw::DrawViewPart>;
}// namespace App

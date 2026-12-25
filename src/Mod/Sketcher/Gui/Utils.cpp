// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2021 Abdullah Tahiri
// SPDX-FileNotice: Part of the FreeCAD project.

/******************************************************************************
 *                                                                            *
 *   FreeCAD is free software: you can redistribute it and/or modify          *
 *   it under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1            *
 *   of the License, or (at your option) any later version.                   *
 *                                                                            *
 *   FreeCAD is distributed in the hope that it will be useful,               *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty              *
 *   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                  *
 *   See the GNU Lesser General Public License for more details.              *
 *                                                                            *
 *   You should have received a copy of the GNU Lesser General Public         *
 *   License along with FreeCAD. If not, see https://www.gnu.org/licenses     *
 *                                                                            *
 ******************************************************************************/

#include <QCursor>
#include <QDir>
#include <QDirIterator>
#include <QFileInfo>
#include <QLocale>
#include <QRegularExpression>

#include <algorithm>

#include <App/Application.h>
#include <App/Expression.h>
#include <App/ExpressionParser.h>
#include <App/ObjectIdentifier.h>
#include <App/Transactions.h>
#include <App/UserParameters.h>
#include <Base/Quantity.h>
#include <Base/Interpreter.h>
#include <Base/UnitsApi.h>
#include <Gui/ComboView.h>
#include <Gui/CommandT.h>
#include <Gui/Dialogs/DocumentParameters.h>
#include <Gui/Document.h>
#include <Gui/DockWindowManager.h>
#include <Gui/EditableDatumLabel.h>
#include <Gui/Selection/Selection.h>
#include <Gui/Notifications.h>
#include <Mod/Sketcher/App/GeometryFacade.h>
#include <Mod/Part/App/GeometryPy.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "DrawSketchHandler.h"
#include "Utils.h"
#include "ViewProviderSketch.h"


using namespace std;
using namespace SketcherGui;
using namespace Sketcher;

bool Sketcher::isCircle(const Part::Geometry& geom)
{
    return geom.is<Part::GeomCircle>();
}

std::unique_ptr<Sketcher::Constraint> SketcherGui::copyTransformedGroup(
    const Sketcher::Constraint& constraint,
    const std::vector<int>& geometry,
    int firstGeometry
)
{
    auto result = std::unique_ptr<Sketcher::Constraint>(constraint.copy());
    for (int index = 0; constraint.hasElement(index); ++index) {
        const int geoId = constraint.getGeoId(index);
        if (geoId == Sketcher::GeoEnum::GeoUndef) {
            continue;
        }
        auto member = std::ranges::find(geometry, geoId);
        if (member == geometry.end()) {
            return nullptr;
        }
        result->setGeoId(index, firstGeometry + static_cast<int>(member - geometry.begin()));
    }
    return result;
}

bool Sketcher::isArcOfCircle(const Part::Geometry& geom)
{
    return geom.is<Part::GeomArcOfCircle>();
}

bool Sketcher::isEllipse(const Part::Geometry& geom)
{
    return geom.is<Part::GeomEllipse>();
}

bool Sketcher::isArcOfEllipse(const Part::Geometry& geom)
{
    return geom.is<Part::GeomArcOfEllipse>();
}

bool Sketcher::isLineSegment(const Part::Geometry& geom)
{
    return geom.is<Part::GeomLineSegment>();
}

bool Sketcher::isArcOfHyperbola(const Part::Geometry& geom)
{
    return geom.is<Part::GeomArcOfHyperbola>();
}

bool Sketcher::isArcOfParabola(const Part::Geometry& geom)
{
    return geom.is<Part::GeomArcOfParabola>();
}

bool Sketcher::isBSplineCurve(const Part::Geometry& geom)
{
    return geom.is<Part::GeomBSplineCurve>();
}

bool Sketcher::isPeriodicBSplineCurve(const Part::Geometry& geom)
{
    if (geom.is<Part::GeomBSplineCurve>()) {
        auto* spline = static_cast<const Part::GeomBSplineCurve*>(&geom);
        return spline->isPeriodic();
    }
    return false;
}

bool Sketcher::isPoint(const Part::Geometry& geom)
{
    return geom.is<Part::GeomPoint>();
}

bool Sketcher::isCircleOrArc(const Part::Geometry& geo)
{
    return isCircle(geo) || isArcOfCircle(geo);
};

std::tuple<double, Base::Vector3d> Sketcher::getRadiusCenterCircleArc(const Part::Geometry* geo)
{
    if (isArcOfCircle(*geo)) {
        auto arc = static_cast<const Part::GeomArcOfCircle*>(geo);  // NOLINT
        return std::tuple<double, Base::Vector3d>(arc->getRadius(), arc->getCenter());
    }
    else if (isCircle(*geo)) {
        auto circ = static_cast<const Part::GeomCircle*>(geo);  // NOLINT
        return std::tuple<double, Base::Vector3d>(circ->getRadius(), circ->getCenter());
    }

    THROWM(Base::TypeError, "getRadiusCenterCircleArc - Neither an arc nor a circle")
};

bool SketcherGui::tryAutoRecompute(Sketcher::SketchObject* obj, bool& autoremoveredundants)
{
    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher"
    );
    bool autoRecompute = hGrp->GetBool("AutoRecompute", false);
    bool autoRemoveRedundants = hGrp->GetBool("AutoRemoveRedundants", false);

    // We need to make sure the solver has right redundancy information before trying to remove the
    // redundants. for example if a non-driving constraint has been added.
    if (autoRemoveRedundants && autoRecompute) {
        obj->solve();
    }

    if (autoRemoveRedundants) {
        obj->autoRemoveRedundants();
    }

    if (autoRecompute) {
        Gui::Command::updateActive();
    }

    autoremoveredundants = autoRemoveRedundants;

    return autoRecompute;
}

bool SketcherGui::tryAutoRecompute(Sketcher::SketchObject* obj)
{
    bool autoremoveredundants;

    return tryAutoRecompute(obj, autoremoveredundants);
}

void SketcherGui::tryAutoRecomputeIfNotSolve(Sketcher::SketchObject* obj)
{
    bool autoremoveredundants;

    if (!tryAutoRecompute(obj, autoremoveredundants)) {
        obj->solve();

        if (autoremoveredundants) {
            obj->autoRemoveRedundants();
        }
    }
}

void SketcherGui::closeAndRecompute(int& tid, bool abort, Sketcher::SketchObject* Obj)
{
    if (tid == App::NullTransaction) {
        tryAutoRecompute(Obj);
    }
    if (abort) {
        Gui::Command::abortCommand(tid);
        tryAutoRecompute(Obj);
    }
    else {
        tryAutoRecompute(Obj);
        Gui::Command::commitCommand(tid);
    }
}

std::string SketcherGui::getStrippedPythonExceptionString(const Base::Exception& e)
{
    std::string msg = e.what();

    if (msg.length() > 26 && msg.substr(0, 26) == "FreeCAD exception thrown (") {
        return msg.substr(26, msg.length() - 27);
    }
    else {
        return msg;
    }
}

bool SketcherGui::ReleaseHandler(Gui::Document* doc)
{
    if (doc) {
        if (doc->getInEdit() && doc->getInEdit()->isDerivedFrom<SketcherGui::ViewProviderSketch>()) {
            SketcherGui::ViewProviderSketch* vp = static_cast<SketcherGui::ViewProviderSketch*>(
                doc->getInEdit()
            );

            if (static_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit())->getSketchMode()
                == ViewProviderSketch::STATUS_SKETCH_UseHandler) {

                vp->purgeHandler();
                return true;
            }
        }
    }
    return false;
}

void SketcherGui::getIdsFromName(
    const std::string& name,
    const Sketcher::SketchObject* Obj,
    int& GeoId,
    PointPos& PosId
)
{
    GeoId = GeoEnum::GeoUndef;
    PosId = Sketcher::PointPos::none;

    if (name.size() > 4 && name.substr(0, 4) == "Edge") {
        GeoId = std::atoi(name.substr(4, 4000).c_str()) - 1;
        // A fixed-size block is selected by its handle, which is a point and not a curve.
        const auto* geo = Obj->getGeometry(GeoId);
        if (geo && isPoint(*geo)) {
            PosId = Sketcher::PointPos::start;
        }
    }
    else if (name.size() == 9 && name.substr(0, 9) == "RootPoint") {
        GeoId = Sketcher::GeoEnum::RtPnt;
        PosId = Sketcher::PointPos::start;
    }
    else if (name.size() == 6 && name.substr(0, 6) == "H_Axis") {
        GeoId = Sketcher::GeoEnum::HAxis;
    }
    else if (name.size() == 6 && name.substr(0, 6) == "V_Axis") {
        GeoId = Sketcher::GeoEnum::VAxis;
    }
    else if (name.size() > 12 && name.substr(0, 12) == "ExternalEdge") {
        GeoId = Sketcher::GeoEnum::RefExt + 1 - std::atoi(name.substr(12, 4000).c_str());
    }
    else if (name.size() > 6 && name.substr(0, 6) == "Vertex") {
        int VtId = std::atoi(name.substr(6, 4000).c_str()) - 1;
        Obj->getGeoVertexIndex(VtId, GeoId, PosId);
    }
}

std::vector<int> SketcherGui::getGeoIdsOfEdgesFromNames(
    const Sketcher::SketchObject* Obj,
    const std::vector<std::string>& names
)
{
    std::vector<int> geoids;

    for (const auto& name : names) {
        if (name.size() > 4 && name.substr(0, 4) == "Edge") {
            geoids.push_back(std::atoi(name.substr(4, 4000).c_str()) - 1);
        }
        else if (name.size() > 12 && name.substr(0, 12) == "ExternalEdge") {
            geoids.push_back(Sketcher::GeoEnum::RefExt + 1 - std::atoi(name.substr(12, 4000).c_str()));
        }
        else if (name.size() > 6 && name.substr(0, 6) == "Vertex") {
            int VtId = std::atoi(name.substr(6, 4000).c_str()) - 1;
            int GeoId;
            Sketcher::PointPos PosId;
            Obj->getGeoVertexIndex(VtId, GeoId, PosId);
            const Part::Geometry* geo = Obj->getGeometry(GeoId);
            if (geo->is<Part::GeomPoint>()) {
                geoids.push_back(GeoId);
            }
        }
    }

    return geoids;
}

bool SketcherGui::checkBothExternal(int GeoId1, int GeoId2)
{
    if (GeoId1 == GeoEnum::GeoUndef || GeoId2 == GeoEnum::GeoUndef) {
        return false;
    }
    else {
        return (GeoId1 < 0 && GeoId2 < 0);
    }
}

bool SketcherGui::isPointOrSegmentFixed(const Sketcher::SketchObject* Obj, int GeoId)
{
    const std::vector<Sketcher::Constraint*>& vals = Obj->Constraints.getValues();

    if (GeoId == GeoEnum::GeoUndef) {
        return false;
    }
    else {
        return checkConstraint(vals, Sketcher::Block, GeoId, Sketcher::PointPos::none)
            || GeoId <= Sketcher::GeoEnum::RtPnt;
    }
}

bool SketcherGui::areBothPointsOrSegmentsFixed(const Sketcher::SketchObject* Obj, int GeoId1, int GeoId2)
{
    const std::vector<Sketcher::Constraint*>& vals = Obj->Constraints.getValues();

    if (GeoId1 == GeoEnum::GeoUndef || GeoId2 == GeoEnum::GeoUndef) {
        return false;
    }
    else {
        return (
            (checkConstraint(vals, Sketcher::Block, GeoId1, Sketcher::PointPos::none)
             || GeoId1 <= Sketcher::GeoEnum::RtPnt)
            && (checkConstraint(vals, Sketcher::Block, GeoId2, Sketcher::PointPos::none)
                || GeoId2 <= Sketcher::GeoEnum::RtPnt)
        );
    }
}

bool SketcherGui::areAllPointsOrSegmentsFixed(
    const Sketcher::SketchObject* Obj,
    int GeoId1,
    int GeoId2,
    int GeoId3
)
{
    const std::vector<Sketcher::Constraint*>& vals = Obj->Constraints.getValues();

    if (GeoId1 == GeoEnum::GeoUndef || GeoId2 == GeoEnum::GeoUndef || GeoId3 == GeoEnum::GeoUndef) {
        return false;
    }
    else {
        return (
            (checkConstraint(vals, Sketcher::Block, GeoId1, Sketcher::PointPos::none)
             || GeoId1 <= Sketcher::GeoEnum::RtPnt)
            && (checkConstraint(vals, Sketcher::Block, GeoId2, Sketcher::PointPos::none)
                || GeoId2 <= Sketcher::GeoEnum::RtPnt)
            && (checkConstraint(vals, Sketcher::Block, GeoId3, Sketcher::PointPos::none)
                || GeoId3 <= Sketcher::GeoEnum::RtPnt)
        );
    }
}

bool SketcherGui::isSimpleVertex(const Sketcher::SketchObject* Obj, int GeoId, PointPos PosId)
{
    if (PosId == Sketcher::PointPos::start
        && (GeoId == Sketcher::GeoEnum::HAxis || GeoId == Sketcher::GeoEnum::VAxis)) {
        return true;
    }
    const Part::Geometry* geo = Obj->getGeometry(GeoId);
    if (geo->is<Part::GeomPoint>()) {
        return true;
    }
    else if (PosId == Sketcher::PointPos::mid) {
        return true;
    }
    else {
        return false;
    }
}

bool SketcherGui::isBsplineKnot(const Sketcher::SketchObject* Obj, int GeoId)
{
    auto gf = Obj->getGeometryFacade(GeoId);
    return (gf && gf->getInternalType() == Sketcher::InternalType::BSplineKnotPoint);
}

bool SketcherGui::isBsplineKnotOrEndPoint(
    const Sketcher::SketchObject* Obj,
    int GeoId,
    Sketcher::PointPos PosId
)
{
    // check first using geometry facade
    if (isBsplineKnot(Obj, GeoId)) {
        return true;
    }

    const Part::Geometry* geo = Obj->getGeometry(GeoId);
    // end points of B-Splines are also knots
    if (geo && geo->is<Part::GeomBSplineCurve>()
        && (PosId == Sketcher::PointPos::start || PosId == Sketcher::PointPos::end)) {
        return true;
    }

    return false;
}

bool SketcherGui::IsPointAlreadyOnCurve(
    int GeoIdCurve,
    int GeoIdPoint,
    Sketcher::PointPos PosIdPoint,
    Sketcher::SketchObject* Obj
)
{
    // This func is a "smartness" behind three-element tangent-, perp.- and angle-via-point.
    // We want to find out, if the point supplied by user is already on
    //  both of the curves. If not, necessary point-on-object constraints
    //  are to be added automatically.
    // Simple geometric test seems to be the best, because a point can be
    //  constrained to a curve in a number of ways (e.g. it is an endpoint of an
    //  arc, or is coincident to endpoint of an arc, or it is an endpoint of an
    //  ellipse's major diameter line). Testing all those possibilities is way
    //  too much trouble, IMO(DeepSOIC).
    //  One exception: check for knots on their B-splines, at least until point on B-spline is
    //  implemented. (Ajinkya)
    if (isBsplineKnot(Obj, GeoIdPoint)) {
        const Part::Geometry* geoCurve = Obj->getGeometry(GeoIdCurve);
        if (geoCurve->is<Part::GeomBSplineCurve>()) {
            const std::vector<Constraint*>& constraints = Obj->Constraints.getValues();
            for (const auto& constraint : constraints) {
                if (constraint->Type == Sketcher::ConstraintType::InternalAlignment
                    && constraint->First == GeoIdPoint && constraint->Second == GeoIdCurve) {
                    return true;
                }
            }
        }
    }

    Base::Vector3d p = Obj->getPoint(GeoIdPoint, PosIdPoint);
    return Obj->isPointOnCurve(GeoIdCurve, p.x, p.y);
}

bool SketcherGui::isBsplinePole(const Part::Geometry* geo)
{
    auto gf = GeometryFacade::getFacade(geo);

    if (gf) {
        return gf->getInternalType() == InternalType::BSplineControlPoint;
    }

    THROWM(Base::ValueError, "Null geometry in isBsplinePole - please report")
}

bool SketcherGui::isBsplinePole(const Sketcher::SketchObject* Obj, int GeoId)
{

    auto geom = Obj->getGeometry(GeoId);

    return isBsplinePole(geom);
}

bool SketcherGui::checkConstraint(
    const std::vector<Sketcher::Constraint*>& vals,
    ConstraintType type,
    int geoid,
    PointPos pos
)
{
    for (std::vector<Sketcher::Constraint*>::const_iterator itc = vals.begin(); itc != vals.end();
         ++itc) {
        if ((*itc)->Type == type && (*itc)->First == geoid && (*itc)->FirstPos == pos) {
            return true;
        }
    }

    return false;
}

/* helper functions ======================================================*/

// Return counter-clockwise angle from horizontal out of p1 to p2 in radians.
double SketcherGui::GetPointAngle(const Base::Vector2d& p1, const Base::Vector2d& p2)
{
    double dX = p2.x - p1.x;
    double dY = p2.y - p1.y;
    return dY >= 0 ? atan2(dY, dX) : atan2(dY, dX) + 2 * std::numbers::pi;
}

// Set the two points on circles at minimal distance
// in concentric case set points on relative X axis
void SketcherGui::GetCirclesMinimalDistance(
    const Part::Geometry* geom1,
    const Part::Geometry* geom2,
    Base::Vector3d& point1,
    Base::Vector3d& point2
)
{
    // This will throw if geom1 or geom2 are not circles or arcs
    auto [radius1, center1] = getRadiusCenterCircleArc(geom1);
    auto [radius2, center2] = getRadiusCenterCircleArc(geom2);

    point1 = center1;
    point2 = center2;

    Base::Vector3d v = point2 - point1;
    double length = v.Length();

    if (length == 0) {  // concentric case
        point1.x += radius1;
        point2.x += radius2;
    }
    else {
        v = v.Normalize();
        if (length <= std::max(radius1, radius2)) {  // inner case
            if (radius1 > radius2) {
                point1 += v * radius1;
                point2 += v * radius2;
            }
            else {
                point1 += -v * radius1;
                point2 += -v * radius2;
            }
        }
        else {  // outer case
            point1 += v * radius1;
            point2 += -v * radius2;
        }
    }
}

void SketcherGui::ActivateHandler(Gui::Document* doc, std::unique_ptr<DrawSketchHandler> handler)
{
    if (doc) {
        if (doc->getInEdit() && doc->getInEdit()->isDerivedFrom<SketcherGui::ViewProviderSketch>()) {
            SketcherGui::ViewProviderSketch* vp = static_cast<SketcherGui::ViewProviderSketch*>(
                doc->getInEdit()
            );
            vp->purgeHandler();
            vp->activateHandler(std::move(handler));
        }
    }
}

bool SketcherGui::isSketchInEdit(Gui::Document* doc)
{
    if (doc) {
        // checks if a Sketch Viewprovider is in Edit and is in no special mode
        auto* vp = dynamic_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit());
        return (vp != nullptr && vp->isInEditMode());
    }
    return false;
}

bool SketcherGui::isCommandActive(Gui::Document* doc)
{
    if (isSketchInEdit(doc)) {
        auto mode = static_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit())->getSketchMode();

        if (mode == ViewProviderSketch::STATUS_NONE
            || mode == ViewProviderSketch::STATUS_SKETCH_UseHandler) {
            return true;
        }
    }

    return false;
}

bool SketcherGui::isCommandNeedingConstraintActive(Gui::Document* doc)
{
    if (!isCommandActive(doc)) {
        return false;
    }

    std::vector<Gui::SelectionObject> sel = Gui::Selection().getSelectionEx(
        doc->getDocument()->getName(),
        Sketcher::SketchObject::getClassTypeId()
    );
    if (sel.size() == 1) {
        for (const std::string& name : sel[0].getSubNames()) {
            if (name.starts_with("Constraint")) {
                return true;
            }
        }
    }
    return false;
}

bool SketcherGui::isCommandNeedingGeometryActive(Gui::Document* doc)
{
    if (!isCommandActive(doc)) {
        return false;
    }

    std::vector<Gui::SelectionObject> sel = Gui::Selection().getSelectionEx(
        doc->getDocument()->getName(),
        Sketcher::SketchObject::getClassTypeId()
    );
    if (sel.size() == 1) {
        auto* Obj = static_cast<Sketcher::SketchObject*>(sel[0].getObject());
        for (const std::string& name : sel[0].getSubNames()) {
            int geoId {GeoEnum::GeoUndef};
            PointPos posId {PointPos::none};
            getIdsFromName(name, Obj, geoId, posId);

            if (geoId != GeoEnum::GeoUndef) {
                return true;
            }
        }
    }
    return false;
}

bool SketcherGui::isCreateBlockActive(Gui::Document* doc)
{
    if (!isCommandActive(doc)) {
        return false;
    }
    const auto selection = Gui::Selection().getSelectionEx(
        doc->getDocument()->getName(),
        Sketcher::SketchObject::getClassTypeId()
    );
    auto* sketch = static_cast<ViewProviderSketch*>(doc->getInEdit())->getSketchObject();
    if (selection.size() != 1 || selection[0].getObject() != sketch) {
        return false;
    }
    std::set<int> edges;
    for (const auto& name : selection[0].getSubNames()) {
        if (name.starts_with("Edge") || name.starts_with("ExternalEdge")) {
            int geoId;
            PointPos posId;
            getIdsFromName(name, sketch, geoId, posId);
            if (sketch->getGeometry(geoId)) {
                edges.insert(geoId);
            }
        }
    }
    return edges.size() >= 2;
}

bool SketcherGui::isCommandNeedingBSplineActive(Gui::Document* doc)
{
    if (!isCommandActive(doc)) {
        return false;
    }

    std::vector<Gui::SelectionObject> sel = Gui::Selection().getSelectionEx(
        doc->getDocument()->getName(),
        Sketcher::SketchObject::getClassTypeId()
    );
    if (sel.size() == 1) {
        auto* Obj = static_cast<Sketcher::SketchObject*>(sel[0].getObject());
        for (const std::string& name : sel[0].getSubNames()) {

            int geoId {GeoEnum::GeoUndef};
            PointPos posId {PointPos::none};
            getIdsFromName(name, Obj, geoId, posId);

            if (geoId != GeoEnum::GeoUndef) {
                const Part::Geometry* geo = Obj->getGeometry(geoId);

                if (geo && geo->is<Part::GeomBSplineCurve>()) {
                    return true;
                }
            }
        }
    }
    return false;
}

SketcherGui::ViewProviderSketch* SketcherGui::getInactiveHandlerEditModeSketchViewProvider(
    Gui::Document* doc
)
{
    if (doc) {
        return dynamic_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit());
    }

    return nullptr;
}

SketcherGui::ViewProviderSketch* SketcherGui::getInactiveHandlerEditModeSketchViewProvider()
{
    Gui::Document* doc = Gui::Application::Instance->activeDocument();

    return getInactiveHandlerEditModeSketchViewProvider(doc);
}

void SketcherGui::removeRedundantHorizontalVertical(
    Sketcher::SketchObject* psketch,
    std::vector<AutoConstraint>& sug1,
    std::vector<AutoConstraint>& sug2
)
{
    if (sug1.empty() || sug2.empty()) {
        return;
    }

    bool rmvhorvert = false;

    // we look for:
    // 1. Coincident to external on both endpoints
    // 2. Coincident in one endpoint to origin and pointonobject/tangent to an axis on the other
    auto detectredundant =
        [psketch](std::vector<AutoConstraint>& sug, bool& ext, bool& orig, bool& axis) {
            ext = false;
            orig = false;
            axis = false;

            for (auto& it : sug) {
                if (it.Type == Sketcher::Coincident && !ext) {
                    const std::map<int, Sketcher::PointPos> coincidents
                        = psketch->getAllCoincidentPoints(it.GeoId, it.PosId);

                    if (!coincidents.empty()) {
                        // the keys are ordered, so if the first is negative, it is coincident
                        // with external
                        ext = coincidents.begin()->first < 0;

                        std::map<int, Sketcher::PointPos>::const_iterator geoId1iterator;

                        geoId1iterator = coincidents.find(-1);

                        if (geoId1iterator != coincidents.end()) {
                            if ((*geoId1iterator).second == Sketcher::PointPos::start) {
                                orig = true;
                            }
                        }
                    }
                    else {  // it may be that there is no constraint at all, but there is
                            // external geometry
                        ext = it.GeoId < 0;
                        orig = (it.GeoId == -1 && it.PosId == Sketcher::PointPos::start);
                    }
                }
                else if (it.Type == Sketcher::PointOnObject && !axis) {
                    axis
                        = ((it.GeoId == -1 && it.PosId == Sketcher::PointPos::none)
                           || (it.GeoId == -2 && it.PosId == Sketcher::PointPos::none));
                }
            }
        };

    bool firstext = false, secondext = false, firstorig = false, secondorig = false,
         firstaxis = false, secondaxis = false;

    detectredundant(sug1, firstext, firstorig, firstaxis);
    detectredundant(sug2, secondext, secondorig, secondaxis);


    rmvhorvert
        = ((firstext && secondext) ||    // coincident with external on both endpoints
           (firstorig && secondaxis) ||  // coincident origin and point on object on other
           (secondorig && firstaxis));

    if (rmvhorvert) {
        for (std::vector<AutoConstraint>::reverse_iterator it = sug2.rbegin(); it != sug2.rend();
             ++it) {
            if ((*it).Type == Sketcher::Horizontal || (*it).Type == Sketcher::Vertical) {
                sug2.erase(std::next(it).base());
                it = sug2.rbegin();  // erase invalidates the iterator
            }
        }
    }
}

void SketcherGui::ConstraintToAttachment(
    Sketcher::GeoElementId element,
    Sketcher::GeoElementId attachment,
    double distance,
    App::DocumentObject* obj,
    bool forceDimensional
)
{
    // A forced zero distance to an axis stays a distance (the origin has no such constraint).
    if (distance == 0.
        && !(forceDimensional
             && (attachment == Sketcher::GeoElementId::VAxis
                 || attachment == Sketcher::GeoElementId::HAxis))) {

        if (attachment.isCurve()) {
            Gui::cmdAppObjectArgs(
                obj,
                "addConstraint(Sketcher.Constraint('PointOnObject',%d,%d,%d)) ",
                element.GeoId,
                element.posIdAsInt(),
                attachment.GeoId
            );
        }
        else {
            Gui::cmdAppObjectArgs(
                obj,
                "addConstraint(Sketcher.Constraint('Coincident',%d,%d,%d,%d)) ",
                element.GeoId,
                element.posIdAsInt(),
                attachment.GeoId,
                attachment.posIdAsInt()
            );
        }
    }
    else {
        if (attachment == Sketcher::GeoElementId::VAxis) {
            Gui::cmdAppObjectArgs(
                obj,
                "addConstraint(Sketcher.Constraint('DistanceX',%d,%d,%f)) ",
                element.GeoId,
                element.posIdAsInt(),
                distance
            );
        }
        else if (attachment == Sketcher::GeoElementId::HAxis) {
            Gui::cmdAppObjectArgs(
                obj,
                "addConstraint(Sketcher.Constraint('DistanceY',%d,%d,%f)) ",
                element.GeoId,
                element.posIdAsInt(),
                distance
            );
        }
    }
}

void SketcherGui::ConstraintLineByAngle(
    int geoId,
    double angle,
    App::DocumentObject* obj,
    bool forceDimensional
)
{
    using std::numbers::pi;

    if (!forceDimensional && fabs(std::remainder(angle, pi)) < Precision::Confusion()) {
        Gui::cmdAppObjectArgs(obj, "addConstraint(Sketcher.Constraint('Horizontal',%d)) ", geoId);
    }
    else if (!forceDimensional && fabs(std::remainder(angle, pi / 2)) < Precision::Confusion()) {
        Gui::cmdAppObjectArgs(obj, "addConstraint(Sketcher.Constraint('Vertical',%d)) ", geoId);
    }
    else {
        Gui::cmdAppObjectArgs(
            obj,
            "addConstraint(Sketcher.Constraint('Angle',%d,%d,%f)) ",
            Sketcher::GeoEnum::HAxis,
            geoId,
            angle
        );
    }
}

namespace
{
// Tells the user that the expression of the on-view parameter @p label is not bound, and why.
void warnOnViewParameterNotBound(
    Sketcher::SketchObject* sketch,
    const Gui::EditableDatumLabel& label,
    const QString& reason
)
{
    const std::string& name = label.getUserParameterName();
    const auto expression = label.getUserExpression();
    const QString what = name.empty()
        ? QObject::tr("The expression '%1' was used as a plain value: %2")
              .arg(QString::fromStdString(expression->toString()), reason)
        : QObject::tr("The user parameter '%1' was not created: %2")
              .arg(QString::fromStdString(name), reason);
    Gui::TranslatedUserWarning(sketch, QObject::tr("On-view parameter"), what);
}
}  // namespace

void SketcherGui::warnOnViewParameterExpressionNotBound(
    Sketcher::SketchObject* sketch,
    const Gui::EditableDatumLabel& label,
    const std::string& missingParameter
)
{
    if (!sketch || !label.getUserExpression()) {
        return;
    }
    warnOnViewParameterNotBound(
        sketch,
        label,
        QObject::tr("it uses the user parameter '%1', which was not created.")
            .arg(QString::fromStdString(missingParameter))
    );
}

bool SketcherGui::removeOnViewUserParameter(Sketcher::SketchObject* sketch, const std::string& name)
{
    if (!sketch) {
        return false;
    }
    // The parameter is on the holder of the user parameters of the document, not on the sketch.
    App::Property* parameter = App::UserParameters::findParameter(sketch->getDocument(), name);
    const auto* holder = parameter
        ? freecad_cast<App::DocumentObject*>(parameter->getContainer())
        : nullptr;
    if (!holder) {
        return false;
    }
    // Removing a parameter that is still used would leave an expression that cannot resolve.
    // A reference without a path is only a guess (an object that depends on the holder and has
    // expressions of its own, e.g. a spreadsheet using another parameter): nothing but the tool
    // can use a parameter that the tool has just created.
    const auto references = Gui::Parameters::findReferences(holder, name);
    const bool used = std::ranges::any_of(references, [](const auto& reference) {
        return !reference.path.empty();
    });
    if (used) {
        return false;
    }
    return App::UserParameters::removeParameter(parameter);
}

SketcherGui::OnViewParameterBinding SketcherGui::bindOnViewParameterExpression(
    Sketcher::SketchObject* sketch,
    const Gui::EditableDatumLabel& label,
    int firstConstraint,
    int endConstraint
)
{
    const std::string& name = label.getUserParameterName();
    const auto expression = label.getUserExpression();
    if (!sketch || !expression) {
        return {};
    }

    const auto warn = [&](const QString& reason) {
        warnOnViewParameterNotBound(sketch, label, reason);
        return OnViewParameterBinding {};
    };

    // The tool may add several constraints for one on-view parameter (e.g. a point on an axis
    // first); the value is carried by the last dimensional one.
    const auto& constraints = sketch->Constraints.getValues();
    const int end = std::min(endConstraint, static_cast<int>(constraints.size()));
    int index = -1;
    for (int i = end - 1; i >= std::max(firstConstraint, 0); --i) {
        if (constraints[i]->isDimensional() && constraints[i]->isDriving) {
            index = i;
            break;
        }
    }
    if (index < 0) {
        return warn(QObject::tr("no dimensional constraint was created from this value."));
    }

    // Tools store some values as absolute values with the points swapped; anything else (e.g. a
    // value converted or adjusted by the tool) cannot be bound safely.
    // Compare in the stored unit (rad for angles, mm otherwise): the tools write the datums with
    // Gui::cmdAppObjectArgs("%f"), i.e. rounded to 6 decimals in that unit (30 deg is stored as
    // 0.523599 rad). The tolerance is therefore absolute and at least that formatting step, and
    // relative for large values. The binding then sets the exact value of the expression.
    const Sketcher::Constraint* constraint = constraints[index];
    const double datum = constraint->getValue();
    const double value = constraint->Type == Sketcher::Angle
        ? Base::toRadians(label.getUserExpressionValue())
        : label.getUserExpressionValue();
    constexpr double formattingStep = 1e-6;
    const double tolerance = std::max(formattingStep, Precision::Confusion() * std::fabs(value));
    bool negate = false;
    if (std::fabs(datum - value) > tolerance) {
        if (std::fabs(datum + value) > tolerance) {
            return warn(QObject::tr("the created constraint does not hold this value."));
        }
        negate = true;
    }

    const App::ObjectIdentifier path = sketch->Constraints.createPath(index);
    App::Property* parameter = nullptr;
    try {
        // A bare name of the expression is a user parameter typed in another on-view parameter
        // of the tool: pending when the expression was accepted, created by now on the holder
        // (see DrawSketchController::bindOnViewParameterExpressions()), where the sketch only
        // finds it by its qualified name. On a copy: the label keeps what was typed.
        std::shared_ptr<App::Expression> binding(expression->copy());
        App::UserParameters::qualifyReferences(sketch, *binding);
        if (!name.empty()) {
            parameter = App::UserParameters::createParameter(
                sketch,
                name,
                binding,
                label.getUserExpressionUnit()
            );
            // The parameter is a property of the holder: the sketch refers to it qualified.
            binding = App::UserParameters::referenceTo(sketch, parameter);
            if (!binding) {
                throw Base::RuntimeError("Cannot refer to the user parameter '" + name + "'");
            }
        }
        if (negate) {
            binding = App::ExpressionParser::parse(
                sketch,
                ("-(" + binding->toString() + ")").c_str()
            );
        }
        const std::string error = sketch->ExpressionEngine.validateExpression(path, binding);
        if (!error.empty()) {
            throw Base::RuntimeError(error);
        }
        sketch->setExpression(path, binding);
    }
    catch (const Base::Exception& e) {
        // No parameter is created when the constraint is not bound. A holder that was created
        // for it stays, empty, as when a tool takes a parameter back (and as in
        // Gui::QuantitySpinBox): it goes with the command of the tool when that is undone.
        if (parameter) {
            App::UserParameters::removeParameter(parameter);
        }
        return warn(QString::fromUtf8(e.what()));
    }
    return {.bound = true, .createdParameter = parameter ? name : std::string()};
}

void SketcherGui::Constraint2LinesByAngle(
    int geoId1,
    int geoId2,
    double angle,
    App::DocumentObject* obj,
    bool forceDimensional
)
{
    using std::numbers::pi;
    double angleModPi = std::fmod(angle, pi);
    double angleModHalfPi = std::fmod(angle, pi / 2);

    if (forceDimensional) {
        Gui::cmdAppObjectArgs(
            obj,
            "addConstraint(Sketcher.Constraint('Angle',%d, 2, %d, 1, %f)) ",
            geoId1,
            geoId2,
            angle
        );
    }
    else if (fabs(angleModPi) < Precision::Confusion()) {
        Gui::cmdAppObjectArgs(obj, "addConstraint(Sketcher.Constraint('Parallel',%d,%d)) ", geoId1, geoId2);
    }
    else if (fabs(angleModHalfPi) < Precision::Confusion()) {
        Gui::cmdAppObjectArgs(
            obj,
            "addConstraint(Sketcher.Constraint('Perpendicular',%d,%d)) ",
            geoId1,
            geoId2
        );
    }
    else {
        Gui::cmdAppObjectArgs(
            obj,
            "addConstraint(Sketcher.Constraint('Angle',%d, 2, %d, 1, %f)) ",
            geoId1,
            geoId2,
            angle
        );
    }
}

// convenience functions for cursor display
bool SketcherGui::hideUnits()
{
    Base::Reference<ParameterGrp> hGrp = App::GetApplication()
                                             .GetUserParameter()
                                             .GetGroup("BaseApp")
                                             ->GetGroup("Preferences")
                                             ->GetGroup("Mod/Sketcher");
    return hGrp->GetBool("HideUnits", false);
}

bool SketcherGui::showCursorCoords()
{
    Base::Reference<ParameterGrp> hGrp = App::GetApplication()
                                             .GetUserParameter()
                                             .GetGroup("BaseApp")
                                             ->GetGroup("Preferences")
                                             ->GetGroup("Mod/Sketcher");
    return hGrp->GetBool("ShowCursorCoords", true);  // true for testing. set to false for prod.
}

bool SketcherGui::useSystemDecimals()
{
    Base::Reference<ParameterGrp> hGrp = App::GetApplication()
                                             .GetUserParameter()
                                             .GetGroup("BaseApp")
                                             ->GetGroup("Preferences")
                                             ->GetGroup("Mod/Sketcher");
    return hGrp->GetBool("UseSystemDecimals", true);
}

// convert value to display format %0.[digits]f. Units are displayed if
// preference "ShowUnits" is true, or if the unit schema in effect uses
// multiple units (ex. Ft/In). Digits parameter is ignored for multi-unit
// schemata
// TODO:: if the user string is delivered in 1.23e45 format, this might not work
//        correctly.
std::string SketcherGui::lengthToDisplayFormat(double value, int digits)
{
    Base::Quantity asQuantity;
    asQuantity.setValue(value);
    asQuantity.setUnit(Base::Unit::Length);
    std::string userString = asQuantity.getUserString();
    if (Base::UnitsApi::isMultiUnitLength() || (!hideUnits() && useSystemDecimals())) {
        // just return the user string
        return userString;
    }

    // find the unit of measure
    double factor = 1.0;
    std::string unitString;
    std::string translate = Base::UnitsApi::schemaTranslate(asQuantity, factor, unitString);
    std::string unitPart = " " + unitString;

    // get the numeric part of the user string
    QRegularExpression rxNoUnits(QStringLiteral("(.*) \\D*$"));  // text before space + any non
                                                                 // digits at end of string
    QRegularExpressionMatch match = rxNoUnits.match(QString::fromStdString(userString));
    if (!match.hasMatch()) {
        // no units in userString?
        return userString;
    }
    QString matched = match.captured(1);  // matched is the numeric part of user string
    auto smatched = matched.toStdString();
    int dpPos = matched.indexOf(QLocale().decimalPoint());
    if (dpPos < 0) {
        // no decimal separator (ie an integer), return all the digits
        if (!hideUnits()) {
            smatched.append(unitPart);
        }
        return smatched;
    }

    // real number
    if (useSystemDecimals() && hideUnits()) {
        // return just the numeric part of the user string
        return smatched;
    }

    // real number and not using system decimals
    int requiredLength = dpPos + digits + 1;
    if (requiredLength > matched.size()) {
        // just take the whole thing
        requiredLength = matched.size();
    }
    auto numericPart = matched.left(requiredLength).toStdString();
    if (!hideUnits()) {
        numericPart.append(unitPart);
    }
    return numericPart;
}

// convert value to display format %0.[digits]f. Units are always displayed for
// angles - 123.456° or 12°34'56". Digits parameter is ignored for multi-unit
// schemata. Note small differences between this method and lengthToDisplyFormat
// TODO:: if the user string is delivered in 1.23e45 format, this might not work
//        correctly.
std::string SketcherGui::angleToDisplayFormat(double value, int digits)
{
    Base::Quantity asQuantity;
    asQuantity.setValue(value);
    asQuantity.setUnit(Base::Unit::Angle);
    QString qUserString = QString::fromStdString(asQuantity.getUserString());
    if (Base::UnitsApi::isMultiUnitAngle()) {
        // just return the user string
        // Coin SbString doesn't handle utf8 well, so we convert to ascii
        QString schemeMinute = QStringLiteral("\xE2\x80\xB2");  // prime symbol
        QString schemeSecond = QStringLiteral("\xE2\x80\xB3");  // double prime symbol
        QString escapeMinute = QStringLiteral("\'");            // substitute ascii single quote
        QString escapeSecond = QStringLiteral("\"");            // substitute ascii double quote
        QString displayString = qUserString.replace(schemeMinute, escapeMinute);
        displayString = displayString.replace(schemeSecond, escapeSecond);
        return displayString.toStdString();
    }

    // we always use use U+00B0 (°) as the unit of measure for angles in
    // single unit schema.  Will need a change to support rads or grads.
    std::string unitString = "°";
    auto decimalSep = QLocale().decimalPoint();

    // get the numeric part of the user string
    QRegularExpression rxNoUnits(
        QStringLiteral("(\\d*\\%1?\\d*)(\\D*)$").arg(decimalSep)
    );  // number + non digits at end of string
    QRegularExpressionMatch match = rxNoUnits.match(qUserString);
    if (!match.hasMatch()) {
        // no units in userString?
        return qUserString.toStdString();
    }
    QString matched = match.captured(1);  // matched is the numeric part of user string
    int dpPos = matched.indexOf(decimalSep);
    if (dpPos < 0 || useSystemDecimals()) {
        // just the numeric part of the user string + degree symbol
        auto angle = matched.toStdString();
        angle.append(unitString);
        return angle;
    }

    // real number and not using system decimals
    int requiredLength = dpPos + digits + 1;
    if (requiredLength > matched.size()) {
        // just take the whole thing
        requiredLength = matched.size();
    }
    auto numericPart = matched.left(requiredLength).toStdString();
    numericPart.append(unitString);
    return numericPart;
}


bool SketcherGui::areCollinear(
    const Base::Vector2d& p1,
    const Base::Vector2d& p2,
    const Base::Vector2d& p3
)
{
    Base::Vector2d u = p2 - p1;
    Base::Vector2d v = p3 - p2;
    Base::Vector2d w = p1 - p3;

    double uu = u * u;
    double vv = v * v;
    double ww = w * w;

    double eps2 = Precision::SquareConfusion();
    if (uu < eps2 || vv < eps2 || ww < eps2) {
        return true;
    }

    double uv = -(u * v);
    double vw = -(v * w);
    double uw = -(u * w);

    double w0 = (2 * sqrt(abs(uu * ww - uw * uw)) * uw / (uu * ww));
    double w1 = (2 * sqrt(abs(uu * vv - uv * uv)) * uv / (uu * vv));
    double w2 = (2 * sqrt(abs(vv * ww - vw * vw)) * vw / (vv * ww));

    double wx = w0 + w1 + w2;

    if (abs(wx) < Precision::Confusion()) {
        return true;
    }

    return false;
}

int SketcherGui::indexOfGeoId(const std::vector<int>& vec, int elem)
{
    if (elem == GeoEnum::GeoUndef) {
        return GeoEnum::GeoUndef;
    }
    for (size_t i = 0; i < vec.size(); i++) {
        if (vec[i] == elem) {
            return static_cast<int>(i);
        }
    }
    return -1;
}

Gui::TreeWidget* SketcherGui::findModelTreeWidget()
{
    // The target dock's name depends on the tree mode
    // (Independent -> "Tree view", Combined -> "Model").
    auto* mgr = Gui::DockWindowManager::instance();

    auto* dock = mgr->getDockWindow("Tree view");
    if (!dock || !dock->inherits("Gui::TreeDockWidget")) {
        dock = mgr->getDockWindow("Model");
        if (!dock || !dock->inherits("Gui::DockWnd::ComboView")) {
            return nullptr;
        }
    }

    for (auto* w : dock->findChildren<QWidget*>()) {
        if (w->inherits("Gui::TreeWidget")) {
            return static_cast<Gui::TreeWidget*>(w);
        }
    }
    return nullptr;
}

std::vector<std::unique_ptr<Part::Geometry>> SketcherGui::readBlockGeometry(
    const std::string& filename,
    bool* fixedSize,
    Base::Vector3d* sourceHandle
)
{
    Base::PyGILStateLocker lock;
    try {
        PyObject* module = PyImport_ImportModule("SketcherBlock");
        if (!module) {
            throw Py::Exception();
        }
        Py::Module blocks(module, true);
        Py::Tuple args(1);
        args.setItem(0, Py::String(filename));
        Py::List list(blocks.callMemberFunction("read", args));
        if (fixedSize || sourceHandle) {
            Py::Dict options(blocks.callMemberFunction("metadata", args));
            if (fixedSize) {
                *fixedSize = Py::Boolean(options.getItem("fixed_size")).isTrue();
            }
            if (sourceHandle) {
                Py::Tuple handle(options.getItem("handle"));
                *sourceHandle = Base::Vector3d(Py::Float(handle[0]), Py::Float(handle[1]), 0);
            }
        }
        std::vector<std::unique_ptr<Part::Geometry>> result;
        for (const auto& item : list) {
            if (!PyObject_TypeCheck(item.ptr(), &Part::GeometryPy::Type)) {
                throw Base::TypeError("Expected Part geometry in block file");
            }
            result.emplace_back(static_cast<Part::GeometryPy*>(item.ptr())->getGeometryPtr()->copy());
        }
        return result;
    }
    catch (Py::Exception&) {
        Base::PyException error;
        throw Base::RuntimeError(error.what());
    }
}

void SketcherGui::reloadFileGroup(ViewProviderSketch* view, int constraintId)
{
    if (!view) {
        return;
    }
    auto* sketch = view->getSketchObject();
    const auto& constraints = sketch->Constraints.getValues();
    if (constraintId < 0 || constraintId >= static_cast<int>(constraints.size())) {
        return;
    }
    const QString file = QString::fromStdString(constraints[constraintId]->getFile());
    const bool svg = QFileInfo(file).suffix().compare(QStringLiteral("svg"), Qt::CaseInsensitive)
        == 0;
    const char* module = svg ? "importSVG" : "SketcherBlock";
    const char* function = svg ? "reloadSketchGroup" : "reload";
    // The members get new indices, and the selected names would mean other geometry.
    Gui::Selection().clearSelection();
    auto* doc = view->getDocument();
    doc->openCommand(QT_TRANSLATE_NOOP("Command", "Reload group from file"));
    try {
        Gui::Command::doCommand(Gui::Command::App, "import %s", module);
        Gui::Command::doCommand(
            Gui::Command::Doc,
            "%s.%s(%s, %d)",
            module,
            function,
            Gui::Command::getObjectCmd(sketch).c_str(),
            constraintId
        );
        if (sketch->solve() != Sketcher::SketchSolveStatus::Success) {
            throw Base::RuntimeError("The reloaded group could not be solved");
        }
        doc->commitCommand();
        view->draw(false, false);
    }
    catch (const Base::Exception& error) {
        doc->abortCommand();
        Gui::NotifyError(view, QT_TRANSLATE_NOOP("Notifications", "Cannot reload group"), error.what());
    }
}

int SketcherGui::selectedBlockConstraint(Gui::Document* doc)
{
    if (!isCommandActive(doc)) {
        return -1;
    }
    auto* sketch = static_cast<ViewProviderSketch*>(doc->getInEdit())->getSketchObject();
    // This runs on every command update: find the block constraints first, so that a sketch
    // without blocks costs one pass over its constraints and no selection work.
    std::vector<int> blocks;
    const auto& constraints = sketch->Constraints.getValues();
    for (int i = 0; i < static_cast<int>(constraints.size()); ++i) {
        const auto* c = constraints[i];
        if (c->Type == Sketcher::Group
            && QFileInfo(QString::fromStdString(c->getFile()))
                    .suffix()
                    .compare(QStringLiteral("txt"), Qt::CaseInsensitive)
                == 0) {
            blocks.push_back(i);
        }
    }
    if (blocks.empty()) {
        return -1;
    }
    const auto selection = Gui::Selection().getSelectionEx(
        doc->getDocument()->getName(),
        Sketcher::SketchObject::getClassTypeId()
    );
    if (selection.size() != 1 || selection[0].getObject() != sketch) {
        return -1;
    }
    std::set<std::string> selectedNames;
    std::set<int> selectedGeoIds;
    for (const auto& name : selection[0].getSubNames()) {
        int geoId = GeoEnum::GeoUndef;
        PointPos posId = PointPos::none;
        getIdsFromName(name, sketch, geoId, posId);
        if (geoId != GeoEnum::GeoUndef) {
            selectedGeoIds.insert(geoId);
        }
        selectedNames.insert(name);
    }
    std::set<int> candidates;
    for (int i : blocks) {
        const auto* c = constraints[i];
        if (selectedNames.contains("Constraint" + std::to_string(i + 1))) {
            candidates.insert(i);
        }
        for (int j = 0; c->hasElement(j); ++j) {
            if (selectedGeoIds.contains(c->getGeoId(j))) {
                candidates.insert(i);
            }
        }
    }
    return candidates.size() == 1 ? *candidates.begin() : -1;
}

void SketcherGui::editFileBlock(ViewProviderSketch* view, int constraintId)
{
    if (!view) {
        return;
    }
    try {
        Gui::Command::doCommand(Gui::Command::App, "import SketcherBlock");
        Gui::Command::doCommand(
            Gui::Command::App,
            "SketcherBlock.edit(%s, %d)",
            Gui::Command::getObjectCmd(view->getSketchObject()).c_str(),
            constraintId
        );
    }
    catch (const Base::Exception& error) {
        Gui::NotifyError(view, QT_TRANSLATE_NOOP("Notifications", "Cannot edit block"), error.what());
    }
}

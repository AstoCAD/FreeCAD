// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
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


#include <Mod/Part/App/FCBRepAlgoAPI_Common.h>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_Copy.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepPrimAPI_MakeCylinder.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <BRepProj_Projection.hxx>
#include <BRepTools.hxx>
#include <BRep_Builder.hxx>
#include <Bnd_Box.hxx>
#include <QtConcurrentRun>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Shape.hxx>
#include <TopoDS_Shell.hxx>
#include <TopoDS_Solid.hxx>
#include <gp_Ax2.hxx>
#include <gp_Dir.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt.hxx>
#include <set>
#include <sstream>


#include <App/Application.h>
#include <App/Document.h>
#include <Base/Console.h>
#include <Base/Parameter.h>
#include <Base/Tools.h>
#include <Base/UnitsApi.h>

#include "DrawComplexSection.h"
#include "DrawPage.h"
#include "DrawUtil.h"
#include <App/FeaturePythonPyImp.h>
#include "DrawViewDetail.h"
#include "DrawViewPartPy.h"
#include "DrawViewSection.h"
#include "GeometryObject.h"
#include "Preferences.h"
#include "ShapeUtils.h"


using namespace TechDraw;
using DU = DrawUtil;

namespace
{

//! true if following BaseView from this detail through other details and sections
//! reaches a view a second time. Details and sections recompute the views based on
//! them when their computation finishes, so along such a loop they would recompute
//! each other forever.
bool baseViewChainLoops(const DrawViewDetail* detail)
{
    std::set<const App::DocumentObject*> visited;
    const App::DocumentObject* current = detail;
    while (current) {
        if (!visited.insert(current).second) {
            return true;
        }
        if (current->isDerivedFrom<DrawViewDetail>()) {
            current = static_cast<const DrawViewDetail*>(current)->BaseView.getValue();
        }
        else if (current->isDerivedFrom<DrawViewSection>()) {
            current = static_cast<const DrawViewSection*>(current)->BaseView.getValue();
        }
        else {
            break;
        }
    }
    return false;
}

}  // namespace

//===========================================================================
// DrawViewDetail
//===========================================================================

PROPERTY_SOURCE(TechDraw::DrawViewDetail, TechDraw::DrawViewPart)

DrawViewDetail::DrawViewDetail() : m_waitingForDetail(false)
{
    static const char* dgroup = "Detail";

    ADD_PROPERTY_TYPE(BaseView, (nullptr), dgroup, App::Prop_None,
                      "2D View source for this Section");
    BaseView.setScope(App::LinkScope::Global);
    ADD_PROPERTY_TYPE(AnchorPoint, (0, 0, 0), dgroup, App::Prop_None,
                      "Location of detail in BaseView");
    ADD_PROPERTY_TYPE(Radius, (10.0), dgroup, App::Prop_None, "Size of detail area");
    ADD_PROPERTY_TYPE(Reference, ("1"), dgroup, App::Prop_None, "An identifier for this detail");
    ADD_PROPERTY_TYPE(Connect, (false), dgroup, App::Prop_None,
                      "Connect the detail highlight to the detailed view");

    static const char* agroup{"Appearance"};
    ADD_PROPERTY_TYPE(ShowMatting, (Preferences::showDetailMatting()), agroup, App::Prop_None,
             "Show or hide the matting around the detail view");
    ADD_PROPERTY_TYPE(ShowHighlight, (Preferences::showDetailHighlight()), agroup, App::Prop_None,
             "Show or hide the detail highlight in the source view");


    getParameters();
    m_fudge = 1.01;

    //hide Properties not relevant to DVDetail
    Direction.setStatus(App::Property::ReadOnly, true);//Should be same as BaseView
    Rotation.setStatus(App::Property::ReadOnly, true); //same as BaseView
    ScaleType.setValue("Custom");                      //dvd uses scale from BaseView
}

DrawViewDetail::~DrawViewDetail()
{
    //don't delete this object while it still has dependent tasks running
    //waitForFinished() rethrows an exception of the task, which must not leave a destructor
    if (m_detailFuture.isRunning()) {
        Base::Console().message("{} is waiting for detail cut to finish\n", Label.getValue());
        try {
            m_detailFuture.waitForFinished();
        }
        catch (...) {
        }
    }
}

short DrawViewDetail::mustExecute() const
{
    if (isRestoring()) {
        TechDraw::DrawView::mustExecute();
    }

    if (AnchorPoint.isTouched() || Radius.isTouched() || BaseView.isTouched()) {
        return 1;
    }

    return TechDraw::DrawView::mustExecute();
}

void DrawViewDetail::onChanged(const App::Property* prop)
{
    if (isRestoring()) {
        DrawView::onChanged(prop);
        return;
    }

    if (prop == &Reference) {
        std::string captionText = makeCaption();
        Caption.setValue(captionText);
    }

    if (prop == &Connect) {
        auto* baseView = dynamic_cast<DrawViewPart*>(BaseView.getValue());
        if (baseView) {
            baseView->requestPaint();
        }
    }

    DrawViewPart::onChanged(prop);
}

std::string DrawViewDetail::makeCaption() {

    std::string caption = Caption.getValue();

    if (caption.find("<REF>") == std::string::npos && !m_refAdded) {
        caption = "DETAIL <REF>";
        m_refAdded = true;
    }

    if (caption.find("<SCALE>") != std::string::npos || m_scaleAdded) {
        return caption;
    }

    App::DocumentObject* baseObj = BaseView.getValue();
    auto* baseView = dynamic_cast<TechDraw::DrawView*>(baseObj);
    if (!baseView) {
        return caption;
    }

    auto page = baseView->findParentPage();
    if (!page) {
        return caption;
    }
    double pageScale = page->Scale.getValue();

    double relativeScale = Scale.getValue() / pageScale;

    if (relativeScale == 1.0) {
        return caption;
    }

    m_scaleAdded = true;
    return caption + "\nSCALE <SCALE>";
}


App::DocumentObjectExecReturn* DrawViewDetail::execute()
{
    if (!keepUpdated()) {
        return DrawView::execute();
    }

    App::DocumentObject* baseObj = BaseView.getValue();
    if (!baseObj) {
        return DrawView::execute();
    }

    if (!baseObj->isDerivedFrom<TechDraw::DrawViewPart>()) {
        //this can only happen via scripting?
        return DrawView::execute();
    }

    if (baseViewChainLoops(this)) {
        return new App::DocumentObjectExecReturn("BaseView chain leads back to a view in it");
    }

    DrawViewPart* dvp = static_cast<DrawViewPart*>(baseObj);
    TopoDS_Shape shape3d = dvp->getShapeForDetail();
    DrawViewSection* dvs = nullptr;
    if (dvp->isDerivedFrom<TechDraw::DrawViewSection>()) {
        dvs = static_cast<TechDraw::DrawViewSection*>(dvp);
    }

    if (shape3d.IsNull()) {
        return DrawView::execute();
    }

    // The detail is made in its BaseView's frame (makeDetailShape), so its own Direction and
    // XDirection must follow the BaseView's: getShapeForDetail and the views based on this
    // one read them. They are only copied when the detail is created, and the BaseView's
    // direction may change later (a projection group is rotated, a view is redirected).
    const Base::Vector3d baseDirection = dvp->Direction.getValue();
    if (Direction.getValue() != baseDirection) {
        Direction.setValue(baseDirection);
        Direction.purgeTouched();//don't trigger updates!
    }
    const Base::Vector3d baseXDirection = dvp->getXDirection();
    if (XDirection.getValue() != baseXDirection) {
        XDirection.setValue(baseXDirection);
        XDirection.purgeTouched();//don't trigger updates!
    }

    bool haveX = checkXDirection();
    if (!haveX) {
        //block touch/onChanged stuff
        Base::Vector3d newX = getXDirection();
        XDirection.setValue(newX);
        XDirection.purgeTouched();//don't trigger updates!
        //unblock
    }

    detailExec(shape3d, dvp, dvs);

    dvp->requestPaint();//to refresh detail highlight in base view
    return DrawView::execute();
}

//try to create a detail of the solids & shells in shape
//if there are no solids/shells in shape, use the edges in shape
void DrawViewDetail::detailExec(TopoDS_Shape& shape, DrawViewPart* dvp, DrawViewSection* dvs)
{
    if (waitingForHlr() || waitingForDetail()) {
        return;
    }

    if (!DU::isGuiUp()) {
        // without the gui we will never be informed of completion of the separate thread
        makeDetailShape(shape, dvp, dvs);
        onMakeDetailFinished();
        waitingForDetail(false);
        return;
    }

    //note that &m_detailWatcher in the third parameter is not strictly required, but using the
    //4 parameter signature instead of the 3 parameter signature prevents clazy warning:
    //https://github.com/KDE/clazy/blob/1.11/docs/checks/README-connect-3arg-lambda.md
    connectDetailWatcher =
        QObject::connect(&m_detailWatcher, &QFutureWatcherBase::finished, &m_detailWatcher,
                         [this] { this->onMakeDetailFinished(); });

    // We create a lambda closure to hold a copy of shape.
    // This is important because this variable might be local to the calling
    // function and might get destructed before the parallel processing finishes.
    // TODO: What about dvp and dvs? Do they live past makeDetailShape?
    auto lambda = [this, shape, dvp, dvs]{this->makeDetailShape(shape, dvp, dvs);};
    m_detailFuture = QtConcurrent::run(std::move(lambda));
    m_detailWatcher.setFuture(m_detailFuture);
    waitingForDetail(true);
}

//this runs in a separate thread since it can sometimes take a long time
//make a common of the input shape and a cylinder (or prism depending on
//the matting style)
void DrawViewDetail::makeDetailShape(const TopoDS_Shape& shape3d, DrawViewPart* dvp, DrawViewSection* dvs)
{
    showProgressMessage(getNameInDocument(), "is making detail shape");

    Base::Vector3d dirDetail = dvp->Direction.getValue();
    Base::Vector3d dirXDetail = dvp->XDirection.getValue();
    double radius = getFudgeRadius();

    //make a copy of the input shape so we don't inadvertently change it
    BRepBuilderAPI_Copy BuilderCopy(shape3d);
    TopoDS_Shape copyShape = BuilderCopy.Shape();
    m_saveShape = copyShape;

    gp_Pnt gpCenter = ShapeUtils::findCentroid(copyShape, dirDetail);
    Base::Vector3d shapeCenter = Base::Vector3d(gpCenter.X(), gpCenter.Y(), gpCenter.Z());
    m_saveCentroid = shapeCenter;//centroid of original shape

    //the shape of a section (its cut shape) or of a detail (its detail shape) is
    //already centred on the origin of that view
    if (!dvs && !dvp->isDerivedFrom<DrawViewDetail>()) {
        copyShape = ShapeUtils::moveShape(copyShape,//centre shape on origin
                                        -shapeCenter);
    }

    shapeCenter = Base::Vector3d(0.0, 0.0, 0.0);


    m_viewAxis = dvp->getProjectionCS(shapeCenter);//save the CS for later
    Base::Vector3d anchor = AnchorPoint.getValue();//this is a 2D point in base view local coords

    anchor = DrawUtil::toR3(m_viewAxis, anchor);//actual anchor coords in R3

    Bnd_Box bbxSource;
    bbxSource.SetGap(0.0);
    BRepBndLib::AddOptimal(copyShape, bbxSource);
    double diag = sqrt(bbxSource.SquareExtent());

    Base::Vector3d toolPlaneOrigin = anchor + dirDetail * diag * -1.0;//center tool about anchor
    double extrudeLength = 2.0 * toolPlaneOrigin.Length();

    gp_Pnt gpnt(toolPlaneOrigin.x, toolPlaneOrigin.y, toolPlaneOrigin.z);
    gp_Dir gdir(dirDetail.x, dirDetail.y, dirDetail.z);
    gp_Dir gxdir = Base::convertTo<gp_Dir>(dirXDetail);

    TopoDS_Face extrusionFace;
    Base::Vector3d extrudeVec = dirDetail * extrudeLength;

    gp_Vec extrudeDir(extrudeVec.x, extrudeVec.y, extrudeVec.z);
    TopoDS_Shape tool;
    if (Preferences::mattingStyle()) {
        //square mat
        gp_Ax3 csPln(gpnt, gdir, gxdir);
        gp_Pln gpln(csPln);
        BRepBuilderAPI_MakeFace mkFace(gpln, -radius, radius, -radius, radius);
        extrusionFace = mkFace.Face();
        if (extrusionFace.IsNull()) {
            Base::Console().warning("DVD::makeDetailShape - {} - failed to create tool base face\n",
                                    getNameInDocument());
            return;
        }
        tool = BRepPrimAPI_MakePrism(extrusionFace, extrudeDir, false, true).Shape();
        if (tool.IsNull()) {
            Base::Console().warning("DVD::makeDetailShape - {} - failed to create tool (prism)\n",
                                    getNameInDocument());
            return;
        }
    }
    else {
        //circular mat
        gp_Ax2 cs(gpnt, gdir);
        BRepPrimAPI_MakeCylinder mkTool(cs, radius, extrudeLength);
        tool = mkTool.Shape();
        if (tool.IsNull()) {
            Base::Console().warning("DVD::detailExec - {} - failed to create tool (cylinder)\n",
                                    getNameInDocument());
            return;
        }
    }

    //for each solid and shell in the input shape, make a common with the tool and
    //add the result to a compound.  This avoids issues with some geometry errors in the
    //input shape.
    BRep_Builder builder;
    TopoDS_Compound pieces;
    builder.MakeCompound(pieces);
    TopExp_Explorer expl1(copyShape, TopAbs_SOLID);
    for (; expl1.More(); expl1.Next()) {
        const TopoDS_Solid& s = TopoDS::Solid(expl1.Current());
        FCBRepAlgoAPI_Common mkCommon(s, tool);
        if (!mkCommon.IsDone()) {
            continue;
        }
        if (mkCommon.Shape().IsNull()) {
            continue;
        }
        //Did we get a result?
        TopExp_Explorer xp;
        xp.Init(mkCommon.Shape(), TopAbs_SOLID);
        if (xp.More() != Standard_True) {
            continue;
        }
        builder.Add(pieces, mkCommon.Shape());
    }

    TopExp_Explorer expl2(copyShape, TopAbs_SHELL, TopAbs_SOLID);
    for (; expl2.More(); expl2.Next()) {
        const TopoDS_Shell& s = TopoDS::Shell(expl2.Current());
        FCBRepAlgoAPI_Common mkCommon(s, tool);
        if (!mkCommon.IsDone()) {
            continue;
        }
        if (mkCommon.Shape().IsNull()) {
            continue;
        }
        //Did we get a result?
        TopExp_Explorer xp;
        xp.Init(mkCommon.Shape(), TopAbs_SHELL);
        if (xp.More() != Standard_True) {
            continue;
        }
        builder.Add(pieces, mkCommon.Shape());
    }

    // now get any loose edges in the input
    TopExp_Explorer expl3(copyShape, TopAbs_EDGE, TopAbs_FACE);
    for (; expl3.More(); expl3.Next()) {
        const TopoDS_Edge& e = TopoDS::Edge(expl3.Current());
        FCBRepAlgoAPI_Common mkCommon(e, tool);
        if (!mkCommon.IsDone()) {
            continue;
        }
        if (mkCommon.Shape().IsNull()) {
            continue;
        }
        //Did we get a result?
        TopExp_Explorer xp;
        xp.Init(mkCommon.Shape(), TopAbs_EDGE);
        if (xp.More() != Standard_True) {
            continue;
        }
        builder.Add(pieces, mkCommon.Shape());
    }

    // save the detail shape for further processing
    m_detailShape = pieces;

    if (debugDetail()) {
        BRepTools::Write(tool, "DVDTool.brep");     //debug
        BRepTools::Write(copyShape, "DVDCopy.brep");//debug
        BRepTools::Write(m_detailShape, "DVDCommon.brep"); //debug
    }

    gp_Pnt inputCenter = ShapeUtils::findCentroid(m_detailShape, dirDetail);
    Base::Vector3d centroid(inputCenter.X(), inputCenter.Y(), inputCenter.Z());
    m_saveCentroid += centroid;//center of massaged shape
    //align shape with detail anchor
    TopoDS_Shape centeredShape = ShapeUtils::moveShape(m_detailShape, anchor * -1.0);
    m_centeredShape = centeredShape;

    Base::Vector3d stdOrg(0.0, 0.0, 0.0);
    m_viewAxis = dvp->getProjectionCS(stdOrg);

    scaleDetailShape();

    showProgressMessage(getNameInDocument(), "has finished making detail shape");
}

//! make the shape to project from the centred detail shape
void DrawViewDetail::scaleDetailShape()
{
    m_scaledShape = ShapeUtils::scaleShape(m_centeredShape, getScale());

    if (debugDetail()) {
        BRepTools::Write(m_scaledShape, "DVDScaled.brep");//debug
    }

    if (!DrawUtil::fpCompare(Rotation.getValue(), 0.0)) {
        m_scaledShape = ShapeUtils::rotateShape(m_scaledShape, m_viewAxis, Rotation.getValue());
    }
}

//! the detail shape does not depend on the scale, but the shape to project does
void DrawViewDetail::rescaleExec()
{
    scaleDetailShape();
    m_tempGeometryObject = buildGeometryObject(getShapeForGeometryBuild(), m_viewAxis);
    if (CoarseView.getValue() || !DU::isGuiUp()) {
        onHlrFinished();
    }
}

void DrawViewDetail::postHlrTasks(void)
{
    const GeometryObjectPtr finishedGeometry = geometryObject;
    DrawViewPart::postHlrTasks();
    if (isProjectedAgain(finishedGeometry)) {
        return;
    }

    geometryObject->pruneVertexGeom(Base::Vector3d(0.0, 0.0, 0.0),
                                    Radius.getValue()
                                        * getScale());//remove vertices beyond clipradius

    auto* baseView = freecad_cast<DrawViewPart*>(BaseView.getValue());
    if (!baseView) {
        throw Base::RuntimeError("Detail has no base view!");
    }
    baseView->requestPaint();   // repaint the highlight on the base view.

    overrideKeepUpdated(false);
}

TopoDS_Shape DrawViewDetail::getShapeForGeometryBuild() const
{
    return m_scaledShape;
}

//! deliver a shape for making a detail view based on this view: the area shown by this
//! detail, unscaled and centred on its anchor like the view itself, so that the
//! AnchorPoint of a detail of this detail is read in this detail's coordinates.
//! While the detail shape is being made there is none; the views based on this one
//! are recomputed when it is ready (postDetailTasks).
TopoDS_Shape DrawViewDetail::getShapeForDetail() const
{
    if (waitingForDetail() || m_centeredShape.IsNull()) {
        return {};
    }
    gp_Ax2 viewAxis = getProjectionCS();
    TopoDS_Shape shape = ShapeUtils::rotateShape(m_centeredShape, viewAxis, Rotation.getValue());
    Bnd_Box bbx;
    BRepBndLib::AddOptimal(shape, bbx, true, false);
    if (bbx.IsVoid()) {
        return {};
    }
    //makeDetailShape expects a shape around the origin, as it centres the shape of a plain
    //view. Centre this one along the view direction too: that leaves its projection,
    //and so the coordinates of this view, unchanged.
    gp_Vec center(ShapeUtils::findCentroid(shape, viewAxis).XYZ());
    gp_Vec viewDir(viewAxis.Direction());
    double depth = center.Dot(viewDir);
    return ShapeUtils::moveShape(shape, Base::convertTo<Base::Vector3d>(viewDir) * -depth);
}

//continue processing after makeDetailShape thread is finished
void DrawViewDetail::onMakeDetailFinished(void)
{
    waitingForDetail(false);
    QObject::disconnect(connectDetailWatcher);

    postDetailTasks();

    m_tempGeometryObject = buildGeometryObject(getShapeForGeometryBuild(), m_viewAxis);
    // a coarse view is projected here, not in another thread that would tell when it is done
    if (CoarseView.getValue() || !DU::isGuiUp()) {
        onHlrFinished();
    }
}

// activities that depend on a valid detail shape
void DrawViewDetail::postDetailTasks()
{
    std::vector<App::DocumentObject*> children = getInList();
    for (auto& c : children) {
        if (c->isDerivedFrom<DrawViewPart>()) {
            // details or sections of this need the detail shape
            c->recomputeFeature();
        }
    }
}

bool DrawViewDetail::waitingForResult() const
{
    if (DrawViewPart::waitingForResult() || waitingForDetail()) {
        return true;
    }
    return false;
}
TopoDS_Shape DrawViewDetail::projectEdgesOntoFace(TopoDS_Shape& edgeShape, TopoDS_Face& projFace,
                                                  gp_Dir& projDir)
{
    BRep_Builder builder;
    TopoDS_Compound edges;
    builder.MakeCompound(edges);
    TopExp_Explorer Ex(edgeShape, TopAbs_EDGE);
    while (Ex.More()) {
        TopoDS_Edge e = TopoDS::Edge(Ex.Current());
        BRepProj_Projection mkProj(e, projFace, projDir);
        if (mkProj.IsDone()) {
            builder.Add(edges, mkProj.Shape());
        }
        Ex.Next();
    }
    if (debugDetail()) {
        BRepTools::Write(edges, "DVDEdges.brep");//debug
    }

    return TopoDS_Shape(std::move(edges));
}

//! given a 3d point, find the corresponding point in this view (unscaled).
//! The detail is cut from the base view's shape for detail, which is rotated by the base
//! view's Rotation, around the AnchorPoint and is then rotated by this view's Rotation.
//! A detail hands its own area, in its own coordinates, to the details based on it
//! (getShapeForDetail), so a detail of a detail starts from the point in the base detail.
Base::Vector3d DrawViewDetail::mapPoint3dToDetail(const Base::Vector3d& inPoint) const
{
    auto baseObj = BaseView.getValue();
    auto baseDvp = freecad_cast<DrawViewPart*>(baseObj);
    if (!baseDvp) {
        throw Base::RuntimeError("Detail has no BaseView");
    }
    Base::Vector3d pointOnBase;
    if (auto baseDetail = freecad_cast<DrawViewDetail*>(baseDvp)) {
        if (baseViewChainLoops(this)) {
            throw Base::RuntimeError("BaseView chain leads back to a view in it");
        }
        pointOnBase = DU::invertY(baseDetail->mapPoint3dToDetail(inPoint));
    }
    else {
        pointOnBase = baseDvp->projectPoint(inPoint, false);
        pointOnBase.RotateZ(Base::toRadians(baseDvp->Rotation.getValue()));
    }
    auto detailCenter = AnchorPoint.getValue();
    auto pointOnDetail = pointOnBase - detailCenter;
    pointOnDetail.RotateZ(Base::toRadians(Rotation.getValue()));
    return DU::invertY(pointOnDetail);
}

//! the projection CS turned as the detail's geometry is: by the rotations of the base views
//! (the base view's rotated CS) and then by this view's Rotation, as in mapPoint3dToDetail.
gp_Ax2 DrawViewDetail::getRotatedCS(const Base::Vector3d basePoint) const
{
    auto baseDvp = freecad_cast<DrawViewPart*>(BaseView.getValue());
    if (!baseDvp
        || (baseDvp->isDerivedFrom<DrawViewDetail>() && baseViewChainLoops(this))) {
        return DrawViewPart::getRotatedCS(basePoint);
    }
    gp_Ax2 baseCS = baseDvp->getRotatedCS(basePoint);
    gp_Ax1 rotationAxis(Base::convertTo<gp_Pnt>(basePoint), baseCS.Direction());
    return baseCS.Rotated(rotationAxis, -Base::toRadians(Rotation.getValue()));
}

//we don't want to paint detail highlights on top of detail views,
//so tell the Gui that there are no details for this view
std::vector<DrawViewDetail*> DrawViewDetail::getDetailRefs() const
{
    return std::vector<DrawViewDetail*>();
}

double DrawViewDetail::getFudgeRadius() { return Radius.getValue() * m_fudge; }

bool DrawViewDetail::debugDetail() const
{
    return Preferences::getPreferenceGroup("debug")->GetBool("debugDetail", false);
}

void DrawViewDetail::handleChangedPropertyType(Base::XMLReader &reader, const char * TypeName, App::Property * prop)
{
    DrawViewPart::handleChangedPropertyType(reader, TypeName, prop);
    if (prop == &AnchorPoint) {
        // AnchorPoint was PropertyVector, then briefly PropertyPosition, now back to PropertyVector
        App::PropertyPosition tmp;
        if (tmp.getTypeId().getName() == TypeName) {
            tmp.setContainer(this);
            tmp.Restore(reader);
            auto tmpValue = tmp.getValue();
            AnchorPoint.setValue(tmpValue);
        }
        return;
    }

    if (prop == &Radius) {
        // Radius was PropertyFloat, then briefly PropertyLength, now back to PropertyFloat
        App::PropertyLength tmp;
        if (tmp.getTypeId().getName() == TypeName) {
            tmp.setContainer(this);
            tmp.Restore(reader);
            auto tmpValue = tmp.getValue();
            Radius.setValue(tmpValue);
        }
        return;
    }
}

void DrawViewDetail::unsetupObject()
{
    App::DocumentObject* baseObj = BaseView.getValue();
    DrawView* base = freecad_cast<DrawView*>(baseObj);
    if (base) {
        base->requestPaint();
    }
    DrawViewPart::unsetupObject();
}

void DrawViewDetail::getParameters() {}

// Python Drawing feature ---------------------------------------------------------

namespace App
{
/// @cond DOXERR
PROPERTY_SOURCE_TEMPLATE(TechDraw::DrawViewDetailPython, TechDraw::DrawViewDetail)
template<> const char* TechDraw::DrawViewDetailPython::getViewProviderName() const
{
    return "TechDrawGui::ViewProviderViewPart";
}
template<>
PyObject* TechDraw::DrawViewDetailPython::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::asObject(new FeaturePythonPyT<TechDraw::DrawViewPartPy>(this));
    }
    return Py::new_reference_to(PythonObject);
}
/// @endcond

// explicit template instantiation
template class TechDrawExport FeaturePythonT<TechDraw::DrawViewDetail>;
}// namespace App

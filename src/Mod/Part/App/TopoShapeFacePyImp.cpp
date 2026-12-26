// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2008 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <algorithm>
#include <memory>
#include <vector>

#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepTools.hxx>
#include <BRepBuilderAPI_FindPlane.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepGProp.hxx>
#include <BRepLProp_SLProps.hxx>
#include <BRepOffsetAPI_MakeOffset.hxx>
#include <BRepPrimAPI_MakeHalfSpace.hxx>
#include <BRepTopAdaptor_FClass2d.hxx>
#include <Geom_ConicalSurface.hxx>
#include <Geom_Curve.hxx>
#include <Geom_CylindricalSurface.hxx>
#include <Geom_Plane.hxx>
#include <Geom_RectangularTrimmedSurface.hxx>
#include <Geom_SphericalSurface.hxx>
#include <Geom_Surface.hxx>
#include <Geom_ToroidalSurface.hxx>
#include <Geom2d_Curve.hxx>
#include <gp_Cylinder.hxx>
#include <gp_Cone.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt2d.hxx>
#include <gp_Sphere.hxx>
#include <gp_Torus.hxx>
#include <GProp_GProps.hxx>
#include <GProp_PrincipalProps.hxx>
#include <Poly_Triangulation.hxx>
#include <Precision.hxx>
#include <ShapeAnalysis.hxx>
#include <ShapeFix_Face.hxx>
#include <ShapeFix_Shape.hxx>
#include <ShapeFix_Wire.hxx>
#include <TColgp_Array1OfPnt2d.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopoDS_Wire.hxx>
#include <TopoDS_Edge.hxx>
#include <TopTools_IndexedMapOfShape.hxx>

#include <BRepOffsetAPI_MakeEvolved.hxx>

#include <Base/GeometryPyCXX.h>
#include <Base/PyWrapParseTupleAndKeywords.h>
#include <Base/VectorPy.h>

#include <Mod/Part/App/BezierSurfacePy.h>
#include <Mod/Part/App/BSplineSurfacePy.h>
#include <Mod/Part/App/ConePy.h>
#include <Mod/Part/App/CylinderPy.h>
#include <Mod/Part/App/OffsetSurfacePy.h>
#include <Mod/Part/App/PlanePy.h>
#include <Mod/Part/App/SpherePy.h>
#include <Mod/Part/App/SurfaceOfExtrusionPy.h>
#include <Mod/Part/App/SurfaceOfRevolutionPy.h>
#include <Mod/Part/App/TopoShapeEdgePy.h>
#include <Mod/Part/App/TopoShapeFacePy.h>
#include <Mod/Part/App/TopoShapeFacePy.cpp>
#include <Mod/Part/App/TopoShapeSolidPy.h>
#include <Mod/Part/App/TopoShapeWirePy.h>
#include <Mod/Part/App/ToroidPy.h>

#include "FaceMaker.h"
#include "Geometry2d.h"
#include "OCCError.h"
#include "PartPyCXX.h"
#include "PyFiniteInput.h"
#include "Tools.h"


using namespace Part;

namespace Part
{
extern Py::Object shape2pyshape(const TopoDS_Shape& shape);
}

namespace
{
const TopoDS_Face& getTopoDSFace(const TopoShapeFacePy* theFace)
{
    const TopoDS_Face& f = TopoDS::Face(theFace->getTopoShapePtr()->getShape());
    if (f.IsNull()) {
        throw Py::ValueError("Face is null");
    }
    return f;
}

// The state of a wire relative to a single-wire face, classified the way
// ShapeFix_Face::FixOrientation() does it: the middle of each edge's pcurve, IN or OUT when
// the classified points agree, UNKNOWN otherwise.
TopAbs_State classifyWire(const TopoDS_Wire& wire,
                          const TopoDS_Face& face,
                          const BRepTopAdaptor_FClass2d& classifier)
{
    TopAbs_State state = TopAbs_UNKNOWN;
    for (TopoDS_Iterator it(wire); it.More(); it.Next()) {
        double first {};
        double last {};
        Handle(Geom2d_Curve) pcurve =
            BRep_Tool::CurveOnSurface(TopoDS::Edge(it.Value()), face, first, last);
        if (pcurve.IsNull()) {
            continue;
        }
        TopAbs_State edgeState = classifier.Perform(pcurve->Value((first + last) / 2.), false);
        if (edgeState != TopAbs_IN && edgeState != TopAbs_OUT) {
            continue;
        }
        if (state == TopAbs_UNKNOWN) {
            state = edgeState;
        }
        else if (state != edgeState) {
            return TopAbs_UNKNOWN;
        }
    }
    return state;
}

// True when ShapeFix_Face::FixOrientation() has nothing to change on this planar face: exactly
// one wire is oriented as an outer bound, every other wire is oriented as a hole, lies inside
// the outer wire and has the outer wire outside it. This is linear in the number of wires, while
// BRepCheck_Analyzer on a face grows with the square of its holes. Anything else (other
// surfaces, where FixOrientation also shifts pcurves by the period or adds natural bounds,
// internal wires, vertices, null-length wires it drops) answers false and takes the full path.
bool holesOrientedInsideOuter(const TopoDS_Face& face)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    if (surface.IsNull() || surface->DynamicType() != STANDARD_TYPE(Geom_Plane)) {
        return false;
    }

    std::vector<TopoDS_Wire> wires;
    for (TopoDS_Iterator it(face, false); it.More(); it.Next()) {
        const TopoDS_Shape& child = it.Value();
        if (child.ShapeType() != TopAbs_WIRE
            || (child.Orientation() != TopAbs_FORWARD && child.Orientation() != TopAbs_REVERSED)) {
            return false;
        }
        TopoDS_Iterator edges(child, false);
        if (!edges.More()) {
            return false;
        }
        TopoDS_Edge edge = TopoDS::Edge(edges.Value());
        edges.Next();
        if (!edges.More()) {
            // FixOrientation() drops a one-edge wire of (nearly) null length
            double first {};
            double last {};
            Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, first, last);
            if (curve.IsNull()) {
                return false;
            }
            double length = 0.0;
            gp_Pnt previous = curve->Value(first);
            const int samples = 10;
            for (int i = 1; i < samples; i++) {
                double param = ((samples - 1 - i) * first + i * last) / (samples - 1);
                gp_Pnt current = curve->Value(param);
                length += previous.Distance(current);
                previous = current;
            }
            if (length <= 1000.0 * Precision::Confusion()) {
                return false;
            }
        }
        wires.push_back(TopoDS::Wire(child));
    }
    if (wires.size() < 2) {
        return false;
    }

    BRep_Builder builder;
    std::vector<std::unique_ptr<BRepTopAdaptor_FClass2d>> classifiers;
    classifiers.reserve(wires.size());
    std::size_t outer = wires.size();
    for (std::size_t i = 0; i < wires.size(); i++) {
        TopoDS_Face single = TopoDS::Face(face.EmptyCopied());
        single.Orientation(TopAbs_FORWARD);
        builder.Add(single, wires[i]);
        classifiers.push_back(
            std::make_unique<BRepTopAdaptor_FClass2d>(single, Precision::PConfusion()));
        if (classifiers.back()->PerformInfinitePoint() == TopAbs_OUT) {
            if (outer != wires.size()) {
                return false;
            }
            outer = i;
        }
    }
    if (outer == wires.size()) {
        return false;
    }

    for (std::size_t i = 0; i < wires.size(); i++) {
        if (i == outer) {
            continue;
        }
        if (classifiers[i]->PerformInfinitePoint() != TopAbs_IN
            || classifyWire(wires[i], face, *classifiers[outer]) != TopAbs_IN
            || classifyWire(wires[outer], face, *classifiers[i]) != TopAbs_IN) {
            return false;
        }
    }
    return true;
}

// True when the wires of a planar face are nested, and each one is already oriented for its depth:
// an outer bound, the holes in it, islands in these holes and so on. BRepCheck_Analyzer rejects such
// a face, but it has the right area, while FixOrientation() would turn the islands into holes.
bool wiresOrientedByNesting(const TopoDS_Face& face)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    if (surface.IsNull() || surface->DynamicType() != STANDARD_TYPE(Geom_Plane)) {
        return false;
    }

    BRep_Builder builder;
    std::vector<TopoDS_Wire> wires;
    std::vector<std::unique_ptr<BRepTopAdaptor_FClass2d>> classifiers;
    for (TopoDS_Iterator it(face, false); it.More(); it.Next()) {
        if (it.Value().ShapeType() != TopAbs_WIRE) {
            return false;
        }
        wires.push_back(TopoDS::Wire(it.Value()));
        TopoDS_Face single = TopoDS::Face(face.EmptyCopied());
        single.Orientation(TopAbs_FORWARD);
        builder.Add(single, wires.back());
        classifiers.push_back(
            std::make_unique<BRepTopAdaptor_FClass2d>(single, Precision::PConfusion()));
    }

    // an island is a second wire oriented as a bound, in a wire oriented as a hole
    const std::size_t bounds = std::count_if(
        classifiers.begin(), classifiers.end(),
        [](const auto& classifier) { return classifier->PerformInfinitePoint() == TopAbs_OUT; });
    if (bounds < 2 || bounds == wires.size()) {
        return false;
    }

    std::size_t outerWires = 0;
    bool hasIsland = false;
    for (std::size_t i = 0; i < wires.size(); i++) {
        std::size_t depth = 0;
        for (std::size_t j = 0; j < wires.size(); j++) {
            if (i == j) {
                continue;
            }
            const TopAbs_State state = classifyWire(wires[i], face, *classifiers[j]);
            if (state == TopAbs_UNKNOWN) {
                return false;
            }
            if (state != classifiers[j]->PerformInfinitePoint()) {
                depth++;
            }
        }
        const bool isBound = classifiers[i]->PerformInfinitePoint() == TopAbs_OUT;
        if (isBound != (depth % 2 == 0)) {
            return false;
        }
        outerWires += depth == 0 ? 1 : 0;
        hasIsland = hasIsland || depth > 1;
    }
    return outerWires == 1 && hasIsland;
}

// BRepBuilderAPI_MakeFace::Add() takes the hole wires as they are. A hole wire oriented
// like the outer wire gives an invalid face that bounds the wrong side of the hole:
// re-orient the wires. A valid face is returned unchanged, and so is a face with an edge that has
// no pcurve on it, e.g. a wire projected onto a cylinder: FixOrientation() throws without the
// pcurves. TopoShapeFacePy::validate() adds them and then orients the wires.
TopoDS_Face fixHoleOrientation(const TopoDS_Face& face)
{
    // the common case, correctly oriented holes: FixOrientation() would not change the face,
    // so the expensive validity check is not needed to decide
    if (holesOrientedInsideOuter(face)) {
        return face;
    }
    BRepCheck_Analyzer aChecker(face);
    if (!aChecker.IsValid()) {
        for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
            double first {};
            double last {};
            if (BRep_Tool::CurveOnSurface(TopoDS::Edge(it.Current()), face, first, last).IsNull()) {
                return face;
            }
        }
        if (wiresOrientedByNesting(face)) {
            return face;
        }
        ShapeFix_Face fix(face);
        if (fix.FixOrientation()) {
            return fix.Face();
        }
    }
    return face;
}
}  // namespace

// returns a string which represent the object e.g. when printed in python
std::string TopoShapeFacePy::representation() const
{
    std::stringstream str;
    str << "<Face object at " << getTopoShapePtr() << ">";

    return str.str();
}

PyObject* TopoShapeFacePy::PyMake(struct _typeobject*, PyObject*, PyObject*)  // Python wrapper
{
    // create a new instance of TopoShapeFacePy and the Twin object
    return new TopoShapeFacePy(new TopoShape);
}

// constructor method
int TopoShapeFacePy::PyInit(PyObject* args, PyObject* /*kwd*/)
{
    if (PyArg_ParseTuple(args, "")) {
        // Undefined Face
        getTopoShapePtr()->setShape(TopoDS_Face());
        return 0;
    }

    PyErr_Clear();
    PyObject* pW;
    if (PyArg_ParseTuple(args, "O!", &(Part::TopoShapePy::Type), &pW)) {
        try {
            const TopoShape& sh = *(static_cast<Part::TopoShapePy*>(pW)->getTopoShapePtr());
            if (sh.isNull()) {
                PyErr_SetString(PartExceptionOCCError, "cannot create face out of empty wire");
                return -1;
            }

            if (sh.shapeType() == TopAbs_WIRE) {
                BRepBuilderAPI_MakeFace mkFace(TopoDS::Wire(sh.getShape()));
                if (!mkFace.IsDone()) {
                    PyErr_SetString(PartExceptionOCCError, "Failed to create face from wire");
                    return -1;
                }
                getTopoShapePtr()->setShape(mkFace.Face());
                getTopoShapePtr()->mapSubElement(sh);
                return 0;
            }
            else if (sh.shapeType() == TopAbs_FACE) {
                getTopoShapePtr()->setShape(sh);
                return 0;
            }
        }
        catch (Standard_Failure& e) {
            PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
            return -1;
        }
    }

    PyErr_Clear();
    PyObject *face, *wire;
    if (PyArg_ParseTuple(
            args,
            "O!O!",
            &(Part::TopoShapeFacePy::Type),
            &face,
            &(Part::TopoShapeWirePy::Type),
            &wire
        )) {
        try {
            const TopoShape& f = *(static_cast<Part::TopoShapePy*>(face)->getTopoShapePtr());
            if (f.isNull()) {
                PyErr_SetString(PartExceptionOCCError, "cannot create face out of empty support face");
                return -1;
            }
            const TopoShape& w = *(static_cast<Part::TopoShapePy*>(wire)->getTopoShapePtr());
            if (w.isNull()) {
                PyErr_SetString(PartExceptionOCCError, "cannot create face out of empty boundary wire");
                return -1;
            }

            const TopoDS_Face& supportFace = TopoDS::Face(f.getShape());
            const TopoDS_Wire& boundaryWire = TopoDS::Wire(w.getShape());
            BRepBuilderAPI_MakeFace mkFace(supportFace, boundaryWire);
            if (!mkFace.IsDone()) {
                PyErr_SetString(PartExceptionOCCError, "Failed to create face from wire");
                return -1;
            }
            // the wire is added to the wires of the support face: a hole if it has some
            if (TopoDS_Iterator(supportFace).More()) {
                getTopoShapePtr()->setShape(fixHoleOrientation(mkFace.Face()));
            }
            else {
                getTopoShapePtr()->setShape(mkFace.Face());
            }
            getTopoShapePtr()->mapSubElement(f);
            getTopoShapePtr()->mapSubElement(w);
            return 0;
        }
        catch (Standard_Failure& e) {
            PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
            return -1;
        }
    }

    PyErr_Clear();
    PyObject* surf;
    if (PyArg_ParseTuple(
            args,
            "O!O!",
            &(Part::GeometrySurfacePy::Type),
            &surf,
            &(Part::TopoShapeWirePy::Type),
            &wire
        )) {
        try {
            Handle(Geom_Surface) S = Handle(Geom_Surface)::DownCast(
                static_cast<GeometryPy*>(surf)->getGeometryPtr()->handle()
            );
            if (S.IsNull()) {
                PyErr_SetString(PyExc_TypeError, "geometry is not a valid surface");
                return -1;
            }
            const TopoShape& w = *(static_cast<Part::TopoShapePy*>(wire)->getTopoShapePtr());
            if (w.isNull()) {
                PyErr_SetString(PartExceptionOCCError, "cannot create face out of empty boundary wire");
                return -1;
            }

            const TopoDS_Wire& boundaryWire = TopoDS::Wire(w.getShape());
            BRepBuilderAPI_MakeFace mkFace(S, boundaryWire);
            if (!mkFace.IsDone()) {
                PyErr_SetString(PartExceptionOCCError, "Failed to create face from wire");
                return -1;
            }
            getTopoShapePtr()->setShape(mkFace.Face());
            getTopoShapePtr()->mapSubElement(w);
            return 0;
        }
        catch (Standard_Failure& e) {
            PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
            return -1;
        }
    }

    PyErr_Clear();
    PyObject* bound = nullptr;
    if (PyArg_ParseTuple(args, "O!|O!", &(GeometryPy::Type), &surf, &(PyList_Type), &bound)) {
        try {
            Handle(Geom_Surface) S = Handle(Geom_Surface)::DownCast(
                static_cast<GeometryPy*>(surf)->getGeometryPtr()->handle()
            );
            if (S.IsNull()) {
                PyErr_SetString(PyExc_TypeError, "geometry is not a valid surface");
                return -1;
            }

            std::vector<TopoShape> wires;
            BRepBuilderAPI_MakeFace mkFace(S, Precision::Confusion());
            if (bound) {
                Py::List list(bound);
                for (Py::List::iterator it = list.begin(); it != list.end(); ++it) {
                    PyObject* item = (*it).ptr();
                    if (PyObject_TypeCheck(item, &(Part::TopoShapePy::Type))) {
                        const TopoShape& sh = *(
                            static_cast<Part::TopoShapePy*>(item)->getTopoShapePtr()
                        );
                        if (sh.shapeType() == TopAbs_WIRE) {
                            wires.push_back(sh);
                            mkFace.Add(TopoDS::Wire(sh.getShape()));
                        }
                        else {
                            PyErr_SetString(PyExc_TypeError, "shape is not a wire");
                            return -1;
                        }
                    }
                    else {
                        PyErr_SetString(PyExc_TypeError, "item is not a shape");
                        return -1;
                    }
                }
            }

            if (wires.size() > 1) {
                getTopoShapePtr()->setShape(fixHoleOrientation(mkFace.Face()));
            }
            else {
                getTopoShapePtr()->setShape(mkFace.Face());
            }
            getTopoShapePtr()->mapSubElement(wires);
            return 0;
        }
        catch (Standard_Failure& e) {
            PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
            return -1;
        }
    }

    PyErr_Clear();
    if (PyArg_ParseTuple(args, "O!", &(PyList_Type), &bound)) {
        try {
            std::vector<TopoShape> wires;
            Py::List list(bound);
            for (Py::List::iterator it = list.begin(); it != list.end(); ++it) {
                PyObject* item = (*it).ptr();
                if (PyObject_TypeCheck(item, &(Part::TopoShapePy::Type))) {
                    const TopoShape& sh = *(static_cast<Part::TopoShapePy*>(item)->getTopoShapePtr());
                    if (sh.shapeType() == TopAbs_WIRE) {
                        wires.push_back(sh);
                    }
                    else {
                        throw Standard_Failure("shape is not a wire");
                    }
                }
                else {
                    throw Standard_Failure("shape is not a wire");
                }
            }

            if (!wires.empty()) {
                BRepBuilderAPI_MakeFace mkFace(TopoDS::Wire(wires.front().getShape()));
                if (!mkFace.IsDone()) {
                    switch (mkFace.Error()) {
                        case BRepBuilderAPI_NoFace:
                            throw Standard_Failure("No face");
                            break;
                        case BRepBuilderAPI_NotPlanar:
                            throw Standard_Failure("Not planar");
                            break;
                        case BRepBuilderAPI_CurveProjectionFailed:
                            throw Standard_Failure("Curve projection failed");
                            break;
                        case BRepBuilderAPI_ParametersOutOfRange:
                            throw Standard_Failure("Parameters out of range");
                            break;
                        default:
                            throw Standard_Failure("Unknown failure");
                            break;
                    }
                }
                for (std::size_t i = 1; i < wires.size(); i++) {
                    mkFace.Add(TopoDS::Wire(wires[i].getShape()));
                }
                if (wires.size() > 1) {
                    getTopoShapePtr()->setShape(fixHoleOrientation(mkFace.Face()));
                }
                else {
                    getTopoShapePtr()->setShape(mkFace.Face());
                }
                getTopoShapePtr()->mapSubElement(wires);
                return 0;
            }
            else {
                throw Standard_Failure("no wires in list");
            }
        }
        catch (Standard_Failure& e) {
            PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
            return -1;
        }
    }

    char* className = nullptr;
    PyObject* pcPyShapeOrList = nullptr;
    PyErr_Clear();
    if (PyArg_ParseTuple(args, "Os", &pcPyShapeOrList, &className)) {
        try {
            getTopoShapePtr()->makeElementFace(getPyShapes(pcPyShapeOrList), 0, className);
            return 0;
        }
        catch (Base::Exception& e) {
            e.setPyException();
            return -1;
        }
        catch (Standard_Failure& e) {
            PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
            return -1;
        }
    }

    PyErr_SetString(
        PartExceptionOCCError,
        "Argument list signature is incorrect.\n\nSupported signatures:\n"
        "(face)\n"
        "(wire)\n"
        "(face, wire)\n"
        "(surface, wire)\n"
        "(list_of_wires)\n"
        "(wire, facemaker_class_name)\n"
        "(list_of_wires, facemaker_class_name)\n"
        "(surface, list_of_wires)\n"
    );
    return -1;
}

/*!
 * \brief TopoShapeFacePy::addWire
 * \code
circle = Part.Circle()
circle.Radius = 10
wire = Part.Wire(circle.toShape())
Part.show(wire)

circle2 = Part.Circle()
circle2.Radius = 4
wire2 = Part.Wire(circle2.toShape())
Part.show(wire2)

plane = Part.Plane()
face = plane.toShape()

face.addWire(wire)
face.Area
Part.show(face)

face.addWire(wire2.reversed())
face.Area
Part.show(face)
 * \endcode
 */
PyObject* TopoShapeFacePy::addWire(PyObject* args)
{
    PyObject* wire;
    if (!PyArg_ParseTuple(args, "O!", &TopoShapeWirePy::Type, &wire)) {
        return nullptr;
    }

    BRep_Builder aBuilder;
    TopoDS_Face face = getTopoDSFace(this);
    const TopoDS_Shape& shape = static_cast<TopoShapeWirePy*>(wire)->getTopoShapePtr()->getShape();
    if (shape.IsNull()) {
        PyErr_SetString(PyExc_ValueError, "Wire is null");
        return nullptr;
    }
    aBuilder.Add(face, shape);
    getTopoShapePtr()->setShape(face);
    Py_Return;
}

PyObject* TopoShapeFacePy::makeOffset(PyObject* args) const
{
    Py::Dict dict;
    return TopoShapePy::makeOffset2D(args, dict.ptr());
}

/*
import PartEnums
v = App.Vector
profile = Part.makePolygon([v(0.,0.,0.), v(-60.,-60.,-100.), v(-60.,-60.,-140.)])
spine = Part.Face(Part.makePolygon([v(0.,0.,0.), v(100.,0.,0.), v(100.,100.,0.), v(0.,100.,0.),
v(0.,0.,0.)])) evolve = spine.makeEvolved(Profile=profile, Join=PartEnums.JoinType.Arc)
*/
PyObject* TopoShapeFacePy::makeEvolved(PyObject* args, PyObject* kwds) const
{
    return TopoShapePy::makeEvolved(args, kwds);
}

PyObject* TopoShapeFacePy::valueAt(PyObject* args) const
{
    double u, v;
    if (!PyArg_ParseTuple(args, "dd", &u, &v)) {
        return nullptr;
    }

    auto f = getTopoDSFace(this);

    BRepAdaptor_Surface adapt(f);
    BRepLProp_SLProps prop(adapt, u, v, 0, Precision::Confusion());
    const gp_Pnt& V = prop.Value();
    return new Base::VectorPy(new Base::Vector3d(V.X(), V.Y(), V.Z()));
}

PyObject* TopoShapeFacePy::normalAt(PyObject* args) const
{
    double u, v;
    if (!PyArg_ParseTuple(args, "dd", &u, &v)) {
        return nullptr;
    }

    auto f = getTopoDSFace(this);
    Standard_Boolean done;
    gp_Dir dir;

    Tools::getNormal(f, u, v, Precision::Confusion(), dir, done);

    if (!done) {
        PyErr_SetString(PartExceptionOCCError, "normal not defined");
        return nullptr;
    }

    return new Base::VectorPy(new Base::Vector3d(dir.X(), dir.Y(), dir.Z()));
}

PyObject* TopoShapeFacePy::getUVNodes(PyObject* args) const
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    auto f = getTopoDSFace(this);
    TopLoc_Location aLoc;
    Handle(Poly_Triangulation) mesh = BRep_Tool::Triangulation(f, aLoc);
    if (mesh.IsNull()) {
        PyErr_SetString(PyExc_RuntimeError, "Face has no triangulation");
        return nullptr;
    }

    Py::List list;
    if (!mesh->HasUVNodes()) {
        return Py::new_reference_to(list);
    }

    for (int i = 1; i <= mesh->NbNodes(); i++) {
        gp_Pnt2d pt2d = mesh->UVNode(i);
        Py::Tuple uv(2);
        uv.setItem(0, Py::Float(pt2d.X()));
        uv.setItem(1, Py::Float(pt2d.Y()));
        list.append(uv);
    }

    return Py::new_reference_to(list);
}

PyObject* TopoShapeFacePy::tangentAt(PyObject* args) const
{
    double u, v;
    if (!PyArg_ParseTuple(args, "dd", &u, &v)) {
        return nullptr;
    }

    gp_Dir dir;
    Py::Tuple tuple(2);
    auto f = getTopoDSFace(this);
    BRepAdaptor_Surface adapt(f);

    BRepLProp_SLProps prop(adapt, u, v, 2, Precision::Confusion());
    if (prop.IsTangentUDefined()) {
        prop.TangentU(dir);
        tuple.setItem(0, Py::Vector(Base::Vector3d(dir.X(), dir.Y(), dir.Z())));
    }
    else {
        PyErr_SetString(PartExceptionOCCError, "tangent in u not defined");
        return nullptr;
    }
    if (prop.IsTangentVDefined()) {
        prop.TangentV(dir);
        tuple.setItem(1, Py::Vector(Base::Vector3d(dir.X(), dir.Y(), dir.Z())));
    }
    else {
        PyErr_SetString(PartExceptionOCCError, "tangent in v not defined");
        return nullptr;
    }

    return Py::new_reference_to(tuple);
}

PyObject* TopoShapeFacePy::curvatureAt(PyObject* args) const
{
    double u, v;
    if (!PyArg_ParseTuple(args, "dd", &u, &v)) {
        return nullptr;
    }

    Py::Tuple tuple(2);
    auto f = getTopoDSFace(this);
    BRepAdaptor_Surface adapt(f);

    BRepLProp_SLProps prop(adapt, u, v, 2, Precision::Confusion());
    if (prop.IsCurvatureDefined()) {
        tuple.setItem(0, Py::Float(prop.MinCurvature()));
        tuple.setItem(1, Py::Float(prop.MaxCurvature()));
    }
    else {
        PyErr_SetString(PartExceptionOCCError, "curvature not defined");
        return nullptr;
    }

    return Py::new_reference_to(tuple);
}

PyObject* TopoShapeFacePy::derivative1At(PyObject* args) const
{
    double u, v;
    if (!PyArg_ParseTuple(args, "dd", &u, &v)) {
        return nullptr;
    }

    Py::Tuple tuple(2);
    auto f = getTopoDSFace(this);
    BRepAdaptor_Surface adapt(f);

    try {
        BRepLProp_SLProps prop(adapt, u, v, 1, Precision::Confusion());
        const gp_Vec& vecU = prop.D1U();
        tuple.setItem(0, Py::Vector(Base::Vector3d(vecU.X(), vecU.Y(), vecU.Z())));
        const gp_Vec& vecV = prop.D1V();
        tuple.setItem(1, Py::Vector(Base::Vector3d(vecV.X(), vecV.Y(), vecV.Z())));
        return Py::new_reference_to(tuple);
    }
    catch (Standard_Failure& e) {
        PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
        return nullptr;
    }
}

PyObject* TopoShapeFacePy::derivative2At(PyObject* args) const
{
    double u, v;
    if (!PyArg_ParseTuple(args, "dd", &u, &v)) {
        return nullptr;
    }

    Py::Tuple tuple(2);
    auto f = getTopoDSFace(this);
    BRepAdaptor_Surface adapt(f);

    try {
        BRepLProp_SLProps prop(adapt, u, v, 2, Precision::Confusion());
        const gp_Vec& vecU = prop.D2U();
        tuple.setItem(0, Py::Vector(Base::Vector3d(vecU.X(), vecU.Y(), vecU.Z())));
        const gp_Vec& vecV = prop.D2V();
        tuple.setItem(1, Py::Vector(Base::Vector3d(vecV.X(), vecV.Y(), vecV.Z())));
        return Py::new_reference_to(tuple);
    }
    catch (Standard_Failure& e) {
        PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
        return nullptr;
    }
}

PyObject* TopoShapeFacePy::isPartOfDomain(PyObject* args) const
{
    double u, v;
    if (!PyArg_ParseTuple(args, "dd", &u, &v)) {
        return nullptr;
    }

    const TopoDS_Face& face = TopoDS::Face(getTopoShapePtr()->getShape());

    double tol;
    // double u1, u2, v1, v2, dialen;
    tol = Precision::Confusion();
    try {
        // BRepTools::UVBounds(face, u1, u2, v1, v2);
        // dialen = (u2-u1)*(u2-u1) + (v2-v1)*(v2-v1);
        // dialen = sqrt(dialen)/400.0;
        // tol = std::max<double>(dialen, tol);
        BRepTopAdaptor_FClass2d CL(face, tol);
        TopAbs_State state = CL.Perform(gp_Pnt2d(u, v));
        return PyBool_FromLong((state == TopAbs_ON || state == TopAbs_IN) ? 1 : 0);
    }
    catch (Standard_Failure& e) {
        PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
        return nullptr;
    }
}

PyObject* TopoShapeFacePy::makeHalfSpace(PyObject* args) const
{
    PyObject* pPnt;
    if (!PyArg_ParseTuple(args, "O!", &(Base::VectorPy::Type), &pPnt)) {
        return nullptr;
    }

    gp_Pnt pt = toFinitePnt(Py::Vector(pPnt, false).toVector(), "Point");
    try {
        BRepPrimAPI_MakeHalfSpace mkHS(TopoDS::Face(this->getTopoShapePtr()->getShape()), pt);
        return new TopoShapeSolidPy(new TopoShape(mkHS.Solid()));
    }
    catch (Standard_Failure& e) {
        PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
        return nullptr;
    }
}

PyObject* TopoShapeFacePy::validate(PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    try {
        const TopoDS_Face& face = TopoDS::Face(getTopoShapePtr()->getShape());
        BRepCheck_Analyzer aChecker(face);
        if (!aChecker.IsValid()) {
            TopoDS_Wire outerwire = BRepTools::OuterWire(face);
            TopTools_IndexedMapOfShape myMap;
            myMap.Add(outerwire);

            TopExp_Explorer xp(face, TopAbs_WIRE);
            ShapeFix_Wire fix;
            fix.SetFace(face);
            fix.Load(outerwire);
            fix.Perform();
            BRepBuilderAPI_MakeFace mkFace(fix.WireAPIMake());
            while (xp.More()) {
                if (!myMap.Contains(xp.Current())) {
                    fix.Load(TopoDS::Wire(xp.Current()));
                    fix.Perform();
                    mkFace.Add(fix.WireAPIMake());
                }
                xp.Next();
            }

            aChecker.Init(mkFace.Face());
            if (!aChecker.IsValid()) {
                ShapeFix_Shape fix(mkFace.Face());
                fix.SetPrecision(Precision::Confusion());
                fix.SetMaxTolerance(Precision::Confusion());
                fix.Perform();
                fix.FixWireTool()->Perform();
                fix.FixFaceTool()->Perform();
                getTopoShapePtr()->setShape(fix.Shape());
            }
            else {
                getTopoShapePtr()->setShape(mkFace.Face());
            }
        }

        Py_Return;
    }
    catch (Standard_Failure& e) {
        PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
        return nullptr;
    }
}

PyObject* TopoShapeFacePy::countNodes(PyObject* args) const
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    const TopoDS_Face& aFace = getTopoDSFace(this);
    TopLoc_Location aLoc;
    const Handle(Poly_Triangulation) & aTriangulation = BRep_Tool::Triangulation(aFace, aLoc);
    int count = 0;
    if (!aTriangulation.IsNull()) {
        count = aTriangulation->NbNodes();
    }

    return Py::new_reference_to(Py::Long(count));
}

PyObject* TopoShapeFacePy::countTriangles(PyObject* args) const
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    const TopoDS_Face& aFace = getTopoDSFace(this);
    TopLoc_Location aLoc;
    const Handle(Poly_Triangulation) & aTriangulation = BRep_Tool::Triangulation(aFace, aLoc);
    int count = 0;
    if (!aTriangulation.IsNull()) {
        count = aTriangulation->NbTriangles();
    }

    return Py::new_reference_to(Py::Long(count));
}

PyObject* TopoShapeFacePy::curveOnSurface(PyObject* args) const
{
    PyObject* e;
    if (!PyArg_ParseTuple(args, "O!", &(TopoShapeEdgePy::Type), &e)) {
        return nullptr;
    }

    try {
        TopoDS_Shape shape = static_cast<TopoShapeEdgePy*>(e)->getTopoShapePtr()->getShape();
        if (shape.IsNull()) {
            PyErr_SetString(PyExc_RuntimeError, "invalid shape");
            return nullptr;
        }

        TopoDS_Edge edge = TopoDS::Edge(shape);
        const TopoDS_Face& face = TopoDS::Face(getTopoShapePtr()->getShape());

        Standard_Real first, last;
        Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(edge, face, first, last);
        std::unique_ptr<Part::Geom2dCurve> geo2d = makeFromCurve2d(curve);
        if (!geo2d) {
            Py_Return;
        }

        Py::Tuple tuple(3);
        tuple.setItem(0, Py::asObject(geo2d->getPyObject()));
        tuple.setItem(1, Py::Float(first));
        tuple.setItem(2, Py::Float(last));
        return Py::new_reference_to(tuple);
    }
    catch (Standard_Failure& e) {
        PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
        return nullptr;
    }
}

PyObject* TopoShapeFacePy::cutHoles(PyObject* args)
{
    PyObject* holes = nullptr;
    if (PyArg_ParseTuple(args, "O!", &(PyList_Type), &holes)) {
        try {
            std::vector<TopoDS_Wire> wires;
            Py::List list(holes);
            for (Py::List::iterator it = list.begin(); it != list.end(); ++it) {
                PyObject* item = (*it).ptr();
                if (PyObject_TypeCheck(item, &(Part::TopoShapePy::Type))) {
                    const TopoDS_Shape& sh
                        = static_cast<Part::TopoShapePy*>(item)->getTopoShapePtr()->getShape();
                    if (!sh.IsNull() && sh.ShapeType() == TopAbs_WIRE) {
                        wires.push_back(TopoDS::Wire(sh));
                    }
                    else {
                        throw Standard_Failure("shape is not a wire");
                    }
                }
                else {
                    throw Standard_Failure("argument is not a shape");
                }
            }

            if (!wires.empty()) {
                auto f = getTopoDSFace(this);
                BRepBuilderAPI_MakeFace mkFace(f);
                for (const auto& wire : wires) {
                    mkFace.Add(wire);
                }
                if (!mkFace.IsDone()) {
                    switch (mkFace.Error()) {
                        case BRepBuilderAPI_NoFace:
                            throw Standard_Failure("No face");
                            break;
                        case BRepBuilderAPI_NotPlanar:
                            throw Standard_Failure("Not planar");
                            break;
                        case BRepBuilderAPI_CurveProjectionFailed:
                            throw Standard_Failure("Curve projection failed");
                            break;
                        case BRepBuilderAPI_ParametersOutOfRange:
                            throw Standard_Failure("Parameters out of range");
                            break;
                        default:
                            throw Standard_Failure("Unknown failure");
                            break;
                    }
                }

                getTopoShapePtr()->setShape(fixHoleOrientation(mkFace.Face()));
                Py_Return;
            }
            else {
                throw Standard_Failure("empty wire list");
            }
        }
        catch (Standard_Failure& e) {
            PyErr_SetString(PartExceptionOCCError, e.GetMessageString());
            return nullptr;
        }
    }
    PyErr_SetString(PyExc_RuntimeError, "invalid list of wires");
    return nullptr;
}

Py::Object TopoShapeFacePy::getSurface() const
{
    const TopoDS_Face& f = TopoDS::Face(getTopoShapePtr()->getShape());
    if (f.IsNull()) {
        return Py::None();
    }
    BRepAdaptor_Surface adapt(f);
    Base::PyObjectBase* surface = nullptr;
    switch (adapt.GetType()) {
        case GeomAbs_Plane: {
            GeomPlane* plane = new GeomPlane();
            Handle(Geom_Plane) this_surf = Handle(Geom_Plane)::DownCast(plane->handle());
            this_surf->SetPln(adapt.Plane());
            surface = new PlanePy(plane);
            break;
        }
        case GeomAbs_Cylinder: {
            GeomCylinder* cylinder = new GeomCylinder();
            Handle(Geom_CylindricalSurface)
                this_surf = Handle(Geom_CylindricalSurface)::DownCast(cylinder->handle());
            this_surf->SetCylinder(adapt.Cylinder());
            surface = new CylinderPy(cylinder);
            break;
        }
        case GeomAbs_Cone: {
            GeomCone* cone = new GeomCone();
            Handle(Geom_ConicalSurface)
                this_surf = Handle(Geom_ConicalSurface)::DownCast(cone->handle());
            this_surf->SetCone(adapt.Cone());
            surface = new ConePy(cone);
            break;
        }
        case GeomAbs_Sphere: {
            GeomSphere* sphere = new GeomSphere();
            Handle(Geom_SphericalSurface)
                this_surf = Handle(Geom_SphericalSurface)::DownCast(sphere->handle());
            this_surf->SetSphere(adapt.Sphere());
            surface = new SpherePy(sphere);
            break;
        }
        case GeomAbs_Torus: {
            GeomToroid* toroid = new GeomToroid();
            Handle(Geom_ToroidalSurface)
                this_surf = Handle(Geom_ToroidalSurface)::DownCast(toroid->handle());
            this_surf->SetTorus(adapt.Torus());
            surface = new ToroidPy(toroid);
            break;
        }
        case GeomAbs_BezierSurface: {
            GeomBezierSurface* surf = new GeomBezierSurface(adapt.Bezier());
            surface = new BezierSurfacePy(surf);
            break;
        }
        case GeomAbs_BSplineSurface: {
            GeomBSplineSurface* surf = new GeomBSplineSurface(adapt.BSpline());
            surface = new BSplineSurfacePy(surf);
            break;
        }
        case GeomAbs_SurfaceOfRevolution: {
            Handle(Geom_Surface) s = BRep_Tool::Surface(f);
            Handle(Geom_SurfaceOfRevolution) rev = Handle(Geom_SurfaceOfRevolution)::DownCast(s);
            if (rev.IsNull()) {
                Handle(Geom_RectangularTrimmedSurface)
                    rect = Handle(Geom_RectangularTrimmedSurface)::DownCast(s);
                rev = Handle(Geom_SurfaceOfRevolution)::DownCast(rect->BasisSurface());
            }
            if (!rev.IsNull()) {
                GeomSurfaceOfRevolution* surf = new GeomSurfaceOfRevolution(rev);
                surface = new SurfaceOfRevolutionPy(surf);
                break;
            }
            else {
                throw Py::RuntimeError("Failed to convert to surface of revolution");
            }
        }
        case GeomAbs_SurfaceOfExtrusion: {
            Handle(Geom_Surface) s = BRep_Tool::Surface(f);
            Handle(Geom_SurfaceOfLinearExtrusion)
                ext = Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(s);
            if (ext.IsNull()) {
                Handle(Geom_RectangularTrimmedSurface)
                    rect = Handle(Geom_RectangularTrimmedSurface)::DownCast(s);
                ext = Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(rect->BasisSurface());
            }
            if (!ext.IsNull()) {
                GeomSurfaceOfExtrusion* surf = new GeomSurfaceOfExtrusion(ext);
                surface = new SurfaceOfExtrusionPy(surf);
                break;
            }
            else {
                throw Py::RuntimeError("Failed to convert to surface of extrusion");
            }
        }
        case GeomAbs_OffsetSurface: {
            Handle(Geom_Surface) s = BRep_Tool::Surface(f);
            Handle(Geom_OffsetSurface) off = Handle(Geom_OffsetSurface)::DownCast(s);
            if (off.IsNull()) {
                Handle(Geom_RectangularTrimmedSurface)
                    rect = Handle(Geom_RectangularTrimmedSurface)::DownCast(s);
                off = Handle(Geom_OffsetSurface)::DownCast(rect->BasisSurface());
            }
            if (!off.IsNull()) {
                GeomOffsetSurface* surf = new GeomOffsetSurface(off);
                surface = new OffsetSurfacePy(surf);
                break;
            }
            else {
                throw Py::RuntimeError("Failed to convert to offset surface");
            }
        }
        case GeomAbs_OtherSurface:
            break;
    }

    if (surface) {
        surface->setNotTracking();
        return Py::asObject(surface);
    }

    throw Py::TypeError("undefined surface type");
}

Py::Float TopoShapeFacePy::getTolerance() const
{
    auto f = getTopoDSFace(this);
    return Py::Float(BRep_Tool::Tolerance(f));
}

void TopoShapeFacePy::setTolerance(Py::Float tol)
{
    BRep_Builder aBuilder;
    auto f = getTopoDSFace(this);
    aBuilder.UpdateFace(f, (double)tol);
}

Py::Tuple TopoShapeFacePy::getParameterRange() const
{
    auto f = getTopoDSFace(this);
    BRepAdaptor_Surface adapt(f);
    double u1 = adapt.FirstUParameter();
    double u2 = adapt.LastUParameter();
    double v1 = adapt.FirstVParameter();
    double v2 = adapt.LastVParameter();

    Py::Tuple t(4);
    t.setItem(0, Py::Float(u1));
    t.setItem(1, Py::Float(u2));
    t.setItem(2, Py::Float(v1));
    t.setItem(3, Py::Float(v2));
    return t;
}

// deprecated
Py::Object TopoShapeFacePy::getWire() const
{
    return getOuterWire();
}

Py::Object TopoShapeFacePy::getOuterWire() const
{
    const TopoDS_Shape& shape = getTopoShapePtr()->getShape();
    if (shape.IsNull()) {
        throw Py::RuntimeError("Null shape");
    }
    if (shape.ShapeType() == TopAbs_FACE) {
        TopoDS_Wire wire = BRepTools::OuterWire(TopoDS::Face(shape));
        Base::PyObjectBase* wirepy = new TopoShapeWirePy(new TopoShape(wire));
        wirepy->setNotTracking();
        return Py::asObject(wirepy);
    }
    else {
        throw Py::TypeError("Internal error, TopoDS_Shape is not a face!");
    }
}

Py::Object TopoShapeFacePy::getMass() const
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(getTopoShapePtr()->getShape(), props);
    double c = props.Mass();
    return Py::Float(c);
}

Py::Object TopoShapeFacePy::getCenterOfMass() const
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(getTopoShapePtr()->getShape(), props);
    gp_Pnt c = props.CentreOfMass();
    return Py::Vector(Base::Vector3d(c.X(), c.Y(), c.Z()));
}

Py::Object TopoShapeFacePy::getMatrixOfInertia() const
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(getTopoShapePtr()->getShape(), props);
    gp_Mat m = props.MatrixOfInertia();
    Base::Matrix4D mat;
    for (int i = 0; i < 3; i++) {
        for (int j = 0; j < 3; j++) {
            mat[i][j] = m(i + 1, j + 1);
        }
    }
    return Py::Matrix(mat);
}

Py::Object TopoShapeFacePy::getStaticMoments() const
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(getTopoShapePtr()->getShape(), props);
    Standard_Real lx, ly, lz;
    props.StaticMoments(lx, ly, lz);
    Py::Tuple tuple(3);
    tuple.setItem(0, Py::Float(lx));
    tuple.setItem(1, Py::Float(ly));
    tuple.setItem(2, Py::Float(lz));
    return tuple;
}

Py::Dict TopoShapeFacePy::getPrincipalProperties() const
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(getTopoShapePtr()->getShape(), props);
    GProp_PrincipalProps pprops = props.PrincipalProperties();

    Py::Dict dict;
    dict.setItem("SymmetryAxis", Py::Boolean(pprops.HasSymmetryAxis() ? true : false));
    dict.setItem("SymmetryPoint", Py::Boolean(pprops.HasSymmetryPoint() ? true : false));
    Standard_Real lx, ly, lz;
    pprops.Moments(lx, ly, lz);
    Py::Tuple tuple(3);
    tuple.setItem(0, Py::Float(lx));
    tuple.setItem(1, Py::Float(ly));
    tuple.setItem(2, Py::Float(lz));
    dict.setItem("Moments", tuple);
    dict.setItem(
        "FirstAxisOfInertia",
        Py::Vector(Base::convertTo<Base::Vector3d>(pprops.FirstAxisOfInertia()))
    );
    dict.setItem(
        "SecondAxisOfInertia",
        Py::Vector(Base::convertTo<Base::Vector3d>(pprops.SecondAxisOfInertia()))
    );
    dict.setItem(
        "ThirdAxisOfInertia",
        Py::Vector(Base::convertTo<Base::Vector3d>(pprops.ThirdAxisOfInertia()))
    );

    Standard_Real Rxx, Ryy, Rzz;
    pprops.RadiusOfGyration(Rxx, Ryy, Rzz);
    Py::Tuple rog(3);
    rog.setItem(0, Py::Float(Rxx));
    rog.setItem(1, Py::Float(Ryy));
    rog.setItem(2, Py::Float(Rzz));
    dict.setItem("RadiusOfGyration", rog);
    return dict;
}

PyObject* TopoShapeFacePy::getCustomAttributes(const char*) const
{
    return nullptr;
}

int TopoShapeFacePy::setCustomAttributes(const char*, PyObject*)
{
    return 0;
}

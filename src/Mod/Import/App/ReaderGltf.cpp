// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2023 Werner Mayer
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


#include <boost/core/ignore_unused.hpp>
#include <Standard_Version.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <Message_ProgressRange.hxx>
#include <NCollection_DataMap.hxx>
#include <Poly_Triangulation.hxx>
#include <Quantity_ColorRGBA.hxx>
#include <RWGltf_CafReader.hxx>
#include <TDF_Label.hxx>
#include <TDF_TagSource.hxx>
#include <TopLoc_Location.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopTools_ShapeMapHasher.hxx>
#include <XCAFDoc_DocumentTool.hxx>
#include <XCAFDoc_ColorTool.hxx>
#include <XCAFDoc_ShapeTool.hxx>
#include <XCAFDoc_VisMaterial.hxx>
#include <XCAFDoc_VisMaterialTool.hxx>
#include <gp_Trsf.hxx>

#include <cmath>
#include <map>

#include "ReaderGltf.h"
#include "Tools.h"
#include <Base/Exception.h>
#include <Mod/Part/App/TopoShape.h>
#include <Mod/Part/App/Tools.h>

using namespace Import;

namespace
{

// OCCT keeps the uniform scale of a glTF node in the location of its shape. A placement cannot hold
// a scale, so it would get lost on import. Here it is applied to the points of the meshes instead.
class GltfCafReader: public RWGltf_CafReader
{
protected:
    void fillDocument() override
    {
        bool scaled = false;
        for (int i = 1; i <= myRootShapes.Length() && !scaled; i++) {
            scaled = hasScale(myRootShapes.Value(i));
        }
        if (scaled) {
            for (int i = 1; i <= myRootShapes.Length(); i++) {
                myRootShapes.ChangeValue(i) = applyScale(myRootShapes.Value(i), 1.0);
            }
        }
        RWGltf_CafReader::fillDocument();
    }

private:
    // Relative. Files often have matrices in single precision, their scale is only nearly one.
    static constexpr double scaleTolerance = 1e-6;

    static bool isSameScale(double scale1, double scale2)
    {
        return std::abs(scale1 - scale2) <= scaleTolerance * std::abs(scale2);
    }

    static bool hasScale(const TopoDS_Shape& shape)
    {
        if (!isSameScale(shape.Location().Transformation().ScaleFactor(), 1.0)) {
            return true;
        }
        for (TopoDS_Iterator it(shape, false, false); it.More(); it.Next()) {
            if (hasScale(it.Value())) {
                return true;
            }
        }
        return false;
    }

    // Returns the shape with a location free of scale. The scale of the parents goes into the
    // translation, and together with the own scale into the content of the shape.
    TopoDS_Shape applyScale(const TopoDS_Shape& shape, double parentScale)
    {
        const TopoDS_Shape content = shape.Located(TopLoc_Location());
        if (shape.Location().IsIdentity()) {
            return scaledContent(content, parentScale);
        }

        gp_Trsf trsf = shape.Location().Transformation();
        TopoDS_Shape result = scaledContent(content, parentScale * trsf.ScaleFactor());
        trsf.SetScaleFactor(1.0);
        trsf.SetTranslationPart(gp_Vec(trsf.TranslationPart() * parentScale));
        // Even an identity transformation is kept as location: it tells the instances apart
        result.Location(TopLoc_Location(trsf));
        copyAttributes(shape, result);
        return result;
    }

    TopoDS_Shape scaledContent(const TopoDS_Shape& content, double scale)
    {
        // A mesh used by several nodes of the same scale stays shared
        scale = knownScale(scale);
        ShapeMap& known = scaledShapes[scale];
        if (known.IsBound(content)) {
            return known.Find(content);
        }

        TopoDS_Shape result = content;
        if (content.ShapeType() == TopAbs_COMPOUND) {
            BRep_Builder builder;
            result = content.EmptyCopied();
            for (TopoDS_Iterator it(content, false, false); it.More(); it.Next()) {
                builder.Add(result, applyScale(it.Value(), scale));
            }
        }
        else if (content.ShapeType() == TopAbs_FACE && scale != 1.0) {
            result = scaledFace(TopoDS::Face(content), scale);
        }
        copyAttributes(content, result);
        known.Bind(content, result);
        return result;
    }

    double knownScale(double scale) const
    {
        if (isSameScale(scale, 1.0)) {
            return 1.0;
        }
        const auto it = scaledShapes.lower_bound(scale - scaleTolerance * std::abs(scale));
        return it != scaledShapes.end() && isSameScale(it->first, scale) ? it->first : scale;
    }

    static TopoDS_Shape scaledFace(const TopoDS_Face& face, double scale)
    {
        TopLoc_Location location;
        Handle(Poly_Triangulation) mesh = BRep_Tool::Triangulation(face, location);
        if (mesh.IsNull()) {
            return face;
        }

        mesh = mesh->Copy();
        for (int i = 1; i <= mesh->NbNodes(); i++) {
            mesh->SetNode(i, gp_Pnt(mesh->Node(i).XYZ() * scale));
        }
        if (scale < 0.0) {
            // Mirrored: keep the outer side of the triangles outside
            for (int i = 1; i <= mesh->NbTriangles(); i++) {
                const Poly_Triangle triangle = mesh->Triangle(i);
                mesh->SetTriangle(
                    i,
                    Poly_Triangle(triangle.Value(1), triangle.Value(3), triangle.Value(2))
                );
            }
        }

        TopoDS_Shape result = face.EmptyCopied();
        BRep_Builder().UpdateFace(TopoDS::Face(result), mesh);
        return result;
    }

    // Names, colors and materials are registered per shape
    void copyAttributes(const TopoDS_Shape& from, const TopoDS_Shape& to)
    {
        if (from.IsSame(to)) {
            return;
        }
        RWMesh_NodeAttributes attributes;
        if (myAttribMap.Find(from, attributes)) {
            myAttribMap.Bind(to, attributes);
        }
#if OCC_VERSION_HEX >= 0x080000
        // OCCT applies the non-uniform scale of a node by itself
        gp_XYZ factors;
        if (myShapeScaleMap && myShapeScaleMap->Find(from, factors)) {
            myShapeScaleMap->Bind(to, factors);
        }
#endif
    }

private:
    using ShapeMap = NCollection_DataMap<TopoDS_Shape, TopoDS_Shape, TopTools_ShapeMapHasher>;
    std::map<double, ShapeMap> scaledShapes;
};

}  // namespace

// NOLINTNEXTLINE
ReaderGltf::ReaderGltf(const Base::FileInfo& file)
    : file {file}
{}

// NOLINTNEXTLINE
void ReaderGltf::read(Handle(TDocStd_Document) hDoc, const Message_ProgressRange& theProgress)
{
    const double unit = 0.001;  // mm
    GltfCafReader aReader;
    aReader.SetSystemLengthUnit(unit);
    aReader.SetSystemCoordinateSystem(RWMesh_CoordinateSystem_Zup);
    aReader.SetDocument(hDoc);
    aReader.SetParallel(true);

    TCollection_AsciiString filename(file.filePath().c_str());
    Standard_Boolean ret = aReader.Perform(filename, theProgress);
    if (!ret) {
        throw Base::FileException("Cannot read from file: ", file);
    }

    processDocument(hDoc);
}

// NOLINTNEXTLINE
void ReaderGltf::processDocument(Handle(TDocStd_Document) hDoc)
{
    Handle(XCAFDoc_ShapeTool) aShapeTool = XCAFDoc_DocumentTool::ShapeTool(hDoc->Main());

    TDF_LabelSequence shapeLabels;
    aShapeTool->GetShapes(shapeLabels);
    for (Standard_Integer i = 1; i <= shapeLabels.Length(); i++) {
        auto topLevelshape = shapeLabels.Value(i);
        TopoDS_Shape shape = aShapeTool->GetShape(topLevelshape);
        if (!shape.IsNull()) {
            TDF_LabelSequence subShapeLabels;
            if (XCAFDoc_ShapeTool::GetSubShapes(topLevelshape, subShapeLabels)) {
                TopoDS_Shape compound = processSubShapes(hDoc, subShapeLabels);
                aShapeTool->SetShape(topLevelshape, compound);
            }
            else {
                aShapeTool->SetShape(topLevelshape, fixShape(shape));
            }
        }
    }
}

// NOLINTNEXTLINE
TopoDS_Shape ReaderGltf::processSubShapes(
    Handle(TDocStd_Document) hDoc,
    const TDF_LabelSequence& subShapeLabels
)
{
    TopoDS_Compound compound;
    Handle(XCAFDoc_ShapeTool) aShapeTool = XCAFDoc_DocumentTool::ShapeTool(hDoc->Main());
    Handle(XCAFDoc_ColorTool) aColorTool = XCAFDoc_DocumentTool::ColorTool(hDoc->Main());
    Handle(XCAFDoc_VisMaterialTool) aVisTool = XCAFDoc_DocumentTool::VisMaterialTool(hDoc->Main());

    BRep_Builder builder;
    builder.MakeCompound(compound);
    for (Standard_Integer i = 1; i <= subShapeLabels.Length(); i++) {
        auto faceLabel = subShapeLabels.Value(i);

        // OCCT handles colors of a glTF with material labels but the ImportOCAF(2) class
        // expects color labels. Thus, the material labels are converted into color labels.
        Handle(XCAFDoc_VisMaterial) aVisMat = aVisTool->GetShapeMaterial(faceLabel);

        Quantity_ColorRGBA rgba;
        bool hasVisMat {false};
        if (!aVisMat.IsNull()) {
            rgba = aVisMat->BaseColor();
            hasVisMat = true;
        }

        TopoDS_Shape face = aShapeTool->GetShape(faceLabel);
        TopoDS_Shape fixed = fixShape(face);
        builder.Add(compound, fixed);
        aShapeTool->SetShape(faceLabel, fixed);

        if (hasVisMat) {
            aColorTool->SetColor(faceLabel, rgba, XCAFDoc_ColorSurf);
        }
    }

    return {std::move(compound)};
}

bool ReaderGltf::cleanup() const
{
    return clean;
}

void ReaderGltf::setCleanup(bool value)
{
    clean = value;
}

TopoDS_Shape ReaderGltf::fixShape(TopoDS_Shape shape)  // NOLINT
{
    // The glTF reader creates a compound of faces that only contains the triangulation
    // but not the underlying surfaces. This leads to faces without boundaries.
    // The triangulation is used to create a valid shape.
    const double tolerance = 0.5;
    std::vector<Base::Vector3d> points;
    std::vector<Data::ComplexGeoData::Facet> facets;
    Part::TopoShape sh(shape);
    sh.getFaces(points, facets, tolerance);
    sh.setFaces(points, facets, tolerance);

    if (cleanup()) {
        sh.sewShape();
        try {
            return sh.removeSplitter();
        }
        catch (const Standard_Failure& e) {
            return sh.getShape();
        }
    }

    return sh.getShape();
}

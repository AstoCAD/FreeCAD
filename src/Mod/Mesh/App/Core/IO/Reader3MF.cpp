// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2022 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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
#include <boost/tokenizer.hpp>
#include <memory>
#include <numeric>
#include <ostream>
#include <set>
#include <sstream>
#include <stdexcept>
#include <xercesc/dom/DOM.hpp>
#include <xercesc/parsers/XercesDOMParser.hpp>


#include "Core/MeshIO.h"
#include "Core/MeshKernel.h"
#include <Base/Console.h>
#include <Base/InputSource.h>
#include <Base/XMLTools.h>
#include <Base/ZipHeader.h>
#include <zipios++/zipfile.h>

#include "Reader3MF.h"


using namespace MeshCore;
using namespace XERCES_CPP_NAMESPACE;

Reader3MF::Reader3MF(std::istream& str)
{
    file = std::make_unique<zipios::ZipHeader>(str);
    if (file->isValid()) {
        zip.reset(file->getInputStream("3D/3dmodel.model"));
    }
}

Reader3MF::Reader3MF(const std::string& filename)
{
    file = std::make_unique<zipios::ZipFile>(filename);
    if (file->isValid()) {
        zip.reset(file->getInputStream("3D/3dmodel.model"));
    }
}

Reader3MF::~Reader3MF() = default;

std::vector<int> Reader3MF::GetMeshIds() const
{
    std::vector<int> ids(meshes.size());
    std::iota(ids.begin(), ids.end(), 0);
    return ids;
}

bool Reader3MF::Load()
{
    try {
        return TryLoad();
    }
    catch (const std::exception&) {
        return false;
    }
}

bool Reader3MF::TryLoad()
{
    if (!zip) {
        return false;
    }

    LoadModel(*zip, std::string());
    try {
        LoadParts();
        PlaceMeshes();
    }
    catch (const std::exception& e) {
        // Refuse the file rather than load its meshes at wrong places
        Base::Console().error("3MF file not loaded: {}\n", e.what());
        meshes.clear();
        throw;
    }

    return (!meshes.empty());
}

void Reader3MF::LoadParts()
{
    std::set<std::string> loaded {std::string()};
    // a copy of the path, the components can become more while a part is read
    auto loadPart = [&](const std::string part) {
        if (!loaded.insert(part).second) {
            return;
        }
        zip.reset(file->getInputStream(part));
        // the part a component refers to may be missing from the archive
        if (zip) {
            LoadModel(*zip, part);
        }
        else {
            Base::Console().warning("3MF file: part '{}' is missing\n", part);
        }
    };

    for (const auto& item : items) {
        loadPart(item.path);
    }
    for (std::size_t i = 0; i < components.size(); i++) {
        loadPart(components[i].path);
    }
}

bool Reader3MF::LoadModel(std::istream& str, const std::string& part)
{
    // What was read until an error is kept
    std::string error;
    try {
        return TryLoadModel(str, part);
    }
    catch (const XMLException& e) {
        error = StrXUTF8(e.getMessage()).str;
    }
    catch (const DOMException& e) {
        error = StrXUTF8(e.getMessage()).str;
    }
    catch (const std::exception& e) {
        error = e.what();  // e.g. an invalid number
    }
    Base::Console().warning(
        "3MF file: '{}' could not be read completely: {}\n",
        part.empty() ? "3dmodel.model" : part,
        error
    );
    return false;
}

std::unique_ptr<XercesDOMParser> Reader3MF::makeDomParser()
{
    std::unique_ptr<XercesDOMParser> parser(new XercesDOMParser);
    parser->setValidationScheme(XercesDOMParser::Val_Auto);
    parser->setDoNamespaces(false);
    parser->setDoSchema(false);
    parser->setValidationSchemaFullChecking(false);
    parser->setCreateEntityReferenceNodes(false);
    XMLTools::disableEntities(*parser);
    return parser;
}

bool Reader3MF::TryLoadModel(std::istream& str, const std::string& part)
{
    if (!str) {
        return false;
    }

    Base::StdInputSource inputSource(str, part.empty() ? "3dmodel.model" : part.c_str());
    std::unique_ptr<XercesDOMParser> parser = makeDomParser();
    parser->parse(inputSource);
    // a file that ends too early gives no exception but the document read until then
    const bool complete = parser->getErrorCount() == 0;
    std::unique_ptr<DOMDocument> xmlDocument(parser->adoptDocument());
    if (!xmlDocument) {
        return false;
    }
    const bool loaded = LoadModel(*xmlDocument, part);
    if (!complete) {
        throw std::runtime_error("invalid XML");
    }
    return loaded;
}

bool Reader3MF::LoadModel(DOMDocument& xmlDocument, const std::string& part)
{
    DOMNodeList* nodes = xmlDocument.getElementsByTagName(XStrLiteral("model").unicodeForm());
    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* node = nodes->item(i);
        if (node->getNodeType() == DOMNode::ELEMENT_NODE) {
            return LoadResourcesAndBuild(static_cast<DOMElement*>(node), part);
        }
    }

    return false;
}

bool Reader3MF::LoadResourcesAndBuild(DOMElement* node, const std::string& part)
{
    bool resource
        = LoadResources(node->getElementsByTagName(XStrLiteral("resources").unicodeForm()), part);
    // Only the build of the root model counts
    if (!part.empty()) {
        return resource;
    }

    bool build = LoadBuild(node->getElementsByTagName(XStrLiteral("build").unicodeForm()));

    return (resource && build);
}

void Reader3MF::PlaceMeshes()
{
    // An object can be used by several build items and components, each with its own transform
    std::vector<std::vector<Base::Matrix4D>> placements(meshes.size());
    std::vector<Component> parents;
    if (items.empty()) {
        AddItems();
    }
    componentCount = 0;
    for (const auto& item : items) {
        AddPlacements(item, item.transform, parents, placements);
    }

    // The facets in the file itself are not limited, only the copies made of them
    std::size_t facetCount = 0;
    for (std::size_t i = 0; i < meshes.size(); i++) {
        if (placements[i].size() > 1) {
            facetCount += meshes[i].kernel.CountFacets() * (placements[i].size() - 1);
        }
    }
    if (facetCount > maximumFacetCount) {
        throw std::length_error("Too many facets in 3MF components");
    }

    std::set<std::string> usedParts;
    for (std::size_t i = 0; i < meshes.size(); i++) {
        if (!placements[i].empty()) {
            usedParts.insert(meshes[i].path);
        }
    }

    std::vector<MeshKernelAndTransform> placed;
    for (std::size_t i = 0; i < meshes.size(); i++) {
        if (placements[i].empty()) {
            // The other objects of a part have no place in this file. Objects of the root model
            // are kept, and those of a part to which only wrong ids refer.
            if (!meshes[i].path.empty() && usedParts.count(meshes[i].path) > 0) {
                Base::Console().warning(
                    "3MF file: object {} of part '{}' is not used and left out\n",
                    meshes[i].objectId,
                    meshes[i].path
                );
                continue;
            }
            placed.push_back(meshes[i]);
        }
        for (const auto& transform : placements[i]) {
            placed.push_back(meshes[i]);
            placed.back().transform = transform;
        }
    }
    meshes.swap(placed);
}

void Reader3MF::AddItems()
{
    // Without build items take the objects of the root model that are not part of another one
    std::set<int> known;
    for (const auto& component : components) {
        if (component.path.empty()) {
            known.insert(component.objectId);
        }
    }
    for (const auto& component : components) {
        if (component.parentPath.empty() && known.insert(component.parentId).second) {
            Component item;
            item.objectId = component.parentId;
            items.push_back(item);
        }
    }
}

void Reader3MF::AddPlacements(
    const Component& object,
    const Base::Matrix4D& transform,
    std::vector<Component>& parents,
    std::vector<std::vector<Base::Matrix4D>>& placements
)
{
    // Components of components multiply: a few hundred bytes can ask for billions of meshes
    if ((!parents.empty() && ++componentCount > maximumComponentCount)
        || parents.size() > maximumDepth) {
        throw std::length_error("Too many 3MF components");
    }

    for (std::size_t i = 0; i < meshes.size(); i++) {
        if (meshes[i].objectId == object.objectId && meshes[i].path == object.path) {
            placements[i].push_back(transform);
        }
    }

    // an object must not contain itself
    if (std::any_of(parents.begin(), parents.end(), [&object](const Component& parent) {
            return parent.objectId == object.objectId && parent.path == object.path;
        })) {
        return;
    }
    parents.push_back(object);
    for (const auto& component : components) {
        if (component.parentId == object.objectId && component.parentPath == object.path) {
            AddPlacements(component, transform * component.transform, parents, placements);
        }
    }
    parents.pop_back();
}

bool Reader3MF::LoadResources(DOMNodeList* nodes, const std::string& part)
{
    if (!nodes) {
        return false;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* node = nodes->item(i);
        if (node->getNodeType() == DOMNode::ELEMENT_NODE) {
            auto elem = static_cast<DOMElement*>(node);
            DOMNodeList* objectList = elem->getElementsByTagName(XStrLiteral("object").unicodeForm());
            return LoadObject(objectList, part);
        }
    }

    return false;
}

bool Reader3MF::LoadBuild(DOMNodeList* nodes)
{
    if (!nodes) {
        return false;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* node = nodes->item(i);
        if (node->getNodeType() == DOMNode::ELEMENT_NODE) {
            auto elem = static_cast<DOMElement*>(node);
            DOMNodeList* objectList = elem->getElementsByTagName(XStrLiteral("item").unicodeForm());
            return LoadItems(objectList);
        }
    }

    return false;
}

bool Reader3MF::LoadItems(DOMNodeList* nodes)
{
    if (!nodes) {
        return false;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* itemNode = nodes->item(i);
        DOMNamedNodeMap* nodeMap = itemNode->getAttributes();
        Component item = ReadComponent(nodeMap, std::string());
        if (item.objectId >= 0) {
            items.push_back(item);
        }
    }

    return true;
}

std::optional<Base::Matrix4D> Reader3MF::ReadTransform(DOMNode* transformAttr)
{
    constexpr const std::size_t numEntries = 12;
    using Pos2d = std::array<std::array<int, 2>, numEntries>;
    // clang-format off
    static Pos2d pos = {{
        {0, 0}, {1, 0}, {2, 0},
        {0, 1}, {1, 1}, {2, 1},
        {0, 2}, {1, 2}, {2, 2},
        {0, 3}, {1, 3}, {2, 3}
    }};
    // clang-format on

    if (transformAttr) {
        std::string transform = StrX(transformAttr->getNodeValue()).c_str();
        boost::char_separator<char> sep(" ,");
        boost::tokenizer<boost::char_separator<char>> tokens(transform, sep);
        std::vector<std::string> token_results;
        token_results.assign(tokens.begin(), tokens.end());
        if (token_results.size() == numEntries) {
            Base::Matrix4D mat;
            // NOLINTBEGIN
            int index = 0;
            for (const auto& it : pos) {
                auto [r, c] = it;
                mat[r][c] = std::stod(token_results[index++]);
            }
            // NOLINTEND
            return mat;
        }
    }
    return {};
}

bool Reader3MF::LoadObject(DOMNodeList* nodes, const std::string& part)
{
    if (!nodes) {
        return false;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* objectNode = nodes->item(i);
        if (objectNode->getNodeType() == DOMNode::ELEMENT_NODE) {
            auto attrs = objectNode->getAttributes();
            DOMNode* idAttr = attrs->getNamedItem(XStrLiteral("id").unicodeForm());
            auto elem = static_cast<DOMElement*>(objectNode);
            if (idAttr) {
                int id = std::stoi(StrX(idAttr->getNodeValue()).c_str());
                DOMNode* nameAttr = attrs->getNamedItem(XStrLiteral("name").unicodeForm());
                std::string name;
                if (nameAttr) {
                    name = StrXUTF8(nameAttr->getNodeValue()).str;
                }
                DOMNodeList* meshNode = elem->getElementsByTagName(XStrLiteral("mesh").unicodeForm());
                if (meshNode->getLength() > 0) {
                    LoadMesh(meshNode, id, part, name);
                }
                else {
                    DOMNodeList* compNode = elem->getElementsByTagName(
                        XStrLiteral("components").unicodeForm()
                    );
                    LoadComponents(compNode, id, part);
                }
            }
        }
    }

    return (!meshes.empty());
}

void Reader3MF::LoadComponents(DOMNodeList* nodes, int id, const std::string& part)
{
    if (!nodes) {
        return;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* objectNode = nodes->item(i);
        if (objectNode->getNodeType() == DOMNode::ELEMENT_NODE) {
            auto elem = static_cast<DOMElement*>(objectNode);
            DOMNodeList* compNode = elem->getElementsByTagName(XStrLiteral("component").unicodeForm());
            if (compNode->getLength() > 0) {
                LoadComponent(compNode, id, part);
            }
        }
    }
}

void Reader3MF::LoadComponent(DOMNodeList* nodes, int id, const std::string& part)
{
    if (!nodes) {
        return;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* compNode = nodes->item(i);
        if (compNode->getNodeType() == DOMNode::ELEMENT_NODE) {
            if (DOMNamedNodeMap* attr = compNode->getAttributes()) {
                Component component = ReadComponent(attr, part);
                component.parentPath = part;
                component.parentId = id;
                if (component.objectId >= 0) {
                    components.push_back(component);
                }
            }
        }
    }
}

Reader3MF::Component Reader3MF::ReadComponent(DOMNamedNodeMap* attr, const std::string& part)
{
    Component component;
    component.path = part;
    if (DOMNode* pathAttr = attr->getNamedItem(XStrLiteral("p:path").unicodeForm())) {
        // part names in the archive are UTF-8
        std::string path = StrXUTF8(pathAttr->getNodeValue()).str;
        if (!path.empty()) {
            // relative to the archive, and empty for the root model
            component.path = path.substr(path.front() == '/' ? 1 : 0);
            if (component.path == "3D/3dmodel.model") {
                component.path.clear();
            }
        }
    }
    if (DOMNode* idAttr = attr->getNamedItem(XStrLiteral("objectid").unicodeForm())) {
        component.objectId = std::stoi(StrX(idAttr->getNodeValue()).c_str());
    }
    if (DOMNode* transformAttr = attr->getNamedItem(XStrLiteral("transform").unicodeForm())) {
        std::optional<Base::Matrix4D> mat = ReadTransform(transformAttr);
        if (mat) {
            component.transform = mat.value();
        }
    }
    return component;
}

void Reader3MF::LoadMesh(
    DOMNodeList* nodes,
    int id,
    const std::string& part,
    const std::string& name
)
{
    if (!nodes) {
        return;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* node = nodes->item(i);
        if (node->getNodeType() == DOMNode::ELEMENT_NODE) {
            auto elem = static_cast<DOMElement*>(node);
            MeshPointArray points;
            MeshFacetArray facets;
            LoadVertices(elem->getElementsByTagName(XStrLiteral("vertices").unicodeForm()), points);
            LoadTriangles(elem->getElementsByTagName(XStrLiteral("triangles").unicodeForm()), facets);

            MeshCleanup meshCleanup(points, facets);
            meshCleanup.RemoveInvalids();
            MeshPointFacetAdjacency meshAdj(points.size(), facets);
            meshAdj.SetFacetNeighbourhood();

            MeshKernelAndTransform kernelTrsf;
            kernelTrsf.kernel.Adopt(points, facets);
            kernelTrsf.name = name;
            kernelTrsf.path = part;
            kernelTrsf.objectId = id;
            meshes.push_back(kernelTrsf);
        }
    }
}

void Reader3MF::LoadVertices(DOMNodeList* nodes, MeshPointArray& points)
{
    if (!nodes) {
        return;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* node = nodes->item(i);
        if (node->getNodeType() == DOMNode::ELEMENT_NODE) {
            auto elem = static_cast<DOMElement*>(node);
            DOMNodeList* vertexList = elem->getElementsByTagName(XStrLiteral("vertex").unicodeForm());
            if (vertexList) {
                ReadVertices(vertexList, points);
            }
        }
    }
}

void Reader3MF::ReadVertices(DOMNodeList* vertexList, MeshPointArray& points)
{
    XMLSize_t numVertices = vertexList->getLength();
    points.reserve(numVertices);
    for (XMLSize_t j = 0; j < numVertices; j++) {
        DOMNode* vertexNode = vertexList->item(j);
        DOMNamedNodeMap* attr = vertexNode->getAttributes();
        if (attr) {
            DOMNode* xAttr = attr->getNamedItem(XStrLiteral("x").unicodeForm());
            DOMNode* yAttr = attr->getNamedItem(XStrLiteral("y").unicodeForm());
            DOMNode* zAttr = attr->getNamedItem(XStrLiteral("z").unicodeForm());
            if (xAttr && yAttr && zAttr) {
                // NOLINTBEGIN
                float x = std::stof(StrX(xAttr->getNodeValue()).c_str());
                float y = std::stof(StrX(yAttr->getNodeValue()).c_str());
                float z = std::stof(StrX(zAttr->getNodeValue()).c_str());
                points.emplace_back(x, y, z);
                // NOLINTEND
            }
        }
    }
}

void Reader3MF::LoadTriangles(DOMNodeList* nodes, MeshFacetArray& facets)
{
    if (!nodes) {
        return;
    }

    for (XMLSize_t i = 0; i < nodes->getLength(); i++) {
        DOMNode* node = nodes->item(i);
        if (node->getNodeType() == DOMNode::ELEMENT_NODE) {
            auto elem = static_cast<DOMElement*>(node);
            DOMNodeList* triangleList = elem->getElementsByTagName(
                XStrLiteral("triangle").unicodeForm()
            );
            if (triangleList) {
                ReadTriangles(triangleList, facets);
            }
        }
    }
}

void Reader3MF::ReadTriangles(DOMNodeList* triangleList, MeshFacetArray& facets)
{
    XMLSize_t numTriangles = triangleList->getLength();
    facets.reserve(numTriangles);
    for (XMLSize_t j = 0; j < numTriangles; j++) {
        DOMNode* triangleNode = triangleList->item(j);
        DOMNamedNodeMap* attr = triangleNode->getAttributes();
        if (attr) {
            DOMNode* v1Attr = attr->getNamedItem(XStrLiteral("v1").unicodeForm());
            DOMNode* v2Attr = attr->getNamedItem(XStrLiteral("v2").unicodeForm());
            DOMNode* v3Attr = attr->getNamedItem(XStrLiteral("v3").unicodeForm());
            if (v1Attr && v2Attr && v3Attr) {
                PointIndex v1 = std::stoul(StrX(v1Attr->getNodeValue()).c_str());
                PointIndex v2 = std::stoul(StrX(v2Attr->getNodeValue()).c_str());
                PointIndex v3 = std::stoul(StrX(v3Attr->getNodeValue()).c_str());
                facets.emplace_back(v1, v2, v3);
            }
        }
    }
}

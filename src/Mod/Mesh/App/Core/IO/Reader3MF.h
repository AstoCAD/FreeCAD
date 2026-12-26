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


#pragma once

#include <Mod/Mesh/App/Core/MeshKernel.h>
#include <Mod/Mesh/MeshGlobal.h>
#include <iosfwd>
#include <memory>
#include <optional>
#include <xercesc/util/XercesDefs.hpp>

namespace XERCES_CPP_NAMESPACE
{
class DOMDocument;
class DOMElement;
class DOMNode;
class DOMNodeList;
class DOMNamedNodeMap;
class XercesDOMParser;
}  // namespace XERCES_CPP_NAMESPACE

namespace zipios
{
class FileCollection;
}

namespace MeshCore
{

/** Loads the mesh object from data in 3MF format. */
class MeshExport Reader3MF
{
public:
    /*!
     * \brief Reader3MF
     * \param str
     *
     * Passes an input stream to the constructor.
     */
    explicit Reader3MF(std::istream& str);

    /*!
     * \brief Reader3MF
     * \param filename
     *
     * Passes a file name to the constructor
     */
    explicit Reader3MF(const std::string& filename);
    ~Reader3MF();
    /*!
     * \brief Load the mesh from the input stream or file
     * \return true on success and false otherwise
     */
    bool Load();
    std::vector<int> GetMeshIds() const;
    const MeshKernel& GetMesh(int id) const
    {
        return meshes.at(id).kernel;
    }
    const Base::Matrix4D& GetTransform(int id) const
    {
        return meshes.at(id).transform;
    }
    const std::string& GetName(int id) const
    {
        return meshes.at(id).name;
    }

private:
    // A reference to an object, from a build item or as component of a parent object. The ids are
    // only unique within a part of the archive, the path of the root model is empty.
    struct Component
    {
        std::string parentPath;
        int parentId = -1;
        std::string path;
        int objectId = -1;
        Base::Matrix4D transform;
    };
    static std::unique_ptr<XERCES_CPP_NAMESPACE::XercesDOMParser> makeDomParser();
    bool TryLoad();
    bool LoadModel(std::istream&, const std::string& part);
    bool TryLoadModel(std::istream&, const std::string& part);
    bool LoadModel(XERCES_CPP_NAMESPACE::DOMDocument&, const std::string& part);
    bool LoadResourcesAndBuild(XERCES_CPP_NAMESPACE::DOMElement*, const std::string& part);
    bool LoadResources(XERCES_CPP_NAMESPACE::DOMNodeList*, const std::string& part);
    bool LoadBuild(XERCES_CPP_NAMESPACE::DOMNodeList*);
    bool LoadItems(XERCES_CPP_NAMESPACE::DOMNodeList*);
    bool LoadObject(XERCES_CPP_NAMESPACE::DOMNodeList*, const std::string& part);
    Component ReadComponent(XERCES_CPP_NAMESPACE::DOMNamedNodeMap*, const std::string& part);
    void LoadComponents(XERCES_CPP_NAMESPACE::DOMNodeList*, int id, const std::string& part);
    void LoadComponent(XERCES_CPP_NAMESPACE::DOMNodeList*, int id, const std::string& part);
    void LoadMesh(
        XERCES_CPP_NAMESPACE::DOMNodeList*,
        int id,
        const std::string& part,
        const std::string& name
    );
    void LoadVertices(XERCES_CPP_NAMESPACE::DOMNodeList*, MeshPointArray&);
    void ReadVertices(XERCES_CPP_NAMESPACE::DOMNodeList*, MeshPointArray&);
    void LoadTriangles(XERCES_CPP_NAMESPACE::DOMNodeList*, MeshFacetArray&);
    void ReadTriangles(XERCES_CPP_NAMESPACE::DOMNodeList*, MeshFacetArray&);
    void LoadParts();
    void PlaceMeshes();
    void AddItems();
    void AddPlacements(
        const Component& object,
        const Base::Matrix4D& transform,
        std::vector<Component>& parents,
        std::vector<std::vector<Base::Matrix4D>>& placements
    );
    std::optional<Base::Matrix4D> ReadTransform(XERCES_CPP_NAMESPACE::DOMNode*);

private:
    std::vector<Component> components;
    std::vector<Component> items;
    static constexpr std::size_t maximumComponentCount = 20000;
    static constexpr std::size_t maximumDepth = 256;
    static constexpr std::size_t maximumFacetCount = 20000000;
    std::size_t componentCount = 0;
    struct MeshKernelAndTransform
    {
        MeshKernel kernel;
        Base::Matrix4D transform;
        std::string name;
        std::string path;
        int objectId = -1;
    };
    std::vector<MeshKernelAndTransform> meshes;
    std::unique_ptr<zipios::FileCollection> file;
    std::unique_ptr<std::istream> zip;
};

}  // namespace MeshCore

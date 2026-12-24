// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2024 Ondsel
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


#pragma once

#include <functional>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include <Mod/Assembly/AssemblyGlobal.h>

#include <App/FeaturePython.h>
#include <App/Part.h>
#include <App/PropertyLinks.h>


namespace Assembly
{
class AssemblyObject;
class JointGroup;

class AssemblyExport AssemblyLink: public App::Part
{
    PROPERTY_HEADER_WITH_OVERRIDE(Assembly::AssemblyLink);

public:
    AssemblyLink();
    ~AssemblyLink() override;

    PyObject* getPyObject() override;

    /// returns the type name of the ViewProvider
    const char* getViewProviderName() const override
    {
        return "AssemblyGui::ViewProviderAssemblyLink";
    }

    App::DocumentObjectExecReturn* execute() override;

    // The linked assembly is the AssemblyObject that this AssemblyLink pseudo-links to recursively.
    AssemblyObject* getLinkedAssembly() const;
    // The parent assembly is the main assembly in which the linked assembly is contained
    AssemblyObject* getParentAssembly() const;

    // Overriding DocumentObject::getLinkedObject is giving bugs
    // This function returns the linked object, either an AssemblyObject or an AssemblyLink
    App::DocumentObject* getLinkedObject2(bool recurse = true) const;

    void onDocumentRestored()override;
    void onParentLabelChanged(App::DocumentObject* parent, const std::string& oldParentLabel) override;
    App::DocumentObject* getInstanceLabelTarget() const override
    {
        return getLinkedObject2();
    }

    bool isRigid() const;

    /**
     * Update all of the components and joints from the Assembly.
     * scaleChanged: the Scale of this link was changed, so the components take it over even
     * when it is 1.
     */
    void updateContents(bool scaleChanged = false);
    void updateParentJoints();

    /**
     * Whether a component of this link lost its linked object for good: undo removed the object
     * from the linked assembly. Not when only its file is missing, and not as long as redo refers
     * to the component, because redo gives it its linked object back.
     */
    bool hasDeadComponent() const;

    /**
     * Call function for each assembly link whose linked object is assembly (an AssemblyObject or
     * an AssemblyLink). The function may change which objects refer to the assembly.
     */
    static void forEachLinkTo(
        const App::DocumentObject* assembly,
        const std::function<void(AssemblyLink*)>& function
    );

    void synchronizeComponents(bool scaleChanged = false);
    void synchronizeJoints();
    void handleJointReference(
        App::DocumentObject* joint,
        App::DocumentObject* lJoint,
        const char* refName
    );
    void ensureNoJointGroup();
    JointGroup* ensureJointGroup();
    std::vector<App::DocumentObject*> getJoints();

    bool isEmpty() const;
    int numberOfComponents() const;

    App::PropertyXLink LinkedObject;
    App::PropertyBool Rigid;
    App::PropertyFloat Scale;

    std::unordered_map<App::DocumentObject*, App::DocumentObject*> objLinkMap;

protected:
    /// get called by the container whenever a property has been changed
    void onChanged(const App::Property* prop) override;

private:
    // The object of this link that stands for srcObj, an object of the linked assembly: one
    // of its components, or an object inside one of its flexible sub-assemblies (at any
    // depth). subPrefix receives the sub-name prefix to add to its references.
    App::DocumentObject* getLocalObject(App::DocumentObject* srcObj, std::string& subPrefix) const;
    // The reverse of getLocalObject(): the object of the linked assembly that localObj, an
    // object of this link, stands for.
    App::DocumentObject* getSourceObject(App::DocumentObject* localObj) const;
    // The assembly links of the linked assembly, each with the assembly link of this link
    // that stands for it.
    std::vector<std::pair<AssemblyLink*, AssemblyLink*>> getSubAssemblyLinks() const;

    std::unordered_map<App::DocumentObject*, std::string> objSubPrefixMap;
};


}  // namespace Assembly

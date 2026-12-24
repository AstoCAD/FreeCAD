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

#include <algorithm>
#include <cmath>
#include <utility>
#include <vector>


#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObjectGroup.h>
#include <App/FeaturePythonPyImp.h>
#include <App/Link.h>
#include <App/PropertyPythonObject.h>
#include <App/PropertyUnits.h>
#include <Base/Console.h>
#include <Base/Placement.h>
#include <Base/Rotation.h>
#include <Base/Tools.h>
#include <Base/Interpreter.h>

#include <Mod/Part/App/LinkArray.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/App/TopoShape.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/Part/App/DatumFeature.h>

#include "AssemblyObject.h"
#include "AssemblyUtils.h"
#include "Groups.h"

#include "AssemblyLink.h"
#include "AssemblyLinkPy.h"

namespace PartApp = Part;

using namespace Assembly;

namespace
{
void syncSuppressedState(App::DocumentObject* source, App::DocumentObject* target)
{
    auto* sourceExt = source ? source->getExtension<App::SuppressibleExtension>() : nullptr;
    auto* targetExt = target ? target->getExtension<App::SuppressibleExtension>() : nullptr;
    if (sourceExt && targetExt
        && sourceExt->Suppressed.getValue() != targetExt->Suppressed.getValue()) {
        targetExt->Suppressed.setValue(sourceExt->Suppressed.getValue());
    }
}
}  // namespace

// ================================ Assembly Object ============================

PROPERTY_SOURCE(Assembly::AssemblyLink, App::Part)

AssemblyLink::AssemblyLink()
{
    ADD_PROPERTY_TYPE(
        Rigid,
        (true),
        "General",
        (App::PropertyType)(App::Prop_None),
        "If the sub-assembly is set to Rigid, it will act "
        "as a rigid body. Else its joints will be taken into account."
    );

    ADD_PROPERTY_TYPE(
        LinkedObject,
        (nullptr),
        "General",
        (App::PropertyType)(App::Prop_None),
        "The linked assembly."
    );

    ADD_PROPERTY_TYPE(
        Scale,
        (1.0f),
        "General",
        (App::PropertyType)(App::Prop_None),
        "The scale factor applied to the assembly link."
    );
}

AssemblyLink::~AssemblyLink() = default;

PyObject* AssemblyLink::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new AssemblyLinkPy(this), true);
    }
    return Py::new_reference_to(PythonObject);
}

App::DocumentObjectExecReturn* AssemblyLink::execute()
{
    updateContents();

    return App::Part::execute();
}

void AssemblyLink::onChanged(const App::Property* prop)
{
    if (App::GetApplication().isRestoring()) {
        App::Part::onChanged(prop);
        return;
    }

    if (prop == &Group && !isRemoving()) {
        // (not while this link is being deleted, see AssemblyObject::onChanged)
        forEachLinkTo(this, [](AssemblyLink* assemblyLink) {
            // Not during undo/redo, see AssemblyObject::onChanged
            if (!assemblyLink->getDocument()->isPerformingTransaction()) {
                assemblyLink->updateContents();
            }
        });
    }

    if (prop == &Scale) {
        // Undo/redo already restores the placements and scales of the components.
        if (!getDocument()->isPerformingTransaction()) {
            updateContents(true);
        }
        App::Part::onChanged(prop);
        return;
    }

    if (prop == &Rigid && getDocument()->isPerformingTransaction()) {
        // Undo/redo already restores the joint group, the joints, the grounded joints
        // and the placements that toggling Rigid created, deleted or changed.
        App::Part::onChanged(prop);
        return;
    }

    if (prop == &Rigid) {
        Base::Placement movePlc;

        // A flexible sub-assembly cannot be grounded.
        // If a rigid sub-assembly has an object that is grounded, we also remove it.
        auto groundedJoints = getParentAssembly()->getGroundedJoints();
        for (auto* joint : groundedJoints) {
            auto* propObj = dynamic_cast<App::PropertyLink*>(
                joint->getPropertyByName("ObjectToGround")
            );
            if (!propObj) {
                continue;
            }
            auto* groundedObj = propObj->getValue();
            if (auto* linkElt = dynamic_cast<App::LinkElement*>(groundedObj)) {
                // hasObject does not handle link groups so we must handle it manually.
                groundedObj = linkElt->getLinkGroup();
            }

            if (Rigid.getValue() ? hasObject(groundedObj) : groundedObj == this) {
                getDocument()->removeObject(joint->getNameInDocument());
            }
        }

        // A flexible link has a joint group. A link that was rigid already keeps its placement.
        if (Rigid.getValue() && getJointGroup(this)) {
            // movePlc needs to be computed before updateContents.
            App::DocumentObject* firstLink = nullptr;
            for (auto* obj : Group.getValues()) {
                if (obj && (obj->isDerivedFrom<App::Link>() || obj->isDerivedFrom<AssemblyLink>())) {
                    firstLink = obj;
                    break;
                }
            }

            if (firstLink) {
                App::DocumentObject* sourceObj = nullptr;
                if (auto* link = dynamic_cast<App::Link*>(firstLink)) {
                    sourceObj = link->getLinkedObject(false);  // Get non-recursive linked object
                }
                else if (auto* asmLink = dynamic_cast<AssemblyLink*>(firstLink)) {
                    sourceObj = asmLink->getLinkedAssembly();
                }

                if (sourceObj) {
                    auto* propSource = dynamic_cast<App::PropertyPlacement*>(
                        sourceObj->getPropertyByName("Placement")
                    );
                    auto* propLink = dynamic_cast<App::PropertyPlacement*>(
                        firstLink->getPropertyByName("Placement")
                    );

                    if (propSource && propLink) {
                        // A scaled link has its components at scaled positions,
                        // see synchronizeComponents()
                        Base::Placement sourcePlc = propSource->getValue();
                        sourcePlc.setPosition(sourcePlc.getPosition() * Scale.getValue());
                        movePlc = propLink->getValue() * sourcePlc.inverse();
                    }
                }
            }
        }

        updateContents();

        auto* propPlc = dynamic_cast<App::PropertyPlacement*>(getPropertyByName("Placement"));
        if (!propPlc) {
            return;
        }

        if (!Rigid.getValue()) {
            // when the assemblyLink becomes flexible, we need to make sure its placement is
            // identity or it's going to mess up moving parts placement within.
            Base::Placement plc = propPlc->getValue();
            if (!plc.isIdentity()) {
                propPlc->setValue(Base::Placement());

                // We need to apply the placement of the assembly link to the children or they will
                // move.
                std::vector<App::DocumentObject*> group = Group.getValues();
                for (auto* obj : group) {
                    if (!obj->isDerivedFrom<App::Part>() && !obj->isDerivedFrom<PartApp::Feature>()
                        && !obj->isDerivedFrom<App::Link>()) {
                        continue;
                    }

                    if (obj->isLinkGroup()) {
                        auto* srcLink = static_cast<App::Link*>(obj);
                        const std::vector<App::DocumentObject*> srcElements
                            = srcLink->ElementList.getValues();

                        for (auto elt : srcElements) {
                            if (!elt) {
                                continue;
                            }

                            auto* prop = dynamic_cast<App::PropertyPlacement*>(
                                elt->getPropertyByName("Placement")
                            );
                            if (prop) {
                                prop->setValue(plc * prop->getValue());
                            }
                        }
                    }
                    else {
                        auto* prop = dynamic_cast<App::PropertyPlacement*>(
                            obj->getPropertyByName("Placement")
                        );
                        if (prop) {
                            prop->setValue(plc * prop->getValue());
                        }
                    }
                }

                AssemblyObject::redrawJointPlacements(getJoints());
            }
        }
        else {
            // For the assemblylink not to move to origin, we need to update its placement.
            if (!movePlc.isIdentity()) {
                propPlc->setValue(movePlc);
            }
        }
        updateParentJoints();
        return;
    }

    else if (prop == &LinkedObject) {
        // Linking to an object that depends on this link (e.g. the parent assembly, or an
        // assembly link that links back to this one) builds a cycle: resolving or
        // synchronizing the linked assembly then never ends.
        auto* linked = LinkedObject.getValue();
        if (linked && !getDocument()->isPerformingTransaction()
            && !testIfLinkDAGCompatible(linked)) {
            LinkedObject.setValue(nullptr);
            throw Base::ValueError("An assembly link cannot link to an object that depends on it");
        }
        // Opening the file of the assembly again renames nothing
        if (!LinkedObject.testFlag(App::PropertyLinkBase::LinkRestoring)) {
            // Keep a label given by the user
            auto* target = getLinkedObject2();
            const bool replace = App::Link::hasInitialLabel(this)
                || (target && App::Link::repeatsLabel(this, target->Label.getStrValue()));
            const std::string label = Label.getStrValue();
            App::Link::updateLabelUtility(this, target, !replace);
            // As in App::Link::onChanged(): the assembly links to this one follow its assembly
            if (target && !isRestoring() && label == Label.getStrValue()) {
                notifyParentLabelChanged(label);
            }
        }
    }
    App::Part::onChanged(prop);
}

void AssemblyLink::onDocumentRestored()
{
    App::Part::onDocumentRestored();
    updateContents();
}

void AssemblyLink::updateParentJoints()
{
    AssemblyObject* parent = getParentAssembly();
    if (!parent) {
        return;
    }

    bool rigid = Rigid.getValue();
    // Iterate joints in the immediate parent assembly only (recursive=false)
    for (auto* joint : parent->getJoints(false, false)) {
        for (const char* refName : {"Reference1", "Reference2"}) {
            auto* prop = dynamic_cast<App::PropertyXLinkSub*>(joint->getPropertyByName(refName));
            if (!prop) {
                continue;
            }
            App::DocumentObject* refObj = prop->getValue();
            if (!refObj) {
                continue;
            }

            if (rigid) {  // Flexible -> Rigid
                if (hasObject(refObj)) {
                    // The joint currently points to a child (refObj) inside this AssemblyLink.
                    // We must repoint it to 'this' and prepend the child's name to the sub-elements.
                    std::vector<std::string> subs = prop->getSubValues();
                    std::vector<std::string> newSubs;
                    std::string prefix = refObj->getNameInDocument();
                    prefix += ".";
                    for (const auto& s : subs) {
                        newSubs.push_back(prefix + s);
                    }
                    prop->setValue(this);
                    prop->setSubValues(std::move(newSubs));
                }
            }
            else {  // Rigid -> Flexible
                if (refObj == this) {
                    // The joint currently points to 'this'.
                    // We must extract the child's name from the sub-element, point to the child,
                    // and strip the prefix.
                    std::vector<std::string> subs = prop->getSubValues();
                    if (subs.empty()) {
                        continue;
                    }
                    std::vector<std::string> parts = Base::Tools::splitSubName(subs[0]);
                    if (parts.empty()) {
                        continue;
                    }
                    std::string childName = parts[0];
                    App::DocumentObject* child = getDocument()->getObject(childName.c_str());
                    if (child && hasObject(child)) {
                        std::vector<std::string> newSubs;
                        size_t prefixLen = childName.length() + 1;  // "Name."
                        for (const auto& s : subs) {
                            if (s.length() >= prefixLen) {
                                newSubs.push_back(s.substr(prefixLen));
                            }
                            else {
                                newSubs.push_back(s);
                            }
                        }
                        prop->setValue(child);
                        prop->setSubValues(std::move(newSubs));
                    }
                }
            }
        }
        if (joint->isTouched()) {
            joint->recomputeFeature();
        }
    }
}

void AssemblyLink::updateContents(bool scaleChanged)
{
    synchronizeComponents(scaleChanged);

    if (isRigid()) {
        ensureNoJointGroup();
    }
    else {
        synchronizeJoints();
    }
    purgeTouched();
}

bool AssemblyLink::hasDeadComponent() const
{
    const auto isDead = [this](const App::DocumentObject* component) {
        const App::PropertyXLink* source = nullptr;
        if (const auto* assemblyLink = freecad_cast<AssemblyLink*>(component)) {
            source = &assemblyLink->LinkedObject;
        }
        else if (const auto* link = freecad_cast<App::Link*>(component)) {
            // The copy of a link array has no linked object when the array has none
            source = link->isLinkGroup() ? nullptr : &link->LinkedObject;
        }
        return source && !source->getValue() && Base::Tools::isNullOrEmpty(source->getFilePath())
            && !getDocument()->redoRefersTo(component);
    };
    // Only a link that has its assembly gets its components updated
    return std::ranges::any_of(Group.getValues(), isDead) && getLinkedAssembly();
}

void AssemblyLink::forEachLinkTo(
    const App::DocumentObject* assembly,
    const std::function<void(AssemblyLink*)>& function
)
{
    const std::vector<App::DocumentObject*> inList = assembly->getInList();
    for (auto* obj : inList) {
        // It can have been deleted meanwhile
        if (std::ranges::find(assembly->getInList(), obj) == assembly->getInList().end()) {
            continue;
        }
        if (auto* assemblyLink = freecad_cast<AssemblyLink*>(obj)) {
            function(assemblyLink);
        }
    }
}

void AssemblyLink::synchronizeComponents(bool scaleChanged)
{
    App::Document* doc = getDocument();

    AssemblyObject* assembly = getLinkedAssembly();
    if (!assembly) {
        return;
    }

    objLinkMap.clear();
    objSubPrefixMap.clear();

    std::vector<App::DocumentObject*> assemblyGroup = assembly->Group.getValues();
    std::vector<App::DocumentObject*> assemblyLinkGroup = Group.getValues();

    float currentScale = Scale.getValue();
    bool shouldScale = std::abs(currentScale - 1.0f) > Precision::Confusion();
    // The link arrays whose elements stand for elements of the linked assembly. The
    // elements carry the scale, see "Propagate Scale to children" below.
    std::set<App::DocumentObject*> arraysWithScaledElements;

    // The components of a link that is not scaled keep the scale the user gave them. When the
    // scale of the link goes back to 1, theirs does too.
    auto propagateScale = [&](App::DocumentObject* local, float targetScale) {
        if (!shouldScale && !scaleChanged) {
            return;
        }
        auto* propScale = dynamic_cast<App::PropertyFloat*>(local->getPropertyByName("Scale"));
        if (propScale && propScale->getValue() != targetScale) {
            propScale->setValue(targetScale);
        }
    };

    // A rigid link synchronizes every placement below. A flexible link leaves the placements
    // of its components to the parent assembly, but a component it gains starts where it is
    // in the sub-assembly, like the elements of a link array, not at the origin.
    auto placeNewComponent = [&](App::DocumentObject* source, App::DocumentObject* local) {
        if (isRigid()) {
            return;
        }
        syncPlacements(source, local);
        auto* propPlc = local->getPlacementProperty();
        if (shouldScale && propPlc) {
            Base::Placement plc = propPlc->getValue();
            plc.setPosition(plc.getPosition() * currentScale);
            propPlc->setValue(plc);
        }
    };

    // Filter out child objects from Part-workbench features to get only top-level components.
    // An object is considered a child if it's referenced by another object's 'Base', 'Tool',
    // or 'Shapes' property within the same group.
    std::set<App::DocumentObject*> children;
    for (auto* obj : assemblyGroup) {
        if (auto* partFeat = dynamic_cast<PartApp::Feature*>(obj)) {
            if (auto* prop = dynamic_cast<App::PropertyLink*>(partFeat->getPropertyByName("Base"))) {
                if (prop->getValue()) {
                    children.insert(prop->getValue());
                }
            }
            if (auto* prop = dynamic_cast<App::PropertyLink*>(partFeat->getPropertyByName("Tool"))) {
                if (prop->getValue()) {
                    children.insert(prop->getValue());
                }
            }
            if (auto* prop
                = dynamic_cast<App::PropertyLinkList*>(partFeat->getPropertyByName("Shapes"))) {
                for (auto* shapeObj : prop->getValues()) {
                    children.insert(shapeObj);
                }
            }
        }
    }

    std::vector<App::DocumentObject*> topLevelComponents;
    std::copy_if(
        assemblyGroup.begin(),
        assemblyGroup.end(),
        std::back_inserter(topLevelComponents),
        [&children](App::DocumentObject* obj) { return children.find(obj) == children.end(); }
    );

    // We check if a component needs to be added to the AssemblyLink
    for (auto* obj : topLevelComponents) {
        if (isSuppressedLinkElement(obj)) {
            continue;
        }
        if (!obj->isDerivedFrom<App::Part>() && !obj->isDerivedFrom<PartApp::Feature>()
            && !obj->isDerivedFrom<App::Link>()) {
            continue;
        }

        // Note, the user can have nested sub-assemblies.
        // In which case we need to add an AssemblyLink and not a Link.
        App::DocumentObject* link = nullptr;
        bool found = false;
        std::set<App::Link*> linkGroupsAdded;

        for (auto* obj2 : assemblyLinkGroup) {
            App::DocumentObject* linkedObj;

            auto* subAsmLink = freecad_cast<AssemblyLink*>(obj2);
            auto* link2 = dynamic_cast<App::Link*>(obj2);

            if (subAsmLink) {
                linkedObj = subAsmLink->getLinkedObject2(false);  // not recursive
            }
            else if (link2) {
                if (obj->isLinkGroup() && link2->isLinkGroup()) {
                    auto* srcLink = static_cast<App::Link*>(obj);
                    if ((srcLink->getTrueLinkedObject(false) == link2->getTrueLinkedObject(false))
                        && link2->ElementCount.getValue() == srcLink->ElementCount.getValue()
                        && linkGroupsAdded.find(srcLink) == linkGroupsAdded.end()) {
                        found = true;
                        link = obj2;
                        // In case where there are more than 2 link groups with the
                        // same number of elements.
                        linkGroupsAdded.insert(srcLink);

                        const std::vector<App::DocumentObject*> srcElements
                            = srcLink->ElementList.getValues();
                        const std::vector<App::DocumentObject*> newElements
                            = link2->ElementList.getValues();
                        for (size_t i = 0; i < srcElements.size(); ++i) {
                            if (i >= newElements.size() || !srcElements[i] || !newElements[i]) {
                                continue;
                            }
                            syncSuppressedState(srcElements[i], newElements[i]);
                            if (isSuppressedLinkElement(srcElements[i])) {
                                // Not in objLinkMap, but it must have the right scale when it
                                // is unsuppressed.
                                propagateScale(newElements[i], currentScale);
                                continue;
                            }
                            objLinkMap[srcElements[i]] = newElements[i];
                            arraysWithScaledElements.insert(link2);
                        }
                        break;
                    }
                }
                else if (obj->isLinkGroup() && !link2->isLinkGroup()) {
                    continue;  // make sure we migrate sub assemblies that had link to linkgroups
                }
                linkedObj = link2->getLinkedObject(false);  // not recursive
            }
            else {
                // We consider only Links and AssemblyLinks
                continue;
            }

            if (linkedObj == obj) {
                found = true;
                link = obj2;
                break;
            }
        }
        if (!found) {
            // A link that is just being made, like by the insert commands: its component is added
            // when it is linked, and then named after its linked object. The linked object of a
            // link whose file is missing is still known by the file path.
            const auto* source
                = freecad_cast<App::PropertyXLink*>(obj->getPropertyByName("LinkedObject"));
            if (source && !source->getValue()
                && Base::Tools::isNullOrEmpty(source->getFilePath())) {
                continue;
            }
            // Add a link or a AssemblyLink to it in the AssemblyLink.
            // It has its final label from the start. A formula may have an unresolved reference
            // to the plain name of the component: with that label, even for a moment, the
            // component would take it over.
            const auto addComponent = [&](const char* type, const std::string& label) {
                return doc->addObject(
                    type,
                    obj->getNameInDocument(),
                    true,
                    nullptr,
                    false,
                    label.c_str()
                );
            };
            if (obj->isDerivedFrom<AssemblyLink>()) {
                auto* asmLink = static_cast<AssemblyLink*>(obj);

                const std::string label = App::Link::makeInstanceLabel(
                    doc,
                    asmLink->getLinkedObject2(),
                    obj->Label.getStrValue()
                );
                App::DocumentObject* newObj = addComponent("Assembly::AssemblyLink", label);
                auto* subAsmLink = static_cast<AssemblyLink*>(newObj);
                subAsmLink->LinkedObject.setValue(obj);
                subAsmLink->Rigid.setValue(asmLink->Rigid.getValue());
                subAsmLink->Label.setValue(label);
                addObject(subAsmLink);
                link = subAsmLink;
                // A rigid sub-assembly is one component of the parent assembly. A flexible
                // one is not: its own components are, and it places them itself.
                if (asmLink->isRigid()) {
                    placeNewComponent(obj, subAsmLink);
                }
            }
            else if (obj->isDerivedFrom<App::Link>() && obj->isLinkGroup()) {
                auto* srcLink = static_cast<App::Link*>(obj);

                // A link array is not an instance, it keeps its name
                const std::string label
                    = App::Link::makeInstanceLabel(doc, nullptr, obj->Label.getStrValue());
                auto* newLink = static_cast<App::Link*>(addComponent("App::Link", label));
                newLink->LinkedObject.setValue(srcLink->getTrueLinkedObject(false));

                newLink->Label.setValue(label);
                addObject(newLink);

                newLink->ElementCount.setValue(srcLink->ElementCount.getValue());
                const std::vector<App::DocumentObject*> srcElements = srcLink->ElementList.getValues();
                const std::vector<App::DocumentObject*> newElements = newLink->ElementList.getValues();
                for (size_t i = 0; i < srcElements.size(); ++i) {
                    if (i >= newElements.size()) {
                        continue;
                    }
                    auto* newObj = newElements[i];
                    auto* srcObj = srcElements[i];

                    if (!newObj || !srcObj) {
                        continue;
                    }

                    syncSuppressedState(srcObj, newObj);
                    syncPlacements(srcObj, newObj);

                    if (isSuppressedLinkElement(srcObj)) {
                        continue;
                    }

                    if (shouldScale) {
                        if (auto propPlc = newObj->getPlacementProperty()) {
                            Base::Placement plc = propPlc->getValue();
                            plc.setPosition(plc.getPosition() * currentScale);
                            propPlc->setValue(plc);
                            newObj->purgeTouched();
                        }
                    }
                    objLinkMap[srcObj] = newObj;
                    arraysWithScaledElements.insert(newLink);
                }

                link = newLink;
            }
            else {
                // A link whose linked object is missing cannot be named after it
                const auto* sourceLink = freecad_cast<App::Link*>(obj);
                const bool isBroken = sourceLink && !sourceLink->LinkedObject.getValue();
                const std::string label = App::Link::makeInstanceLabel(
                    doc,
                    isBroken ? nullptr : obj->getLinkedObject(),
                    obj->Label.getStrValue()
                );
                auto* newLink = static_cast<App::Link*>(addComponent("App::Link", label));
                newLink->LinkedObject.setValue(obj);
                newLink->Label.setValue(label);
                addObject(newLink);
                link = newLink;
                placeNewComponent(obj, newLink);
            }
        }

        objLinkMap[obj] = link;

        if (auto* srcLinkArray = freecad_cast<PartApp::LinkArray*>(obj)) {
            if (srcLinkArray->ShowElement.getValue()) {
                const auto srcElements = srcLinkArray->ElementList.getValues();
                for (size_t i = 0; i < srcElements.size(); ++i) {
                    if (!srcElements[i] || isSuppressedLinkElement(srcElements[i])) {
                        continue;
                    }
                    objSubPrefixMap[srcElements[i]] = std::to_string(i) + ".";
                }
            }
        }
    }

    // If the assemblyLink is rigid, then we keep all placements synchronized.
    if (isRigid()) {
        for (const auto& [sourceObj, linkObj] : objLinkMap) {
            syncPlacements(sourceObj, linkObj);

            if (shouldScale && linkObj) {
                if (auto propPlc = linkObj->getPlacementProperty()) {
                    Base::Placement plc = propPlc->getValue();
                    plc.setPosition(plc.getPosition() * currentScale);
                    propPlc->setValue(plc);
                    linkObj->purgeTouched();
                }
            }
        }
    }

    // We check if a component needs to be removed from the AssemblyLink
    // NOTE: this is not being executed when a src link is deleted, because the link
    // is then in error, and so AssemblyLink::execute() does not get called.
    std::set<App::DocumentObject*> validLinks;
    for (const auto& pair : objLinkMap) {
        validLinks.insert(pair.second);
    }
    for (auto* obj : assemblyLinkGroup) {
        // We don't need to update assemblyLinkGroup after the addition since we're not removing
        // something we just added.
        if (!obj->isDerivedFrom<App::Part>() && !obj->isDerivedFrom<PartApp::Feature>()
            && !obj->isDerivedFrom<App::Link>()) {
            continue;
        }
        // As long as redo refers to the component it has to stay, see hasDeadComponent()
        if (validLinks.find(obj) == validLinks.end() && !doc->redoRefersTo(obj)) {
            doc->removeObject(obj->getNameInDocument());
        }
    }

    // Propagate Scale to children. This comes last and uses a copy of the map: a sub-assembly
    // that gains components while it is scaled makes this link synchronize again (see
    // onChanged()), which rebuilds the map.
    const auto components = objLinkMap;
    for (const auto& [sourceObj, linkObj] : components) {
        if (!linkObj) {
            continue;
        }

        auto* sourceAsmLink = freecad_cast<AssemblyLink*>(sourceObj);
        auto* localAsmLink = freecad_cast<AssemblyLink*>(linkObj);
        if (sourceAsmLink && localAsmLink) {
            // Its components come from the linked assembly itself, so unlike an App::Link it
            // does not get the scale of the assembly link it stands for.
            const float targetScale = currentScale * sourceAsmLink->Scale.getValue();
            if (localAsmLink->Scale.getValue() != targetScale) {
                localAsmLink->Scale.setValue(targetScale);
                if (App::GetApplication().isRestoring()) {
                    // onChanged() does nothing during restore.
                    localAsmLink->updateContents(true);
                }
            }
            continue;
        }

        // App::Link applies the scale of a link array on top of the placement and scale
        // of each element. The elements are scaled (and their positions too), so the
        // array keeps scale 1, or its elements would be scaled twice.
        propagateScale(linkObj, arraysWithScaledElements.count(linkObj) ? 1.0f : currentScale);
    }
}

namespace
{
template<typename T>
void copyPropertyIfDifferent(
    App::DocumentObject* source,
    App::DocumentObject* target,
    const char* propertyName
)
{
    auto sourceProp = freecad_cast<T*>(source->getPropertyByName(propertyName));
    auto targetProp = freecad_cast<T*>(target->getPropertyByName(propertyName));
    if (sourceProp && targetProp && sourceProp->getValue() != targetProp->getValue()) {
        targetProp->setValue(sourceProp->getValue());
    }
}

[[maybe_unused]] std::string removeUpToName(const std::string& sub, const std::string& name)
{
    size_t pos = sub.find(name);
    if (pos != std::string::npos) {
        // Move the position to the character after the found substring and the following '.'
        pos += name.length() + 1;
        if (pos < sub.length()) {
            return sub.substr(pos);
        }
    }
    // If s2 is not found in s1, return the original string
    return sub;
}

[[maybe_unused]] std::string replaceLastOccurrence(
    const std::string& str,
    const std::string& oldStr,
    const std::string& newStr
)
{
    size_t pos = str.rfind(oldStr);
    if (pos != std::string::npos) {
        std::string result = str;
        result.replace(pos, oldStr.length(), newStr);
        return result;
    }
    return str;
}
};  // namespace

void AssemblyLink::synchronizeJoints()
{
    App::Document* doc = getDocument();
    AssemblyObject* assembly = getLinkedAssembly();
    if (!assembly) {
        return;
    }

    JointGroup* jGroup = ensureJointGroup();

    std::vector<App::DocumentObject*> assemblyJoints = assembly->getJoints(false, false);
    std::vector<App::DocumentObject*> assemblyLinkJoints = getJoints();

    // We delete the excess of joints if any
    for (size_t i = assemblyJoints.size(); i < assemblyLinkJoints.size(); ++i) {
        // As long as redo refers to the joint it has to stay, like a component
        if (!doc->redoRefersTo(assemblyLinkJoints[i])) {
            doc->removeObject(assemblyLinkJoints[i]->getNameInDocument());
        }
    }

    // We make sure the joints match.
    for (size_t i = 0; i < assemblyJoints.size(); ++i) {
        App::DocumentObject* joint = assemblyJoints[i];
        App::DocumentObject* lJoint;
        if (i < assemblyLinkJoints.size()) {
            lJoint = assemblyLinkJoints[i];
        }
        else {
            auto ret = doc->copyObject({joint});
            if (ret.size() != 1) {
                continue;
            }
            lJoint = ret[0];
            jGroup->addObject(lJoint);
        }

        // Then we have to check the properties one by one.
        copyPropertyIfDifferent<App::PropertyBool>(joint, lJoint, "Suppressed");
        copyPropertyIfDifferent<App::PropertyFloat>(joint, lJoint, "Distance");
        copyPropertyIfDifferent<App::PropertyFloat>(joint, lJoint, "Distance2");
        copyPropertyIfDifferent<App::PropertyFloat>(joint, lJoint, "Angle");
        copyPropertyIfDifferent<App::PropertyEnumeration>(joint, lJoint, "JointType");
        copyPropertyIfDifferent<App::PropertyPlacement>(joint, lJoint, "Offset1");
        copyPropertyIfDifferent<App::PropertyPlacement>(joint, lJoint, "Offset2");

        copyPropertyIfDifferent<App::PropertyBool>(joint, lJoint, "Detach1");
        copyPropertyIfDifferent<App::PropertyBool>(joint, lJoint, "Detach2");
        // A detached JCS is not computed from its reference: its placement is set by the user.
        auto copyDetachedPlacement = [&](const char* detachName, const char* placementName) {
            auto* detach = freecad_cast<App::PropertyBool*>(joint->getPropertyByName(detachName));
            if (detach && detach->getValue()) {
                copyPropertyIfDifferent<App::PropertyPlacement>(joint, lJoint, placementName);
            }
        };
        copyDetachedPlacement("Detach1", "Placement1");
        copyDetachedPlacement("Detach2", "Placement2");

        copyPropertyIfDifferent<App::PropertyFloat>(joint, lJoint, "AngleMax");
        copyPropertyIfDifferent<App::PropertyFloat>(joint, lJoint, "AngleMin");
        copyPropertyIfDifferent<App::PropertyFloat>(joint, lJoint, "LengthMax");
        copyPropertyIfDifferent<App::PropertyFloat>(joint, lJoint, "LengthMin");
        copyPropertyIfDifferent<App::PropertyBool>(joint, lJoint, "EnableAngleMax");
        copyPropertyIfDifferent<App::PropertyBool>(joint, lJoint, "EnableAngleMin");
        copyPropertyIfDifferent<App::PropertyBool>(joint, lJoint, "EnableLengthMax");
        copyPropertyIfDifferent<App::PropertyBool>(joint, lJoint, "EnableLengthMin");
        copyPropertyIfDifferent<App::PropertyEnumeration>(joint, lJoint, "LengthMinLimitBehavior");
        copyPropertyIfDifferent<App::PropertyQuantity>(joint, lJoint, "LengthMinLimitStiffness");
        copyPropertyIfDifferent<App::PropertyQuantity>(joint, lJoint, "LengthMinLimitDamping");
        copyPropertyIfDifferent<App::PropertyEnumeration>(joint, lJoint, "LengthMaxLimitBehavior");
        copyPropertyIfDifferent<App::PropertyQuantity>(joint, lJoint, "LengthMaxLimitStiffness");
        copyPropertyIfDifferent<App::PropertyQuantity>(joint, lJoint, "LengthMaxLimitDamping");
        copyPropertyIfDifferent<App::PropertyEnumeration>(joint, lJoint, "AngleMinLimitBehavior");
        copyPropertyIfDifferent<App::PropertyQuantity>(joint, lJoint, "AngleMinLimitStiffness");
        copyPropertyIfDifferent<App::PropertyQuantity>(joint, lJoint, "AngleMinLimitDamping");
        copyPropertyIfDifferent<App::PropertyEnumeration>(joint, lJoint, "AngleMaxLimitBehavior");
        copyPropertyIfDifferent<App::PropertyQuantity>(joint, lJoint, "AngleMaxLimitStiffness");
        copyPropertyIfDifferent<App::PropertyQuantity>(joint, lJoint, "AngleMaxLimitDamping");
        // The reference needs to be handled specifically
        handleJointReference(joint, lJoint, "Reference1");
        handleJointReference(joint, lJoint, "Reference2");
    }

    assemblyLinkJoints = getJoints();

    for (auto* joint : assemblyLinkJoints) {
        joint->purgeTouched();
    }
}


void AssemblyLink::handleJointReference(
    App::DocumentObject* joint,
    App::DocumentObject* lJoint,
    const char* refName
)
{
    auto prop1 = dynamic_cast<App::PropertyXLinkSub*>(joint->getPropertyByName(refName));
    auto prop2 = dynamic_cast<App::PropertyXLinkSub*>(lJoint->getPropertyByName(refName));
    if (!prop1 || !prop2) {
        return;
    }

    // 1. Get the external component prop1 is [ExternalPart, "Sub"]
    App::DocumentObject* externalComponent = prop1->getValue();
    if (!externalComponent) {
        return;
    }
    if (isSuppressedLinkElement(externalComponent)) {
        return;
    }

    // 2. Map to local link
    std::string subPrefix;
    App::DocumentObject* localLink = getLocalObject(externalComponent, subPrefix);
    if (!localLink) {
        Base::Console().warning(
            "AssemblyLink: Could not map external component {} to a local link for joint {}\n",
            externalComponent->getNameInDocument(),
            joint->getNameInDocument()
        );
        return;
    }

    // 3. Set the new reference
    // The local joint now points to the local link [LocalLink, "Sub"]
    if (prop2->getValue() != localLink) {
        prop2->setValue(localLink);
    }

    // 4. Sync sub-elements
    // The sub-elements (e.g. "Body.Face1") are relative to the component.
    // Since the LocalLink points to the ExternalPart, the relative path is identical.
    std::vector<std::string> subs1 = prop1->getSubValues();
    if (!subPrefix.empty()) {
        if (subs1.empty()) {
            subs1.push_back(subPrefix);
        }
        else {
            for (auto& sub : subs1) {
                sub = subPrefix + sub;
            }
        }
    }
    std::vector<std::string> subs2 = prop2->getSubValues();

    bool changed = false;
    if (subs1.size() != subs2.size()) {
        changed = true;
    }
    else {
        for (size_t i = 0; i < subs1.size(); ++i) {
            if (subs1[i] != subs2[i]) {
                changed = true;
                break;
            }
        }
    }

    if (changed) {
        prop2->setSubValues(std::move(subs1));
    }
}

App::DocumentObject* AssemblyLink::getLocalObject(
    App::DocumentObject* srcObj,
    std::string& subPrefix
) const
{
    auto it = objLinkMap.find(srcObj);
    auto prefixIt = objSubPrefixMap.find(srcObj);
    if (it == objLinkMap.end() && prefixIt != objSubPrefixMap.end()) {
        auto* linkElement = freecad_cast<App::LinkElement*>(srcObj);
        auto* linkGroup = linkElement ? linkElement->getLinkGroup() : nullptr;
        if (linkGroup) {
            it = objLinkMap.find(linkGroup);
        }
    }
    if (it != objLinkMap.end()) {
        subPrefix = prefixIt != objSubPrefixMap.end() ? prefixIt->second : std::string();
        return it->second;
    }

    // The joints of an assembly reference the parts of its flexible sub-assemblies directly,
    // i.e. the objects of their assembly links. Such an object stands for an object of the
    // assembly linked by that sub-assembly link, and the assembly link of this link that
    // stands for the sub-assembly link links to the same assembly.
    for (const auto& [source, local] : getSubAssemblyLinks()) {
        if (auto* obj = source->getSourceObject(srcObj)) {
            return local->getLocalObject(obj, subPrefix);
        }
    }
    return nullptr;
}

App::DocumentObject* AssemblyLink::getSourceObject(App::DocumentObject* localObj) const
{
    for (const auto& [srcObj, link] : objLinkMap) {
        if (link == localObj) {
            return srcObj;
        }
    }

    for (const auto& [source, local] : getSubAssemblyLinks()) {
        if (auto* obj = local->getSourceObject(localObj)) {
            std::string subPrefix;
            return source->getLocalObject(obj, subPrefix);
        }
    }
    return nullptr;
}

std::vector<std::pair<AssemblyLink*, AssemblyLink*>> AssemblyLink::getSubAssemblyLinks() const
{
    std::vector<std::pair<AssemblyLink*, AssemblyLink*>> result;
    AssemblyObject* assembly = getLinkedAssembly();
    if (!assembly) {
        return result;
    }

    // objLinkMap is only rebuilt when this link synchronizes: use the current objects of the
    // linked assembly and of this link, not entries that may refer to deleted objects.
    const std::vector<App::DocumentObject*> group = Group.getValues();
    for (auto* obj : assembly->Group.getValues()) {
        auto* source = freecad_cast<AssemblyLink*>(obj);
        if (!source) {
            continue;
        }
        auto it = objLinkMap.find(source);
        if (it == objLinkMap.end()
            || std::find(group.begin(), group.end(), it->second) == group.end()) {
            continue;
        }
        if (auto* local = freecad_cast<AssemblyLink*>(it->second)) {
            result.emplace_back(source, local);
        }
    }
    return result;
}

void AssemblyLink::ensureNoJointGroup()
{
    // Make sure there is no joint group
    JointGroup* jGroup = getJointGroup(this);
    if (jGroup) {
        // If there is a joint group, we delete it and its content.
        jGroup->removeObjectsFromDocument();
        getDocument()->removeObject(jGroup->getNameInDocument());
    }
}
JointGroup* AssemblyLink::ensureJointGroup()
{
    // Make sure there is a jointGroup
    JointGroup* jGroup = getJointGroup(this);
    if (!jGroup) {
        jGroup = new JointGroup();
        getDocument()->addObject(jGroup, tr("Joints").toStdString().c_str());

        std::vector<DocumentObject*> grp = Group.getValues();
        grp.insert(grp.begin(), jGroup);
        Group.setValues(grp);
    }
    return jGroup;
}

App::DocumentObject* AssemblyLink::getLinkedObject2(bool recursive) const
{
    auto* obj = LinkedObject.getValue();
    auto* assembly = freecad_cast<AssemblyObject*>(obj);
    if (assembly) {
        return assembly;
    }
    else {
        auto* assemblyLink = freecad_cast<AssemblyLink*>(obj);
        if (assemblyLink) {
            if (recursive) {
                return assemblyLink->getLinkedObject2(recursive);
            }
            else {
                return assemblyLink;
            }
        }
    }

    return nullptr;
}

AssemblyObject* AssemblyLink::getLinkedAssembly() const
{
    return freecad_cast<AssemblyObject*>(getLinkedObject2());
}

AssemblyObject* AssemblyLink::getParentAssembly() const
{
    std::vector<App::DocumentObject*> inList = getInList();
    for (auto* obj : inList) {
        auto* assembly = freecad_cast<AssemblyObject*>(obj);
        if (assembly) {
            return assembly;
        }
    }

    return nullptr;
}

bool AssemblyLink::isRigid() const
{
    auto* prop = dynamic_cast<App::PropertyBool*>(getPropertyByName("Rigid"));
    if (!prop) {
        return true;
    }
    return prop->getValue();
}

std::vector<App::DocumentObject*> AssemblyLink::getJoints()
{
    JointGroup* jointGroup = getJointGroup(this);

    if (!jointGroup) {
        return {};
    }
    return jointGroup->getJoints();
}

int AssemblyLink::numberOfComponents() const
{
    return isRigid() ? 1 : getLinkedAssembly()->numberOfComponents();
}

bool AssemblyLink::isEmpty() const
{
    return numberOfComponents() == 0;
}

void AssemblyLink::onParentLabelChanged(App::DocumentObject* parent, const std::string& oldParentLabel)
{
    auto* linked = getLinkedObject2();
    if (!linked) {
        return;
    }
    if (linked == parent) {
        App::Link::updateLabelUtility(this, linked, !App::Link::repeatsLabel(this, oldParentLabel));
    }
    // An assembly link to the same assembly, like the one this link links to, was relabeled.
    // It is relabeled when it is linked to another assembly, which is then the assembly of
    // this link too (see App::Link::onParentLabelChanged()).
    else if (auto* parentLink = freecad_cast<AssemblyLink*>(parent);
             parentLink && parentLink->getLinkedObject2() == linked) {
        App::Link::updateLabelUtility(this, linked, true);
    }
}

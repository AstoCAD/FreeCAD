// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2023 Ondsel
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

#include <cmath>
#include <set>
#include <vector>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObjectGroup.h>
#include <App/FeaturePythonPyImp.h>
#include <App/Link.h>
#include <App/PropertyPythonObject.h>
#include <App/Range.h>
#include <Base/Console.h>
#include <Base/Parameter.h>
#include <Base/Placement.h>
#include <Base/Rotation.h>
#include <Base/Tools.h>
#include <Base/Vector3D.h>
#include <Base/Interpreter.h>
#include <QObject>

#include <Mod/Part/App/PartFeature.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/Spreadsheet/App/Cell.h>

#include "AssemblyObject.h"
#include "AssemblyLink.h"
#include "AssemblyUtils.h"
#include "BomObject.h"
#include "BomObjectPy.h"


using namespace Assembly;

namespace
{

// The orientation of a link scale: -1 if it mirrors, 1 if not, 0 if it is degenerate.
// Compose signs rather than magnitudes so extreme scales cannot overflow or underflow
// the mirror test.
int scaleOrientation(const Base::Vector3d& scale)
{
    if (scale.x == 0.0 || scale.y == 0.0 || scale.z == 0.0 || std::isnan(scale.x)
        || std::isnan(scale.y) || std::isnan(scale.z)) {
        return 0;
    }
    return ((scale.x < 0.0) ^ (scale.y < 0.0) ^ (scale.z < 0.0)) ? -1 : 1;
}

}  // namespace

// ================================ Assembly Object ============================

PROPERTY_SOURCE(Assembly::BomObject, Spreadsheet::Sheet)

BomObject::BomObject()
    : Spreadsheet::Sheet()
{
    ADD_PROPERTY_TYPE(
        columnsNames,
        ("Index"),
        "Bom",
        (App::PropertyType)(App::Prop_None),
        "List of the columns of the Bill of Materials."
    );

    ADD_PROPERTY_TYPE(
        detailSubAssemblies,
        (true),
        "Bom",
        (App::PropertyType)(App::Prop_None),
        "Detail sub-assemblies components."
    );

    ADD_PROPERTY_TYPE(
        detailParts,
        (true),
        "Bom",
        (App::PropertyType)(App::Prop_None),
        "Detail Parts sub-components."
    );

    ADD_PROPERTY_TYPE(
        onlyParts,
        (false),
        "Bom",
        (App::PropertyType)(App::Prop_None),
        "Only Part containers will be added. Solids like PartDesign Bodies will be ignored."
    );
}
BomObject::~BomObject() = default;

PyObject* BomObject::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new BomObjectPy(this), true);
    }
    return Py::new_reference_to(PythonObject);
}

App::DocumentObjectExecReturn* BomObject::execute()
{
    generateBOM();

    return Spreadsheet::Sheet::execute();
}

void BomObject::saveCustomColumnData()
{
    // This function saves data that is not automatically generated.
    dataElements.clear();
    std::tuple<App::CellAddress, App::CellAddress> res = getUsedRange();
    int maxRow = std::get<1>(res).row();
    int nameColIndex = getColumnIndex("Name");

    for (int row = 1; row <= maxRow; ++row) {

        size_t col = 0;
        // Here we do not iterate columnName : columnsNames.getValues() because they may have
        // changed
        for (size_t i = 0; i < columnsNames.getValues().size(); ++i) {
            std::string columnName = getText(0, i);
            if (columnName != "Index" && columnName != "Name" && columnName != "Quantity"
                && columnName != "File Name") {
                // Base::Console().warning("row col {} {}\n", row, col);
                //  save custom data if any.
                // Keep the content as typed, with the quote of a text cell: it is
                // restored through setCell(), which would otherwise turn a text that
                // looks like a number or a formula ("'0042", "'1/2") into one.
                std::string text;
                if (const Spreadsheet::Cell* cell = getCell(App::CellAddress(row, col))) {
                    cell->getStringContent(text);
                }
                if (text != "") {
                    std::string objName = getText(row, nameColIndex);
                    BomDataElement el(objName, columnName, text);
                    dataElements.push_back(el);
                }
            }

            ++col;
        }
    }
}

void BomObject::generateBOM()
{
    saveCustomColumnData();
    clearAll();
    size_t row = 0;
    size_t col = 0;

    auto hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Assembly"
    );
    mirroredSuffix = hGrp->GetASCII("BomMirroredSuffix", " (mirrored)");

    // Populate headers
    for (auto& columnName : columnsNames.getValues()) {
        setCell(App::CellAddress(row, col), columnName.c_str());
        ++col;
    }
    ++row;

    auto* assembly = getAssembly();
    if (assembly) {
        addObjectChildrenToBom(assembly->Group.getValues(), row, "");
    }
    else {
        addObjectChildrenToBom(getDocument()->getRootObjectsIgnoreLinks(), row, "");
    }
}

void BomObject::addObjectChildrenToBom(
    std::vector<App::DocumentObject*> objs,
    size_t& row,
    std::string index
)
{
    int quantityColIndex = getColumnIndex("Quantity");
    bool hasQuantityCol = hasQuantityColumn();

    struct SiblingBomEntry
    {
        App::DocumentObject* object;
        bool isMirrored;
        size_t row;
    };
    std::vector<SiblingBomEntry> siblings;

    if (index != "") {
        index = index + ".";
    }

    size_t sub_i = 1;

    // The Base of an array (Draft array) stays in the group, hidden. The array lists it
    // with its count, so it is not a component of its own.
    std::set<App::DocumentObject*> arrayBases;
    for (auto* obj : objs) {
        if (!obj) {
            continue;
        }
        auto* baseProp = obj->getPropertyByName<App::PropertyLink>("Base");
        if (baseProp && baseProp->getValue()
            && obj->getPropertyByName<App::PropertyInteger>("Count")) {
            arrayBases.insert(baseProp->getValue());
        }
    }

    // The objects to list, with their mirror state and quantity. A link array whose
    // elements are mirrored one by one gives one occurrence per mirror state.
    struct BomOccurrence
    {
        App::DocumentObject* object;
        bool isMirrored;
        int quantity;
    };
    std::vector<BomOccurrence> occurrences;

    for (auto* child : objs) {
        if (!child || arrayBases.count(child) > 0) {
            continue;
        }

        bool isMirrored = isObjMirrored(child);
        int quantity = 1;
        int mirroredQuantity = 0;

        if (auto* asmLink = freecad_cast<AssemblyLink*>(child)) {
            child = asmLink->getLinkedAssembly();
            if (!child) {
                continue;
            }
        }
        else if (child->isDerivedFrom<App::Link>()) {
            auto* link = static_cast<App::Link*>(child);
            // A link array (App::Link with elements, or Part::LinkArray) is several
            // occurrences of the linked object. Suppressed elements are not counted.
            // getLinkedObject() returns the array itself, so ask for the true linked object.
            if (link->ElementCount.getValue() > 0) {
                // Each element is mirrored by its own scale composed with the array's: the
                // element's ScaleVector when the elements are shown, else its ScaleList entry.
                const auto& elements = link->ElementList.getValues();
                const auto& scales = link->ScaleList.getValues();
                const int arrayOrientation = scaleOrientation(link->getScaleVector());
                quantity = 0;
                for (int i = 0; i < link->ElementCount.getValue(); ++i) {
                    bool elementMirrored = false;
                    if (static_cast<size_t>(i) < elements.size()) {
                        if (isSuppressedLinkElement(elements[i])) {
                            continue;
                        }
                        elementMirrored = isObjMirrored(elements[i]);
                    }
                    else {
                        const Base::Vector3d scale = static_cast<size_t>(i) < scales.size()
                            ? scales[i]
                            : Base::Vector3d(1.0, 1.0, 1.0);
                        elementMirrored = scaleOrientation(scale) * arrayOrientation < 0;
                    }
                    if (elementMirrored) {
                        ++mirroredQuantity;
                    }
                    else {
                        ++quantity;
                    }
                }
                if (quantity <= 0 && mirroredQuantity <= 0) {
                    continue;
                }
                isMirrored = false;
                child = link->getTrueLinkedObject(true);
            }
            else {
                child = link->getLinkedObject();
            }
            if (!child) {
                continue;
            }
        }

        if (quantity > 0) {
            occurrences.push_back({child, isMirrored, quantity});
        }
        if (mirroredQuantity > 0) {
            occurrences.push_back({child, true, mirroredQuantity});
        }
    }

    // The components of a sub-assembly or part follow its row when its details are asked for:
    // its group members, not every object it depends on (getOutList() also holds the objects
    // used by its expressions).
    auto addDetailsToBom = [this, &row](App::DocumentObject* obj, const std::string& objIndex) {
        const bool isAssembly = obj->isDerivedFrom<AssemblyObject>();
        if ((isAssembly && detailSubAssemblies.getValue())
            || (!isAssembly && obj->isDerivedFrom<App::Part>() && detailParts.getValue())) {
            addObjectChildrenToBom(static_cast<App::Part*>(obj)->Group.getValues(), row, objIndex);
        }
    };

    for (const auto& [child, isMirrored, quantity] : occurrences) {
        // Draft Array Detection
        auto* baseProp = child->getPropertyByName<App::PropertyLink>("Base");
        auto* countProp = child->getPropertyByName<App::PropertyInteger>("Count");
        bool isDraftArray = baseProp && countProp && baseProp->getValue();

        if (!child->isDerivedFrom<AssemblyObject>() && !child->isDerivedFrom<App::Part>()
            && !isDraftArray && !(child->isDerivedFrom<Part::Feature>() && !onlyParts.getValue())) {
            continue;
        }

        if (hasQuantityCol) {
            // Check if the object is not already in (case of links). And if so just increment.
            // Note: an object can be used in several parts. In which case we do no want to blindly
            // increment.
            // We also check if the Mirror state matches. Mirrored parts should not group with
            // non-mirrored parts.
            bool found = false;
            for (auto& sibling : siblings) {
                if (child == sibling.object && isMirrored == sibling.isMirrored) {
                    int qty = std::stoi(getText(sibling.row, quantityColIndex)) + quantity;
                    setCell(
                        App::CellAddress(sibling.row, quantityColIndex),
                        std::to_string(qty).c_str()
                    );
                    found = true;
                    break;
                }
            }
            if (found) {
                continue;
            }
        }

        std::string sub_index = index + std::to_string(sub_i);
        ++sub_i;

        size_t childRow = row;
        addObjectToBom(child, childRow, sub_index, isMirrored, quantity);
        siblings.push_back({child, isMirrored, childRow});
        ++row;

        if (isDraftArray) {
            App::DocumentObject* baseObj = baseProp->getValue();
            int arrayCount = countProp->getValue();
            const bool baseMirrored = isObjMirrored(baseObj);
            // List the part that a link Base stands for, as for the components above.
            if (baseObj->isDerivedFrom<App::Link>()) {
                if (auto* linked = baseObj->getLinkedObject()) {
                    baseObj = linked;
                }
            }

            // Add the Base Object as a sub-component
            // We use sub_index + ".1" to represent it is inside the array
            const std::string baseIndex = sub_index + ".1";
            addObjectToBom(baseObj, row, baseIndex, baseMirrored, arrayCount);
            row++;
            // The Base has no row of its own among the components, so its details go here
            addDetailsToBom(baseObj, baseIndex);
        }
        else {
            addDetailsToBom(child, sub_index);
        }
    }
}

bool BomObject::isObjMirrored(App::DocumentObject* obj)
{
    // Use the same scale vector as the link transform.
    const auto orientation = [](const App::LinkBaseExtension& link) {
        return scaleOrientation(link.getScaleVector());
    };

    int accumulatedOrientation = 1;
    if (auto element = freecad_cast<App::LinkElement*>(obj)) {
        accumulatedOrientation *= orientation(*element);

        if (auto group = element->getLinkGroup()) {
            accumulatedOrientation *= orientation(*group);
        }
    }
    else if (auto link = freecad_cast<App::Link*>(obj)) {
        accumulatedOrientation *= orientation(*link);
    }
    else if (auto asmLink = freecad_cast<AssemblyLink*>(obj)) {
        // An assembly link is not a link extension: it is mirrored by a negative Scale,
        // which it applies to its components (see AssemblyLink::synchronizeComponents).
        return asmLink->Scale.getValue() < 0.0;
    }
    return accumulatedOrientation < 0;
}

void BomObject::addObjectToBom(
    App::DocumentObject* obj,
    size_t row,
    std::string index,
    bool isMirrored,
    int quantity
)
{
    std::string name = obj->Label.getValue();
    // Distinctly label mirrored parts so they are identifiable in the BOM
    if (isMirrored) {
        if (auto* linkedObj = obj->getLinkedObject()) {
            // We add a suffix only if the label is the same.
            if (name == linkedObj->Label.getValue()) {
                name += mirroredSuffix;
            }
        }
    }

    size_t col = 0;
    for (auto& columnName : columnsNames.getValues()) {
        if (columnName == "Index") {
            setCell(App::CellAddress(row, col), (std::string("'") + index).c_str());
        }
        else if (columnName == "Name") {
            // Like the index, a label is text: do not let the cell parse it as a
            // number, quantity or formula ("007", "1/2", "=A1"). getText() strips the quote.
            setCell(App::CellAddress(row, col), (std::string("'") + name).c_str());
        }
        else if (columnName == "File Name") {
            setCell(App::CellAddress(row, col), obj->getDocument()->getFileName());
        }
        else if (columnName == "Quantity") {
            setCell(App::CellAddress(row, col), std::to_string(quantity).c_str());
        }
        else if (columnName.starts_with(".")) {
            // Column names that start with a dot are considered property names
            // Extract the property name
            std::string baseName = columnName.substr(1);

            auto propertyValue = getBomPropertyValue(obj, baseName);
            if (!propertyValue.empty()) {
                setCell(App::CellAddress(row, col), propertyValue.c_str());
            }
        }
        else {
            // load custom data if any. It was saved under the text of the Name column.
            for (auto& el : dataElements) {
                if (el.objName == name && el.columnName == columnName) {
                    setCell(App::CellAddress(row, col), el.value.c_str());
                    break;
                }
            }
        }
        ++col;
    }
}

std::string BomObject::getBomPropertyValue(App::DocumentObject* obj, const std::string& baseName)
{
    // The result is the content given to setCell(), which parses it. Text goes in with
    // the quote that marks a text cell, so that "0042" or "=1+1" is listed as it is
    // instead of as a number or a formula. Numbers and quantities stay numeric.
    const auto asText = [](const std::string& text) {
        return text.empty() ? text : "'" + text;
    };

    App::Property* prop = obj->getPropertyByName(baseName.c_str());

    if (!prop) {
        Base::Console().warning("Property not found: {}\n", baseName);
        return asText(QObject::tr("N/A").toStdString());
    }

    // Only support a subset of property types for BOM
    if (auto propStr = freecad_cast<App::PropertyString*>(prop)) {
        return asText(propStr->getValue());
    }
    if (auto propQuantity = freecad_cast<App::PropertyQuantity*>(prop)) {
        return propQuantity->getQuantityValue().getUserString();
    }
    if (auto propEnum = freecad_cast<App::PropertyEnumeration*>(prop)) {
        return asText(propEnum->getValueAsString());
    }
    if (auto propFloat = freecad_cast<App::PropertyFloat*>(prop)) {
        return std::to_string(propFloat->getValue());
    }
    if (auto propInt = freecad_cast<App::PropertyInteger*>(prop)) {
        return std::to_string(propInt->getValue());
    }
    if (auto propBool = freecad_cast<App::PropertyBool*>(prop)) {
        return asText(propBool->getValue() ? "True" : "False");
    }

    Base::Console().warning("Property type not supported for: {}\n", prop->getName());
    return asText(QObject::tr("Not supported").toStdString());
}

AssemblyObject* BomObject::getAssembly() const
{
    for (auto& obj : getInList()) {
        if (obj->isDerivedFrom<AssemblyObject>()) {
            return static_cast<AssemblyObject*>(obj);
        }
    }
    return nullptr;
}

bool BomObject::hasQuantityColumn() const
{
    for (auto& columnName : columnsNames.getValues()) {
        if (columnName == "Quantity") {
            return true;
        }
    }
    return false;
}

std::string Assembly::BomObject::getText(size_t row, size_t col) const
{
    const Spreadsheet::Cell* cell = getCell(App::CellAddress(row, col));
    std::string cellName;
    if (cell) {
        cell->getStringContent(cellName);

        // getStringContent is adding a ' before the string for whatever reason.
        if (!cellName.empty() && cellName.front() == '\'') {
            cellName.erase(0, 1);  // Remove the first character if it's a '
        }
    }

    return cellName;
}

int BomObject::getColumnIndex(std::string name) const
{
    int col = 0;
    for (auto& columnName : columnsNames.getValues()) {
        if (columnName == name) {
            return col;
        }
        ++col;
    }
    return -1;
}

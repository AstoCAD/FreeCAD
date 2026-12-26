/***************************************************************************
 *   Copyright (c) 2017 Stefan Tröger <stefantroeger@gmx.net>              *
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

#include <QApplication>
#include <QDialog>
#include <QVBoxLayout>
#include <QLineEdit>
#include <QCheckBox>
#include <QPushButton>

#include <App/GroupExtension.h>
#include <App/Document.h>

#include "Command.h"
#include "Control.h"
#include "ActiveObjectList.h"
#include "Application.h"
#include "Document.h"
#include "MDIView.h"
#include "ViewProviderDocumentObject.h"
#include "Selection.h"

#include <Gui/TaskView/TaskNewObject.h>
#include <Gui/Dialogs/DlgDocumentParameters.h>

using namespace Gui;

//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

//===========================================================================
// Std_Part
//===========================================================================
DEF_STD_CMD_A(StdCmdPart)

StdCmdPart::StdCmdPart()
    : Command("Std_Part")
{
    sGroup = "Structure";
    sMenuText = QT_TR_NOOP("New Part");
    sToolTipText = QT_TR_NOOP(
        "Creates a part, which is a general-purpose container to group objects so they "
        "act as a unit in the 3D view. It is intended to arrange objects that have a part "
        "TopoShape, like part primitives, Part Design bodies, and other parts."
    );
    sWhatsThis = "Std_Part";
    sStatusTip = sToolTipText;
    sPixmap = "Geofeaturegroup";
}

void StdCmdPart::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    openCommand(QT_TRANSLATE_NOOP("Command", "Add a part"));

    std::string PartName;
    PartName = getUniqueObjectName("Part");
    doCommand(
        Doc,
        "App.activeDocument().Tip = App.activeDocument().addObject('App::Part','%s')",
        PartName.c_str()
    );
    // TODO We really must set label ourselves? (2015-08-17, Fat-Zer)
    doCommand(
        Doc,
        "App.activeDocument().%s.Label = '%s'",
        PartName.c_str(),
        QObject::tr("Part").toUtf8().data()
    );

    doCommand(
        Doc,
        "selected_objects = Gui.Selection.getSelection()\n"
        "if len(selected_objects) > 1:\n"
        "    for obj in selected_objects:\n"
        "        App.activeDocument().%s.addObject(obj)\n",
        PartName.c_str(),
        PartName.c_str()
    );

    doCommand(
        Gui::Command::Gui,
        "Gui.activateView('Gui::View3DInventor', True)\n"
        "activePart = Gui.activeView().getActiveObject('%s')\n"
        "activeAsm = Gui.activeView().getActiveObject('%s')\n"
        "if activePart and not activeAsm:\n"
        "    activePart.addObject(App.activeDocument().Tip)\n"
        "elif not activePart and activeAsm:\n"
        "    activeAsm.addObject(App.activeDocument().Tip)\n"
        "elif activePart and activeAsm:\n"
        "    if activePart.hasObject(activeAsm, True):\n"
        "        activeAsm.addObject(App.activeDocument().Tip)\n"
        "    elif activeAsm.hasObject(activePart, True):\n"
        "        activePart.addObject(App.activeDocument().Tip)\n"
        "Gui.activeView().setActiveObject('%s', App.activeDocument().%s)",
        PARTKEY,
        ASSEMBLYKEY,
        PARTKEY,
        PartName.c_str()
    );

    commitCommand();

    updateActive();
}

bool StdCmdPart::isActive()
{
    return hasActiveDocument();
}

//===========================================================================
// Std_NewPart
//===========================================================================
DEF_STD_CMD_A(StdCmdNewPart)

StdCmdNewPart::StdCmdNewPart()
    : Command("Std_NewPart")
{
    sGroup = "Structure";
    sMenuText = QT_TR_NOOP("New part");
    sToolTipText = QT_TR_NOOP("Create a new part in a new document, optionally with a body.");
    sWhatsThis = "Std_NewPart";
    sStatusTip = sToolTipText;
    sPixmap = "Geofeaturegroup";
}

void StdCmdNewPart::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    Gui::Control().showDialog(new Gui::TaskNewObject("App::Part"));
}

bool StdCmdNewPart::isActive()
{
    // Also without a document, but the task panel would replace an open task dialog
    return !Gui::Control().activeDialog();
}

//===========================================================================
// Std_NewAssembly
//===========================================================================
DEF_STD_CMD_A(StdCmdNewAssembly)

StdCmdNewAssembly::StdCmdNewAssembly()
    : Command("Std_NewAssembly")
{
    sGroup = "Structure";
    sMenuText = QT_TR_NOOP("New assembly");
    sToolTipText = QT_TR_NOOP("Create a new assembly in a new document.");
    sWhatsThis = "Std_NewAssembly";
    sStatusTip = sToolTipText;
    sPixmap = "Geoassembly";
}

void StdCmdNewAssembly::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    Gui::Control().showDialog(new Gui::TaskNewObject("Assembly::AssemblyObject"));
}

bool StdCmdNewAssembly::isActive()
{
    // Also without a document, but the task panel would replace an open task dialog
    return !Gui::Control().activeDialog();
}


//===========================================================================
// Std_NewGroup
//===========================================================================
class StdCmdNewGroup: public Gui::GroupCommand
{
public:
    StdCmdNewGroup()
        : GroupCommand("Std_NewGroup")
    {
        sGroup = "Structure";
        sMenuText = QT_TR_NOOP("New...");
        sToolTipText = QT_TR_NOOP("Create new file: empty, part or assembly.");
        sWhatsThis = "Std_NewGroup";
        sStatusTip = sToolTipText;

        setCheckable(false);
        setRememberLast(false);

        addCommand("Std_New");
        addCommand("Std_NewPart");
        addCommand("Std_NewAssembly");
    }

    const char* className() const override
    {
        return "StdCmdNewGroup";
    }
};

//===========================================================================
// Std_Group
//===========================================================================
DEF_STD_CMD_A(StdCmdGroup)

StdCmdGroup::StdCmdGroup()
    : Command("Std_Group")
{
    sGroup = "Structure";
    sMenuText = QT_TR_NOOP("New Group");
    sToolTipText = QT_TR_NOOP(
        "Creates a group, which is a general-purpose container to group objects in the "
        "tree view, regardless of their data type. It is a simple folder to organize "
        "the objects in a model. Selected objects are moved into the new group."
    );
    sWhatsThis = "Std_Group";
    sStatusTip = sToolTipText;
    sPixmap = "folder";
}

void StdCmdGroup::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    openCommand(QT_TRANSLATE_NOOP("Command", "Add a group"));

    // remember the selection before the group is created, it is moved into the new group below.
    // A selection resolved through a link can be an object of another document: it is left out,
    // a group only takes objects of its own document.
    doCommand(
        Doc,
        "selected_objects = [o for o in Gui.Selection.getSelection(App.activeDocument().Name) "
        "if o.Document == App.activeDocument()]"
    );
    // Of a selected group and its selected content only the group is moved, with its content:
    // moving the content as well would take it out of its group.
    doCommand(
        Doc,
        "selected_objects = [o for o in selected_objects if not any("
        "s != o and s.hasExtension('App::GroupExtension') and s.hasObject(o, True) "
        "for s in selected_objects)]"
    );
    // An origin stays where it is, and so do the planes, axes and the point of any coordinate
    // system: the new group must not take them, nor be created in the origin.
    doCommand(
        Doc,
        "selected_objects = [o for o in selected_objects if not o.isDerivedFrom('App::Origin') "
        "and not any(o in getattr(p, 'OriginFeatures', []) for p in o.InList)]"
    );

    std::string GroupName;
    GroupName = getUniqueObjectName("Group");
    QString label = QApplication::translate("Std_Group", "Group");

    // create a group
    doCommand(
        Doc,
        "group = App.activeDocument().addObject('App::DocumentObjectGroup','%s')",
        GroupName.c_str()
    );
    doCommand(Doc, "group.Label = '%s'", label.toUtf8().data());
    doCommand(Doc, "App.activeDocument().Tip = group");

    // try to add the group to any active object that supports grouping (has GroupExtension)
    if (auto* activeDoc = Gui::Application::Instance->activeDocument()) {
        if (auto* activeView = activeDoc->getActiveView()) {
            // find the first active object with GroupExtension
            if (auto* activeObj = activeView->getActiveObjectWithExtension(
                    App::GroupExtension::getExtensionClassTypeId()
                )) {
                doCommand(
                    Doc,
                    "active_obj = App.activeDocument().getObject('%s')\n"
                    "if active_obj and active_obj.allowObject(group):\n"
                    "    active_obj.Group += [group]",
                    activeObj->getNameInDocument()
                );
            }
        }
    }

    // otherwise, if all selected objects share the same parent (group or part), create the group
    // there, else the group is added to the root of the document
    doCommand(
        Doc,
        "parents = {(p.Name if p else '') for p in (obj.getParent() for obj in "
        "selected_objects)}\n"
        "if not group.getParent() and len(parents) == 1 and '' not in parents:\n"
        "    parent = App.activeDocument().getObject(parents.pop())\n"
        "    if parent.allowObject(group):\n"
        "        parent.addObject(group)"
    );

    // move the selected objects into the new group, objects already in another group are taken
    // out of it. Skip what the group does not accept, what contains the group itself and what
    // would have to leave its coordinate system (part, body) to go into the group.
    doCommand(
        Doc,
        "def _geo_name(o):\n"
        "    g = o.getParentGeoFeatureGroup()\n"
        "    return g.Name if g else ''\n"
        "for obj in selected_objects:\n"
        "    if obj == group or not group.allowObject(obj):\n"
        "        continue\n"
        "    if obj.hasExtension('App::GroupExtension') and obj.hasObject(group, True):\n"
        "        continue\n"
        "    if _geo_name(obj) != _geo_name(group):\n"
        "        continue\n"
        "    group.addObject(obj)"
    );

    commitCommand();

    Gui::Document* gui = Application::Instance->activeDocument();
    App::Document* app = gui->getDocument();
    ViewProvider* vp = gui->getViewProvider(app->getActiveObject());
    if (vp && vp->isDerivedFrom<ViewProviderDocumentObject>()) {
        gui->signalScrollToObject(*static_cast<ViewProviderDocumentObject*>(vp));
    }
}

bool StdCmdGroup::isActive()
{
    return hasActiveDocument();
}

//===========================================================================
// Std_VarSet
//===========================================================================
DEF_STD_CMD_A(StdCmdVarSet)

StdCmdVarSet::StdCmdVarSet()
    : Command("Std_VarSet")
{
    sGroup = "Structure";
    sMenuText = QT_TR_NOOP("Variable Set");
    sToolTipText
        = QT_TR_NOOP("Creates a variable set, which is an object that maintains a set of properties to be used as variables");
    sWhatsThis = "Std_VarSet";
    sStatusTip = sToolTipText;
    sPixmap = "VarSet";
}

void StdCmdVarSet::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    openCommand(QT_TRANSLATE_NOOP("Command", "Add a variable set"));

    std::string VarSetName;
    VarSetName = getUniqueObjectName("VarSet");
    doCommand(Doc, "App.activeDocument().addObject('App::VarSet','%s')", VarSetName.c_str());

    Gui::Document* docGui = Application::Instance->activeDocument();
    App::Document* doc = docGui->getDocument();

    // add the varset to a group if it is selected
    auto sels = Selection().getSelectionEx(
        nullptr,
        App::DocumentObject::getClassTypeId(),
        ResolveMode::OldStyleElement,
        true
    );
    if (sels.size() == 1) {
        App::DocumentObject* obj = sels[0].getObject();
        auto group = obj->getExtension<App::GroupExtension>();
        if (group) {
            group->addObject(doc->getObject(VarSetName.c_str()));
        }
    }

    // select the new varset
    Selection().clearSelection();
    Selection().addSelection(doc->getName(), VarSetName.c_str());

    commitCommand();

    doCommand(Doc, "App.ActiveDocument.getObject('%s').ViewObject.doubleClicked()", VarSetName.c_str());
}

bool StdCmdVarSet::isActive()
{
    return hasActiveDocument();
}

//===========================================================================
// Std_Parameters
//===========================================================================
DEF_STD_CMD_A(StdCmdParameters)

StdCmdParameters::StdCmdParameters()
    : Command("Std_Parameters")
{
    sGroup = "Structure";
    sMenuText = QT_TR_NOOP("Parameters…");
    sToolTipText = QT_TR_NOOP(
        "Opens the parameters of the active document: the user parameters, the variable sets "
        "and, optionally, the model parameters, to edit, rename, add or delete them"
    );
    sWhatsThis = "Std_Parameters";
    sStatusTip = sToolTipText;
    sPixmap = "VarSet";
}

namespace
{
// Every action of the Parameters dialog is its own transaction, booked on the active document.
// Booking it while a task dialog holds a transaction of that document (editing or creating a
// Pad, ...) would commit the task's changes and leave its further changes outside any
// transaction, so that Cancel can no longer revert them. The dialog is application-modal, so
// nothing else books a transaction while it is open.
bool parametersWouldBreakTaskTransaction(const App::Document* doc)
{
    return doc && Gui::Control().activeDialog() && doc->getBookedTransactionID() != 0;
}
}  // namespace

void StdCmdParameters::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    Gui::Document* docGui = Application::Instance->activeDocument();
    if (docGui && !parametersWouldBreakTaskTransaction(App::GetApplication().getActiveDocument())) {
        Dialog::DlgDocumentParameters::showFor(docGui->getDocument());
    }
}

bool StdCmdParameters::isActive()
{
    return hasActiveDocument()
        && !parametersWouldBreakTaskTransaction(App::GetApplication().getActiveDocument());
}

//===========================================================================
// Std_ParametersGroup
//===========================================================================
class StdCmdParametersGroup: public Gui::GroupCommand
{
public:
    StdCmdParametersGroup()
        : GroupCommand("Std_ParametersGroup")
    {
        sGroup = "Structure";
        sMenuText = QT_TR_NOOP("Parameters");
        sToolTipText = QT_TR_NOOP("Opens the parameters of the active document or creates a variable set");
        sWhatsThis = "Std_ParametersGroup";
        sStatusTip = sToolTipText;
        sPixmap = "VarSet";

        setCheckable(false);
        setRememberLast(false);

        addCommand("Std_Parameters");
        addCommand("Std_VarSet");
    }

    const char* className() const override
    {
        return "StdCmdParametersGroup";
    }
};

namespace Gui
{

void CreateStructureCommands()
{
    CommandManager& rcCmdMgr = Application::Instance->commandManager();

    rcCmdMgr.addCommand(new StdCmdPart());
    rcCmdMgr.addCommand(new StdCmdNewPart());
    rcCmdMgr.addCommand(new StdCmdNewAssembly());
    rcCmdMgr.addCommand(new StdCmdNewGroup());
    rcCmdMgr.addCommand(new StdCmdGroup());
    rcCmdMgr.addCommand(new StdCmdVarSet());
    rcCmdMgr.addCommand(new StdCmdParameters());
    // after the commands it groups
    rcCmdMgr.addCommand(new StdCmdParametersGroup());
}

}  // namespace Gui

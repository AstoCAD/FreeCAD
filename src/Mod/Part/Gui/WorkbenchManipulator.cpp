// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2023 Werner Mayer <wmayer[at]users.sourceforge.net>     *
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Lesser General Public      *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 **************************************************************************/


#include <cstring>

#include "WorkbenchManipulator.h"
#include <Gui/MenuManager.h>
#include <Gui/ToolBarManager.h>

using namespace PartGui;

void WorkbenchManipulator::modifyMenuBar(Gui::MenuItem* menuBar)
{
    if (auto edit = menuBar->findItem("&Edit")) {
        if (auto create = edit->findItem("Create")) {
            auto add = new Gui::MenuItem();  // NOLINT
            add->setCommand("Part_Datums");
            if (auto item = create->findItem("Std_LinkActions")) {
                create->insertItem(item, add);
            }
            else {
                create->appendItem(add);
            }
        }
    }
}

void WorkbenchManipulator::modifyContextMenu(const char* recipient, Gui::MenuItem* menuBar)
{
    if (strcmp(recipient, "View") == 0) {
        addSelectionFilter(menuBar);
    }
}

void WorkbenchManipulator::modifyToolBars(Gui::ToolBarItem* toolBar)
{
    addSelectionFilter(toolBar);
    addDatums(toolBar);
}

void WorkbenchManipulator::modifyDockWindows([[maybe_unused]] Gui::DockWindowItems* dockWindow)
{}

void WorkbenchManipulator::addSelectionFilter(Gui::MenuItem* menuBar)
{
    // The 3D view context menu offers the selection filter next to the draw style
    const char* drawStyle = "Std_DrawStyle";
    if (auto par = menuBar->findParentOf(drawStyle)) {
        auto add = new Gui::MenuItem();  // NOLINT
        add->setCommand("Part_SelectFilter");
        auto next = par->afterItem(par->findItem(drawStyle));
        if (!next || !par->insertItem(next, add)) {
            par->appendItem(add);
        }
    }
}

void WorkbenchManipulator::addSelectionFilter(Gui::ToolBarItem* toolBar)
{
    if (auto view = toolBar->findItem("View")) {
        auto add = new Gui::ToolBarItem();  // NOLINT
        add->setCommand("Part_SelectFilter");
        auto items = view->getItems();
        auto drawStyleIdx = items.indexOf(view->findItem("Std_DrawStyle"));
        if (drawStyleIdx >= 0 && drawStyleIdx + 1 < items.size()) {
            view->insertItem(items.at(drawStyleIdx + 1), add);
        }
        else {
            view->appendItem(add);
        }
    }
}

void WorkbenchManipulator::addDatums(Gui::ToolBarItem* toolBar)
{
    if (auto view = toolBar->findItem("File")) {
        auto add = new Gui::ToolBarItem();  // NOLINT
        add->setCommand("Part_Datums");
        auto item = view->findItem("Std_ParametersGroup");
        if (!item) {
            item = view->findItem("Std_VarSet");
        }
        if (item) {
            view->insertItem(item, add);
        }
        else {
            view->appendItem(add);
        }
    }
}

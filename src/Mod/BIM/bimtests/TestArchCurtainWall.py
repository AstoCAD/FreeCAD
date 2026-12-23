# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2025 Furgo
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

from types import SimpleNamespace
from unittest import mock

import Arch
import Draft
from bimtests import TestArchBase
from draftutils import gui_utils


class TestArchCurtainWall(TestArchBase.TestArchBase):

    def test_makeCurtainWall(self):
        """Test the makeCurtainWall function."""
        operation = "Testing makeCurtainWall function"
        self.printTestMessage(operation)

        curtain_wall = Arch.makeCurtainWall(name="TestCurtainWall")
        self.assertIsNotNone(
            curtain_wall, "makeCurtainWall failed to create a curtain wall object."
        )
        self.assertEqual(curtain_wall.Label, "TestCurtainWall", "Curtain wall label is incorrect.")

    def test_autogroup_single_host(self):
        """Draft.autogroup handles objects whose Host is a single link: a curtain wall
        without a host goes to the active group, a hosted one is left to its host."""
        group = self.document.addObject("App::DocumentObjectGroup", "ActiveGroup")
        wall = Arch.makeWall(None, 1000, 200, 3000)
        free = Arch.makeCurtainWall(name="Free")
        hosted = Arch.makeCurtainWall(name="Hosted")
        hosted.Host = wall

        # autogroup() returns early without the GUI: give it the two objects it needs
        tool_bar = SimpleNamespace(autogroup=group.Name, isConstructionMode=lambda: False)
        app = SimpleNamespace(GuiUp=True, ActiveDocument=self.document)
        gui = SimpleNamespace(draftToolBar=tool_bar)
        with mock.patch.object(gui_utils, "App", app), mock.patch.object(
            gui_utils, "Gui", gui, create=True
        ):
            Draft.autogroup(free)
            Draft.autogroup(hosted)
        self.assertEqual(group.Group, [free])

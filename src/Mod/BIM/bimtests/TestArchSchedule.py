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

import Arch
from bimtests import TestArchBase


class TestArchSchedule(TestArchBase.TestArchBase):

    def test_makeSchedule(self):
        """Test the makeSchedule function."""
        operation = "Testing makeSchedule..."
        self.printTestMessage(operation)

        obj = Arch.makeSchedule()
        self.assertIsNotNone(obj, "makeSchedule failed to create an object")
        self.assertEqual(obj.Label, "Schedule", "Incorrect default label for Schedule")

    def test_numbers_as_text(self):
        """A text property that holds a number is listed like any other text."""
        for tags in (("1", "2"), ("1.5", "W2")):
            with self.subTest(tags=tags):
                walls = []
                for tag in tags:
                    wall = Arch.makeWall(None, 1000, 200, 3000)
                    wall.Tag = tag
                    walls.append(wall)
                schedule = Arch.makeSchedule()
                schedule.Operation = ["Walls", "Tags"]
                schedule.Value = ["Count", "Tag"]
                schedule.Unit = ["", ""]
                schedule.Objects = [";".join(wall.Name for wall in walls)] * 2
                schedule.Filter = ["IfcType:Wall"] * 2
                schedule.DetailedResults = True
                self.document.recompute()

                self.assertTrue(schedule.isValid())
                values = list(schedule.Proxy.data.values())
                self.assertIn("2", values)
                for wall, tag in zip(walls, tags):
                    row = f"{wall.Name} ({wall.Label})"
                    cell = next(key for key, value in schedule.Proxy.data.items() if value == row)
                    self.assertEqual(schedule.Proxy.data["B" + cell[1:]], tag)

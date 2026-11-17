# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2023 Ondsel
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

import TestApp

from AssemblyTests.TestCore import TestCore
from AssemblyTests.TestFastenerLink import TestFastenerLink
from AssemblyTests.TestHeadlessJointRestore import TestHeadlessJointSerialization
from AssemblyTests.TestDynamics import TestDynamics
from AssemblyTests.TestPointMeasurement import TestPointMeasurement
from AssemblyTests.TestMotionProfile import TestMotionProfile
from AssemblyTests.TestSimulationEvents import TestSimulationEvents
from AssemblyTests.TestSimulationRegression import TestSimulationRegression
from AssemblyTests.TestContact import TestContact
from AssemblyTests.TestContactGroups import TestContactGroups
from AssemblyTests.TestMassProperties import TestMassProperties

# Use the modules so that code checkers don't complain (flake8)
True if TestCore else False
True if TestFastenerLink else False
True if TestHeadlessJointSerialization else False
True if TestDynamics else False
True if TestPointMeasurement else False
True if TestMotionProfile else False
True if TestSimulationEvents else False
True if TestSimulationRegression else False
True if TestContact else False
True if TestContactGroups else False
True if TestMassProperties else False

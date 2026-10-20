# SPDX-License-Identifier: LGPL-2.1-or-later

from AssemblyTests.TestHeadlessJointRestore import TestHeadlessJointRestoreGui
from AssemblyTests.TestLoadUI import TestLoadUI
from AssemblyTests.TestInitialVelocityUI import TestInitialVelocityUI
from AssemblyTests.TestCommandInsertLink import TestCommandInsertLink
from AssemblyTests.TestGroupedInsertGui import TestGroupedAssemblyInsert
from AssemblyTests.TestBomRestoredColumnsGui import TestBomRestoredColumns
from AssemblyTests.TestCommandCreateView import TestCommandCreateView
from AssemblyTests.TestCommandCreateJoint import TestCommandCreateJoint
from AssemblyTests.TestRigidGroupTransactionGui import TestRigidGroupTransactionGui
from AssemblyTests.TestSimulationExport import TestSimulationExport
from AssemblyTests.TestSimulationGravity import TestSimulationGravity
from AssemblyTests.TestSimulationTabs import TestSimulationTabs
from AssemblyTests.TestViewProviderAssembly import TestViewProviderAssembly

# Use the modules so that code checkers don't complain (flake8)
True if TestHeadlessJointRestoreGui else False
True if TestLoadUI else False
True if TestInitialVelocityUI else False
True if TestCommandInsertLink else False
True if TestGroupedAssemblyInsert else False
True if TestBomRestoredColumns else False
True if TestCommandCreateView else False
True if TestCommandCreateJoint else False
True if TestRigidGroupTransactionGui else False
True if TestSimulationExport else False
True if TestSimulationGravity else False
True if TestSimulationTabs else False
True if TestViewProviderAssembly else False

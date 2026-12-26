# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2011 Juergen Riegel
# SPDX-FileCopyrightText: 2021 Emmanuel O'Brien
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

# Broken-out test modules
from SketcherTests.TestSketcherSolver import TestSketcherSolver
from SketcherTests.TestSketchFillet import TestSketchFillet
from SketcherTests.TestSketchExpression import TestSketchExpression
from SketcherTests.TestSketchUserParameters import TestSketchUserParameters
from SketcherTests.TestSketchValidateCoincidents import TestSketchValidateCoincidents
from SketcherTests.TestSketchCarbonCopyReverseMapping import (
    TestSketchCarbonCopyReverseMapping,
    TestSketchCarbonCopyReverseMappingPlaced,
    TestSketchCarbonCopyReverseMappingArcs,
    TestSketchCarbonCopyExternalGeometry,
)
from SketcherTests.TestPerpendicularArcProjection import TestPerpendicularArcProjection
from SketcherTests.TestPerpendicularPointPointLine import TestPerpendicularPointPointLine
from SketcherTests.TestDrivenAngleConstraints import TestDrivenAngleConstraints
from SketcherTests.TestDrivenConstraintEvaluation import TestDrivenConstraintEvaluation
from SketcherTests.TestSketchJoinCurves import TestSketchJoinCurves
from SketcherTests.TestSketchInvalidConstraintList import TestSketchInvalidConstraintList
from SketcherTests.TestSketchInternalFaces import TestSketchInternalFaces
from SketcherTests.TestSketcherEllipse import TestSketcherEllipse
from SketcherTests.TestSketchLayers import TestSketchLayers
from SketcherTests.TestSketchAnnotations import TestSketchAnnotations
from SketcherTests.TestSketchGroups import TestSketchGroups
from SketcherTests.TestSketchExternalContext import TestSketchExternalContext
from SketcherTests.TestConstraintIntegerRange import (
    TestConstraintElementIntegerRange,
    TestConstraintElementAttributeRange,
)
from SketcherTests.TestConstraintScalarDispatch import (
    TestConstraintScalarIntegerValues,
    TestConstraintScalarDispatchCompatibility,
)
from SketcherTests.TestConstraintPythonSerialization import (
    TestConstraintValuePythonRoundTrip,
    TestConstraintPythonRoundTripCompatibility,
    TestConstraintPythonThirdElementRoundTrip,
    TestReversedArcPythonRoundTrip,
    TestReversedConicArcPythonRoundTrip,
)
from SketcherTests.TestSketchBlocks import TestSketchBlocks
from SketcherTests.TestRemoveAxesAlignment import TestRemoveAxesAlignment
from SketcherTests.TestSketchNormal import TestSketchNormal
from SketcherTests.TestSketchSplitTrimConstraints import TestSketchSplitTrimConstraints
from SketcherTests.TestSketchSymmetricCopy import TestSketchSymmetricCopy
from SketcherTests.TestSketchMoveUndo import TestSketchMoveUndo
from SketcherTests.TestSketchExtendUndo import TestSketchExtendUndo
from SketcherTests.TestSketchDeleteOnPointUndo import TestSketchDeleteOnPointUndo
from SketcherTests.TestSketchReversedConicArcs import TestSketchReversedConicArcs
from SketcherTests.TestSketchBSplineEndToEnd import TestSketchBSplineEndToEnd
from SketcherTests.TestSketchSetDatumUnits import TestSketchSetDatumUnits

# Path and PartDesign tests use these functions that used to live here
# but moved to SketcherTests/TestSketcherSolver.py
from SketcherTests.TestSketcherSolver import CreateCircleSketch
from SketcherTests.TestSketcherSolver import CreateRectangleSketch
from SketcherTests.TestSketcherSolver import CreateSlotPlateSet

# Export test cases for unittest discovery and the legacy sketch helpers.
__all__ = [
    "TestSketcherSolver",
    "TestSketchFillet",
    "TestSketchExpression",
    "TestSketchUserParameters",
    "TestSketchValidateCoincidents",
    "TestSketchCarbonCopyReverseMapping",
    "TestSketchCarbonCopyReverseMappingPlaced",
    "TestSketchCarbonCopyReverseMappingArcs",
    "TestSketchCarbonCopyExternalGeometry",
    "TestPerpendicularArcProjection",
    "TestPerpendicularPointPointLine",
    "TestDrivenAngleConstraints",
    "TestDrivenConstraintEvaluation",
    "TestSketchJoinCurves",
    "TestSketchInvalidConstraintList",
    "TestSketchInternalFaces",
    "TestSketcherEllipse",
    "TestSketchGroups",
    "TestConstraintElementIntegerRange",
    "TestConstraintScalarIntegerValues",
    "TestConstraintScalarDispatchCompatibility",
    "TestConstraintValuePythonRoundTrip",
    "TestConstraintPythonRoundTripCompatibility",
    "TestConstraintPythonThirdElementRoundTrip",
    "TestReversedArcPythonRoundTrip",
    "TestReversedConicArcPythonRoundTrip",
    "TestSketchAnnotations",
    "TestSketchLayers",
    "TestSketchBlocks",
    "TestRemoveAxesAlignment",
    "TestSketchNormal",
    "TestSketchSplitTrimConstraints",
    "TestSketchSymmetricCopy",
    "TestSketchMoveUndo",
    "TestSketchExtendUndo",
    "TestSketchDeleteOnPointUndo",
    "TestSketchReversedConicArcs",
    "TestSketchBSplineEndToEnd",
    "TestSketchSetDatumUnits",
    "CreateCircleSketch",
    "CreateRectangleSketch",
    "CreateSlotPlateSet",
]

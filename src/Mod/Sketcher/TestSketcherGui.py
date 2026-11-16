# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

from SketcherTests.TestConstraintPreselectionGui import SketcherGuiTestCases
from SketcherTests.TestDistanceLabelExtensionGui import TestDistanceLabelExtensionGui
from SketcherTests.TestConstraintCommandsGui import TestConstraintCommandsGui
from SketcherTests.TestBSplineEndpointTransactionGui import TestBSplineEndpointTransactionGui
from SketcherTests.TestToggleActiveSelectionTransactionGui import (
    TestToggleActiveSelectionTransactionGui,
)
from SketcherTests.TestCoincidentCommandGui import TestCoincidentCommandGui
from SketcherTests.TestOnViewParameterGui import TestOnViewParameterGui
from SketcherTests.TestPlacementUpdate import TestSketchPlacementUpdate
from SketcherTests.TestExternalFacePreselection import TestExternalFacePreselection
from SketcherTests.TestVisualLayerListGui import TestVisualLayerListGui
from SketcherTests.TestCarbonCopyModelTreeDragging import TestCarbonCopyModelTreeDragging
from SketcherTests.TestViewSectionGui import TestViewSectionGui
from SketcherTests.TestConvertToNURBSGui import TestConvertToNURBSGui
from SketcherTests.TestAttachmentSupport import TestSketchAttachmentSupport
from SketcherTests.TestSketchGroupsGui import TestSketchGroupsGui
from SketcherTests.TestSketchTransformExpressionsGui import TestSketchTransformExpressionsGui
from SketcherTests.TestSketchEndpointExpressionsGui import TestSketchEndpointExpressionsGui
from SketcherTests.TestSketchAnnotationsGui import TestSketchAnnotationsGui
from SketcherTests.TestSketchLayersGui import TestSketchLayersGui
from SketcherTests.TestSketchBlocksGui import TestSketchBlocksGui
from SketcherTests.TestSketchRubberbandGui import TestSketchRubberbandGui
from SketcherTests.TestSketchDatumNavigationGui import TestSketchDatumNavigationGui
from SketcherTests.TestSketchReorientGui import TestSketchReorientGui
from SketcherTests.TestAssociatedConstraintPointFilterGui import (
    TestAssociatedConstraintPointFilter28516Gui,
)
from SketcherTests.TestConstraintListStaleIndexGui import TestConstraintListStaleIndexGui
from SketcherTests.TestAutoConstraintsPreferenceGui import TestAutoConstraintsPreferenceGui
from SketcherTests.TestEditTextDialogGui import TestEditTextDialogGui
from SketcherTests.TestPasteSelectionGui import TestPasteSelectionGui
from SketcherTests.TestWireSelectionGui import TestWireSelectionGui
from SketcherTests.TestAlignCameraOnEditGui import TestAlignCameraOnEditGui
from SketcherTests.TestSnellsLawCommandGui import TestSnellsLawCommandGui
from SketcherTests.TestToolWidgetTabGui import TestToolWidgetTabGui
from SketcherTests.TestEditDatumConflictGui import TestEditDatumConflictGui
from SketcherTests.TestMoveGeometryRedrawGui import TestMoveGeometryRedrawGui
from SketcherTests.TestOffsetConstraintGui import TestOffsetConstraintGui
from SketcherTests.TestTextToolLastFontGui import TestTextToolLastFontGui
from SketcherTests.TestAutoConstraintRedundancyGui import TestAutoConstraintRedundancyGui
from SketcherTests.TestExternalInAssemblyGui import TestExternalInAssemblyGui
from SketcherTests.TestSplitContinuousModeGui import TestSplitContinuousModeGui
from SketcherTests.TestElementsExternalFilterGui import TestElementsExternalFilterGui
from SketcherTests.TestImportInEditGui import TestImportInEditGui

# Use the module so that code checkers don't complain (flake8)
(
    True
    if SketcherGuiTestCases
    and TestDistanceLabelExtensionGui
    and TestConstraintCommandsGui
    and TestBSplineEndpointTransactionGui
    and TestToggleActiveSelectionTransactionGui
    and TestCoincidentCommandGui
    and TestSketchPlacementUpdate
    and TestOnViewParameterGui
    and TestExternalFacePreselection
    and TestVisualLayerListGui
    and TestCarbonCopyModelTreeDragging
    and TestViewSectionGui
    and TestConvertToNURBSGui
    and TestSketchAttachmentSupport
    and TestSketchGroupsGui
    and TestSketchTransformExpressionsGui
    and TestSketchEndpointExpressionsGui
    and TestSketchAnnotationsGui
    and TestSketchLayersGui
    and TestSketchBlocksGui
    and TestSketchRubberbandGui
    and TestSketchDatumNavigationGui
    and TestSketchReorientGui
    and TestAssociatedConstraintPointFilter28516Gui
    and TestConstraintListStaleIndexGui
    and TestAutoConstraintsPreferenceGui
    and TestEditTextDialogGui
    and TestPasteSelectionGui
    and TestWireSelectionGui
    and TestAlignCameraOnEditGui
    and TestSnellsLawCommandGui
    and TestToolWidgetTabGui
    and TestEditDatumConflictGui
    and TestMoveGeometryRedrawGui
    and TestOffsetConstraintGui
    and TestTextToolLastFontGui
    and TestAutoConstraintRedundancyGui
    and TestExternalInAssemblyGui
    and TestSplitContinuousModeGui
    and TestElementsExternalFilterGui
    and TestImportInEditGui
    else False
)

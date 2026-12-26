# SPDX-License-Identifier: LGPL-2.1-or-later

# **************************************************************************
#   Copyright (c) 2022 WandererFan <wandererfan@gmail.com>                *
#                                                                         *
#   This file is part of the FreeCAD CAx development system.              *
#                                                                         *
#   This program is free software; you can redistribute it and/or modify  *
#   it under the terms of the GNU Lesser General Public License (LGPL)    *
#   as published by the Free Software Foundation; either version 2 of     *
#   the License, or (at your option) any later version.                   *
#   for detail see the LICENCE text file.                                 *
#                                                                         *
#   FreeCAD is distributed in the hope that it will be useful,            *
#   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
#   GNU Library General Public License for more details.                  *
#                                                                         *
#   You should have received a copy of the GNU Library General Public     *
#   License along with FreeCAD; if not, write to the Free Software        *
#   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
#   USA                                                                   *
# **************************************************************************

#these tests require QApplication in order to process events while waiting for 
#threads to complete
from TDTest.DrawViewSectionTest import DrawViewSectionTest  # noqa: F401
from TDTest.DrawComplexSectionPlacementGuiTest import TestComplexSectionPlacementGui  # noqa: F401
from TDTest.DrawViewSectionSelectionTest import DrawViewSectionSelectionTest  # noqa: F401
from TDTest.DrawViewPartTest import DrawViewPartTest  # noqa: F401
from TDTest.DrawViewDetailTest import DrawViewDetailTest  # noqa: F401
from TDTest.DrawViewDimensionTest import DrawViewDimensionTest  # noqa: F401
from TDTest.TestAreaLeaderRedrawGui import TestAreaLeaderRedrawGui  # noqa: F401
from TDTest.DrawDimensionApiTest import DrawDimensionApiTest  # noqa: F401
from TDTest.DrawDimensionShapeNameTest import DrawDimensionShapeNameTest  # noqa: F401
from TDTest.DrawDimensionEdgeVertexTest import DrawDimensionEdgeVertexTest  # noqa: F401
from TDTest.DrawCreationDocumentTest import DrawCreationDocumentTest  # noqa: F401
from TDTest.DrawSpreadsheetLabelXmlTest import DrawSpreadsheetLabelXmlTest  # noqa: F401
from TDTest.DrawBoltCircleTest import DrawBoltCircleTest  # noqa: F401
from TDTest.DrawAxoLengthTransactionGuiTest import TestAxoLengthTransactionGui  # noqa: F401
from TDTest.TestExtendShortenEmptySelectionGui import TestExtendShortenTransactionGui  # noqa: F401
from TDTest.TestViewLockNoViewSelectionGui import TestViewLockNoViewSelectionGui  # noqa: F401
from TDTest.TestLineParallelEmptySelectionGui import TestLineParallelEmptySelectionGui  # noqa: F401
from TDTest.TestTwoPointCircleEmptySelectionGui import TestTwoPointCircleEmptySelectionGui  # noqa: F401
from TDTest.TestHorizontalChainPendingGui import TestHorizontalChainPendingGui  # noqa: F401
from TDTest.TestChainWarningsPendingGui import TestChainWarningsPendingGui  # noqa: F401
from TDTest.TestDimensionFormatPendingGui import TestDimensionFormatPendingGui  # noqa: F401
from TDTest.TestDxfExportPendingTransactionGui import TestDxfExportPendingTransactionGui  # noqa: F401
from TDTest.TestDxfExportDraftWarningGui import TestDxfExportDraftWarningGui  # noqa: F401
from TDTest.DrawMoveViewPageChooserGuiTest import DrawMoveViewPageChooserGuiTest  # noqa: F401
from TDTest.DrawFindPageGuiTest import DrawFindPageGuiTest  # noqa: F401
from TDTest.DrawRadiusLeaderSideGuiTest import DrawRadiusLeaderSideGuiTest  # noqa: F401
from TDTest.DrawViewBreakMarksGuiTest import DrawViewBreakMarksGuiTest  # noqa: F401
from TDTest.DrawBrokenViewSelectionGuiTest import DrawBrokenViewSelectionGuiTest  # noqa: F401
from TDTest.DrawTemplateFieldsDismissalGuiTest import DrawTemplateFieldsDismissalGuiTest  # noqa: F401
from TDTest.TestTemplateFieldsMissingTemplateGui import TestTemplateFieldsMissingTemplateGui  # noqa: F401
from TDTest.DrawPositionSectionSelectionGuiTest import TestPositionSectionSelectionGui  # noqa: F401
from TDTest.DrawModelSelectionGuiTest import TestTechDrawModelSelectionGui  # noqa: F401
from TDTest.DrawCosmeticCircleGuiTest import (  # noqa: F401
    TestCosmeticCircleSelection, TestCosmeticCircleCompatibility,
)
from TDTest.DrawDraftViewDocumentTest import DrawDraftViewDocumentTest  # noqa: F401
from TDTest.DrawArchViewDocumentTest import DrawArchViewDocumentTest  # noqa: F401
from TDTest.DrawViewLineCapGuiTest import DrawViewLineCapGuiTest  # noqa: F401
from TDTest.DrawImportFilenameTest import DrawImportFilenameTest  # noqa: F401
from TDTest.DrawPagePdfFilenameTest import DrawPagePdfFilenameTest  # noqa: F401
from TDTest.DrawPageUnshownExportTest import (  # noqa: F401
    DrawPageUnshownExportTest,
    DrawPageWithoutTemplateTest,
)
from TDTest.DrawPagesPdfExportTest import DrawPagesPdfExportTest  # noqa: F401
from TDTest.DrawRationalSplineTest import DrawRationalSplineTest  # noqa: F401
from TDTest.HatchFaceLastUsedGuiTest import HatchFaceLastUsedGuiTest  # noqa: F401
from TDTest.CascadeSpacingPreferenceGuiTest import CascadeSpacingPreferenceGuiTest  # noqa: F401
from TDTest.DrawSvgzSymbolTest import DrawSvgzSymbolTest  # noqa: F401
from TDTest.DrawViewDimensionTreeTest import DrawViewDimensionTreeTest  # noqa: F401
from TDTest.DrawPageDocumentWindowMenuGuiTest import DrawPageDocumentWindowMenuGuiTest  # noqa: F401
from TDTest.DrawPageResizeGuiTest import DrawPageResizeGuiTest  # noqa: F401
from TDTest.DrawViewAnnotationSpacesGuiTest import DrawViewAnnotationSpacesGuiTest  # noqa: F401
from TDTest.DrawViewSelectionTeardownGuiTest import DrawViewSelectionTeardownGuiTest  # noqa: F401
from TDTest.DrawViewDeleteWhileRunningGuiTest import DrawViewDeleteWhileRunningGuiTest  # noqa: F401
from TDTest.TestInsertSymbolStackTopGui import TestInsertSymbolStackTopGui  # noqa: F401
from TDTest.TestDimensionLabelSnapGui import TestDimensionLabelSnapGui  # noqa: F401
from TDTest.DrawTaskUndoGuiTest import DrawTaskUndoGuiTest  # noqa: F401
from TDTest.DrawProjGroupTaskCancelGuiTest import DrawProjGroupTaskCancelGuiTest  # noqa: F401
from TDTest.DrawPageSketchGuiTest import DrawPageSketchGuiTest  # noqa: F401
from TDTest.DrawSectionTabOrderGuiTest import DrawSectionTabOrderGuiTest  # noqa: F401
from TDTest.DrawSectionPageClosedGuiTest import DrawSectionPageClosedGuiTest  # noqa: F401
from TDTest.DrawSectionResetCancelGuiTest import DrawSectionResetCancelGuiTest  # noqa: F401
from TDTest.DrawSectionDirectionVectorGuiTest import DrawSectionDirectionVectorGuiTest  # noqa: F401
from TDTest.DrawComplexSectionCenterFieldsGuiTest import DrawComplexSectionCenterFieldsGuiTest  # noqa: F401
from TDTest.DrawLeaderOptionsGuiTest import DrawLeaderOptionsGuiTest  # noqa: F401
from TDTest.DrawWeldSymbolOnePointLeaderGuiTest import DrawWeldSymbolOnePointLeaderGuiTest  # noqa: F401
from TDTest.DrawCtrlClickJitterGuiTest import DrawCtrlClickJitterGuiTest  # noqa: F401
from TDTest.DrawCompositeHitShapeGuiTest import DrawCompositeHitShapeGuiTest  # noqa: F401
from TDTest.TechDrawTaskTest import TechDrawTaskTest  # noqa: F401


from TDTest.SketchAnnotationsGuiTest import SketchAnnotationsGuiTest  # noqa: F401

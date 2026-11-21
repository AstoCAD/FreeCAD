# SPDX-License-Identifier: LGPL-2.1-or-later

# **************************************************************************
#   Copyright (c) 2015 WandererFan <wandererfan@gmail.com>                *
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

#tests that do not require Gui
from TDTest.DrawHatchTest import DrawHatchTest  # noqa: F401
from TDTest.DrawPageSketchTest import DrawPageSketchTest  # noqa: F401
from TDTest.DrawViewAnnotationTest import DrawViewAnnotationTest  # noqa: F401
from TDTest.DrawViewBalloonTest import DrawViewBalloonTest  # noqa: F401
from TDTest.DrawViewImageTest import DrawViewImageTest  # noqa: F401
from TDTest.DrawViewSymbolTest import DrawViewSymbolTest  # noqa: F401
from TDTest.DrawProjectionGroupTest import DrawProjectionGroupTest  # noqa: F401
from TDTest.DrawViewScaleTypeTest import DrawViewScaleTypeTest  # noqa: F401
from TDTest.PythonFeatureTest import PythonFeatureTest  # noqa: F401
from TDTest.DrawViewRemovalTest import DrawViewRemovalTest  # noqa: F401
from TDTest.DrawViewBreakRemovalTest import DrawViewBreakRemovalTest  # noqa: F401
from TDTest.DrawViewDimensionSavedGeometryTest import DrawViewDimensionSavedGeometryTest  # noqa: F401
from TDTest.DrawCosmeticCircleRadiusTest import DrawCosmeticCircleRadiusTest  # noqa: F401
from TDTest.DrawCosmeticVertex3dTest import DrawCosmeticVertex3dTest  # noqa: F401
from TDTest.DrawCosmeticArcTest import DrawCosmeticArcTest  # noqa: F401
from TDTest.DrawDimensionBSplineCircle3dTest import DrawDimensionBSplineCircle3dTest  # noqa: F401
from TDTest.DrawDimensionAngleReferenceTest import DrawDimensionAngleReferenceTest  # noqa: F401
from TDTest.DrawDimensionCircleAlignmentTest import DrawDimensionCircleAlignmentTest  # noqa: F401
from TDTest.DrawDimension3dReferenceViewTest import DrawDimension3dReferenceViewTest  # noqa: F401
from TDTest.DrawDimensionFilledAreaTest import DrawDimensionFilledAreaTest  # noqa: F401
from TDTest.DrawDimensionViewBreakTest import DrawDimensionViewBreakTest  # noqa: F401
from TDTest.DrawDxfRadialDimTest import DrawDxfRadialDimTest  # noqa: F401
from TDTest.DrawDxfAngle3PtDimTest import DrawDxfAngle3PtDimTest  # noqa: F401
from TDTest.DrawViewScaledLinkTest import DrawViewScaledLinkTest  # noqa: F401
from TDTest.DrawDimensionAreaToleranceTest import DrawDimensionAreaToleranceTest  # noqa: F401
from TDTest.DrawViewWrapperIdentityTest import DrawViewWrapperIdentityTest  # noqa: F401
from TDTest.DrawPageAddViewTypeTest import DrawPageAddViewTypeTest  # noqa: F401
from TDTest.DrawDistanceDim3dTest import DrawDistanceDim3dTest  # noqa: F401
from TDTest.DrawCosmeticEdgeLineNumberTest import DrawCosmeticEdgeLineNumberTest  # noqa: F401
from TDTest.DrawDecorateLineInvalidEdgeTest import DrawDecorateLineInvalidEdgeTest  # noqa: F401
from TDTest.DrawGeomFormatDeletedWrapperTest import DrawGeomFormatDeletedWrapperTest  # noqa: F401
from TDTest.DrawCosmeticRefreshNoGeometryTest import DrawCosmeticRefreshNoGeometryTest  # noqa: F401
from TDTest.DrawCosmeticRemoveUndoTest import DrawCosmeticRemoveUndoTest  # noqa: F401
from TDTest.DrawCenterLineFlipRestoreTest import DrawCenterLineFlipRestoreTest  # noqa: F401
from TDTest.DrawCosmeticTagRestoreTest import DrawCosmeticTagRestoreTest  # noqa: F401
from TDTest.DrawCosmeticRemoveRefreshTest import DrawCosmeticRemoveRefreshTest  # noqa: F401
from TDTest.DrawCosmeticRemoveRefreshTest import DrawCosmeticNonFiniteInputTest  # noqa: F401
from TDTest.DrawEdgeWalkerNullEdgeTest import DrawEdgeWalkerNullEdgeTest  # noqa: F401
from TDTest.DrawNearestFractionTest import DrawNearestFractionTest  # noqa: F401
from TDTest.DrawMakeCanonicalPointTest import DrawMakeCanonicalPointTest  # noqa: F401
from TDTest.DrawClosedDocumentViewTest import DrawClosedDocumentViewTest  # noqa: F401
from TDTest.DrawViewSectionCycleTest import DrawViewSectionCycleTest  # noqa: F401
from TDTest.DrawViewSectionOriginTest import DrawViewSectionOriginTest  # noqa: F401
from TDTest.DrawComplexSectionAlignedHeadlessTest import DrawComplexSectionAlignedHeadlessTest  # noqa: F401
from TDTest.DrawComplexSectionSingleArcTest import DrawComplexSectionSingleArcTest  # noqa: F401
from TDTest.DrawViewSectionDisplayPropertyTest import DrawViewSectionDisplayPropertyTest  # noqa: F401
from TDTest.DrawBrokenOutSectionDepthTest import DrawBrokenOutSectionDepthTest  # noqa: F401
from TDTest.DrawBrokenOutSectionTest import DrawBrokenOutSectionTest  # noqa: F401
from TDTest.DrawLeaderParentLoopTest import DrawLeaderParentLoopTest  # noqa: F401
from TDTest.DrawViewDetailConsoleTest import DrawViewDetailConsoleTest  # noqa: F401
from TDTest.DrawDxfLinearDimBlockTest import DrawDxfLinearDimBlockTest  # noqa: F401
from TDTest.DrawViewDetailOfDetailTest import DrawViewDetailOfDetailTest  # noqa: F401
from TDTest.HoleShaftFitTest import HoleShaftFitTest  # noqa: F401
from TDTest.TemplateFolderLayoutTest import TemplateFolderLayoutTest  # noqa: F401


from TDTest.SketchAnnotationsTest import SketchAnnotationsTest  # noqa: F401
from TDTest.TechDrawModuleApiTest import TechDrawModuleApiTest  # noqa: F401
from TDTest.ProjectToSVGTest import ProjectToSVGTest  # noqa: F401
from TDTest.DrawViewCollectionLoopTest import DrawViewCollectionLoopTest  # noqa: F401

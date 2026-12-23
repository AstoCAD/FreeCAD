// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>
#include <sstream>
#include <Mod/Mesh/App/Core/MeshIO.h>
#include <Mod/Mesh/App/Core/MeshKernel.h>

TEST(MeshIO, LoadAsciiSTLWithoutTrailingNewline)
{
    // Regression test for Issue #32928 -- the solid's name has to be at least 11 chars to trigger
    std::istringstream input(
        "solid ASCII_STL_WITH_A_LONG_NAME\n"
        "facet normal 0 0 1\n"
        "outer loop\n"
        "vertex 0 0 0\n"
        "vertex 1 0 0\n"
        "vertex 0 1 0\n"
        "endloop\n"
        "endfacet\n"
        "endsolid ASCII_STL_WIth_A_LONG_NAME"
    );
    MeshCore::MeshKernel kernel;
    MeshCore::MeshInput reader(kernel);

    EXPECT_TRUE(reader.LoadAsciiSTL(input));
    EXPECT_EQ(kernel.CountFacets(), 1);
}

TEST(MeshIO, LoadNastranWithGapInNodeIds)
{
    std::istringstream input(
        "GRID 1 0.0 0.0 0.0\n"
        "GRID 2 1.0 0.0 0.0\n"
        "GRID 4 0.0 1.0 0.0\n"
        "GRID 5 0.0 0.0 7.0\n"
        "CTRIA3 1 0 1 2 4\n"
    );
    MeshCore::MeshKernel kernel;
    MeshCore::MeshInput reader(kernel);

    ASSERT_TRUE(reader.LoadNastran(input));
    ASSERT_EQ(kernel.CountFacets(), 1);
    EXPECT_EQ(kernel.CountPoints(), 3);
    // The loader swaps the first two nodes of an element
    const MeshCore::MeshGeomFacet facet = kernel.GetFacet(0);
    EXPECT_EQ(facet._aclPoints[0], Base::Vector3f(1.0F, 0.0F, 0.0F));
    EXPECT_EQ(facet._aclPoints[1], Base::Vector3f(0.0F, 0.0F, 0.0F));
    EXPECT_EQ(facet._aclPoints[2], Base::Vector3f(0.0F, 1.0F, 0.0F));
}

TEST(MeshIO, LoadNastranWithSparseNodeIds)
{
    // Issue #34325: the node IDs were used as positions in the point array
    std::istringstream input(
        "GRID 100 0.0 0.0 0.0\n"
        "GRID 200 1.0 0.0 0.0\n"
        "GRID 300 1.0 1.0 0.0\n"
        "GRID 400 0.0 1.0 0.0\n"
        "GRID 500 0.0 0.0 1.0\n"
        "CTRIA3 1 0 100 200 500\n"
        "CQUAD4 2 0 100 200 300 400\n"
    );
    MeshCore::MeshKernel kernel;
    MeshCore::MeshInput reader(kernel);

    ASSERT_TRUE(reader.LoadNastran(input));
    EXPECT_EQ(kernel.CountFacets(), 3);
    EXPECT_EQ(kernel.CountPoints(), 5);
    EXPECT_FLOAT_EQ(kernel.GetSurface(), 1.5F);
}

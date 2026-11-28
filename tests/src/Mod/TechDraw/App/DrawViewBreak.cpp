// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <string>
#include <vector>

#include <src/App/InitApplication.h>
#include <App/Document.h>
#include <Base/Interpreter.h>
#include <Base/Vector3D.h>
#include <Mod/TechDraw/App/DrawBrokenView.h>
#include <Mod/TechDraw/App/DrawViewBreak.h>
#include <Mod/TechDraw/App/DrawViewDetail.h>
#include <Mod/TechDraw/App/DrawViewMulti.h>
#include <Mod/TechDraw/App/DrawViewSection.h>

class TestDrawViewBreak: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
        Base::Interpreter().loadModule("TechDraw");
    }

    void SetUp() override
    {
        _docName = App::GetApplication().getUniqueDocumentName("test");
        _doc = App::GetApplication().newDocument(_docName.c_str(), "testUser");
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(_docName.c_str());
    }

    App::Document* document() const
    {
        return _doc;
    }

    static TechDraw::DrawViewBreak* addBreak(TechDraw::DrawViewPart* view)
    {
        return view->addBreak(Base::Vector3d(3.0, 0.0, 0.0),
                              Base::Vector3d(7.0, 0.0, 0.0),
                              Base::Vector3d(1.0, 0.0, 0.0),
                              1.0,
                              TechDraw::DrawViewPart::BreakType::ZIGZAG);
    }

    static std::vector<Base::Vector3d> brokenOutOutline()
    {
        return {Base::Vector3d(0.0, 0.0, 0.0),
                Base::Vector3d(4.0, 0.0, 0.0),
                Base::Vector3d(4.0, 4.0, 0.0)};
    }

private:
    std::string _docName;
    App::Document* _doc {};
};

TEST_F(TestDrawViewBreak, partViewTakesBreaks)
{
    auto* view = document()->addObject<TechDraw::DrawViewPart>("View");

    EXPECT_TRUE(view->supportsViewBreaks());
    EXPECT_NE(addBreak(view), nullptr);
    EXPECT_EQ(view->getBreakCount(), 1U);
}

// Sections, details and legacy broken views build their geometry without
// applying view breaks, so they must neither take nor report any.
TEST_F(TestDrawViewBreak, viewsWithoutBreakSupportIgnoreBreaks)
{
    auto* part = document()->addObject<TechDraw::DrawViewPart>("View");
    auto* viewBreak = addBreak(part);
    ASSERT_NE(viewBreak, nullptr);

    for (TechDraw::DrawViewPart* view :
         {static_cast<TechDraw::DrawViewPart*>(
              document()->addObject<TechDraw::DrawViewSection>("Section")),
          static_cast<TechDraw::DrawViewPart*>(
              document()->addObject<TechDraw::DrawViewDetail>("Detail")),
          static_cast<TechDraw::DrawViewPart*>(
              document()->addObject<TechDraw::DrawBrokenView>("BrokenView"))}) {
        EXPECT_FALSE(view->supportsViewBreaks()) << view->getNameInDocument();
        const auto objectCount = document()->countObjects();
        EXPECT_EQ(addBreak(view), nullptr) << view->getNameInDocument();
        EXPECT_EQ(document()->countObjects(), objectCount);

        view->Breaks.setValues({viewBreak});
        EXPECT_EQ(view->getBreakCount(), 0U) << view->getNameInDocument();
        EXPECT_EQ(view->getBreakObject(0), nullptr);
    }
}

TEST_F(TestDrawViewBreak, partViewTakesBrokenOutSections)
{
    auto* view = document()->addObject<TechDraw::DrawViewPart>("View");

    EXPECT_TRUE(view->supportsBrokenOutSections());
    EXPECT_NE(view->addBrokenOutSection(brokenOutOutline(), 1.0), nullptr);
    EXPECT_EQ(view->BrokenOutSections.getSize(), 1);
}

// Sections, details, multi views and legacy broken views build their geometry
// without applying broken-out sections, so they must not take any.
TEST_F(TestDrawViewBreak, viewsWithoutBrokenOutSupportRefuseBrokenOutSections)
{
    for (TechDraw::DrawViewPart* view :
         {static_cast<TechDraw::DrawViewPart*>(
              document()->addObject<TechDraw::DrawViewSection>("Section")),
          static_cast<TechDraw::DrawViewPart*>(
              document()->addObject<TechDraw::DrawViewDetail>("Detail")),
          static_cast<TechDraw::DrawViewPart*>(
              document()->addObject<TechDraw::DrawViewMulti>("Multi")),
          static_cast<TechDraw::DrawViewPart*>(
              document()->addObject<TechDraw::DrawBrokenView>("BrokenView"))}) {
        EXPECT_FALSE(view->supportsBrokenOutSections()) << view->getNameInDocument();
        const auto objectCount = document()->countObjects();
        EXPECT_EQ(view->addBrokenOutSection(brokenOutOutline(), 1.0), nullptr)
            << view->getNameInDocument();
        EXPECT_EQ(document()->countObjects(), objectCount);
        EXPECT_EQ(view->BrokenOutSections.getSize(), 0) << view->getNameInDocument();
    }
}

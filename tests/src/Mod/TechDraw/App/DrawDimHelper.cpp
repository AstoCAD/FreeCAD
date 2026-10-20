// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <algorithm>
#include <string>
#include <vector>

#include <BRepPrimAPI_MakeBox.hxx>

#include <src/App/InitApplication.h>
#include <App/Application.h>
#include <App/Document.h>
#include <Base/Interpreter.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/TechDraw/App/DimensionReferences.h>
#include <Mod/TechDraw/App/DrawDimHelper.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawTemplate.h>
#include <Mod/TechDraw/App/DrawViewDimExtent.h>
#include <Mod/TechDraw/App/DrawViewPart.h>

class TestDrawDimHelper: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
        Base::Interpreter().loadModule("TechDraw");
    }

    void SetUp() override
    {
        _ownerName = App::GetApplication().getUniqueDocumentName("owner");
        _owner = App::GetApplication().newDocument(_ownerName.c_str(), "testUser");
        _otherName = App::GetApplication().getUniqueDocumentName("other");
        _other = App::GetApplication().newDocument(_otherName.c_str(), "testUser");
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(_otherName.c_str());
        App::GetApplication().closeDocument(_ownerName.c_str());
    }

    App::Document* owner() const
    {
        return _owner;
    }

    App::Document* other() const
    {
        return _other;
    }

private:
    std::string _ownerName;
    App::Document* _owner {};
    std::string _otherName;
    App::Document* _other {};
};

// The 3D extent dimension must be created in its view's own document, like the
// 2D one, even when another document is active.
TEST_F(TestDrawDimHelper, extentDim3dIsCreatedInViewDocument)
{
    auto* box = owner()->addObject<Part::Feature>("Box");
    box->Shape.setValue(BRepPrimAPI_MakeBox(10.0, 10.0, 10.0).Solid());

    auto* pageTemplate = owner()->addObject<TechDraw::DrawTemplate>("Template");
    pageTemplate->Width.setValue(297.0);
    pageTemplate->Height.setValue(210.0);
    auto* page = owner()->addObject<TechDraw::DrawPage>("Page");
    page->KeepUpdated.setValue(false);
    page->Template.setValue(pageTemplate);
    auto* view = owner()->addObject<TechDraw::DrawViewPart>("View");
    view->Source.setValues({box});
    page->Views.setValues({view});
    ASSERT_EQ(view->findParentPage(), page);

    App::GetApplication().setActiveDocument(other());
    ASSERT_EQ(App::GetApplication().getActiveDocument(), other());
    const auto otherObjectCount = other()->countObjects();

    TechDraw::ReferenceVector references {TechDraw::ReferenceEntry(box, "Edge1")};
    EXPECT_NO_THROW(TechDraw::DrawDimHelper::makeExtentDim3d(view, references, 0));

    EXPECT_EQ(other()->countObjects(), otherObjectCount);
    EXPECT_EQ(App::GetApplication().getActiveDocument(), other());

    std::vector<App::DocumentObject*> created =
        owner()->getObjectsOfType(TechDraw::DrawViewDimExtent::getClassTypeId());
    ASSERT_EQ(created.size(), 1U);
    auto* dimension = static_cast<TechDraw::DrawViewDimExtent*>(created.front());
    EXPECT_EQ(dimension->DirExtent.getValue(), 0);
    EXPECT_TRUE(dimension->Type.isValue("DistanceX"));
    EXPECT_EQ(dimension->Source.getValue(), view);
    const auto& pageViews = page->Views.getValues();
    EXPECT_NE(std::find(pageViews.begin(), pageViews.end(), dimension), pageViews.end());
}

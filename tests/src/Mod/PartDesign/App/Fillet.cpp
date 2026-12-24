// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>
#include "src/App/InitApplication.h"

#include <App/Application.h>
#include <App/Document.h>
#include <Base/Console.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeatureFillet.h>
#include <Mod/PartDesign/App/FeaturePrimitive.h>

// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

namespace
{
class InvalidSolidObserver: public Base::ILogger
{
public:
    InvalidSolidObserver()
    {
        Base::Console().attachObserver(this);
    }

    ~InvalidSolidObserver() override
    {
        Base::Console().detachObserver(this);
    }

    const char* name() override
    {
        return "InvalidSolidObserver";
    }

    void sendLog(
        const std::string& notifier,
        const std::string& message,
        Base::LogStyle level,
        Base::IntendedRecipient,
        Base::ContentType
    ) override
    {
        if (level == Base::LogStyle::Warning
            && message.find("not a valid solid") != std::string::npos) {
            ++warnings;
            lastNotifier = notifier;
        }
    }

    int warnings = 0;
    std::string lastNotifier;
};
}  // namespace

class FilletTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        _doc = App::GetApplication().newDocument("Fillet_test", "testUser");
        auto* body = _doc->addObject<PartDesign::Body>();
        auto* box = _doc->addObject<PartDesign::AdditiveBox>("Box");
        body->addObject(box);
        box->Length.setValue(1.0);
        box->Width.setValue(1.0);
        box->Height.setValue(1.0);
        _doc->recompute();
        _fillet = _doc->addObject<PartDesign::Fillet>("Fillet");
        body->addObject(_fillet);
        _fillet->Base.setValue(box, {"Edge1"});
        _fillet->UseAllEdges.setValue(true);
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(_doc->getName());
    }

    App::Document* _doc = nullptr;
    PartDesign::Fillet* _fillet = nullptr;
};

TEST_F(FilletTest, warnsAboutAnInvalidSolid)
{
    InvalidSolidObserver observer;

    // More than half the edge: the fillets run into each other
    _fillet->Radius.setValue(0.6);
    _doc->recompute();
    ASSERT_FALSE(_fillet->Shape.getShape().isValid());
    EXPECT_EQ(observer.warnings, 1);
    EXPECT_EQ(observer.lastNotifier, _fillet->getFullLabel());
    // Only a warning: a later feature can make the body valid again
    EXPECT_TRUE(_fillet->isValid());

    _fillet->Radius.setValue(0.3);
    _doc->recompute();
    EXPECT_TRUE(_fillet->Shape.getShape().isValid());
    EXPECT_TRUE(_fillet->isValid());
    EXPECT_EQ(observer.warnings, 1);
}

// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <memory>
#include <string>

#include <QCoreApplication>
#include <QElapsedTimer>
#include <QThread>

#include <src/App/InitApplication.h>
#include <App/Application.h>
#include <App/Document.h>
#include <Base/Interpreter.h>
#include <Base/Sequencer.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/App/PreviewExtension.h>
#include <Mod/Part/Gui/PreviewUpdateScheduler.h>

// PROPERTY_HEADER_WITH_OVERRIDE needs the namespace of the module
namespace Part
{

class PreviewSchedulerTestFeature: public Part::Feature, public Part::PreviewExtension
{
    PROPERTY_HEADER_WITH_OVERRIDE(Part::PreviewSchedulerTestFeature);

public:
    PreviewSchedulerTestFeature()
    {
        Part::PreviewExtension::initExtension(this);
    }

    int recomputePreviewCalls {0};

protected:
    App::DocumentObjectExecReturn* recomputePreview() override
    {
        ++recomputePreviewCalls;
        return App::DocumentObject::StdReturn;
    }
};

PROPERTY_SOURCE(Part::PreviewSchedulerTestFeature, Part::Feature)

}  // namespace Part

namespace
{

// Processes events when progress is reported, like the progress bar of the GUI
class EventProcessingSequencer: public Base::SequencerBase
{
protected:
    void setProgress(size_t /*value*/) override
    {
        QCoreApplication::processEvents();
    }
};

}  // namespace

class PreviewUpdateSchedulerTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        if (!QCoreApplication::instance()) {
            static int argc = 1;
            static char name[] = "Part_tests_run";
            static char* argv[] = {name, nullptr};
            qtApp = std::make_unique<QCoreApplication>(argc, argv);
        }
        tests::initApplication();
        // registers Part::Feature, the parent type init() below resolves
        Base::Interpreter().runString("import Part");
        Part::PreviewSchedulerTestFeature::init();
    }

    static void TearDownTestSuite()
    {
        qtApp.reset();
    }

    void SetUp() override
    {
        docName = App::GetApplication().getUniqueDocumentName("previewschedulertest");
        doc = App::GetApplication().newDocument(docName.c_str(), "testUser");
        feature = doc->addObject<Part::PreviewSchedulerTestFeature>("Feature");
        feature->invalidatePreview();
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(docName.c_str());
    }

    void processEventsUntilPreview() const
    {
        QElapsedTimer timer;
        timer.start();
        while (feature->recomputePreviewCalls == 0 && !timer.hasExpired(5000)) {
            QCoreApplication::processEvents();
            QThread::msleep(5);
        }
    }

    App::Document* doc {nullptr};
    Part::PreviewSchedulerTestFeature* feature {nullptr};
    PartGui::QtPreviewUpdateScheduler scheduler;

private:
    static std::unique_ptr<QCoreApplication> qtApp;
    std::string docName;
};

std::unique_ptr<QCoreApplication> PreviewUpdateSchedulerTest::qtApp;

TEST_F(PreviewUpdateSchedulerTest, computesThePreviewOnceWhenEventsAreProcessed)
{
    scheduler.schedulePreviewRecompute(feature);
    scheduler.schedulePreviewRecompute(feature);
    EXPECT_EQ(feature->recomputePreviewCalls, 0);

    QCoreApplication::processEvents();

    EXPECT_EQ(feature->recomputePreviewCalls, 1);
}

TEST_F(PreviewUpdateSchedulerTest, postponesThePreviewUntilARunningOperationIsFinished)
{
    EventProcessingSequencer sequencer;
    scheduler.schedulePreviewRecompute(feature);

    {
        Base::SequencerLauncher operation("Operation", 100);
        operation.setProgress(50);
        EXPECT_EQ(feature->recomputePreviewCalls, 0);
    }

    processEventsUntilPreview();
    EXPECT_EQ(feature->recomputePreviewCalls, 1);
}

TEST_F(PreviewUpdateSchedulerTest, postponesThePreviewUntilTheDocumentIsRecomputed)
{
    scheduler.schedulePreviewRecompute(feature);

    doc->setStatus(App::Document::Recomputing, true);
    QCoreApplication::processEvents();
    doc->setStatus(App::Document::Recomputing, false);
    EXPECT_EQ(feature->recomputePreviewCalls, 0);

    processEventsUntilPreview();
    EXPECT_EQ(feature->recomputePreviewCalls, 1);
}

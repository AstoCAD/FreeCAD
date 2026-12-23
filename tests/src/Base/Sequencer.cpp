// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <chrono>
#include <future>
#include <memory>

#include <Base/Sequencer.h>

namespace
{

// Starts a nested operation while it reports progress and waits for a worker thread of
// that operation, like the progress bar of the GUI when it processes events.
class NestingSequencer: public Base::SequencerBase
{
public:
    bool workerFinished {false};

    void cancel()
    {
        tryToCancel();
    }

protected:
    void setProgress(size_t /*value*/) override
    {
        nested = std::make_unique<Base::SequencerLauncher>("Nested", 10);
        worker = std::async(std::launch::async, [this]() {
            nested->setText("Nested step");
            nested->setProgress(5);
            return nested->wasCanceled();
        });
        workerFinished = worker.wait_for(std::chrono::seconds(5)) == std::future_status::ready;
    }

private:
    std::unique_ptr<Base::SequencerLauncher> nested;
    std::future<bool> worker;  // declared last, so that the thread ends before the launcher
};

}  // namespace

TEST(SequencerTest, workerOfNestedOperationDoesNotWaitForProgressOfEnclosingOne)
{
    NestingSequencer sequencer;
    {
        Base::SequencerLauncher launcher("Outer", 100);
        launcher.setProgress(50);
    }
    EXPECT_TRUE(sequencer.workerFinished);
}

TEST(SequencerTest, cancelRequestIsSeenByOtherThreads)
{
    NestingSequencer sequencer;
    Base::SequencerLauncher launcher("Outer", 100);
    auto wasCanceled = [&launcher]() {
        return launcher.wasCanceled();
    };

    EXPECT_FALSE(std::async(std::launch::async, wasCanceled).get());
    sequencer.cancel();
    EXPECT_TRUE(std::async(std::launch::async, wasCanceled).get());
}

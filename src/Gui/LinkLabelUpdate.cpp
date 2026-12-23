// SPDX-License-Identifier: LGPL-2.1-or-later

#include <algorithm>
#include <string>
#include <utility>
#include <vector>

#include <QCheckBox>
#include <QCoreApplication>
#include <QMessageBox>
#include <QPushButton>
#include <QTimer>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObserver.h>
#include <App/Link.h>
#include <Base/Console.h>
#include <Base/Exception.h>

#include "LinkLabelUpdate.h"
#include "MainWindow.h"


using namespace Gui;

namespace
{

enum Choice : long
{
    Ask = 0,
    Always = 1,
    Never = 2
};

bool isOpening = false;
int blockers = 0;
std::vector<App::DocumentT> openedDocs;

QString translated(const char* text)
{
    return QCoreApplication::translate("Gui::LinkLabelUpdate", text);
}

bool askUser(std::size_t count, ParameterGrp& params)
{
    QMessageBox box(getMainWindow());
    box.setObjectName(QStringLiteral("LinkLabelUpdate"));
    box.setIcon(QMessageBox::Question);
    box.setWindowTitle(translated(QT_TRANSLATE_NOOP("Gui::LinkLabelUpdate", "Link Names")));
    box.setText(translated(QT_TRANSLATE_NOOP(
                               "Gui::LinkLabelUpdate",
                               "Links with old-style names in the opened files: %1.\n"
                               "Update them to the new names, for example \"Wheel <1>\"?"
                           ))
                    .arg(count));
    box.setInformativeText(translated(QT_TRANSLATE_NOOP(
        "Gui::LinkLabelUpdate",
        "The formulas in the open files follow: save all changed files afterwards.\n"
        "Formulas in files that are not open now and use the old names will stop working."
    )));
    // The text is not HTML, although it contains "<1>"
    box.setTextFormat(Qt::PlainText);
    auto* update = box.addButton(
        translated(QT_TRANSLATE_NOOP("Gui::LinkLabelUpdate", "Update")),
        QMessageBox::AcceptRole
    );
    auto* keep = box.addButton(
        translated(QT_TRANSLATE_NOOP("Gui::LinkLabelUpdate", "Keep")),
        QMessageBox::RejectRole
    );
    box.setDefaultButton(keep);
    box.setEscapeButton(keep);
    auto* remember = new QCheckBox(
        translated(QT_TRANSLATE_NOOP("Gui::LinkLabelUpdate", "Don't ask again")),
        &box
    );
    box.setCheckBox(remember);
    box.exec();

    const bool accepted = box.clickedButton() == update;
    if (remember->isChecked()) {
        params.SetInt("UpdateLinkLabels", accepted ? Always : Never);
    }
    return accepted;
}

std::vector<App::Document*> getDocuments(const std::vector<App::DocumentT>& refs)
{
    std::vector<App::Document*> docs;
    bool isVisible = false;
    for (const auto& ref : refs) {
        auto* doc = ref.getDocument();
        // A file that is loaded partially first and then fully is restored twice
        if (doc && std::ranges::find(docs, doc) == docs.end()
            && !doc->testStatus(App::Document::TempDoc)
            && !doc->testStatus(App::Document::PartialDoc)) {
            docs.push_back(doc);
            // A file that was opened for the links of another one is hidden, too
            isVisible = isVisible || !doc->testStatus(App::Document::HiddenDoc);
        }
    }
    if (!isVisible) {
        docs.clear();
    }
    return docs;
}

void offerUpdate()
{
    // Another opening has started meanwhile: its end asks for all
    if (isOpening || openedDocs.empty()) {
        return;
    }
    const auto refs = std::exchange(openedDocs, {});
    auto params = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Document"
    );
    const long choice = params->GetInt("UpdateLinkLabels", Ask);
    // Something is being edited: the next opening of the files asks
    const auto allDocs = App::GetApplication().getDocuments();
    const bool isEditing = std::ranges::any_of(allDocs, [](const auto* doc) {
        return doc->getBookedTransactionID() != App::NullTransaction;
    });
    if (choice == Never || isEditing) {
        return;
    }
    bool isAsked = false;
    try {
        const auto links = App::Link::getOldStyleLinks(getDocuments(refs));
        if (links.empty() || (choice != Always && !askUser(links.size(), *params))) {
            return;
        }
        isAsked = choice != Always;
        // Files may have been closed while the question was open
        App::Link::updateInstanceLabels(getDocuments(refs));
    }
    catch (const Base::Exception& e) {
        if (!isAsked) {
            Base::Console().warning("{}\n", e.what());
            return;
        }
        QMessageBox box(getMainWindow());
        box.setObjectName(QStringLiteral("LinkLabelUpdateFailed"));
        box.setIcon(QMessageBox::Warning);
        box.setWindowTitle(translated(QT_TRANSLATE_NOOP("Gui::LinkLabelUpdate", "Link Names")));
        box.setTextFormat(Qt::PlainText);
        box.setText(QString::fromUtf8(e.what()));
        box.exec();
    }
}

void onFinishOpen()
{
    isOpening = false;
    // Only a running user interface can ask, not a test run or a script started with -c
    if (blockers > 0 || App::Application::Config()["RunMode"] != "Gui") {
        openedDocs.clear();
        return;
    }
    if (!openedDocs.empty()) {
        // The caller of the opening goes on first
        QTimer::singleShot(0, QCoreApplication::instance(), &offerUpdate);
    }
}

}  // namespace

void LinkLabelUpdate::init()
{
    App::GetApplication().signalStartOpenDocument.connect([]() { isOpening = true; });
    App::GetApplication().signalFinishRestoreDocument.connect([](const App::Document& doc) {
        // A document is restored without being opened when it is reverted, for example
        if (isOpening) {
            openedDocs.emplace_back(std::string(doc.getName()));
        }
    });
    App::GetApplication().signalFinishOpenDocument.connect(&onFinishOpen);
}

LinkLabelUpdate::Blocker::Blocker()
{
    ++blockers;
}

LinkLabelUpdate::Blocker::~Blocker()
{
    --blockers;
}

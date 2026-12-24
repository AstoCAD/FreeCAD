// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2015 Eivind Kvedalen
// SPDX-FileNotice: Part of the FreeCAD project.

/******************************************************************************
 *                                                                            *
 *   FreeCAD is free software: you can redistribute it and/or modify          *
 *   it under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1            *
 *   of the License, or (at your option) any later version.                   *
 *                                                                            *
 *   FreeCAD is distributed in the hope that it will be useful,               *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty              *
 *   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                  *
 *   See the GNU Lesser General Public License for more details.              *
 *                                                                            *
 *   You should have received a copy of the GNU Lesser General Public         *
 *   License along with FreeCAD. If not, see https://www.gnu.org/licenses     *
 *                                                                            *
 ******************************************************************************/


#include <algorithm>

#include <QPalette>
#include <QPrintDialog>
#include <QPrintPreviewDialog>
#include <QPrinter>
#include <QTextDocument>
#include <QTimer>


#include <App/Application.h>
#include <App/DocumentObject.h>
#include <App/Range.h>
#include <Base/Quantity.h>
#include <Base/Tools.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/CommandT.h>
#include <Gui/Document.h>
#include <Gui/FileDialog.h>
#include <Gui/MainWindow.h>
#include <Gui/PreferencePages/DlgSettingsPDF.h>

#include <Mod/Spreadsheet/App/Sheet.h>
#include <Mod/Spreadsheet/App/SheetParameter.h>
#include <Mod/Spreadsheet/App/SheetPy.h>

#include "LineEdit.h"
#include "SpreadsheetDelegate.h"
#include "SpreadsheetView.h"
#include "ZoomableView.h"
#include "qtcolorpicker.h"
#include "ui_Sheet.h"


using namespace SpreadsheetGui;
using namespace Spreadsheet;
using namespace Gui;
using namespace App;
namespace sp = std::placeholders;

/* TRANSLATOR SpreadsheetGui::SheetView */

TYPESYSTEM_SOURCE_ABSTRACT(SpreadsheetGui::SheetView, Gui::MDIView)

SheetView::SheetView(Gui::Document* pcDocument, App::DocumentObject* docObj, QWidget* parent)
    : MDIView(pcDocument, parent)
    , sheet(static_cast<Sheet*>(docObj))
{
    // Set up ui

    model = new SheetModel(static_cast<Sheet*>(docObj));

    ui = new Ui::Sheet();
    QWidget* w = new QWidget(this);
    ui->setupUi(w);
    setCentralWidget(w);

    new ZoomableView(ui);

    delegate = new SpreadsheetDelegate(sheet);
    ui->cells->setModel(model);
    ui->cells->setItemDelegate(delegate);
    ui->cells->setSheet(sheet);

    // Connect signals
    connect(
        ui->cells->selectionModel(),
        &QItemSelectionModel::currentChanged,
        this,
        &SheetView::currentChanged
    );
    connect(
        ui->cells->selectionModel(),
        &QItemSelectionModel::selectionChanged,
        this,
        &SheetView::updateSelectionSummary
    );

    connect(
        qobject_cast<SheetViewHeader*>(ui->cells->horizontalHeader()),
        &SheetViewHeader::resizeFinished,
        this,
        &SheetView::columnResizeFinished
    );
    connect(ui->cells->horizontalHeader(), &QHeaderView::sectionResized, this, &SheetView::columnResized);

    connect(
        qobject_cast<SheetViewHeader*>(ui->cells->verticalHeader()),
        &SheetViewHeader::resizeFinished,
        this,
        &SheetView::rowResizeFinished
    );
    connect(ui->cells->verticalHeader(), &QHeaderView::sectionResized, this, &SheetView::rowResized);

    connect(delegate, &SpreadsheetDelegate::finishedWithKey, this, &SheetView::editingFinishedWithKey);
    connect(ui->cellContent, &ExpressionLineEdit::returnPressed, this, [this]() {
        confirmContentChanged(ui->cellContent->text());
    });
    connect(ui->cellAlias, &ExpressionLineEdit::editingFinished, this, [this]() {
        confirmAliasChanged(ui->cellAlias->text());
    });
    connect(ui->cellAlias, &LineEdit::textEdited, this, &SheetView::aliasChanged);

    // NOLINTBEGIN
    activateViewConnection = Gui::Application::Instance->signalActivateView.connect(
        [this](const Gui::MDIView* view) { slotActivateView(view); }
    );
    columnWidthChangedConnection = sheet->columnWidthChanged.connect(
        std::bind(&SheetView::resizeColumn, this, sp::_1, sp::_2)
    );
    rowHeightChangedConnection = sheet->rowHeightChanged.connect(
        std::bind(&SheetView::resizeRow, this, sp::_1, sp::_2)
    );
    // NOLINTEND

    connect(model, &QAbstractItemModel::dataChanged, this, &SheetView::modelUpdated);

    QPalette palette = ui->cells->palette();
    palette.setColor(QPalette::Base, QColor(255, 255, 255));
    palette.setColor(QPalette::AlternateBase, QColor(242, 242, 242));
    palette.setColor(QPalette::Text, QColor(0, 0, 0));
    ui->cells->setPalette(palette);
    // Cells with their own background color keep it
    ui->cells->setAlternatingRowColors(SheetParameter::instance()->getAlternatingRowColors());

    // Set document object to create auto completer
    ui->cellContent->setDocumentObject(sheet);
    // An alias is a new name, not an expression: don't offer user parameters there.
    ui->cellAlias->setUserParameters(false);
    ui->cellAlias->setDocumentObject(sheet);

    ui->cellContent->setPrefix('=');
    // Clicking cells while a formula is typed in the formula bar inserts their address
    ui->cells->setFormulaBar(ui->cellContent);
}

SheetView::~SheetView()
{
    Gui::Application::Instance->detachView(this);
    delete ui;
    delete model;
    delete delegate;
}

bool SheetView::onMsg(const char* pMsg)
{
    if (strcmp("Undo", pMsg) == 0) {
        getGuiDocument()->undo(1);
        App::Document* doc = getAppDocument();
        if (doc) {
            doc->recompute();
        }
        return true;
    }
    else if (strcmp("Redo", pMsg) == 0) {
        getGuiDocument()->redo(1);
        App::Document* doc = getAppDocument();
        if (doc) {
            doc->recompute();
        }
        return true;
    }
    else if (strcmp("Save", pMsg) == 0) {
        getGuiDocument()->save();
        return true;
    }
    else if (strcmp("SaveAs", pMsg) == 0) {
        getGuiDocument()->saveAs();
        return true;
    }
    else if (strcmp("Std_Delete", pMsg) == 0) {
        std::vector<Range> ranges = selectedRanges();
        if (sheet->hasCell(ranges)) {
            sheet->getDocument()->openTransaction(QT_TRANSLATE_NOOP("Command", "Clear Cells"));
            std::vector<Range>::const_iterator i = ranges.begin();
            for (; i != ranges.end(); ++i) {
                FCMD_OBJ_CMD(sheet, "clear('" << i->rangeString() << "')");
            }
            sheet->getDocument()->commitTransaction();
            Gui::Command::doCommand(Gui::Command::Doc, "App.ActiveDocument.recompute()");
        }
        return true;
    }
    else if (strcmp("Cut", pMsg) == 0) {
        ui->cells->cutSelection();
        return true;
    }
    else if (strcmp("Copy", pMsg) == 0) {
        if (!ui->cells->selectionModel()->hasSelection()) {
            // no cells: let Std_Copy copy the selected objects instead
            return false;
        }
        ui->cells->copySelection();
        return true;
    }
    else if (strcmp("Paste", pMsg) == 0) {
        ui->cells->pasteClipboard();
        return true;
    }
    else if (strcmp("SelectAll", pMsg) == 0) {
        ui->cells->selectAll();
        return true;
    }
    else {
        return false;
    }
}

bool SheetView::onHasMsg(const char* pMsg) const
{
    if (strcmp("Undo", pMsg) == 0) {
        App::Document* doc = getAppDocument();
        return doc && doc->getAvailableUndos() > 0;
    }
    if (strcmp("Redo", pMsg) == 0) {
        App::Document* doc = getAppDocument();
        return doc && doc->getAvailableRedos() > 0;
    }
    if (strcmp("Save", pMsg) == 0) {
        return true;
    }
    if (strcmp("SaveAs", pMsg) == 0) {
        return true;
    }
    if (strcmp("Cut", pMsg) == 0 || strcmp("Copy", pMsg) == 0 || strcmp("Std_Delete", pMsg) == 0) {
        // only act on cells when some are selected
        return ui->cells->selectionModel()->hasSelection();
    }
    if (strcmp("Paste", pMsg) == 0) {
        return true;
    }
    if (strcmp("SelectAll", pMsg) == 0) {
        return true;
    }
    if (strcmp(pMsg, "Print") == 0) {
        return true;
    }
    if (strcmp(pMsg, "PrintPreview") == 0) {
        return true;
    }
    if (strcmp(pMsg, "PrintPdf") == 0) {
        return true;
    }

    return false;
}

/**
 * Shows the printer dialog.
 */
void SheetView::print()
{
    QPrinter printer(QPrinter::ScreenResolution);
    printer.setPageOrientation(QPageLayout::Landscape);
    printer.setFullPage(true);
    QPrintDialog dlg(&printer, this);
    if (dlg.exec() == QDialog::Accepted) {
        print(&printer);
    }
}

void SheetView::printPreview()
{
    QPrinter printer(QPrinter::ScreenResolution);
    printer.setPageOrientation(QPageLayout::Landscape);
    QPrintPreviewDialog dlg(&printer, this);
    connect(&dlg, &QPrintPreviewDialog::paintRequested, this, qOverload<QPrinter*>(&SheetView::print));
    dlg.exec();
}

void SheetView::print(QPrinter* printer)
{
#if 0
    ui->cells->render(printer);
#endif
    std::unique_ptr<QTextDocument> document = std::make_unique<QTextDocument>();
    document->setHtml(ui->cells->toHtml());
    document->print(printer);
}

/**
 * Prints the document into a Pdf file.
 */
void SheetView::printPdf()
{
    QString filename = FileDialog::getSaveFileName(
        this,
        tr("Export PDF"),
        QString(),
        FileDialog::FilterList {{QStringLiteral("PDF"), {"*.pdf"}}}
    );
    if (!filename.isEmpty()) {
        QPrinter printer(QPrinter::ScreenResolution);
        // setPdfVersion sets the printed PDF Version to what is chosen in
        // Preferences/Import-Export/PDF more details under:
        // https://www.kdab.com/creating-pdfa-documents-qt/
        printer.setPdfVersion(Gui::Dialog::DlgSettingsPDF::evaluatePDFVersion());
        printer.setPageOrientation(QPageLayout::Landscape);
        printer.setOutputFormat(QPrinter::PdfFormat);
        printer.setOutputFileName(filename);
        printer.setCreator(QString::fromStdString(App::Application::getNameWithVersion()));
        print(&printer);
    }
}

void SheetView::setCurrentCell(QString str)
{
    Q_UNUSED(str);
    updateContentLine();
    updateAliasLine();
}

void SheetView::updateContentLine()
{
    QModelIndex i = ui->cells->currentIndex();

    if (i.isValid()) {
        std::string str;
        if (const auto* cell = sheet->getCell(CellAddress(i.row(), i.column()))) {
            (void)cell->getStringContent(str);
        }
        ui->cellContent->setText(QString::fromUtf8(str.c_str()));
        ui->cellContent->setEnabled(true);

        // Update completer model; for the time being, we do this by setting the document object of
        // the input line.
        ui->cellContent->setDocumentObject(sheet);
    }
}

void SheetView::updateAliasLine()
{
    QModelIndex i = ui->cells->currentIndex();

    if (i.isValid()) {
        std::string str;
        if (const auto* cell = sheet->getCell(CellAddress(i.row(), i.column()))) {
            (void)cell->getAlias(str);
        }
        ui->cellAlias->setText(QString::fromUtf8(str.c_str()));
        ui->cellAlias->setEnabled(true);

        // Update completer model; for the time being, we do this by setting the document object of
        // the input line.
        ui->cellAlias->setDocumentObject(sheet);
    }
}

void SheetView::columnResizeFinished()
{
    if (newColumnSizes.empty()) {
        return;
    }

    blockSignals(true);
    for (auto& v : newColumnSizes) {
        sheet->setColumnWidth(v.first, v.second);
    }
    blockSignals(false);
    newColumnSizes.clear();
}

void SheetView::rowResizeFinished()
{
    if (newRowSizes.empty()) {
        return;
    }

    blockSignals(true);
    for (auto& v : newRowSizes) {
        sheet->setRowHeight(v.first, v.second);
    }
    blockSignals(false);
    newRowSizes.clear();
}

void SheetView::modelUpdated(const QModelIndex& topLeft, const QModelIndex& bottomRight)
{
    const QModelIndex& current = ui->cells->currentIndex();

    if (current < topLeft || bottomRight < current) {
        return;
    }

    updateContentLine();
    updateAliasLine();
}

void SheetView::columnResized(int col, int oldSize, int newSize)
{
    Q_UNUSED(oldSize);
    newColumnSizes[col] = newSize;
}

void SheetView::rowResized(int row, int oldSize, int newSize)
{
    Q_UNUSED(oldSize);
    newRowSizes[row] = newSize;
}

void SheetView::resizeColumn(int col, int newSize)
{
    if (ui->cells->horizontalHeader()->sectionSize(col) != newSize) {
        ui->cells->setColumnWidth(col, newSize);
    }
}

void SheetView::resizeRow(int col, int newSize)
{
    if (ui->cells->verticalHeader()->sectionSize(col) != newSize) {
        ui->cells->setRowHeight(col, newSize);
    }
}

void SheetView::editingFinishedWithKey(int key, Qt::KeyboardModifiers modifiers)
{
    QModelIndex i = ui->cells->currentIndex();

    if (i.isValid()) {
        ui->cells->finishEditWithMove(key, modifiers);
    }
}

void SheetView::confirmAliasChanged(const QString& text)
{
    bool aliasOkay = true;

    ui->cellAlias->setDocumentObject(sheet);
    if (text.length() != 0 && !sheet->isValidAlias(text.toStdString())) {
        aliasOkay = false;
    }

    QModelIndex i = ui->cells->currentIndex();
    if (const auto* cell = sheet->getNewCell(CellAddress(i.row(), i.column()))) {
        if (!aliasOkay) {
            // do not show error message if failure to set new alias is because it is already the
            // same string
            std::string current_alias;
            (void)cell->getAlias(current_alias);
            if (text != QString::fromUtf8(current_alias.c_str())) {
                Base::Console().error("Unable to set alias: {}\n", text.toStdString());
            }
        }
        else {
            std::string address = CellAddress(i.row(), i.column()).toString();
            Gui::cmdAppObjectArgs(sheet, "setAlias('%s', '%s')", address, text.toStdString());
            Gui::cmdAppDocument(sheet->getDocument(), "recompute()");
            ui->cells->setFocus();
        }
    }
}


void SheetView::confirmContentChanged(const QString& text)
{
    QModelIndex i = ui->cells->currentIndex();
    ui->cells->model()->setData(i, QVariant(text), Qt::EditRole);
    ui->cells->setFocus();
}

void SheetView::aliasChanged(const QString& text)
{
    // check live the input and highlight if the user input invalid characters

    bool aliasOk = true;
    static auto originalStylesheet = ui->cellAlias->styleSheet();
    QString warningColor;
    if (qApp->styleSheet().contains(QLatin1String("dark"), Qt::CaseInsensitive)) {
        warningColor = QLatin1String("rgb(255,90,90)");  // Light red for dark mode
    }
    else {
        warningColor = QLatin1String("rgb(200,0,0)");  // Dark red for light mode
    }

    if (!text.isEmpty() && !sheet->isValidAlias(text.toStdString())) {
        aliasOk = false;
    }

    if (!aliasOk) {
        // change tooltip and make text color red
        ui->cellAlias->setToolTip(QObject::tr("Alias contains invalid characters!"));
        ui->cellAlias->setStyleSheet(QLatin1String("color:") + warningColor);
    }
    else {
        // go back to normal
        ui->cellAlias->setToolTip(
            QObject::tr(
                "Refer to cell by alias, for example\nSpreadsheet.my_alias_name instead of "
                "Spreadsheet.B1"
            )
        );
        ui->cellAlias->setStyleSheet(originalStylesheet);
    }
}

void SheetView::currentChanged(const QModelIndex& current, const QModelIndex& previous)
{
    Q_UNUSED(current);
    Q_UNUSED(previous);
    updateContentLine();
    updateAliasLine();
}

/**
 * Show the count, sum, average, minimum and maximum of the numeric cells of a
 * multi-cell selection in the status bar, like other spreadsheets do.
 * Quantities are summed only when they all have the same unit.
 */

void SheetView::updateSelectionSummary()
{
    const std::vector<Range> ranges = selectedRanges();
    long long selectedSize = 0;
    for (const auto& range : ranges) {
        selectedSize += range.size();
    }

    int count = 0;
    int numbers = 0;
    double sum = 0.0;
    double minimum = 0.0;
    double maximum = 0.0;
    Base::Unit unit;
    bool sameUnit = true;

    auto addCell = [&](CellAddress address) {
        auto* prop = sheet->getPropertyByName(
            address.toString(CellAddress::Cell::ShowRowColumn).c_str()
        );
        if (!prop) {
            return;
        }
        ++count;
        double value = 0.0;
        Base::Unit cellUnit;
        if (auto* quantity = freecad_cast<App::PropertyQuantity*>(prop)) {
            value = quantity->getValue();
            cellUnit = quantity->getUnit();
        }
        else if (auto* number = freecad_cast<App::PropertyFloat*>(prop)) {
            value = number->getValue();
        }
        else if (auto* integer = freecad_cast<App::PropertyInteger*>(prop)) {
            value = static_cast<double>(integer->getValue());
        }
        else {
            return;
        }
        if (numbers == 0) {
            unit = cellUnit;
            minimum = value;
            maximum = value;
        }
        else {
            sameUnit = sameUnit && cellUnit == unit;
            minimum = std::min(minimum, value);
            maximum = std::max(maximum, value);
        }
        sum += value;
        ++numbers;
    };

    auto inSelection = [&ranges](CellAddress address) {
        return std::any_of(ranges.begin(), ranges.end(), [&address](const Range& range) {
            return address.row() >= range.from().row() && address.row() <= range.to().row()
                && address.col() >= range.from().col() && address.col() <= range.to().col();
        });
    };

    if (selectedSize > 1) {
        // Small selections are scanned cell by cell, large ones (whole rows
        // or columns) through the cells that have contents.
        constexpr long long maxScannedCells = 4096;
        if (selectedSize <= maxScannedCells) {
            for (auto range : ranges) {
                do {
                    addCell(*range);
                } while (range.next());
            }
        }
        else {
            for (const auto& address : sheet->getCells()->getNonEmptyCells()) {
                if (inSelection(address)) {
                    addCell(address);
                }
            }
        }
    }

    QString message;
    if (count > 1) {
        message = tr("Count: %1").arg(count);
        if (numbers > 0 && sameUnit) {
            auto format = [&unit](double value) {
                return QString::fromStdString(Base::Quantity(value, unit).getUserString());
            };
            message += QStringLiteral("    ")
                + tr("Sum: %1    Average: %2    Min: %3    Max: %4")
                      .arg(format(sum), format(sum / numbers), format(minimum), format(maximum));
        }
    }

    if (!message.isEmpty()) {
        Gui::getMainWindow()->showMessage(message);
        selectionSummaryShown = true;
    }
    else if (selectionSummaryShown) {
        Gui::getMainWindow()->showMessage(QString());
        selectionSummaryShown = false;
    }
}

void SheetView::clearSelectionSummary()
{
    if (selectionSummaryShown && Gui::getMainWindow()) {
        Gui::getMainWindow()->showMessage(QString());
        selectionSummaryShown = false;
    }
}

void SheetView::slotActivateView(const Gui::MDIView* view)
{
    // The status bar is shared: the summary belongs to the active view only
    if (view != this) {
        clearSelectionSummary();
    }
    else {
        // Queued: the sheet that was active before may be told only after this one
        QTimer::singleShot(0, this, &SheetView::updateSelectionSummary);
    }
}

void SheetView::hideEvent(QHideEvent* event)
{
    // The view is closed. One that is only behind another tab is not hidden.
    clearSelectionSummary();
    MDIView::hideEvent(event);
}

void SheetView::updateCell(const App::Property* prop)
{
    try {
        if (prop == &sheet->Label) {
            QString cap = QString::fromUtf8(sheet->Label.getValue());
            setWindowTitle(cap);
        }
        CellAddress address;

        if (!sheet->getCellAddress(prop, address)) {
            return;
        }

        if (currentIndex().row() == address.row() && currentIndex().column() == address.col()) {
            updateContentLine();
            updateAliasLine();
        }
    }
    catch (...) {
        // Property is not a cell
        return;
    }
}

std::vector<Range> SheetView::selectedRanges() const
{
    return ui->cells->selectedRanges();
}

QModelIndexList SheetView::selectedIndexes() const
{
    return ui->cells->selectionModel()->selectedIndexes();
}

QModelIndexList SheetView::selectedIndexesRaw() const
{
    return ui->cells->selectedIndexesRaw();
}

void SpreadsheetGui::SheetView::select(App::CellAddress cell, QItemSelectionModel::SelectionFlags flags)
{
    ui->cells->selectionModel()->select(model->index(cell.row(), cell.col()), flags);
}

void SpreadsheetGui::SheetView::select(
    App::CellAddress topLeft,
    App::CellAddress bottomRight,
    QItemSelectionModel::SelectionFlags flags
)
{
    ui->cells->selectionModel()->select(
        QItemSelection(
            model->index(topLeft.row(), topLeft.col()),
            model->index(bottomRight.row(), bottomRight.col())
        ),
        flags
    );
}

void SheetView::deleteSelection()
{
    ui->cells->deleteSelection();
}

void SheetView::fillDown()
{
    ui->cells->fillDown();
}

void SheetView::fillRight()
{
    ui->cells->fillRight();
}

QModelIndex SheetView::currentIndex() const
{
    return ui->cells->currentIndex();
}

void SpreadsheetGui::SheetView::setCurrentIndex(App::CellAddress cell) const
{
    ui->cells->setCurrentIndex(model->index(cell.row(), cell.col()));
}

PyObject* SheetView::getPyObject()
{
    if (!pythonObject) {
        pythonObject = new SheetViewPy(this);
    }

    Py_INCREF(pythonObject);
    return pythonObject;
}

void SheetView::deleteSelf()
{
    Gui::MDIView::deleteSelf();
}

// ----------------------------------------------------------

void SheetViewPy::init_type()
{
    behaviors().name("SheetViewPy");
    behaviors().doc("Python binding class for the Sheet view class");
    // you must have overwritten the virtual functions
    behaviors().supportRepr();
    behaviors().supportGetattr();
    behaviors().supportSetattr();

    add_varargs_method(
        "selectedRanges",
        &SheetViewPy::selectedRanges,
        "selectedRanges(): Get a list of all selected ranges"
    );
    add_varargs_method(
        "selectedCells",
        &SheetViewPy::selectedCells,
        "selectedCells(): Get a list of all selected cells"
    );
    add_varargs_method(
        "select",
        &SheetViewPy::select,
        "select(cell,flags): Select (or deselect) the given cell, applying "
        "QItemSelectionModel.SelectionFlags\nselect(topLeft,bottomRight,flags): Select (or "
        "deselect) the given range, applying QItemSelectionModel.SelectionFlags"
    );
    add_varargs_method(
        "currentIndex",
        &SheetViewPy::currentIndex,
        "currentIndex(): Get the current index"
    );
    add_varargs_method(
        "setCurrentIndex",
        &SheetViewPy::setCurrentIndex,
        "setCurrentIndex(cell): Set the current index to the named cell (e.g. 'A1')"
    );

    add_varargs_method("getSheet", &SheetViewPy::getSheet, "getSheet()");
    add_varargs_method("cast_to_base", &SheetViewPy::cast_to_base, "cast_to_base() cast to MDIView class");
    behaviors().readyType();
}

SheetViewPy::SheetViewPy(SheetView* mdi)
    : base(mdi)
{}

SheetViewPy::~SheetViewPy() = default;

Py::Object SheetViewPy::repr()
{
    if (!getSheetViewPtr()) {
        throw Py::RuntimeError("Cannot print representation of deleted object");
    }

    return Py::String("SheetView");
}

// Since with PyCXX it's not possible to make a sub-class of MDIViewPy
// a trick is to use MDIViewPy as class member and override getattr() to
// join the attributes of both classes. This way all methods of MDIViewPy
// appear for SheetViewPy, too.
Py::Object SheetViewPy::getattr(const char* attr)
{
    if (!getSheetViewPtr()) {
        std::ostringstream s_out;
        s_out << "Cannot access attribute '" << attr << "' of deleted object";
        throw Py::RuntimeError(s_out.str());
    }
    std::string name(attr);
    if (name == "__dict__" || name == "__class__") {
        Py::Dict dict_self(BaseType::getattr("__dict__"));
        Py::Dict dict_base(base.getattr("__dict__"));
        for (const auto& it : dict_base) {
            dict_self.setItem(it.first, it.second);
        }
        return dict_self;
    }

    try {
        return BaseType::getattr(attr);
    }
    catch (Py::AttributeError& e) {
        e.clear();
        return base.getattr(attr);
    }
}

SheetView* SheetViewPy::getSheetViewPtr()
{
    return qobject_cast<SheetView*>(base.getMDIViewPtr());
}

Py::Object SheetViewPy::getSheet(const Py::Tuple& args)
{
    if (!PyArg_ParseTuple(args.ptr(), "")) {
        throw Py::Exception();
    }
    return Py::asObject(new Spreadsheet::SheetPy(getSheetViewPtr()->getSheet()));
}

Py::Object SheetViewPy::cast_to_base(const Py::Tuple&)
{
    return Gui::MDIViewPy::create(base.getMDIViewPtr());
}

Py::Object SheetViewPy::selectedRanges(const Py::Tuple& args)
{
    if (!PyArg_ParseTuple(args.ptr(), "")) {
        throw Py::Exception();
    }
    SheetView* sheetView = getSheetViewPtr();
    std::vector<App::Range> ranges = sheetView->selectedRanges();
    Py::List list;
    for (const auto& range : ranges) {
        list.append(Py::String(range.rangeString()));
    }

    return list;
}

Py::Object SheetViewPy::selectedCells(const Py::Tuple& args)
{
    if (!PyArg_ParseTuple(args.ptr(), "")) {
        throw Py::Exception();
    }
    SheetView* sheetView = getSheetViewPtr();
    QModelIndexList cells = sheetView->selectedIndexes();
    Py::List list;
    for (const auto& cell : cells) {
        list.append(Py::String(App::CellAddress(cell.row(), cell.column()).toString()));
    }

    return list;
}

Py::Object SheetViewPy::select(const Py::Tuple& _args)
{
    SheetView* sheetView = getSheetViewPtr();

    Py::Sequence args(_args.ptr());

    const char* cell;
    const char* topLeft;
    const char* bottomRight;
    int flags = 0;
    if (args.size() == 2 && PyArg_ParseTuple(_args.ptr(), "si", &cell, &flags)) {
        sheetView->select(
            App::CellAddress(cell),
            static_cast<QItemSelectionModel::SelectionFlags>(flags)
        );
    }
    else if (args.size() == 3 && PyArg_ParseTuple(_args.ptr(), "ssi", &topLeft, &bottomRight, &flags)) {
        sheetView->select(
            App::CellAddress(topLeft),
            App::CellAddress(bottomRight),
            static_cast<QItemSelectionModel::SelectionFlags>(flags)
        );
    }
    else {
        if (args.size() == 2) {
            throw Base::TypeError(
                "Expects the arguments to be a cell name (e.g. 'A1') and "
                "QItemSelectionModel.SelectionFlags"
            );
        }
        else if (args.size() == 3) {
            throw Base::TypeError(
                "Expects the arguments to be a cell name (e.g. 'A1'), a second "
                "cell name (e.g. 'B5'), and QItemSelectionModel.SelectionFlags"
            );
        }
        else {
            throw Base::TypeError(
                "Wrong arguments to select: specify either a cell, or two cells "
                "(for a range), and QItemSelectionModel.SelectionFlags"
            );
        }
    }
    return Py::None();
}

Py::Object SheetViewPy::currentIndex(const Py::Tuple& args)
{
    if (!PyArg_ParseTuple(args.ptr(), "")) {
        throw Py::Exception();
    }
    SheetView* sheetView = getSheetViewPtr();
    auto index = sheetView->currentIndex();
    Py::String str(App::CellAddress(index.row(), index.column()).toString());
    return str;
}

Py::Object SheetViewPy::setCurrentIndex(const Py::Tuple& args)
{
    SheetView* sheetView = getSheetViewPtr();

    const char* cell;
    if (PyArg_ParseTuple(args.ptr(), "s", &cell)) {
        sheetView->setCurrentIndex(App::CellAddress(cell));
    }
    return Py::None();
}


#include "moc_SpreadsheetView.cpp"

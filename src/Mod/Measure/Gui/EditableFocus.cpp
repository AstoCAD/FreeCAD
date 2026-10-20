// SPDX-License-Identifier: LGPL-2.1-or-later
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

#include "EditableFocus.h"

#include <QAbstractSpinBox>
#include <QApplication>
#include <QComboBox>
#include <QGraphicsItem>
#include <QGraphicsProxyWidget>
#include <QGraphicsScene>
#include <QGraphicsView>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QTextEdit>
#include <QWidget>

namespace MeasureGui
{

bool isEditableWidget(QWidget* widget)
{
    for (; widget; widget = widget->parentWidget()) {
        if (auto lineEdit = qobject_cast<QLineEdit*>(widget)) {
            return !lineEdit->isReadOnly();
        }
        if (auto spinBox = qobject_cast<QAbstractSpinBox*>(widget)) {
            return !spinBox->isReadOnly();
        }
        if (auto textEdit = qobject_cast<QTextEdit*>(widget)) {
            return !textEdit->isReadOnly();
        }
        if (auto plainTextEdit = qobject_cast<QPlainTextEdit*>(widget)) {
            return !plainTextEdit->isReadOnly();
        }
        if (auto comboBox = qobject_cast<QComboBox*>(widget)) {
            return comboBox->isEditable();
        }
    }
    return false;
}

bool hasEditableFocus()
{
    QWidget* focusWidget = QApplication::focusWidget();
    if (isEditableWidget(focusWidget)) {
        return true;
    }

    // A proxy editor keeps keyboard focus on its containing graphics view.
    for (QWidget* widget = focusWidget; widget; widget = widget->parentWidget()) {
        auto view = qobject_cast<QGraphicsView*>(widget);
        if (!view || !view->scene()) {
            continue;
        }
        for (auto item = view->scene()->focusItem(); item; item = item->parentItem()) {
            if (auto proxy = qgraphicsitem_cast<QGraphicsProxyWidget*>(item)) {
                QWidget* embeddedWidget = proxy->widget();
                return embeddedWidget
                    && (isEditableWidget(embeddedWidget)
                        || isEditableWidget(embeddedWidget->focusWidget()));
            }
        }
    }
    return false;
}

}  // namespace MeasureGui

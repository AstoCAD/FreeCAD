# SPDX-License-Identifier: LGPL-2.1-or-later

"""Shared Stair Designer task-panel widgets and editors."""

import time

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui

translate = FreeCAD.Qt.translate

# The wheel goes on scrolling a panel until it rests this long, in seconds.
_SCROLL_REST = 0.5


class _TaskForm(QtGui.QWidget):
    """The outer widget of a Stair Designer form.

    A value typed in the panel applies once validated, by Enter among
    others: the editor takes Enter for that and passes it on to its parents
    (Qt's spin boxes do), up to the task view, which would take it for OK
    and close the panel, rebuilding the changes Auto update left waiting.
    Enter stops here. With Ctrl, or another modifier, it goes on: the
    keyboard still reaches OK.

    A wheel event no widget took reaches the form on its way to the area
    that scrolls it, which tells when the panel is being scrolled.
    """

    _last_scroll = None

    @classmethod
    def scrolling(cls):
        """Tell whether the wheel is scrolling the panel."""

        last = _TaskForm._last_scroll
        return last is not None and time.monotonic() - last < _SCROLL_REST

    def wheelEvent(self, event):
        _TaskForm._last_scroll = time.monotonic()
        event.ignore()

    def keyPressEvent(self, event):
        modifiers = event.modifiers() & ~QtCore.Qt.KeypadModifier
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and not modifiers:
            event.accept()
            return
        super().keyPressEvent(event)


def _load_task_form(resource, owner, widget_names):
    """Load a Designer form with an explicit, Python-owned outer widget.

    ``PySideUic.loadUi()`` ignores its nominal ``base`` argument in FreeCAD's
    implementation. Use ``UiLoader.load()`` directly so the loaded root is
    created with *form* as its Qt and Shiboken parent from the beginning.
    """

    form = _TaskForm()
    content = FreeCADGui.UiLoader().load(resource, form)
    if content is None:
        raise RuntimeError(f"Cannot load task form {resource}")
    layout = QtGui.QVBoxLayout(form)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    layout.addWidget(content)
    form.setWindowTitle(content.windowTitle())
    form.ui = content
    for spin in content.findChildren(QtGui.QAbstractSpinBox):
        _ScrollGuard(spin)
    owner.__dict__.setdefault("_ui_forms", []).append((form, content))
    for name in widget_names:
        setattr(owner, name, getattr(content, name))
    return form


class _ScrollGuard(QtCore.QObject):
    """Keep a number having the focus from changing as the panel scrolls.

    As in the rest of the program, the wheel turned over a number changes
    it only when it has the focus. One scrolled under the pointer is
    passed over all the same, until the wheel rests.
    """

    def __init__(self, spin):
        super().__init__(spin)
        spin.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QtCore.QEvent.Wheel and _TaskForm.scrolling():
            event.ignore()
            return True
        return False


def _value(quantity):
    return float(quantity.Value) if hasattr(quantity, "Value") else float(quantity)


def _length_spin(value=0.0, minimum=0.0, maximum=1000000.0):
    spin = QtGui.QDoubleSpinBox()
    spin.setDecimals(2)
    spin.setRange(minimum, maximum)
    spin.setSuffix(" mm")
    spin.setValue(value)
    _ScrollGuard(spin)
    return spin


def _float_spin(value=0.0, minimum=0.0, maximum=1000.0, decimals=3):
    spin = QtGui.QDoubleSpinBox()
    spin.setDecimals(decimals)
    spin.setRange(minimum, maximum)
    spin.setValue(value)
    return spin


def _percent_spin(value=50):
    spin = QtGui.QSpinBox()
    spin.setRange(0, 100)
    spin.setSuffix(" %")
    spin.setValue(int(round(_value(value))))
    return spin


class _ItemEditorGuard(QtCore.QObject):
    """Keep a view's embedded editors from reacting to passing input.

    The wheel over an unfocused editor scrolls what holds it, the view or
    the panel, instead of changing its value; so it does over a focused one
    while it is scrolling the panel. Typed keys that an editor
    leaves unused reach the view, whose type-to-search would move its
    current row.
    """

    NAME = "stair_designer_item_editor_guard"

    def __init__(self, view):
        super().__init__(view)
        self.setObjectName(self.NAME)
        self._view = view

    def eventFilter(self, watched, event):
        if watched is self._view:
            if (
                event.type() == QtCore.QEvent.KeyPress
                and event.text().isprintable()
                and event.text()
                and not event.modifiers()
                & (QtCore.Qt.ControlModifier | QtCore.Qt.AltModifier)
            ):
                return True
            return False
        if event.type() == QtCore.QEvent.Wheel and (
            not watched.hasFocus() or _TaskForm.scrolling()
        ):
            # Ignored, the event goes on to the editor's parents. Sent on
            # to the view instead, it would stop there: Qt passes on only
            # the events the system sent.
            event.ignore()
            return True
        return False


def _prepare_item_editor(view, widget):
    """Prepare ``widget`` to be embedded in the item ``view``: an editor,
    or a row of them from ``_editor_row``.

    The editor only takes focus when clicked or tabbed to, and a typed value
    applies once validated (Enter, Tab, focus out): every value rebuilds the
    stair, and the intermediate values of a number being typed are not meant.
    """

    guard = view.findChild(QtCore.QObject, _ItemEditorGuard.NAME)
    if guard is None:
        guard = _ItemEditorGuard(view)
        view.installEventFilter(guard)
    if widget.property(_EDITOR_ROW):
        editors = widget.findChildren(QtGui.QAbstractSpinBox) + widget.findChildren(
            QtGui.QComboBox
        )
    else:
        editors = [widget]
    for editor in editors:
        editor.setFocusPolicy(QtCore.Qt.StrongFocus)
        editor.installEventFilter(guard)
        if isinstance(editor, QtGui.QAbstractSpinBox):
            editor.setKeyboardTracking(False)


_EDITOR_ROW = "stair_designer_editor_row"


def _editor_row(*widgets):
    """Return a widget laying ``widgets`` out in a row, for one row of an
    item view."""

    row = QtGui.QWidget()
    row.setProperty(_EDITOR_ROW, True)
    layout = QtGui.QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        layout.addWidget(widget)
    return row


class _EditorRowDelegate(QtGui.QStyledItemDelegate):
    """Draws a tree's rows as the captions of their editors.

    A caption is never drawn selected, current or under the mouse: the
    themes draw a row under the mouse as a selected one, which made the
    rows light up as the mouse passed. Each row leaves ``PADDING`` pixels
    around its editor.
    """

    PADDING = 2

    def paint(self, painter, option, index):
        option = QtGui.QStyleOptionViewItem(option)
        option.state &= ~(
            QtGui.QStyle.State_Selected
            | QtGui.QStyle.State_MouseOver
            | QtGui.QStyle.State_HasFocus
        )
        super().paint(painter, option, index)

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        editor = self.parent().indexWidget(index)
        if editor is not None:
            hint.setHeight(max(hint.height(), editor.sizeHint().height() + 2 * self.PADDING))
        return hint

    def updateEditorGeometry(self, editor, option, index):
        pad = self.PADDING
        editor.setGeometry(option.rect.adjusted(pad, pad, -pad, -pad))


class _GroupTreeWidget(QtGui.QTreeWidget):
    """A tree of labelled editors in groups, of which a ``_GroupTabBar``
    shows one: as tall as the group's rows, without scrolling."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.header().setSectionResizeMode(0, QtGui.QHeaderView.ResizeToContents)
        self.header().setSectionResizeMode(1, QtGui.QHeaderView.Stretch)
        self.setItemDelegate(_EditorRowDelegate(self))
        # The rows are captions: nothing to select.
        self.setSelectionMode(QtGui.QAbstractItemView.NoSelection)
        # A view takes the focus from the wheel by default, from an editor
        # being typed in as the panel scrolls past.
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setSizeAdjustPolicy(QtGui.QAbstractScrollArea.AdjustToContents)
        self.setSizePolicy(QtGui.QSizePolicy.Expanding, QtGui.QSizePolicy.Fixed)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)

    @classmethod
    def replacing(cls, tree, layout, *args):
        """Return a new tree put in the place of ``tree`` in ``layout``,
        with its name and tooltip; ``tree`` is deleted."""

        new_tree = cls(*args)
        new_tree.setObjectName(tree.objectName())
        new_tree.setToolTip(tree.toolTip())
        layout.replaceWidget(tree, new_tree)
        tree.hide()
        tree.deleteLater()
        return new_tree

    def minimumSizeHint(self):
        # A scroll area's would keep a few rows about 70 pixels high.
        hint = super().minimumSizeHint()
        return QtCore.QSize(hint.width(), 0)

    def setItemWidget(self, item, column, widget):
        _prepare_item_editor(self, widget)
        super().setItemWidget(item, column, widget)


class _FlightTreeWidget(_GroupTreeWidget):
    """Flight tree that owns and consumes its Delete-key action."""

    def __init__(self, delete_callback, parent=None):
        super().__init__(parent)
        self._delete_callback = delete_callback

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_Delete:
            self._delete_callback()
            event.accept()
            return
        super().keyPressEvent(event)


class _GroupTabBar(QtGui.QTabBar):
    """Tabs over a ``_GroupTreeWidget``: one tab for each top-level item.

    The tree lists the rows of the current tab's item only. The first
    ``fixed_groups`` items, as an "All" item, are always there. With a
    ``close_tooltip``, the others each have a close button while there are
    several; ``tabCloseRequested`` gives the tab's index. With an
    ``add_tooltip``, a last tab, marked with a plus, asks for a new group.
    That tab works as a button and is never the current tab.
    """

    addRequested = QtCore.Signal()

    def __init__(self, tree, close_tooltip=None, add_tooltip=None, parent=None):
        super().__init__(parent)
        self._tree = tree
        self._add_tooltip = add_tooltip
        self._close_tooltip = close_tooltip
        self._shown = 0
        self.fixed_groups = 0
        self.setExpanding(False)
        self.setDrawBase(False)
        self.setUsesScrollButtons(True)
        self.setTabsClosable(close_tooltip is not None)
        self.currentChanged.connect(self._show_group)

    def refresh(self, current=None, fixed_groups=None):
        """Make the tabs of the tree's top-level items again and show the
        group at ``current``, or without it the one that was shown."""

        if fixed_groups is not None:
            self.fixed_groups = fixed_groups
        if current is None:
            current = self._shown
        groups = self._tree.topLevelItemCount()
        closable = groups - self.fixed_groups > 1
        blocked = self.blockSignals(True)
        try:
            while self.count():
                self.removeTab(0)
            for row in range(groups):
                self.addTab(self._tree.topLevelItem(row).text(0))
            if self._add_tooltip is not None:
                add = self.addTab(QtGui.QIcon(":/icons/list-add.svg"), "")
                self.setTabToolTip(add, self._add_tooltip)
            for index in range(self.count()):
                for side in (QtGui.QTabBar.LeftSide, QtGui.QTabBar.RightSide):
                    button = self.tabButton(index, side)
                    if button is None:
                        continue
                    if closable and self.fixed_groups <= index < groups:
                        button.setToolTip(self._close_tooltip)
                    else:
                        # The fixed groups and the last group stay.
                        self.setTabButton(index, side, None)
            self.setCurrentIndex(max(0, min(current, groups - 1)))
        finally:
            self.blockSignals(blocked)
        self._show_group(self.currentIndex())

    def _is_add_tab(self, index):
        return self._add_tooltip is not None and index >= 0 and index == self.count() - 1

    def _show_group(self, index):
        if self._is_add_tab(index):
            # Reached with the keyboard: it only adds when pressed.
            blocked = self.blockSignals(True)
            self.setCurrentIndex(self._shown)
            self.blockSignals(blocked)
            return
        self._shown = index
        self._tree.setRootIndex(self._tree.model().index(index, 0))

    def mousePressEvent(self, event):
        if self._is_add_tab(self.tabAt(event.pos())):
            if event.button() == QtCore.Qt.LeftButton:
                self.addRequested.emit()
            return
        super().mousePressEvent(event)

    def wheelEvent(self, event):
        # The wheel scrolls the panel instead of changing the tab.
        event.ignore()


def _tabs_over_tree(tabs, tree, layout=None):
    """Return a widget holding ``tabs`` right above ``tree``, put where
    ``tree`` was in ``layout``, if given."""

    index = -1
    if layout is not None:
        index = layout.indexOf(tree)
        layout.removeWidget(tree)
    holder = QtGui.QWidget()
    if layout is not None:
        layout.insertWidget(index, holder)
    holder_layout = QtGui.QVBoxLayout(holder)
    holder_layout.setContentsMargins(0, 0, 0, 0)
    holder_layout.setSpacing(0)
    holder_layout.addWidget(tabs)
    holder_layout.addWidget(tree)
    return holder


class _CurrentPageTabWidget(QtGui.QTabWidget):
    """A tab widget whose height follows only its current page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentChanged.connect(self._current_page_changed)

    def _hint_for_current_page(self, minimum=False):
        base_hint = (
            super().minimumSizeHint()
            if minimum
            else super().sizeHint()
        )
        current = self.currentWidget()
        if current is None:
            return base_hint

        page_hints = []
        for index in range(self.count()):
            page = self.widget(index)
            page_hints.append(
                page.minimumSizeHint() if minimum else page.sizeHint()
            )
        if not page_hints:
            return base_hint

        current_hint = (
            current.minimumSizeHint() if minimum else current.sizeHint()
        )
        tallest_page = max(hint.height() for hint in page_hints)
        chrome_height = max(0, base_hint.height() - tallest_page)
        return QtCore.QSize(
            base_hint.width(),
            current_hint.height() + chrome_height,
        )

    def sizeHint(self):
        return self._hint_for_current_page()

    def minimumSizeHint(self):
        return self._hint_for_current_page(minimum=True)

    def _current_page_changed(self, _index):
        self.updateGeometry()
        parent = self.parentWidget()
        if parent is not None:
            parent.updateGeometry()


class _CheckableComboBox(QtGui.QComboBox):
    """Combo box whose items are ticked: any number of them, or none.

    It shows the texts of the ticked items, ``empty_text`` without any, and
    stays open while items are ticked or unticked.
    """

    checkedChanged = QtCore.Signal()

    def __init__(self, empty_text="", parent=None):
        super().__init__(parent)
        self._empty_text = empty_text
        self._pressed = None
        self.setModel(QtGui.QStandardItemModel(self))
        # A combo box's own delegate draws no tick boxes under a style sheet.
        self.setItemDelegate(QtGui.QStyledItemDelegate(self))
        self.view().viewport().installEventFilter(self)
        self.view().installEventFilter(self)

    def set_items(self, items, checked=()):
        """Show ``items``, each a text and its data, with those whose data
        is among ``checked`` ticked."""

        model = self.model()
        items = list(items)
        shown = [model.item(row).data(QtCore.Qt.UserRole) for row in range(model.rowCount())]
        if shown != [data for _text, data in items]:
            model.clear()
            for _text, data in items:
                item = QtGui.QStandardItem()
                item.setFlags(
                    QtCore.Qt.ItemIsEnabled
                    | QtCore.Qt.ItemIsSelectable
                    | QtCore.Qt.ItemIsUserCheckable
                )
                item.setData(data, QtCore.Qt.UserRole)
                model.appendRow(item)
        # The same items are kept: an open list stays where it is.
        for row, (text, data) in enumerate(items):
            item = model.item(row)
            item.setText(text)
            item.setCheckState(QtCore.Qt.Checked if data in checked else QtCore.Qt.Unchecked)
        self.update()

    def _checked_items(self):
        model = self.model()
        items = (model.item(row) for row in range(model.rowCount()))
        return [item for item in items if item.checkState() == QtCore.Qt.Checked]

    def checked_data(self):
        """Return the data of the ticked items, in the order they are shown."""

        return [item.data(QtCore.Qt.UserRole) for item in self._checked_items()]

    def checked_text(self):
        """Return what the box shows: the ticked items' texts, or its empty text."""

        return ", ".join(item.text() for item in self._checked_items()) or self._empty_text

    def toggle(self, row):
        """Tick the item of ``row``, or untick it."""

        item = self.model().item(row)
        if item is None:
            return
        item.setCheckState(
            QtCore.Qt.Unchecked if item.checkState() == QtCore.Qt.Checked else QtCore.Qt.Checked
        )
        self.update()
        self.checkedChanged.emit()

    def showPopup(self):
        self._pressed = None
        super().showPopup()

    def wheelEvent(self, event):
        # The wheel scrolls the panel: there is no current item to change.
        event.ignore()

    def eventFilter(self, watched, event):
        view = self.view()
        if watched is view.viewport():
            if event.type() == QtCore.QEvent.MouseButtonPress:
                self._pressed = view.indexAt(event.pos()).row()
            elif event.type() == QtCore.QEvent.MouseButtonRelease:
                # A click ticks its item and leaves the list open; the
                # release of the click that opened the list does nothing.
                row = view.indexAt(event.pos()).row()
                pressed, self._pressed = self._pressed, None
                if row >= 0 and row == pressed:
                    self.toggle(row)
                return True
        elif watched is view and event.type() == QtCore.QEvent.KeyPress:
            if event.key() == QtCore.Qt.Key_Space:
                self.toggle(view.currentIndex().row())
                return True
        return super().eventFilter(watched, event)

    def paintEvent(self, event):
        painter = QtGui.QStylePainter(self)
        option = QtGui.QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentIcon = QtGui.QIcon()
        option.currentText = ""
        painter.drawComplexControl(QtGui.QStyle.CC_ComboBox, option)
        room = self.style().subControlRect(
            QtGui.QStyle.CC_ComboBox, option, QtGui.QStyle.SC_ComboBoxEditField, self
        )
        option.currentText = self.fontMetrics().elidedText(
            self.checked_text(), QtCore.Qt.ElideRight, max(room.width() - 4, 0)
        )
        painter.drawControl(QtGui.QStyle.CE_ComboBoxLabel, option)

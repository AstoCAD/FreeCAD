# SPDX-License-Identifier: LGPL-2.1-or-later

"""Stringer task-panel controls and per-part overrides."""

from functools import partial

import FreeCAD
import FreeCADGui
from PySide import QtGui

from .object_stringers import CORNER_BLOCK_OWNERS
from .object_utils import get_flights


translate = FreeCAD.Qt.translate

from .taskpanel_widgets import (
    _GroupTreeWidget,
    _length_spin,
    _load_task_form,
    _tabs_over_tree,
    _value,
)

class StringerPanelMixin:
    """Task-panel methods grouped by responsibility."""

    def _make_stringer_panel(self):
        widget = _load_task_form(
            ":/ui/TaskStairDesignerStringers.ui",
            self,
            (
                "stringer_tree",
                "stringer_thickness",
                "stringer_custom_width",
                "stringer_width",
                "stringer_step_overlap",
                "stringer_start_extension",
                "stringer_end_extension",
                "stringer_position_label",
                "stringer_position_editor",
                "stringer_nosing_direction",
                "stringer_nosing_offset",
                "stringer_underside_label",
                "stringer_underside_editor",
                "stringer_underside_direction",
                "stringer_underside_offset",
                "stringer_corner_label",
                "stringer_corner_block",
                "stringer_joinery",
                "stringer_joint_type",
                "stringer_open_housings",
                "stringer_wedged_housings",
            ),
        )
        widget.setWindowIcon(QtGui.QIcon(":/icons/Arch_Stringer.svg"))
        self.stringer_tree = _GroupTreeWidget.replacing(
            self.stringer_tree, widget.ui.verticalLayout
        )
        self.stringer_tree.setToolTip(
            translate(
                "BIM",
                "Sets the stringer type independently for each flight side",
            )
        )
        self.stringer_tabs = self._make_flight_tabs(self.stringer_tree)
        _tabs_over_tree(self.stringer_tabs, self.stringer_tree, widget.ui.verticalLayout)
        self._populate_stringer_tree()

        self.stringer_thickness.setValue(_value(self.stair.StringerThickness))
        self.stringer_custom_width.setChecked(
            self.stair.StringerCustomWidth
        )
        self.stringer_width.setValue(_value(self.stair.StringerWidth))
        self.stringer_width.setReadOnly(
            not self.stringer_custom_width.isChecked()
        )
        self.stringer_step_overlap.setValue(
            _value(self.stair.StringerStepOverlap)
        )
        self.stringer_start_extension.setValue(
            _value(self.stair.StringerStartExtension)
        )
        self.stringer_end_extension.setValue(
            _value(self.stair.StringerEndExtension)
        )
        for combo, value in (
            (self.stringer_nosing_direction, self.stair.StringerNosingOffsetDirection),
            (
                self.stringer_underside_direction,
                self.stair.StringerUndersideOffsetDirection,
            ),
        ):
            combo.addItem(translate("BIM", "Perpendicular"), "Perpendicular")
            combo.addItem(translate("BIM", "Vertical"), "Vertical")
            self._select_data(combo, str(value))
        self.stringer_nosing_offset.setValue(
            _value(self.stair.StringerNosingOffset)
        )
        self.stringer_underside_offset.setValue(
            _value(self.stair.StringerUndersideOffset)
        )
        self.stringer_underside_editor.setEnabled(
            not self.stringer_custom_width.isChecked()
        )
        self._add_corner_block_owners(self.stringer_corner_block)
        self._select_data(self.stringer_corner_block, str(self.stair.StringerCornerBlock))
        self.stringer_joinery.setChecked(self.stair.StringerJoinery)
        self.stringer_joinery.setToolTip(
            translate(
                "BIM",
                "Cuts tread, riser and picket housings into the stringers and "
                "tenons the stringers into posts and into each other",
            )
        )
        self.stringer_joint_type.addItem(
            translate("BIM", "Mortise and tenon"), "Mortise and tenon"
        )
        self.stringer_joint_type.addItem(translate("BIM", "Finger joint (CNC)"), "Finger joint")
        self._select_data(self.stringer_joint_type, str(self.stair.StringerJointType))
        joint_type_help = translate(
            "BIM",
            "How stringers are joined to each other: by a mortise and tenon, "
            "or by a finger joint a CNC router cuts with the stringer's outline",
        )
        self.stringer_joint_type.setToolTip(joint_type_help)
        joint_type_label = widget.ui.stringerForm.labelForField(self.stringer_joint_type)
        if joint_type_label is not None:
            joint_type_label.setToolTip(joint_type_help)
        self.stringer_open_housings.setChecked(self.stair.StringerOpenHousings)
        self.stringer_open_housings.setToolTip(
            translate(
                "BIM",
                "Runs each tread housing of a housed stringer on to the back of "
                "the stringer, so that the steps slide in from behind the stair",
            )
        )
        self.stringer_wedged_housings.setChecked(self.stair.StringerWedgedHousings)
        self.stringer_wedged_housings.setToolTip(
            translate(
                "BIM",
                "Tapers the open housings for wedges driven under the treads "
                "and behind the risers",
            )
        )
        self._update_housing_option_states()
        stringer_help = {
            self.stringer_thickness: translate(
                "BIM", "Board thickness across the stair side"
            ),
            self.stringer_width: translate(
                "BIM",
                "Board width, calculated automatically from the stair geometry unless Custom width is enabled",
            ),
            self.stringer_step_overlap: translate(
                "BIM", "Distance that the tread enters or covers the stringer"
            ),
            self.stringer_start_extension: translate(
                "BIM",
                "Extends only the first flight's stringers beyond the first tread; housed stringers are measured from its nosing. Not used when the stair enters from the side",
            ),
            self.stringer_end_extension: translate(
                "BIM",
                "Extends only the last flight's stringers beyond the last tread",
            ),
            self.stringer_position_editor: translate(
                "BIM",
                "Clear distance from the tread nosing line to the stringer top, measured vertically or perpendicular to the stair pitch",
            ),
            self.stringer_underside_editor: translate(
                "BIM",
                "Timber left between the step housings and the stringer underside, measured vertically or perpendicular to the stair pitch. Not used with a custom width",
            ),
            self.stringer_corner_block: translate(
                "BIM",
                "Where two housed stringers turn a corner, the square where they cross is one level block. Chooses the stringer that keeps it and runs through the corner: the lower one, arriving at the corner, or the upper one, leaving it. The other is cut back and butts against it",
            ),
        }
        for editor, help_text in stringer_help.items():
            editor.setToolTip(help_text)
            label = widget.ui.stringerForm.labelForField(editor)
            if label is not None:
                label.setToolTip(help_text)
        self.stringer_custom_width.setToolTip(
            translate(
                "BIM",
                "Uses a fixed board width instead of the automatic width",
            )
        )
        self.stringer_nosing_direction.setToolTip(
            self.stringer_position_editor.toolTip()
        )
        self.stringer_nosing_offset.setToolTip(
            self.stringer_position_editor.toolTip()
        )
        for editor in (self.stringer_underside_direction, self.stringer_underside_offset):
            editor.setToolTip(self.stringer_underside_editor.toolTip())
        widget.ui.stringer_override_layout.addWidget(
            self._make_stringer_override_widget()
        )

        for editor in (
            self.stringer_thickness,
            self.stringer_step_overlap,
            self.stringer_start_extension,
            self.stringer_end_extension,
            self.stringer_nosing_offset,
            self.stringer_underside_offset,
        ):
            editor.valueChanged.connect(self._apply)
        self.stringer_width.valueChanged.connect(self._apply)
        self.stringer_custom_width.toggled.connect(
            self._stringer_custom_width_changed
        )
        for checkbox in (
            self.stringer_joinery,
            self.stringer_open_housings,
            self.stringer_wedged_housings,
        ):
            checkbox.toggled.connect(self._stringer_housing_options_changed)
        self.stringer_nosing_direction.currentIndexChanged.connect(
            self._apply
        )
        self.stringer_underside_direction.currentIndexChanged.connect(
            self._apply
        )
        self.stringer_joint_type.currentIndexChanged.connect(self._apply)
        self.stringer_corner_block.currentIndexChanged.connect(self._apply)
        return widget

    @staticmethod
    def _add_corner_block_owners(combo):
        for owner, label in zip(
            CORNER_BLOCK_OWNERS,
            (translate("BIM", "On the lower board"), translate("BIM", "On the upper board")),
        ):
            combo.addItem(label, owner)

    def _make_stringer_override_widget(self):
        group = QtGui.QGroupBox(
            translate("BIM", "Selected Stringer Overrides")
        )
        layout = QtGui.QVBoxLayout(group)
        self.stringer_override_name = QtGui.QLabel()
        layout.addWidget(self.stringer_override_name)
        form = QtGui.QFormLayout()

        self.override_thickness = QtGui.QCheckBox(
            translate("BIM", "Override thickness")
        )
        self.override_thickness_value = _length_spin(0.0, 0.01)
        form.addRow(
            self.override_thickness, self.override_thickness_value
        )

        self.override_width = QtGui.QCheckBox(
            translate("BIM", "Override width")
        )
        self.override_width_value = _length_spin(0.0, 0.01)
        form.addRow(self.override_width, self.override_width_value)

        self.override_step_overlap = QtGui.QCheckBox(
            translate("BIM", "Override step overlap")
        )
        self.override_step_overlap_value = _length_spin(
            0.0, -1000000.0
        )
        form.addRow(
            self.override_step_overlap,
            self.override_step_overlap_value,
        )

        self.override_nosing_position = QtGui.QCheckBox(
            translate("BIM", "Override position above nosing")
        )
        position = QtGui.QWidget()
        position_layout = QtGui.QHBoxLayout(position)
        position_layout.setContentsMargins(0, 0, 0, 0)
        self.override_nosing_direction = QtGui.QComboBox()
        self.override_nosing_direction.addItem(
            translate("BIM", "Perpendicular"), "Perpendicular"
        )
        self.override_nosing_direction.addItem(
            translate("BIM", "Vertical"), "Vertical"
        )
        self.override_nosing_offset = _length_spin(0.0)
        position_layout.addWidget(self.override_nosing_direction)
        position_layout.addWidget(self.override_nosing_offset)
        self.override_nosing_position_editor = position
        form.addRow(self.override_nosing_position, position)

        self.override_underside_position = QtGui.QCheckBox(
            translate("BIM", "Override position below steps")
        )
        underside = QtGui.QWidget()
        underside_layout = QtGui.QHBoxLayout(underside)
        underside_layout.setContentsMargins(0, 0, 0, 0)
        self.override_underside_direction = QtGui.QComboBox()
        self.override_underside_direction.addItem(
            translate("BIM", "Perpendicular"), "Perpendicular"
        )
        self.override_underside_direction.addItem(
            translate("BIM", "Vertical"), "Vertical"
        )
        self.override_underside_offset = _length_spin(0.0)
        underside_layout.addWidget(self.override_underside_direction)
        underside_layout.addWidget(self.override_underside_offset)
        self.override_underside_position_editor = underside
        form.addRow(self.override_underside_position, underside)

        # The corner blocks this stringer's boards turn, kept here: at a
        # side entry's start board, and at its top.
        self.override_corner_blocks = {}
        for corner, text, help_text in (
            (
                "Start",
                translate("BIM", "Override corner block at the start"),
                translate(
                    "BIM",
                    "Where the start board of the side entry meets this stringer: chooses the board that keeps the corner block and runs through the corner. The lower board is the start board",
                ),
            ),
            (
                "End",
                translate("BIM", "Override corner block at the end"),
                translate(
                    "BIM",
                    "At the top of this stringer, where it meets the next flight's stringer or the end board of a side exit: chooses the board that keeps the corner block and runs through the corner. The lower board is this stringer",
                ),
            ),
        ):
            checkbox = QtGui.QCheckBox(text)
            combo = QtGui.QComboBox()
            self._add_corner_block_owners(combo)
            for editor in (checkbox, combo):
                editor.setToolTip(help_text)
            form.addRow(checkbox, combo)
            checkbox.toggled.connect(self._apply_stringer_override)
            combo.currentIndexChanged.connect(self._apply_stringer_override)
            self.override_corner_blocks[corner] = (checkbox, combo)
        layout.addLayout(form)

        for checkbox in (
            self.override_thickness,
            self.override_width,
            self.override_step_overlap,
            self.override_nosing_position,
            self.override_underside_position,
        ):
            checkbox.toggled.connect(self._apply_stringer_override)
        for editor in (
            self.override_thickness_value,
            self.override_width_value,
            self.override_step_overlap_value,
            self.override_nosing_offset,
            self.override_underside_offset,
        ):
            editor.valueChanged.connect(self._apply_stringer_override)
        for combo in (self.override_nosing_direction, self.override_underside_direction):
            combo.currentIndexChanged.connect(self._apply_stringer_override)
        self.stringer_override_widget = group
        group.hide()
        return group

    def _populate_stringer_tree(self):
        self.stringer_tree.clear()
        self.stringer_flight_editors = []
        self.stringer_all_editors = {}
        flights = get_flights(self.stair)
        if len(flights) > 1:
            root = QtGui.QTreeWidgetItem(self.stringer_tree)
            root.setText(0, translate("BIM", "All"))
            root.setFirstColumnSpanned(True)
            for side, label in (
                ("Left", translate("BIM", "Left side")),
                ("Right", translate("BIM", "Right side")),
            ):
                values = {
                    str(getattr(flight, f"{side}StringerType"))
                    for flight in flights
                }
                editor = self._make_stringer_type_editor(
                    values.pop() if len(values) == 1 else None
                )
                child = QtGui.QTreeWidgetItem(root)
                child.setText(0, label)
                self.stringer_tree.setItemWidget(child, 1, editor)
                self.stringer_all_editors[side] = editor
                editor.currentIndexChanged.connect(
                    partial(self._all_stringer_type_changed, side, editor)
                )
            root.setExpanded(True)

        for flight in flights:
            root = QtGui.QTreeWidgetItem(self.stringer_tree)
            root.setText(0, flight.Label)
            root.setFirstColumnSpanned(True)
            record = {"flight": flight, "item": root}
            for side, label in (
                ("Left", translate("BIM", "Left side")),
                ("Right", translate("BIM", "Right side")),
            ):
                editor = self._make_stringer_type_editor(
                    str(getattr(flight, f"{side}StringerType"))
                )
                child = QtGui.QTreeWidgetItem(root)
                child.setText(0, label)
                self.stringer_tree.setItemWidget(child, 1, editor)
                record[f"{side.lower()}_type"] = editor
                editor.currentIndexChanged.connect(
                    self._stringer_type_changed
                )
            root.setExpanded(True)
            self.stringer_flight_editors.append(record)
        self.stringer_tabs.refresh(fixed_groups=int(len(flights) > 1))

    def _make_stringer_type_editor(self, value=None):
        editor = QtGui.QComboBox()
        if value is None:
            editor.addItem(translate("BIM", "Mixed"), "__mixed__")
            mixed_item = editor.model().item(0)
            if mixed_item is not None:
                mixed_item.setEnabled(False)
        editor.addItem(translate("BIM", "None"), "None")
        editor.addItem(
            translate("BIM", "Housed stringer"),
            "Housed stringer",
        )
        editor.addItem(
            translate("BIM", "Notched stringer"),
            "Notched stringer",
        )
        if value is not None:
            self._select_data(editor, value)
        return editor

    def _all_stringer_type_changed(self, side, editor, *args):
        if self._loading:
            return
        value = str(editor.itemData(editor.currentIndex()))
        if value == "__mixed__":
            return
        for record in self.stringer_flight_editors:
            flight_editor = record[f"{side.lower()}_type"]
            blocked = flight_editor.blockSignals(True)
            self._select_data(flight_editor, value)
            flight_editor.blockSignals(blocked)
        self._stringer_type_changed()

    def _refresh_all_stringer_editors(self):
        for side, editor in self.stringer_all_editors.items():
            values = {
                str(
                    record[f"{side.lower()}_type"].itemData(
                        record[f"{side.lower()}_type"].currentIndex()
                    )
                )
                for record in self.stringer_flight_editors
            }
            blocked = editor.blockSignals(True)
            mixed_index = next(
                (
                    index
                    for index in range(editor.count())
                    if str(editor.itemData(index)) == "__mixed__"
                ),
                -1,
            )
            if len(values) == 1:
                if mixed_index >= 0:
                    editor.removeItem(mixed_index)
                self._select_data(editor, values.pop())
            else:
                if mixed_index < 0:
                    editor.insertItem(
                        0, translate("BIM", "Mixed"), "__mixed__"
                    )
                    mixed_item = editor.model().item(0)
                    if mixed_item is not None:
                        mixed_item.setEnabled(False)
                    mixed_index = 0
                editor.setCurrentIndex(mixed_index)
            editor.blockSignals(blocked)

    def _stringer_type_changed(self, *args):
        self._refresh_all_stringer_editors()
        self._update_stringer_editor_visibility()
        self._apply()

    def _update_stringer_editor_visibility(self):
        types = {
            str(editor.itemData(editor.currentIndex()))
            for record in self.stringer_flight_editors
            for editor in (
                record["left_type"],
                record["right_type"],
            )
        }
        visible = "Housed stringer" in types
        self.stringer_position_label.setVisible(visible)
        self.stringer_position_editor.setVisible(visible)
        self.stringer_underside_label.setVisible(visible)
        self.stringer_underside_editor.setVisible(visible)
        self.stringer_corner_label.setVisible(visible)
        self.stringer_corner_block.setVisible(visible)
        self.stringer_open_housings.setVisible(visible)
        self.stringer_wedged_housings.setVisible(visible)

    def _update_housing_option_states(self):
        joinery = self.stringer_joinery.isChecked()
        self.stringer_joint_type.setEnabled(joinery)
        self.stringer_open_housings.setEnabled(joinery)
        self.stringer_wedged_housings.setEnabled(
            joinery and self.stringer_open_housings.isChecked()
        )

    def _stringer_housing_options_changed(self, *args):
        self._update_housing_option_states()
        self._apply()

    def _stringer_custom_width_changed(self, checked):
        self.stringer_width.setReadOnly(not checked)
        self.stringer_underside_editor.setEnabled(not checked)
        self._apply()

    def _apply_stringer_override(self, *args):
        if (
            self._loading
            or self._loading_override
            or self.selected_stringer is None
        ):
            return
        part = self.selected_stringer
        try:
            part.OverrideThickness = self.override_thickness.isChecked()
            part.Thickness = self.override_thickness_value.value()
            part.OverrideWidth = self.override_width.isChecked()
            part.Width = self.override_width_value.value()
            part.OverrideStepOverlap = (
                self.override_step_overlap.isChecked()
            )
            part.StepOverlap = self.override_step_overlap_value.value()
            part.OverrideNosingPosition = (
                self.override_nosing_position.isChecked()
            )
            part.NosingOffsetDirection = str(
                self.override_nosing_direction.itemData(
                    self.override_nosing_direction.currentIndex()
                )
            )
            part.NosingOffset = self.override_nosing_offset.value()
            part.OverrideUndersidePosition = (
                self.override_underside_position.isChecked()
            )
            part.UndersideOffsetDirection = str(
                self.override_underside_direction.itemData(
                    self.override_underside_direction.currentIndex()
                )
            )
            part.UndersideOffset = self.override_underside_offset.value()
            for corner in _corner_blocks_shown(part):
                checkbox, combo = self.override_corner_blocks[corner]
                setattr(part, f"Override{corner}CornerBlock", checkbox.isChecked())
                setattr(part, f"{corner}CornerBlock", str(combo.itemData(combo.currentIndex())))
        except ReferenceError:
            self._update_stringer_selection()
            return
        self.stair.Proxy.rebuild(
            self.stair, allow_structure_changes=True
        )
        self.stair.Document.recompute()
        self._update_stringer_selection()
        self._update_regenerate_button()

    def _update_stringer_selection(self):
        if "stringers" not in self.sections:
            return
        candidates = []
        for candidate in FreeCADGui.Selection.getSelection():
            try:
                role = str(
                    getattr(candidate, "StairDesignerRole", "")
                )
                if getattr(candidate, "GeneratedBy", "") != self.stair.Name:
                    continue
                if role in {"LeftStringerBoard", "RightStringerBoard"}:
                    # A flight's other boards follow its stringer's settings.
                    candidate = next(
                        (
                            part
                            for part in self.stair.StringersGroup.Group
                            if str(getattr(part, "StairDesignerRole", "")) == role[: -len("Board")]
                            and getattr(part, "SourceFlight", None) == candidate.SourceFlight
                        ),
                        None,
                    )
                    role = role[: -len("Board")]
                if candidate is not None and role in {"LeftStringer", "RightStringer"}:
                    if candidate not in candidates:
                        candidates.append(candidate)
            except ReferenceError:
                continue
        selected = candidates[0] if len(candidates) == 1 else None
        self.selected_stringer = selected
        self.stringer_override_widget.setVisible(selected is not None)
        if selected is None:
            return

        self._loading_override = True
        try:
            self.stringer_override_name.setText(selected.Label)
            self.override_thickness.setChecked(
                selected.OverrideThickness
            )
            self.override_thickness_value.setValue(
                _value(selected.Thickness)
            )
            self.override_width.setChecked(selected.OverrideWidth)
            self.override_width_value.setValue(_value(selected.Width))
            self.override_step_overlap.setChecked(
                selected.OverrideStepOverlap
            )
            self.override_step_overlap_value.setValue(
                _value(selected.StepOverlap)
            )
            self.override_nosing_position.setChecked(
                selected.OverrideNosingPosition
            )
            self._select_data(
                self.override_nosing_direction,
                str(selected.NosingOffsetDirection),
            )
            self.override_nosing_offset.setValue(
                _value(selected.NosingOffset)
            )
            self.override_underside_position.setChecked(
                selected.OverrideUndersidePosition
            )
            self._select_data(
                self.override_underside_direction,
                str(selected.UndersideOffsetDirection),
            )
            self.override_underside_offset.setValue(
                _value(selected.UndersideOffset)
            )
            housed = str(selected.StringerType) == "Housed stringer"
            self.override_nosing_position.setVisible(housed)
            self.override_nosing_position_editor.setVisible(housed)
            self.override_underside_position.setVisible(housed)
            self.override_underside_position_editor.setVisible(housed)
            shown = _corner_blocks_shown(selected)
            for corner, (checkbox, combo) in self.override_corner_blocks.items():
                checkbox.setVisible(corner in shown)
                combo.setVisible(corner in shown)
                if corner in shown:
                    checkbox.setChecked(getattr(selected, f"Override{corner}CornerBlock"))
                    self._select_data(combo, str(getattr(selected, f"{corner}CornerBlock")))
            self._update_override_editor_states()
        except ReferenceError:
            self.selected_stringer = None
            self.stringer_override_widget.hide()
        finally:
            self._loading_override = False

    def _update_override_editor_states(self):
        self.override_thickness_value.setEnabled(
            self.override_thickness.isChecked()
        )
        self.override_width_value.setEnabled(
            self.override_width.isChecked()
        )
        self.override_step_overlap_value.setEnabled(
            self.override_step_overlap.isChecked()
        )
        enabled = self.override_nosing_position.isChecked()
        self.override_nosing_direction.setEnabled(enabled)
        self.override_nosing_offset.setEnabled(enabled)
        self.override_underside_position_editor.setEnabled(
            self.override_underside_position.isChecked()
        )
        for checkbox, combo in self.override_corner_blocks.values():
            combo.setEnabled(checkbox.isChecked())


def _corner_blocks_shown(part):
    """Return the corner blocks a stringer's boards turned at its last
    rebuild, ``"Start"`` and ``"End"``: those whose settings it shows."""

    return [
        corner
        for corner in ("Start", "End")
        if f"{corner}CornerBlock" in part.PropertiesList
        and "Hidden" not in part.getEditorMode(f"Override{corner}CornerBlock")
    ]

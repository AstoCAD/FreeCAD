# SPDX-License-Identifier: LGPL-2.1-or-later

"""Stair, step, riser, and selected-component task-panel sections."""

import FreeCAD
import FreeCADGui
from PySide import QtGui

from .geometry_core import BLONDEL_MAXIMUM, BLONDEL_MINIMUM
from .object_components import _set_tread_properties
from .object_utils import riser_offset_limit
from .taskpanel_position import _show_dragger_preference


translate = FreeCAD.Qt.translate

from .taskpanel_widgets import (
    _editor_row,
    _length_spin,
    _load_task_form,
    _value,
)

class StepPanelMixin:
    """Task-panel methods grouped by responsibility."""

    def _make_stair_panel(self):
        widget = _load_task_form(
            ":/ui/TaskStairDesignerStair.ui",
            self,
            (
                "riser_height",
                "tread_width",
                "blondel_label",
                "blondel_value",
                "snap_position",
                "show_dragger",
                "show_walking_line",
                "walking_line_going",
                "walking_line_depth",
            ),
        )
        widget.setWindowIcon(QtGui.QIcon(":/icons/Arch_Stairs.svg"))
        # The stair's own settings are the flight tree's General group.
        widget.ui.flight_tree_layout.addWidget(self._make_multiflight_panel())

        self._connect_stair_controls()
        view = getattr(self.stair, "ViewObject", None)
        self.show_walking_line.setChecked(bool(getattr(view, "ShowWalkingLine", False)))
        depth = str(getattr(view, "WalkingLineMeasure", "Going")) == "Tread depth"
        (self.walking_line_depth if depth else self.walking_line_going).setChecked(True)
        self._update_walking_line_measures()
        self.show_walking_line.toggled.connect(self._show_walking_line_toggled)
        # One of the two is on: the going's toggle tells which.
        self.walking_line_going.toggled.connect(self._walking_line_measure_toggled)
        self.snap_position.clicked.connect(self._snap_position)
        self.show_dragger.setChecked(_show_dragger_preference())
        self.show_dragger.toggled.connect(self._show_dragger_toggled)
        return widget

    def _make_general_group(self, tree):
        """Add the stair's own settings to ``tree`` as its first group,
        General, which the flights' groups follow."""

        self.stair_type = QtGui.QComboBox()
        self.stair_type.addItem(translate("BIM", "Wood"), "Wood")
        self.stair_type.addItem(translate("BIM", "Concrete"), "Concrete")
        self._select_data(self.stair_type, str(self.stair.StairType))

        self.floor_height = _length_spin(_value(self.stair.FloorHeight), 1.0)
        self.end_with_riser = QtGui.QCheckBox(translate("BIM", "Ends with riser"))
        self.end_with_riser.setToolTip(
            translate(
                "BIM",
                "When enabled, the upper floor supplies the final tread and the stair "
                "ends with a riser up to floor height. When disabled, the last tread "
                "is at floor height and no final riser is created.",
            )
        )
        self.end_with_riser.setChecked(self.stair.EndWithRiser)

        self.step_count = QtGui.QSpinBox()
        self.step_count.setRange(2, 1000)
        self.step_count.setValue(self.stair.NumberOfSteps)

        self.concrete_thickness = _length_spin(_value(self.stair.ConcreteThickness))
        self.bottom_cut_distance = _length_spin(_value(self.stair.BottomCutDistance))
        self.bottom_cut_distance.setToolTip(
            translate(
                "BIM",
                "Extends the concrete below the stair base before cutting it with a "
                "horizontal plane. Values beyond the natural underside keep the full "
                "triangular end.",
            )
        )
        self.top_cut_distance = _length_spin(_value(self.stair.TopCutDistance))
        self.top_cut_distance.setToolTip(
            translate(
                "BIM",
                "Extends the concrete toward the upper floor and cuts it with a "
                "vertical plane at this horizontal distance beyond the stair end. "
                "Values beyond the natural endpoint keep the full triangular end.",
            )
        )

        self.walking_line_offset = _length_spin(_value(self.stair.WalkingLineOffset))
        self.walking_line_offset.setObjectName("walking_line_offset")
        offset_help = translate(
            "BIM",
            "Distance of the walking line from the inner side of the steps, the "
            "side the stair turns round. The walking line is the path taken up "
            "the stair: the steps' goings are measured and evened out along it, "
            "which places the winders of a turn. On steps narrower than twice "
            "this distance, it runs in their middle. Only used when all flights "
            "are straight",
        )
        self.walking_line_offset.setToolTip(offset_help)

        steps_row = _editor_row(self.step_count, self.end_with_riser)
        cut_row = _editor_row(
            QtGui.QLabel(translate("BIM", "Bottom")),
            self.bottom_cut_distance,
            QtGui.QLabel(translate("BIM", "Top")),
            self.top_cut_distance,
        )

        self.general_item = QtGui.QTreeWidgetItem(tree)
        self.general_item.setText(0, translate("BIM", "General"))
        self.general_item.setFirstColumnSpanned(True)
        rows = {}
        for key, label, editor, help_text in (
            ("type", translate("BIM", "Stair type"), self.stair_type, None),
            ("floor", translate("BIM", "Floor height"), self.floor_height, None),
            ("steps", translate("BIM", "Number of steps"), steps_row, None),
            ("thickness", translate("BIM", "Stair thickness"), self.concrete_thickness, None),
            ("cut", translate("BIM", "Cut distance"), cut_row, None),
            ("walking", translate("BIM", "Walking line offset"), self.walking_line_offset, offset_help),
        ):
            row = QtGui.QTreeWidgetItem(self.general_item)
            row.setText(0, label)
            if help_text:
                row.setToolTip(0, help_text)
            tree.setItemWidget(row, 1, editor)
            rows[key] = row
        self.general_item.setExpanded(True)
        # Shown for concrete stairs only, and while all flights are straight.
        self.concrete_thickness_item = rows["thickness"]
        self.cut_distance_item = rows["cut"]
        self.walking_line_offset_item = rows["walking"]

    def _show_walking_line_toggled(self, checked):
        # Only the view changes: the stair is not rebuilt.
        self._update_walking_line_measures()
        view = getattr(self.stair, "ViewObject", None)
        if view is not None and "ShowWalkingLine" in view.PropertiesList:
            view.ShowWalkingLine = bool(checked)

    def _walking_line_measure_toggled(self, going):
        view = getattr(self.stair, "ViewObject", None)
        if view is not None and "WalkingLineMeasure" in view.PropertiesList:
            view.WalkingLineMeasure = "Going" if going else "Tread depth"

    def _update_walking_line_measures(self):
        # What the line measures only matters while it shows.
        shown = self.show_walking_line.isChecked()
        self.walking_line_going.setEnabled(shown)
        self.walking_line_depth.setEnabled(shown)

    def _make_step_panel(self):
        widget = _load_task_form(
            ":/ui/TaskStairDesignerSteps.ui",
            self,
            (
                "steps_enabled",
                "step_thickness",
                "nosing",
                "structure_width_offset",
                "structure_width_offset_label",
                "risers_group",
                "riser_thickness",
                "priority_to_riser",
                "step_riser_overlap",
                "step_riser_overlap_label",
                "riser_upper_offset",
                "riser_lower_offset",
            ),
        )
        widget.setWindowIcon(QtGui.QIcon(":/icons/Arch_Stairs.svg"))
        self.steps_enabled.setChecked(self.stair.StepsEnabled)
        self.step_thickness.setValue(_value(self.stair.StepThickness))
        self.nosing.setValue(_value(self.stair.Nosing))
        self.nosing_top_fillet = _length_spin(_value(self.stair.NosingTopFillet))
        self.nosing_top_fillet.setObjectName("nosing_top_fillet")
        self.nosing_bottom_fillet = _length_spin(_value(self.stair.NosingBottomFillet))
        self.nosing_bottom_fillet.setObjectName("nosing_bottom_fillet")
        self.nosing_fillets_label = QtGui.QLabel(translate("BIM", "Nosing fillets"))
        fillets_help = translate(
            "BIM",
            "Radii rounding the top and the bottom edge of the steps' nosing. "
            "Together they cannot exceed the step thickness",
        )
        for control in (
            self.nosing_fillets_label,
            self.nosing_top_fillet,
            self.nosing_bottom_fillet,
        ):
            control.setToolTip(fillets_help)
        widget.ui.stepForm.insertRow(
            2,
            self.nosing_fillets_label,
            _editor_row(
                QtGui.QLabel(translate("BIM", "Top")),
                self.nosing_top_fillet,
                QtGui.QLabel(translate("BIM", "Bottom")),
                self.nosing_bottom_fillet,
            ),
        )
        self._update_nosing_fillet_limits()
        # Before the thickness applies: a thinner step first holds them in.
        self.step_thickness.valueChanged.connect(self._update_nosing_fillet_limits)
        self.structure_width_offset.setValue(
            _value(self.stair.StructureWidthOffset)
        )
        widget.ui.selected_step_layout.addWidget(
            self._make_selected_step_widget()
        )
        self.rounded_first_step = QtGui.QComboBox()
        self.rounded_first_step.setObjectName("rounded_first_step")
        for label, value in (
            (translate("BIM", "None"), "None"),
            (translate("BIM", "Left side"), "Left"),
            (translate("BIM", "Right side"), "Right"),
            (translate("BIM", "Both sides"), "Both sides"),
        ):
            self.rounded_first_step.addItem(label, value)
        self._select_data(self.rounded_first_step, str(self.stair.RoundedFirstStep))
        rounded_label = QtGui.QLabel(translate("BIM", "Rounded first step"))
        for control in (rounded_label, self.rounded_first_step):
            control.setToolTip(
                translate(
                    "BIM",
                    "The sides on which the first step of a wooden stair ends free and "
                    "rounded: the stringer and the handrail start at the second riser there",
                )
            )
        rounded_row = QtGui.QHBoxLayout()
        rounded_row.addWidget(rounded_label)
        rounded_row.addWidget(self.rounded_first_step, 1)
        widget.ui.verticalLayout.insertLayout(
            widget.ui.verticalLayout.indexOf(widget.ui.selected_step_container),
            rounded_row,
        )
        self.risers_group.setChecked(self.stair.RisersEnabled)
        self.riser_thickness.setValue(_value(self.stair.RiserThickness))
        self.priority_to_riser.setChecked(self.stair.PriorityToRiser)
        self.step_riser_overlap.setValue(_value(self.stair.StepRiserOverlap))
        self._update_overlap_label()
        self._update_riser_offset_limits()
        # Before the thickness applies, as the fillets.
        self.step_thickness.valueChanged.connect(self._update_riser_offset_limits)
        self.riser_upper_offset.setValue(_value(self.stair.RiserUpperOffset))
        self.riser_lower_offset.setValue(_value(self.stair.RiserLowerOffset))
        self._connect_step_controls()
        return widget

    def _make_selected_step_widget(self):
        group = QtGui.QGroupBox(
            translate("BIM", "Selected Step / Riser")
        )
        layout = QtGui.QVBoxLayout(group)
        self.selected_step_name = QtGui.QLabel()
        layout.addWidget(self.selected_step_name)
        form = QtGui.QFormLayout()
        self.selected_step_extra_width = _length_spin(
            0.0, -1000000.0, 1000000.0
        )
        self.selected_step_extra_width.setToolTip(
            translate(
                "BIM",
                "Adjusts this tread's usable going; positive values widen it "
                "and negative values shorten it while the general going is "
                "redistributed to keep the same total stair length",
            )
        )
        form.addRow(
            translate("BIM", "Extra width"),
            self.selected_step_extra_width,
        )
        self.selected_step_extra_height = _length_spin(
            0.0, -1000000.0, 1000000.0
        )
        self.selected_step_extra_height.setToolTip(
            translate(
                "BIM",
                "Adjusts the rise below this tread; positive values raise it "
                "and negative values lower it while the general riser height "
                "is redistributed to keep the same floor height",
            )
        )
        form.addRow(
            translate("BIM", "Extra height"),
            self.selected_step_extra_height,
        )
        self.selected_step_left_offset = _length_spin(0.0, -1000000.0, 1000000.0)
        self.selected_step_right_offset = _length_spin(0.0, -1000000.0, 1000000.0)
        for spin, label in (
            (self.selected_step_left_offset, translate("BIM", "Left offset")),
            (self.selected_step_right_offset, translate("BIM", "Right offset")),
        ):
            spin.setToolTip(
                translate(
                    "BIM",
                    "Moves where this step's front and its riser meet that side "
                    "of a winding stair, along it, without moving the other "
                    "steps; positive values move it up the stair",
                )
            )
            form.addRow(label, spin)
        layout.addLayout(form)
        for spin in (
            self.selected_step_extra_width,
            self.selected_step_extra_height,
            self.selected_step_left_offset,
            self.selected_step_right_offset,
        ):
            spin.valueChanged.connect(self._apply_selected_step)
        self.selected_step_widget = group
        group.hide()
        return group
    def _connect_stair_controls(self):
        for spin in (
            self.floor_height,
            self.step_count,
            self.concrete_thickness,
            self.bottom_cut_distance,
            self.top_cut_distance,
            self.walking_line_offset,
        ):
            spin.valueChanged.connect(self._apply)
        self.stair_type.currentIndexChanged.connect(self._apply)
        self.end_with_riser.toggled.connect(self._apply)

    def _update_nosing_fillet_limits(self, *args):
        """Leave each nosing fillet the room the other does not take of the
        step thickness."""

        thickness = self.step_thickness.value()
        top, bottom = self.nosing_top_fillet, self.nosing_bottom_fillet
        for spin, other in ((top, bottom), (bottom, top)):
            blocked = spin.blockSignals(True)
            spin.setMaximum(max(thickness - other.value(), 0.0))
            spin.blockSignals(blocked)

    def _update_riser_offset_limits(self, *args):
        """Let the risers no deeper into the steps than these allow."""

        limit = riser_offset_limit(self.step_thickness.value())
        priority = self.priority_to_riser.isChecked()
        for spin, minimum in (
            (self.riser_upper_offset, limit),
            # With priority a riser passes in front of the step before it.
            (self.riser_lower_offset, -1000000.0 if priority else limit),
        ):
            blocked = spin.blockSignals(True)
            spin.setMinimum(minimum)
            spin.blockSignals(blocked)

    def _nosing_fillets_changed(self, *args):
        self._update_nosing_fillet_limits()
        self._apply()

    def _connect_step_controls(self):
        for spin in (self.nosing_top_fillet, self.nosing_bottom_fillet):
            spin.valueChanged.connect(self._nosing_fillets_changed)
        for spin in (
            self.step_thickness,
            self.nosing,
            self.structure_width_offset,
            self.riser_thickness,
            self.step_riser_overlap,
            self.riser_upper_offset,
            self.riser_lower_offset,
        ):
            spin.valueChanged.connect(self._apply)
        self.risers_group.toggled.connect(self._apply)
        self.steps_enabled.toggled.connect(self._apply)
        self.rounded_first_step.currentIndexChanged.connect(self._apply)
        self.priority_to_riser.toggled.connect(self._priority_changed)

    def _apply_selected_step(self, *args):
        if (
            self._loading
            or self._loading_override
            or self.selected_step is None
        ):
            return
        try:
            self.selected_step.ExtraWidth = (
                self.selected_step_extra_width.value()
            )
            self.selected_step.ExtraHeight = (
                self.selected_step_extra_height.value()
            )
            self.selected_step.LeftOffset = self.selected_step_left_offset.value()
            self.selected_step.RightOffset = self.selected_step_right_offset.value()
        except ReferenceError:
            self._update_step_selection()
            return
        self.stair.Proxy.rebuild(
            self.stair, allow_structure_changes=True
        )
        self.stair.Document.recompute()
        self._update_step_selection()
        self._update_regenerate_button()

    def _update_step_selection(self):
        if "steps" not in self.sections:
            return
        if str(self.stair.StairType) != "Wood":
            self.selected_step_component = None
            self.selected_step = None
            self.selected_step_widget.hide()
            return
        candidates = []
        for candidate in FreeCADGui.Selection.getSelection():
            try:
                if (
                    getattr(candidate, "GeneratedBy", "")
                    == self.stair.Name
                    and str(
                        getattr(candidate, "StairDesignerRole", "")
                    )
                    in ("Tread", "Riser")
                ):
                    candidates.append(candidate)
            except ReferenceError:
                continue
        component = candidates[0] if len(candidates) == 1 else None
        selected = None
        if component is not None:
            component_index = int(getattr(component, "Index", 0))
            selected = next(
                (
                    child
                    for child in self.stair.StepsGroup.Group
                    if getattr(child, "GeneratedBy", "")
                    == self.stair.Name
                    and str(
                        getattr(child, "StairDesignerRole", "")
                    )
                    == "Tread"
                    and int(getattr(child, "Index", 0))
                    == component_index
                ),
                None,
            )
        self.selected_step_component = component
        self.selected_step = selected
        self.selected_step_widget.setVisible(selected is not None)
        if selected is None:
            return

        self._loading_override = True
        try:
            if any(
                name not in selected.PropertiesList
                for name in ("ExtraWidth", "ExtraHeight", "LeftOffset", "RightOffset")
            ):
                _set_tread_properties(selected)
            self.selected_step_name.setText(
                translate("BIM", "Step {0} / Riser {0}").format(
                    selected.Index
                )
            )
            self.selected_step_extra_width.setValue(
                _value(selected.ExtraWidth)
            )
            self.selected_step_extra_height.setValue(
                _value(selected.ExtraHeight)
            )
            self.selected_step_left_offset.setValue(_value(selected.LeftOffset))
            self.selected_step_right_offset.setValue(_value(selected.RightOffset))
        except ReferenceError:
            self.selected_step_component = None
            self.selected_step = None
            self.selected_step_widget.hide()
        finally:
            self._loading_override = False

    def _priority_changed(self, *args):
        self._update_overlap_label()
        self._update_riser_offset_limits()
        self._apply(*args)

    def _update_overlap_label(self):
        if self.priority_to_riser.isChecked():
            text = translate("BIM", "Step penetration")
        else:
            text = translate("BIM", "Step rear overlap")
        self.step_riser_overlap_label.setText(text)

    def _refresh_diagnostics(self):
        self.riser_height.setValue(_value(self.stair.RiserHeight))
        self.tread_width.setValue(_value(self.stair.TreadWidth))
        self.blondel_value.setValue(_value(self.stair.BlondelValue))
        compliant = bool(self.stair.BlondelCompliant)
        warning = translate(
            "BIM", "Two risers and one going should add up to {} to {} mm"
        ).format(f"{BLONDEL_MINIMUM:.0f}", f"{BLONDEL_MAXIMUM:.0f}")
        if compliant:
            self.blondel_label.setText(translate("BIM", "Stair rule"))
            self.blondel_label.setStyleSheet("")
            self.blondel_label.setToolTip("")
            self.blondel_value.setToolTip("")
        else:
            self.blondel_label.setText(
                translate("BIM", "\u26a0 Stair rule")
            )
            self.blondel_label.setStyleSheet(
                "color: #b71c1c; font-weight: bold;"
            )
            self.blondel_label.setToolTip(warning)
            self.blondel_value.setToolTip(warning)

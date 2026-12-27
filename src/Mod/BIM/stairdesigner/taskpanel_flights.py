# SPDX-License-Identifier: LGPL-2.1-or-later

"""Multi-flight tree construction and editing."""

import math

import FreeCAD
from PySide import QtCore, QtGui

from .geometry_core import landings_turn_square
from .object_factory import resize_flights
from .object_utils import (
    StairInputs,
    _is_landing_flight,
    get_flights,
    has_side_length_formula,
    has_square_landings,
    linked_circular_radii,
    linked_flight_side_lengths_for_difference,
    straight_turn_side_difference,
    sync_all_flight_side_lengths,
    turns_at_flight,
    undo_type_change,
)


translate = FreeCAD.Qt.translate

from .taskpanel_widgets import (
    _FlightTreeWidget,
    _GroupTabBar,
    _length_spin,
    _percent_spin,
    _tabs_over_tree,
    _value,
)

class FlightPanelMixin:
    """Task-panel methods grouped by responsibility."""

    def _make_multiflight_panel(self):
        self.flight_tree = _FlightTreeWidget(self._remove_flight)
        self.flight_tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.flight_tree.customContextMenuRequested.connect(
            self._show_flight_context_menu
        )
        self.flight_tabs = self._make_flight_tabs(self.flight_tree, editable=True)
        holder = _tabs_over_tree(self.flight_tabs, self.flight_tree)

        # The General group stays first; only the flights' groups are made
        # again, since clearing a group deletes its editors.
        self._make_general_group(self.flight_tree)
        self._populate_flight_tree()
        return holder

    def _make_flight_tabs(self, tree, editable=False):
        """Return the tabs choosing which flight ``tree`` shows, which
        also add and delete flights if ``editable``: the flights' own page
        does, the others only show them."""

        tabs = _GroupTabBar(
            tree,
            translate("BIM", "Deletes this flight") if editable else None,
            translate("BIM", "Adds a flight at the top of the stair") if editable else None,
        )
        tabs.addRequested.connect(self._add_flight)
        tabs.tabCloseRequested.connect(
            lambda index: self._ask_flight_removal(index - tabs.fixed_groups)
        )
        return tabs

    def _flight_tab_bars(self):
        """Return the flight tab bars of the panel, each with the function
        filling its tree."""

        return [
            (getattr(self, tabs), populate)
            for tabs, populate in (
                ("flight_tabs", self._populate_flight_tree),
                ("stringer_tabs", self._populate_stringer_tree),
                ("handrail_tabs", self._populate_handrail_tree),
            )
            if hasattr(self, tabs)
        ]

    def _populate_flight_trees(self, removed=None, added=False):
        """Fill the flight trees again, each showing the flight it showed.

        With the flight at index ``removed`` deleted, those after it move
        down one, and a tree that showed it shows the flight in its place.
        With a flight ``added``, the trees show it.
        """

        count = len(get_flights(self.stair))
        for tabs, populate in self._flight_tab_bars():
            # -1 is an "All" or a "General" tab.
            shown = tabs.currentIndex() - tabs.fixed_groups
            populate()
            if added:
                shown = count - 1
            elif removed is not None and shown > removed:
                shown -= 1
            shown = min(shown, count - 1)
            tabs.refresh(tabs.fixed_groups + shown if shown >= 0 else 0)

    def _populate_flight_tree(self):
        # The turns unfolded stay so.
        unfolded = {
            record["name"]
            for record in getattr(self, "flight_editors", ())
            if record.get("turn_type_item") is not None and record["turn_type_item"].isExpanded()
        }
        # Behind the General group, the first.
        while self.flight_tree.topLevelItemCount() > 1:
            self.flight_tree.takeTopLevelItem(1)
        self.flight_editors = []
        flights = get_flights(self.stair)
        single_flight = len(flights) == 1
        all_straight = all(
            str(flight.FlightType) == "Straight" for flight in flights
        )
        for index, flight in enumerate(flights):
            root = QtGui.QTreeWidgetItem(self.flight_tree)
            root.setText(0, flight.Label)
            root.setFirstColumnSpanned(True)
            record = {"flight": flight, "name": flight.Name, "item": root}

            flight_type = QtGui.QComboBox()
            flight_type.addItem(translate("BIM", "Straight flight"), "Straight")
            flight_type.addItem(translate("BIM", "Circular flight"), "Circular")
            flight_type.addItem(
                translate("BIM", "Straight landing"), "Straight landing"
            )
            flight_type.addItem(
                translate("BIM", "Circular landing"), "Circular landing"
            )
            self._select_data(flight_type, str(flight.FlightType))
            record["flight_type"] = flight_type
            record["left_length"] = _length_spin(_value(flight.LeftLength), 1.0)
            record["right_length"] = _length_spin(_value(flight.RightLength), 1.0)
            record["inner_radius"] = _length_spin(
                _value(flight.InnerRadius), 1.0
            )
            record["outer_radius"] = _length_spin(
                _value(flight.OuterRadius), 1.0
            )
            record["width"] = _length_spin(_value(flight.Width), 1.0)
            record["width"].setToolTip(
                translate(
                    "BIM",
                    "The flight's overall width. On a wooden stair, the stringers and "
                    "handrail posts stand within it, and the steps are narrower.",
                )
            )
            record["angle"] = self._angle_spin(_value(flight.Angle))
            rotation = QtGui.QComboBox()
            rotation.addItem(translate("BIM", "Left"), "Left")
            rotation.addItem(translate("BIM", "Right"), "Right")
            self._select_data(rotation, str(flight.Rotation))
            record["rotation"] = rotation
            is_circular = str(flight.FlightType).startswith("Circular")
            is_landing = str(flight.FlightType).endswith("landing")
            previous_is_circular = index > 0 and str(
                flights[index - 1].FlightType
            ).startswith("Circular")
            previous_is_landing = index > 0 and str(
                flights[index - 1].FlightType
            ).endswith("landing")
            parameters = [(translate("BIM", "Type"), flight_type)]
            if index:
                parameters.append((translate("BIM", "Rotation"), rotation))
            winding_rows = []
            if is_circular:
                record["angle"].setRange(0.01, 359.99)
                parameters.extend(
                    (
                        (translate("BIM", "Inner radius"), record["inner_radius"]),
                        (translate("BIM", "Outer radius"), record["outer_radius"]),
                        (translate("BIM", "Width"), record["width"]),
                        (translate("BIM", "Angle"), record["angle"]),
                    )
                )
            else:
                if single_flight:
                    parameters.extend(
                        (
                            (translate("BIM", "Length"), record["left_length"]),
                            (translate("BIM", "Width"), record["width"]),
                        )
                    )
                else:
                    parameters.extend(
                        (
                            (
                                translate("BIM", "Left length"),
                                record["left_length"],
                            ),
                            (
                                translate("BIM", "Right length"),
                                record["right_length"],
                            ),
                            (translate("BIM", "Width"), record["width"]),
                        )
                    )
            if index:
                turn_type = QtGui.QComboBox()
                turn_type.addItem(
                    translate("BIM", "Herse balancing"), "Herse balancing"
                )
                turn_type.addItem(translate("BIM", "Landing"), "Landing")
                self._select_data(turn_type, str(flight.TurnType))
                record["turn_type"] = turn_type
                if not is_circular:
                    parameters.append((translate("BIM", "Angle"), record["angle"]))
                    supports_winding = not (
                        previous_is_circular
                        or is_landing
                        or previous_is_landing
                    )
                    if supports_winding:
                        local_winding = _percent_spin(flight.WindingLocal)
                        distant_winding = _percent_spin(flight.WindingDistant)
                        local_winding.setToolTip(
                            translate(
                                "BIM",
                                "Adjusts winders nearest the inner corner",
                            )
                        )
                        distant_winding.setToolTip(
                            translate(
                                "BIM",
                                "Adjusts how far winding extends from the inner corner",
                            )
                        )
                        record["winding_local"] = local_winding
                        record["winding_distant"] = distant_winding
                        parameters.append(
                            (translate("BIM", "Turn type"), turn_type)
                        )
                        winding_rows.append(
                            (translate("BIM", "Local winding"), local_winding)
                        )
                        winding_rows.append(
                            (
                                translate("BIM", "Distant winding"),
                                distant_winding,
                            )
                        )
            if is_landing and not is_circular:
                entry_direction = QtGui.QComboBox()
                entry_direction.addItem(
                    translate("BIM", "Straight"), "Straight"
                )
                entry_direction.addItem(
                    translate("BIM", "From left"), "From left"
                )
                entry_direction.addItem(
                    translate("BIM", "From right"), "From right"
                )
                self._select_data(
                    entry_direction, str(flight.EntryDirection)
                )
                record["entry_direction"] = entry_direction
                exit_direction = QtGui.QComboBox()
                exit_direction.addItem(
                    translate("BIM", "Straight"), "Straight"
                )
                exit_direction.addItem(
                    translate("BIM", "To left"), "To left"
                )
                exit_direction.addItem(
                    translate("BIM", "To right"), "To right"
                )
                self._select_data(exit_direction, str(flight.ExitDirection))
                record["exit_direction"] = exit_direction
                parameters.append(
                    (translate("BIM", "Entry direction"), entry_direction)
                )
                parameters.append(
                    (translate("BIM", "Exit direction"), exit_direction)
                )
            if index == 0 and all_straight:
                record["start_angle"] = self._angle_spin(_value(flight.StartAngle))
                record["start_angle"].setRange(-89.0, 89.0)
                entry_direction = QtGui.QComboBox()
                entry_direction.addItem(translate("BIM", "Straight"), "Straight")
                entry_direction.addItem(
                    translate("BIM", "From left"), "From left"
                )
                entry_direction.addItem(
                    translate("BIM", "From right"), "From right"
                )
                self._select_data(entry_direction, str(flight.EntryDirection))
                record["entry_direction"] = entry_direction
                parameters.append(
                    (translate("BIM", "Start angle"), record["start_angle"])
                )
                parameters.append(
                    (translate("BIM", "Entry direction"), entry_direction)
                )
            if index == len(flights) - 1 and all_straight:
                record["end_angle"] = self._angle_spin(_value(flight.EndAngle))
                record["end_angle"].setRange(-89.0, 89.0)
                exit_direction = QtGui.QComboBox()
                exit_direction.addItem(translate("BIM", "Straight"), "Straight")
                exit_direction.addItem(translate("BIM", "To left"), "To left")
                exit_direction.addItem(translate("BIM", "To right"), "To right")
                self._select_data(exit_direction, str(flight.ExitDirection))
                record["exit_direction"] = exit_direction
                # 0 follows the flight width; shown as that width.
                exit_width = _value(getattr(flight, "ExitWidth", 0.0))
                record["exit_width_auto"] = exit_width <= 1e-7
                record["exit_width"] = _length_spin(
                    _value(flight.Width) if record["exit_width_auto"] else exit_width,
                    1.0,
                )
                record["exit_width"].setToolTip(
                    translate(
                        "BIM",
                        "Length of side the exit opens onto, along which the last "
                        "riser runs. Follows the flight width until changed",
                    )
                )
                parameters.append(
                    (translate("BIM", "End angle"), record["end_angle"])
                )
                parameters.append(
                    (translate("BIM", "Exit direction"), exit_direction)
                )
                parameters.append(
                    (translate("BIM", "Exit width"), record["exit_width"])
                )
            turn_type_item = None
            for label, editor in parameters:
                child = QtGui.QTreeWidgetItem(root)
                child.setText(0, label)
                self.flight_tree.setItemWidget(child, 1, editor)
                if editor is record["angle"]:
                    record["angle_item"] = child
                if editor is record.get("exit_direction"):
                    record["exit_direction_item"] = child
                if editor is record.get("turn_type"):
                    turn_type_item = child
                if editor is record.get("exit_width"):
                    record["exit_width_item"] = child
                    child.setHidden(not self._turned_exit(record))
            if turn_type_item is not None:
                record["winding_items"] = []
                hide_winding = str(flight.TurnType) == "Landing"
                for label, editor in winding_rows:
                    child = QtGui.QTreeWidgetItem(turn_type_item)
                    child.setText(0, label)
                    child.setHidden(hide_winding)
                    self.flight_tree.setItemWidget(child, 1, editor)
                    record["winding_items"].append(child)
                record["turn_type_item"] = turn_type_item
                turn_type_item.setExpanded(flight.Name in unfolded)
            root.setExpanded(True)
            self.flight_editors.append(record)
            for key in ("left_length", "right_length"):
                editor = record.get(key)
                if editor:
                    editor.valueChanged.connect(
                        lambda _value, current=record, side=key: (
                            self._flight_length_changed(current, side)
                        )
                    )
            for key in ("inner_radius", "outer_radius"):
                editor = record[key]
                editor.valueChanged.connect(
                    lambda _value, current=record, radius=key: (
                        self._flight_radius_changed(current, radius)
                    )
                )
            for key in ("width", "angle"):
                editor = record.get(key)
                if editor:
                    editor.valueChanged.connect(
                        lambda _value, current=record: self._turn_geometry_changed(
                            current
                        )
                    )
            for key in ("start_angle", "end_angle"):
                editor = record.get(key)
                if editor:
                    editor.valueChanged.connect(
                        lambda _value, current=record: (
                            self._endpoint_angle_changed(current)
                        )
                    )
            editor = record.get("entry_direction")
            if editor:
                editor.currentIndexChanged.connect(self._apply)
            editor = record.get("exit_direction")
            if editor:
                editor.currentIndexChanged.connect(
                    lambda _index, current=record: self._exit_direction_changed(current)
                )
            if record.get("exit_width") is not None:
                record["exit_width"].valueChanged.connect(
                    lambda _value, current=record: self._exit_width_changed(current)
                )
            flight_type.currentIndexChanged.connect(
                lambda _index, current=record: self._flight_type_changed(
                    current
                )
            )
            record["rotation"].currentIndexChanged.connect(
                lambda _index, current=record: self._turn_geometry_changed(
                    current
                )
            )
            if record.get("turn_type") is not None:
                record["turn_type"].currentIndexChanged.connect(
                    lambda _index, current=record: self._turn_type_changed(
                        current
                    )
                )
            for key in ("winding_local", "winding_distant"):
                editor = record.get(key)
                if editor:
                    editor.valueChanged.connect(self._apply)
        self._refresh_landing_hints()
        self.flight_tabs.refresh(fixed_groups=1)

    def _refresh_landing_hints(self):
        """Mark the angle of the landings that the flights entering or
        leaving them sideways do not fit."""

        hint = translate(
            "BIM",
            "This landing only fits at 90 degrees: at another angle, the flight at its "
            "side partly overlaps it and leaves a gap beside it",
        )
        first_hint = translate(
            "BIM",
            "The angle of the first flight is not shown: choose another type for it, then "
            "this one again, to set it to 90 degrees",
        )
        for record in self.flight_editors:
            if "angle_item" in record:
                item, editor = record["angle_item"], record["angle"]
                label, tip = translate("BIM", "Angle"), hint
            elif "exit_direction_item" in record:
                item, editor = record["exit_direction_item"], record["exit_direction"]
                label, tip = translate("BIM", "Exit direction"), f"{hint}. {first_hint}"
            else:
                continue
            askew = self._landing_turns_askew(record["flight"])
            item.setText(0, "\u26a0 " + label if askew else label)
            font = item.font(0)
            font.setBold(askew)
            item.setFont(0, font)
            item.setData(0, QtCore.Qt.ForegroundRole, QtGui.QColor("#b71c1c") if askew else None)
            # The editor covers the second column.
            item.setToolTip(0, tip if askew else "")
            editor.setToolTip(tip if askew else "")

    def _landing_turns_askew(self, flight):
        """Return whether a flight before or after the straight landing
        ``flight`` meets its side at another angle than 90 degrees."""

        if not _is_landing_flight(flight) or str(flight.FlightType).startswith("Circular"):
            return False
        flights = get_flights(self.stair)
        turned = (flight != flights[0] and str(flight.EntryDirection) != "Straight") or (
            flight != flights[-1] and str(flight.ExitDirection) != "Straight"
        )
        return turned and abs(abs(_value(flight.Angle)) - 90.0) > 1e-3

    def _flight_length_changed(self, record, side):
        if self._loading:
            return
        self._sync_flight_length_editors(
            self.flight_editors.index(record),
            "LeftLength" if side == "left_length" else "RightLength",
        )
        self._apply()

    def _flight_radius_changed(self, record, radius):
        if self._loading:
            return
        self._sync_flight_radius_editors(
            self.flight_editors.index(record),
            "InnerRadius" if radius == "inner_radius" else "OuterRadius",
        )
        self._apply()

    @staticmethod
    def _turned_exit(record):
        editor = record.get("exit_direction")
        return (
            editor is not None
            and str(editor.itemData(editor.currentIndex())) != "Straight"
        )

    def _exit_direction_changed(self, record):
        if self._loading:
            return
        item = record.get("exit_width_item")
        if item is not None:
            item.setHidden(not self._turned_exit(record))
        self._apply()

    def _exit_width_changed(self, record):
        if self._loading:
            return
        # Set back to the flight width, it follows that width again.
        record["exit_width_auto"] = (
            abs(record["exit_width"].value() - record["width"].value()) < 1e-6
        )
        self._apply()

    def _turn_geometry_changed(self, record):
        if self._loading:
            return
        exit_width = record.get("exit_width")
        if exit_width is not None and record.get("exit_width_auto"):
            blocked = exit_width.blockSignals(True)
            exit_width.setValue(record["width"].value())
            exit_width.blockSignals(blocked)
        index = self.flight_editors.index(record)
        if self._editor_flight_type(record).startswith("Circular"):
            self._sync_flight_radius_editors(index)
        else:
            self._sync_flight_length_editors(index)
        self._sync_neighbour_length_editors(index)
        self._apply()

    def _turn_type_changed(self, record):
        if self._loading:
            return
        editor = record["turn_type"]
        is_landing = (
            str(editor.itemData(editor.currentIndex())) == "Landing"
        )
        for item in record.get("winding_items", ()):
            item.setHidden(is_landing)
        self._apply()

    def _endpoint_angle_changed(self, record):
        if self._loading:
            return
        self._sync_flight_length_editors(
            self.flight_editors.index(record), "LeftLength"
        )
        self._apply()

    def _flight_type_changed(self, record):
        if self._loading:
            return
        index = self.flight_editors.index(record)
        flight_type = self._editor_flight_type(record)
        flight = record["flight"]
        if flight_type == str(flight.FlightType):
            # Changed elsewhere meanwhile: the editors show it as it is.
            self._reload_flight_trees()
            return
        inputs = StairInputs(self.stair)
        type_before = str(flight.FlightType)
        if (
            flight_type.startswith("Circular")
            or flight_type.endswith("landing")
            or (
                type_before == "Straight landing"
                and has_square_landings(get_flights(self.stair))
            )
        ):
            directions = ("Straight", "Straight")
            if type_before == "Straight" and flight_type == "Straight landing":
                directions = turns_at_flight(self.stair, flight)
            was_updating = getattr(flight.Proxy, "_updating", False)
            flight.Proxy._updating = True
            try:
                flight.EntryDirection, flight.ExitDirection = directions
            finally:
                flight.Proxy._updating = was_updating
            for name, direction in zip(("entry_direction", "exit_direction"), directions):
                editor = record.get(name)
                if editor is not None:
                    blocked = editor.blockSignals(True)
                    self._select_data(editor, direction)
                    editor.blockSignals(blocked)
            for name in ("start_angle", "end_angle"):
                editor = record.get(name)
                if editor is not None:
                    blocked = editor.blockSignals(True)
                    editor.setValue(0.0)
                    editor.blockSignals(blocked)
        if flight_type.startswith("Circular"):
            record["angle"].setRange(0.01, 359.99)
            blocked = record["angle"].blockSignals(True)
            record["angle"].setValue(90.0)
            record["angle"].blockSignals(blocked)
            self._sync_flight_radius_editors(index)
        else:
            record["angle"].setRange(-360.0, 360.0)
            if flight_type.endswith("landing"):
                blocked = record["angle"].blockSignals(True)
                record["angle"].setValue(90.0)
                record["angle"].blockSignals(blocked)
            self._sync_flight_length_editors(index)
        self._sync_neighbour_length_editors(index)
        try:
            self._apply()
        except Exception as error:
            undo_type_change(inputs, flight, flight_type, error)
            self.stair.Document.recompute()
            self._after_rebuild()
        self._reload_flight_trees()

    def _reload_flight_trees(self):
        self._loading = True
        try:
            self._populate_flight_trees()
        finally:
            self._loading = False

    @staticmethod
    def _editor_flight_type(record):
        editor = record["flight_type"]
        return str(editor.itemData(editor.currentIndex()))

    def _editors_turn_landings_square(self):
        return landings_turn_square(
            (self._editor_flight_type(record), record["angle"].value())
            for record in self.flight_editors
        )

    def _sync_neighbour_length_editors(self, index):
        """Link the lengths beside a flight whose type or turn changed, and
        beside every landing when whether they turn square did."""

        neighbours = {index - 1, index + 1}
        flights = get_flights(self.stair)
        if (
            self._editors_turn_landings_square() != has_square_landings(flights)
            and not has_side_length_formula(flights)
        ):
            neighbours.update(range(len(self.flight_editors)))
        for neighbour in sorted(neighbours):
            if neighbour != index and 0 <= neighbour < len(self.flight_editors):
                self._sync_flight_length_editors(neighbour)

    def _sync_flight_length_editors(self, index, driver=None):
        record = self.flight_editors[index]
        if self._editor_flight_type(record).startswith("Circular"):
            self._sync_flight_radius_editors(index)
            return
        next_record = (
            self.flight_editors[index + 1]
            if index + 1 < len(self.flight_editors)
            else None
        )
        previous_record = (
            self.flight_editors[index - 1] if index > 0 else None
        )
        square_landings = self._editors_turn_landings_square() and not has_side_length_formula(
            get_flights(self.stair)
        )

        def beside_landing(neighbour):
            # The flights beside a square landing stop square at its edges.
            return square_landings and any(
                self._editor_flight_type(item).endswith("landing") for item in (record, neighbour)
            )

        incoming_straight_turn = (
            previous_record
            and not beside_landing(previous_record)
            and not self._editor_flight_type(previous_record).startswith(
                "Circular"
            )
            and abs(record["angle"].value()) > 1e-7
        )
        straight_turn = (
            next_record
            and not beside_landing(next_record)
            and not self._editor_flight_type(next_record).startswith("Circular")
            and abs(next_record["angle"].value()) > 1e-7
        )
        signed_length_difference = 0.0
        if incoming_straight_turn:
            turn_difference = straight_turn_side_difference(
                record["width"].value(),
                previous_record["width"].value(),
                record["angle"].value(),
            )
            rotation = record["rotation"]
            if str(rotation.itemData(rotation.currentIndex())) == "Right":
                turn_difference = -turn_difference
            signed_length_difference += turn_difference
        if straight_turn:
            turn_difference = straight_turn_side_difference(
                record["width"].value(),
                next_record["width"].value(),
                next_record["angle"].value(),
            )
            rotation = next_record["rotation"]
            if str(rotation.itemData(rotation.currentIndex())) == "Right":
                turn_difference = -turn_difference
            signed_length_difference += turn_difference
        all_straight = all(
            self._editor_flight_type(item) == "Straight"
            for item in self.flight_editors
        )
        if all_straight and index == 0 and record.get("start_angle") is not None:
            signed_length_difference += record["width"].value() * math.tan(
                math.radians(record["start_angle"].value())
            )
        if (
            all_straight
            and index == len(self.flight_editors) - 1
            and record.get("end_angle") is not None
        ):
            signed_length_difference -= record["width"].value() * math.tan(
                math.radians(record["end_angle"].value())
            )
        left, right = linked_flight_side_lengths_for_difference(
            record["left_length"].value(),
            record["right_length"].value(),
            signed_length_difference,
            driver,
        )
        for editor, value in (
            (record["left_length"], left),
            (record["right_length"], right),
        ):
            blocked = editor.blockSignals(True)
            editor.setValue(value)
            editor.blockSignals(blocked)

    def _sync_flight_radius_editors(self, index, driver=None):
        record = self.flight_editors[index]
        inner, outer = linked_circular_radii(
            record["inner_radius"].value(),
            record["outer_radius"].value(),
            record["width"].value(),
            driver,
        )
        for editor, value in (
            (record["inner_radius"], inner),
            (record["outer_radius"], outer),
        ):
            blocked = editor.blockSignals(True)
            editor.setValue(value)
            editor.blockSignals(blocked)

    def _add_flight(self):
        if self._loading:
            return
        self._loading = True
        try:
            flights = get_flights(self.stair)
            resize_flights(self.stair, len(flights) + 1)
            self.flight = self._first_flight()
            self._populate_flight_trees(added=True)
        finally:
            self._loading = False
        self.stair.Proxy.rebuild(self.stair, allow_structure_changes=True)
        self.stair.Document.recompute()
        self._refresh_diagnostics()
        self._update_regenerate_button()

    def _show_flight_context_menu(self, position):
        menu = QtGui.QMenu(self.flight_tree)
        add_action = menu.addAction(
            QtGui.QIcon(":/icons/Arch_Add.svg"),
            translate("BIM", "Add Flight"),
        )
        add_action.triggered.connect(self._add_flight)
        menu.addSeparator()
        delete_action = menu.addAction(
            QtGui.QIcon(":/icons/Arch_Remove.svg"),
            translate("BIM", "Delete Flight"),
        )
        delete_action.setEnabled(
            len(get_flights(self.stair)) > 1
            and self.flight_tabs.currentIndex() >= self.flight_tabs.fixed_groups
        )
        delete_action.triggered.connect(self._remove_flight)
        menu.exec_(self.flight_tree.viewport().mapToGlobal(position))

    def _remove_flight(self, *args):
        """Delete the flight the flight tree shows, once confirmed."""

        self._ask_flight_removal(self.flight_tabs.currentIndex() - self.flight_tabs.fixed_groups)

    def _ask_flight_removal(self, index):
        """Delete the flight at ``index`` if the user confirms it."""

        flights = get_flights(self.stair)
        if self._loading or len(flights) <= 1 or not 0 <= index < len(flights):
            return
        if self._confirm_flight_removal(flights[index]):
            self._remove_flight_at(index)

    def _confirm_flight_removal(self, flight):
        """Return whether the user confirms deleting ``flight``: a click
        missing a tab's label would otherwise delete it."""

        box = QtGui.QMessageBox(self.form)
        box.setIcon(QtGui.QMessageBox.Question)
        box.setWindowTitle(translate("BIM", "Delete Flight"))
        box.setText(translate("BIM", "Delete {}?").format(flight.Label))
        delete = box.addButton(translate("BIM", "Delete"), QtGui.QMessageBox.DestructiveRole)
        cancel = box.addButton(QtGui.QMessageBox.Cancel)
        box.setDefaultButton(cancel)
        box.exec_()
        return box.clickedButton() is delete

    def _remove_flight_at(self, index):
        """Delete the flight at ``index``, unless it is the only one."""

        flights = get_flights(self.stair)
        if self._loading or len(flights) <= 1 or not 0 <= index < len(flights):
            return
        selected_flight = flights[index]
        self._loading = True
        proxy = self.stair.Proxy
        proxy._updating = True
        try:
            self.stair.FlightsGroup.removeObject(selected_flight)
            self.stair.Document.removeObject(selected_flight.Name)
            remaining = get_flights(self.stair)
            if str(remaining[0].FlightType) == "Straight":
                remaining[0].Angle = 0.0
            for number, flight in enumerate(remaining, 1):
                flight.Label = f"{translate('BIM', 'Flight')} {number}"
            sync_all_flight_side_lengths(self.stair)
            self.flight = self._first_flight()
            self._populate_flight_trees(removed=index)
        finally:
            proxy._updating = False
            self._loading = False
        self.stair.Proxy.rebuild(self.stair, allow_structure_changes=True)
        self.stair.Document.recompute()
        self._refresh_diagnostics()
        self._update_regenerate_button()

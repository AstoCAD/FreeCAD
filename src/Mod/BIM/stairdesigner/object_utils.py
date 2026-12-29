# SPDX-License-Identifier: LGPL-2.1-or-later

"""Shared Stair Designer object and flight utilities."""

import math
import traceback

import FreeCAD
import Part

from .geometry_core import flights_meet_landings_square, landings_turn_square
from .geometry_joinery import MORTISE_WALL


QT_TRANSLATE_NOOP = FreeCAD.Qt.QT_TRANSLATE_NOOP
translate = FreeCAD.Qt.translate

def _add_property(obj, type_id, name, group, description, default=None, editor_mode=None):
    added = False
    if name not in obj.PropertiesList:
        obj.addProperty(type_id, name, group, description, locked=True)
        added = True
        if default is not None:
            setattr(obj, name, default)
    if editor_mode is not None:
        obj.setEditorMode(name, editor_mode)
    return added


def _add_link_property(
    obj,
    type_id,
    name,
    group,
    description,
    editor_mode=None,
):
    """Add a link with explicit scope, migrating an older link if needed."""

    previous = None
    if (
        name in obj.PropertiesList
        and obj.getTypeIdOfProperty(name) != type_id
    ):
        previous = getattr(obj, name)
        obj.setPropertyStatus(name, "-LockDynamic")
        obj.removeProperty(name)
    added = _add_property(
        obj,
        type_id,
        name,
        group,
        description,
        editor_mode=editor_mode,
    )
    if previous is not None:
        setattr(obj, name, previous)
    return added


def _quantity_value(value):
    return float(value.Value) if hasattr(value, "Value") else float(value)


def _first_flight(stair):
    flights = get_flights(stair)
    return flights[0] if flights else None


def get_flights(stair):
    """Return the stair flights in their document order."""

    group = getattr(stair, "FlightsGroup", None)
    if not group:
        return []
    return [
        obj
        for obj in group.Group
        if getattr(getattr(obj, "Proxy", None), "Type", "") == "Flight"
    ]


def first_step_rounded(stair, side):
    """Tell whether a wooden stair's first step is rounded on ``side``.

    A rounded end stands free in front of the stair: that side's board and
    rail start at the second riser. Only a straight flight entered straight
    has such an end: a stair entered from the side has its first step
    against a board there.
    """

    flights = get_flights(stair)
    return (
        bool(flights)
        and str(stair.StairType) != "Concrete"
        and str(flights[0].FlightType).startswith("Straight")
        and str(flights[0].EntryDirection) == "Straight"
        and str(getattr(stair, "RoundedFirstStep", "None")) in (side, "Both sides")
    )


def _side_insets(stair, flights):
    """Return each flight's ``(left, right)`` room beyond its steps' ends.

    A flight's width is the stair's whole width, as the opening it stands
    in: its boards and handrail posts stand within it, and its steps end
    short of it by the room they take on each side. A housed board stands
    out its thickness less the steps' housing in it, a notched one runs
    under the steps' ends; a post stands out half
    its size from the board's centre line, or from the steps' ends without
    a board, less the handrail's offset in. Only a wooden stair of straight
    flights has boards and posts beside its steps.
    """

    if str(stair.StairType) != "Wood" or any(
        _is_circular_flight(flight) or _is_landing_flight(flight) for flight in flights
    ):
        return [(0.0, 0.0)] * len(flights)
    stringers = list(getattr(getattr(stair, "StringersGroup", None), "Group", []) or [])
    post = max(
        _quantity_value(stair.HandrailPostWidth),
        _quantity_value(stair.HandrailPostThickness),
    ) / 2.0
    insets = []
    for flight in flights:
        sides = []
        for side in ("Left", "Right"):
            stringer_type = str(getattr(flight, f"{side}StringerType", "None"))
            thickness = _quantity_value(stair.StringerThickness)
            overlap = _quantity_value(stair.StringerStepOverlap)
            part = next(
                (
                    part
                    for part in stringers
                    if getattr(part, "SourceFlight", None) == flight
                    and str(getattr(part, "Side", "")) == side
                ),
                None,
            )
            if part is not None:
                if getattr(part, "OverrideThickness", False):
                    thickness = _quantity_value(part.Thickness)
                if getattr(part, "OverrideStepOverlap", False):
                    overlap = _quantity_value(part.StepOverlap)
            # The board's centre line, out from the steps' ends.
            if stringer_type == "Housed stringer":
                center = thickness / 2.0 - overlap
            elif stringer_type in ("Notched stringer", "Cut stringer"):
                # Under the steps' ends.
                center = -(overlap + thickness / 2.0)
            else:
                center = None
            room = 0.0 if center is None else center + thickness / 2.0
            if bool(getattr(flight, f"{side}HandrailEnabled", False)):
                room = max(
                    room,
                    (center or 0.0) - _quantity_value(stair.HandrailOffset) + post,
                )
            sides.append(max(room, 0.0))
        insets.append(tuple(sides))
    return insets


def _turned_opening(stair, flight, at_start):
    """Return how far beyond its boards' plan a turned entry or exit opens.

    The steps there reach the floor at the stair's outline, past the room
    the turned side's board and posts take (see ``_side_insets``). 0 for a
    straight entry or exit.
    """

    flights = get_flights(stair)
    if flight not in flights:
        return 0.0
    direction = str(flight.EntryDirection if at_start else flight.ExitDirection).lower()
    if direction == "straight":
        return 0.0
    # As the stair's plan last took them.
    insets = getattr(getattr(stair, "Proxy", None), "plan_insets", None)
    if insets is None or len(insets) != len(flights):
        insets = _side_insets(stair, flights)
    return insets[flights.index(flight)][0 if "left" in direction else 1]


def _is_circular_flight(flight):
    return str(flight.FlightType).startswith("Circular")


def _is_landing_flight(flight):
    return str(flight.FlightType).endswith("landing")


def has_square_landings(flights):
    """Tell whether all straight landings among ``flights`` turn square."""

    return landings_turn_square(
        (flight.FlightType, _quantity_value(flight.Angle)) for flight in flights
    )


def _has_endpoint_angle(flight):
    return (
        abs(_quantity_value(flight.StartAngle)) > 1e-7
        or abs(_quantity_value(flight.EndAngle)) > 1e-7
    )


def _flight_length(flight):
    if _is_circular_flight(flight) and all(
        name in flight.PropertiesList for name in ("InnerRadius", "OuterRadius")
    ):
        center_radius = (
            _quantity_value(flight.InnerRadius)
            + _quantity_value(flight.OuterRadius)
        ) / 2.0
        sweep = math.radians(min(abs(_quantity_value(flight.Angle)), 359.999))
        return max(center_radius * sweep, 0.01)
    return (
        _quantity_value(flight.LeftLength) + _quantity_value(flight.RightLength)
    ) / 2.0


def _flight_path_dimension(flight):
    if _is_circular_flight(flight):
        return _quantity_value(flight.InnerRadius)
    return _flight_length(flight)


def _flight_path_specs(flights):
    """Return the flights as the path geometry takes them."""

    return [
        (
            str(flight.FlightType),
            _flight_path_dimension(flight),
            _quantity_value(flight.Width),
            _quantity_value(flight.Angle),
            str(flight.Rotation),
            str(flight.EntryDirection),
            str(flight.ExitDirection),
        )
        for flight in flights
    ]


def flights_end_square(flights):
    """Tell whether the ``flights`` beside landings end square at them. The
    side lengths are linked where the landings only turn square: they need
    not change with a landing's length."""

    return flights_meet_landings_square(_flight_path_specs(flights))


def has_landings_met_square(flights):
    """Tell whether there are straight landings among ``flights`` and the
    flights beside all of them end square at them."""

    return any(
        str(flight.FlightType) == "Straight landing" for flight in flights
    ) and flights_end_square(flights)


def joins_askew(flights, index):
    """Tell whether the flight at ``index`` is a straight landing another one
    joins from a side, at another angle than 90 degrees: there its plate meets
    that one with a corner only."""

    flight = flights[index]
    if str(flight.FlightType) != "Straight landing" or landings_turn_square(
        [(flight.FlightType, _quantity_value(flight.Angle))]
    ):
        return False
    return (index > 0 and str(flight.EntryDirection) != "Straight") or (
        index < len(flights) - 1 and str(flight.ExitDirection) != "Straight"
    )


def has_askew_landing(flights):
    return any(joins_askew(flights, index) for index in range(len(flights)))


def linked_flight_side_lengths(
    left_length,
    right_length,
    next_width=0.0,
    next_rotation=None,
    driver=None,
):
    """Return linked rail lengths while preserving the requested input."""

    difference = max(float(next_width), 0.0) if next_rotation else 0.0
    signed_difference = (
        -difference if str(next_rotation) == "Right" else difference
    )
    return linked_flight_side_lengths_for_difference(
        left_length,
        right_length,
        signed_difference,
        driver,
    )


def linked_flight_side_lengths_for_difference(
    left_length,
    right_length,
    signed_difference,
    driver=None,
):
    """Link rails to a signed ``right length - left length`` constraint."""

    minimum = 1.0
    left = max(float(left_length), minimum)
    right = max(float(right_length), minimum)
    difference = float(signed_difference)

    if driver == "LeftLength":
        left = max(left, minimum, minimum - difference)
        right = left + difference
    elif driver == "RightLength":
        right = max(right, minimum, minimum + difference)
        left = right - difference
    else:
        center_length = (left + right) / 2.0
        left = center_length - difference / 2.0
        right = center_length + difference / 2.0
        if min(left, right) < minimum:
            adjustment = minimum - min(left, right)
            left += adjustment
            right += adjustment
    return left, right


def straight_turn_side_difference(current_width, next_width, angle):
    """Return the signed outer-minus-inner length at a straight-flight miter."""

    radians = math.radians(abs(float(angle)))
    sine = abs(math.sin(radians))
    if sine < 1e-7:
        return 0.0
    return (
        max(float(next_width), 0.0)
        - max(float(current_width), 0.0) * math.cos(radians)
    ) / sine


def has_side_length_formula(flights):
    """Tell whether a formula sets a rail length of one of the ``flights``.

    It puts its length back, and the other side after it: in such a stair the
    turns at square landings go on counting for how the sides differ. Linked
    otherwise, a stair of an older document would get shorter.
    """

    return any(
        path.lstrip(".") in {"LeftLength", "RightLength"}
        for flight in flights
        for path, *_ in flight.ExpressionEngine
    )


def flight_side_length_difference(stair, flight):
    """Return the required signed right-minus-left rail length.

    The flights beside a square landing stop square at its edges, whichever
    way the stair turns there: neither they nor the landing differ for it,
    but with a formula on a rail length.
    """

    if _is_circular_flight(flight):
        return 0.0
    flights = get_flights(stair)
    try:
        index = flights.index(flight)
    except ValueError:
        return 0.0
    square_landings = has_square_landings(flights) and not has_side_length_formula(flights)

    def beside_landing(neighbour):
        return square_landings and (_is_landing_flight(neighbour) or _is_landing_flight(flight))

    difference = 0.0
    previous_flight = flights[index - 1] if index > 0 else None
    if (
        previous_flight
        and not _is_circular_flight(previous_flight)
        and not beside_landing(previous_flight)
        and abs(_quantity_value(flight.Angle)) > 1e-7
    ):
        turn_difference = straight_turn_side_difference(
            _quantity_value(flight.Width),
            _quantity_value(previous_flight.Width),
            _quantity_value(flight.Angle),
        )
        if str(flight.Rotation) == "Right":
            turn_difference = -turn_difference
        difference += turn_difference
    next_flight = flights[index + 1] if index + 1 < len(flights) else None
    if (
        next_flight
        and not _is_circular_flight(next_flight)
        and not beside_landing(next_flight)
        and abs(_quantity_value(next_flight.Angle)) > 1e-7
    ):
        turn_difference = straight_turn_side_difference(
            _quantity_value(flight.Width),
            _quantity_value(next_flight.Width),
            _quantity_value(next_flight.Angle),
        )
        if str(next_flight.Rotation) == "Right":
            turn_difference = -turn_difference
        difference += turn_difference
    all_straight = all(
        str(item.FlightType) == "Straight" for item in flights
    )
    if all_straight and index == 0:
        difference += _quantity_value(flight.Width) * math.tan(
            math.radians(
                min(max(_quantity_value(flight.StartAngle), -89.0), 89.0)
            )
        )
    if all_straight and index == len(flights) - 1:
        difference -= _quantity_value(flight.Width) * math.tan(
            math.radians(
                min(max(_quantity_value(flight.EndAngle), -89.0), 89.0)
            )
        )
    return difference


def linked_circular_radii(inner_radius, outer_radius, width, driver=None):
    """Return radii linked by the flight width while preserving the driver."""

    minimum = 1.0
    width = max(float(width), minimum)
    inner = max(float(inner_radius), minimum)
    outer = max(float(outer_radius), minimum + width)
    if driver == "OuterRadius":
        inner = outer - width
    else:
        outer = inner + width
    return inner, outer


def sync_circular_radii(flight, driver=None):
    """Link a circular flight's inner and outer radii through its width."""

    inner, outer = linked_circular_radii(
        _quantity_value(flight.InnerRadius),
        _quantity_value(flight.OuterRadius),
        _quantity_value(flight.Width),
        driver,
    )
    proxy = getattr(flight, "Proxy", None)
    was_updating = getattr(proxy, "_updating", False)
    if proxy:
        proxy._updating = True
    try:
        flight.InnerRadius = inner
        flight.OuterRadius = outer
    finally:
        if proxy:
            proxy._updating = was_updating


def sync_flight_side_lengths(stair, flight, driver=None):
    """Link one flight's rail lengths to the turn into its next flight."""

    if _is_circular_flight(flight):
        sync_circular_radii(flight, driver)
        return
    flights = get_flights(stair)
    if flight not in flights:
        return
    left, right = linked_flight_side_lengths_for_difference(
        _quantity_value(flight.LeftLength),
        _quantity_value(flight.RightLength),
        flight_side_length_difference(stair, flight),
        driver,
    )
    proxy = getattr(flight, "Proxy", None)
    was_updating = getattr(proxy, "_updating", False)
    if proxy:
        proxy._updating = True
    try:
        flight.LeftLength = left
        flight.RightLength = right
    finally:
        if proxy:
            proxy._updating = was_updating


def link_unlinked_side_lengths(stair, flights):
    """Link the rail lengths of those straight ``flights`` that are not. They
    keep their center lengths, which are what is built: one too short for
    that is left as it is, and so are all with a formula on one. Return
    whether any was changed."""

    if has_side_length_formula(get_flights(stair)):
        return False
    changed = False
    for flight in flights:
        if _is_circular_flight(flight):
            continue
        lengths = _quantity_value(flight.LeftLength), _quantity_value(flight.RightLength)
        difference = flight_side_length_difference(stair, flight)
        linked = linked_flight_side_lengths_for_difference(*lengths, difference)
        if (
            abs(lengths[1] - lengths[0] - difference) > 1e-6
            and abs(sum(linked) - sum(lengths)) <= 1e-6
        ):
            sync_flight_side_lengths(stair, flight)
            changed = True
    return changed


def link_lengths_beside_landings(stair):
    """Link the rail lengths of landings the flights beside them meet square,
    and of those flights, in a document where they differed for the turns
    there. The stair stays the same, so no flight is left touched for it."""

    flights = get_flights(stair)
    if any("FlightType" not in flight.PropertiesList for flight in flights):
        return
    if not has_landings_met_square(flights):
        return
    untouched = [flight for flight in flights if "Touched" not in flight.State]
    changed = link_unlinked_side_lengths(
        stair,
        [
            flight
            for index, flight in enumerate(flights)
            if any(
                str(near.FlightType) == "Straight landing"
                for near in flights[max(index - 1, 0) : index + 2]
            )
        ],
    )
    for flight in untouched:
        flight.purgeTouched()
    if changed:
        FreeCAD.Console.PrintMessage(
            translate(
                "BIM",
                "{}: the side lengths beside its landing were adjusted, "
                "the middle lengths were kept.",
            ).format(stair.Label)
            + "\n"
        )


def turns_at_flight(stair, flight):
    """Return the ``(EntryDirection, ExitDirection)`` for a landing put in
    the place of a straight ``flight``, which keeps the stair's turns there
    where they are square."""

    flights = get_flights(stair)
    index = flights.index(flight)
    # Its own angle is still that of the turn before it.
    if not has_square_landings([other for other in flights if other != flight]):
        return "Straight", "Straight"

    def turned(corner, neighbour):
        if (
            not 0 < corner < len(flights)
            or str(flights[neighbour].FlightType) != "Straight"
            or abs(_quantity_value(flights[corner].Angle)) <= 1e-7
        ):
            return None
        return str(flights[corner].Rotation).lower()

    entry, leaving = turned(index, index - 1), turned(index + 1, index + 1)
    if not landings_turn_square(
        ("Straight landing", _quantity_value(flights[corner].Angle))
        for corner, turns in ((index, entry), (index + 1, leaving))
        if turns
    ):
        return "Straight", "Straight"
    return (
        f"From {entry}" if entry else "Straight",
        f"To {leaving}" if leaving else "Straight",
    )


def sync_all_flight_side_lengths(stair):
    """Link all rail lengths without changing the flights' center lengths."""

    for flight in get_flights(stair):
        sync_flight_side_lengths(stair, flight)


_INPUT_TYPES = {
    "App::PropertyAngle",
    "App::PropertyBool",
    "App::PropertyDistance",
    "App::PropertyEnumeration",
    "App::PropertyInteger",
    "App::PropertyIntegerConstraint",
    "App::PropertyLength",
    "App::PropertyPercent",
}


def _input_values(obj):
    return {
        name: getattr(obj, name)
        for name in obj.PropertiesList
        if obj.getTypeIdOfProperty(name) in _INPUT_TYPES
    }


def _set_input_values(obj, values):
    """Set the ``values`` that differ, and tell whether any did."""

    changed = False
    for name, value in values.items():
        current = getattr(obj, name, None)
        if getattr(current, "Value", current) != getattr(value, "Value", value):
            setattr(obj, name, value)
            changed = True
    return changed


class StairInputs:
    """What a stair is built from, to take it back to after a change it
    cannot be built with: its own settings, its flights' and those of its
    generated parts, which a rebuild may have removed before it failed.

    ``before`` is the ``(object, property, value)`` of a setting that has
    changed already.
    """

    def __init__(self, stair, before=None):
        self.stair = stair
        self.values = [(obj, _input_values(obj)) for obj in (stair, *get_flights(stair))]
        if before is not None:
            changed, name, value = before
            next(values for obj, values in self.values if obj == changed)[name] = value
        self.parts = {
            key: (part.ID, _input_values(part)) for key, part in self._generated_parts().items()
        }

    def value(self, changed, name):
        """Return the value a setting of ``changed`` goes back to."""

        return next(values for obj, values in self.values if obj == changed)[name]

    def _generated_parts(self):
        return {
            (part.StairDesignerRole, part.Index, getattr(part, "BoardIndex", 0)): part
            for name in ("StepsGroup", "StringersGroup", "HandrailsGroup")
            for part in getattr(getattr(self.stair, name, None), "Group", [])
            if getattr(part, "GeneratedBy", "") == self.stair.Name
        }

    def restore(self):
        """Set the inputs back and rebuild the stair as it was."""

        proxies = [obj.Proxy for obj, _values in self.values]
        were_updating = [getattr(proxy, "_updating", False) for proxy in proxies]
        try:
            for proxy in proxies:
                proxy._updating = True
            for obj, values in self.values:
                _set_input_values(obj, values)
        finally:
            for proxy, was_updating in zip(proxies, were_updating):
                proxy._updating = was_updating
        for flight, _values in self.values[1:]:
            flight.Proxy._update_dimension_visibility(flight)
        self.stair.Proxy.rebuild(self.stair, allow_structure_changes=True)
        made_again = [
            _set_input_values(part, self.parts[key][1])
            for key, part in self._generated_parts().items()
            if key in self.parts and part.ID != self.parts[key][0]
        ]
        if any(made_again):
            self.stair.Proxy.rebuild(self.stair, allow_structure_changes=True)


def _first_line(error):
    """Return what an error says, on one line: the kernel's can have more."""

    lines = [line.strip() for line in str(error).splitlines() if line.strip()]
    return lines[0] if lines else type(error).__name__


def undo_type_change(inputs, flight, flight_type, error):
    """Take a stair back to ``inputs`` as it cannot be built with ``flight``
    a ``flight_type``, and tell the user."""

    # Called while the error is handled.
    FreeCAD.Console.PrintLog(traceback.format_exc())
    message = translate(
        "BIM", "{}: the type stays '{}', the stair cannot be built with '{}': {}"
    ).format(
        flight.Label,
        inputs.value(flight, "FlightType"),
        flight_type,
        _first_line(error),
    )
    try:
        inputs.restore()
    except Exception as error_before:
        # The inputs are back at least.
        FreeCAD.Console.PrintLog(traceback.format_exc())
        message += ". " + translate(
            "BIM", "It cannot be built with the type before either: {}"
        ).format(_first_line(error_before))
    FreeCAD.Console.PrintError(message + "\n")


def _uses_native_container_placement(stair):
    """Return whether FreeCAD applies the Stair placement to its children."""

    return stair.hasExtension("App::GeoFeatureGroupExtensionPython")


def tread_back_extension(stair):
    """Return how far a wooden stair's tread runs on behind the face of the
    riser above it: into that riser, and under it unless the riser has
    priority and comes down in front of the tread."""

    if not stair.RisersEnabled:
        return 0.0
    extension = max(_quantity_value(stair.StepRiserOverlap), 0.0)
    if not stair.PriorityToRiser:
        extension += max(_quantity_value(stair.RiserThickness), 0.01)
    return extension


def riser_offset_limit(step_thickness):
    """Return the least offset of a riser let into a tread: its groove
    keeps ``MORTISE_WALL`` of the tread, which it would otherwise part."""

    return min(MORTISE_WALL - float(step_thickness), 0.0)


def riser_offsets(stair):
    """Return the ``(upper, lower)`` offsets the stair's risers are made with.

    They are those asked for, a negative one no deeper than the tread it
    lets the riser into allows. A riser with priority comes down in front
    of the tread before it instead of standing on it: a wooden one goes on
    down as far as asked, on a cast stair it stands on the concrete.
    """

    limit = riser_offset_limit(_quantity_value(stair.StepThickness))
    upper = max(_quantity_value(stair.RiserUpperOffset), limit)
    lower = _quantity_value(stair.RiserLowerOffset)
    if not stair.PriorityToRiser:
        lower = max(lower, limit)
    elif str(stair.StairType) == "Concrete":
        lower = max(lower, 0.0)
    return upper, lower


def riser_offsets_at(stair, on_lower_floor, at_upper_floor):
    """Return the ``(upper, lower)`` offsets of one of the stair's risers.

    The first riser, ``on_lower_floor``, is not let down into the floor, nor
    the one closing the stair, ``at_upper_floor``, up past the upper floor:
    neither has a tread there to be let into.
    """

    upper, lower = riser_offsets(stair)
    return (
        max(upper, 0.0) if at_upper_floor else upper,
        max(lower, 0.0) if on_lower_floor else lower,
    )


def upper_floor_elevation(stair):
    """Return the elevation the stair climbs to; landings alone climb to none."""

    if _quantity_value(stair.RiserHeight) <= 1e-7:
        return 0.0
    return _quantity_value(stair.FloorHeight)


def _child_placement(stair):
    """Return the placement for geometry already expressed in stair space."""

    return (
        FreeCAD.Placement()
        if _uses_native_container_placement(stair)
        else stair.Placement
    )


def _clear_wedges(part):
    """Forget the wedges of the housings a board had, for the bill of materials."""

    for name in ("TreadWedges", "RiserWedges"):
        if getattr(part, name, None):
            setattr(part, name, [])


def _set_global_shape(part, shape):
    """Assign a shape built in document coordinates, keeping the placement.

    The part's placement moves whatever shape it is given, so the shape is
    first taken back to the part's own coordinates, geometry included: a
    shape that only carried the inverse placement would lose it again as
    the part's placement is restored.
    """

    placement = part.Placement
    part.Shape = (
        shape.copy()
        if placement.isIdentity()
        else shape.transformed(placement.inverse().toMatrix(), True)
    )
    part.Placement = placement


def _global_component_shape(parts):
    """Collect manufactured solids, excluding plan and configuration objects."""
    shapes = []
    for part in parts:
        if not hasattr(part, "Shape") or part.Shape.isNull():
            continue
        shape = part.Shape.copy()
        shape.Placement = part.getGlobalPlacement()
        if shape.Solids:
            shapes.append(shape)
    return Part.makeCompound(shapes) if shapes else Part.Shape()


def _combined_placement(stair, local_placement):
    if _uses_native_container_placement(stair):
        return local_placement
    return stair.Placement.multiply(local_placement)

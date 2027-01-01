# SPDX-License-Identifier: LGPL-2.1-or-later

"""Stringer object generation and planar connection helpers."""

from dataclasses import replace
import functools
import math
import traceback

import FreeCAD
import Part

from .geometry_core import landings_turn_square
from .geometry_stringer_path import (
    PROFILE_MAXIMUM_PITCH,
    _circular_stringer_data,
    _stringer_elevations,
    boundary_stringer_runs,
    notched_stringer_throat,
    planar_stringer_sections,
    straight_stringer_sections,
    stringer_flight_runs,
)
from .geometry_joinery import make_stair_joinery
from .geometry_stringer_shapes import (
    housed_board_supports,
    level_board_corners,
    make_housed_stringer_shape,
    make_notched_stringer_shape,
    make_short_housed_stringer_shape,
)

QT_TRANSLATE_NOOP = FreeCAD.Qt.QT_TRANSLATE_NOOP
translate = FreeCAD.Qt.translate

from .geometry_tangent import _tangent_path_primitives
from .object_components import (
    _generated_parts,
    _make_component_group,
    _resize_generated_parts,
    _set_generated_properties,
)

from .object_utils import (
    _add_link_property,
    _add_property,
    _child_placement,
    _clear_wedges,
    _first_line,
    _flight_path_specs,
    _has_endpoint_angle,
    _is_landing_flight,
    _quantity_value,
    _set_global_shape,
    _turned_opening,
    first_step_rounded,
    flights_end_square,
    get_flights,
    has_askew_landing,
    has_landings_met_square,
    joins_askew,
    upper_floor_elevation,
)

# Which of two housed stringers turning a corner keeps the level block
# where they cross and runs through the corner: the one arriving at the
# corner from below, or the one leaving it upwards. The other is cut back
# and butts against it.
CORNER_BLOCK_OWNERS = ("Lower board", "Upper board")
# Below this volume, in mm3, a board is as good as empty: such pieces are about
# 0.01 mm thick.
FILM_VOLUME = 100.0


def _is_film(shape):
    return abs(shape.Volume) < FILM_VOLUME


# A step this near to a board or a post touches it: far above the error of a
# cut, which is below 0.001 mm, and far below any gap that is meant.
TOUCH = 0.01


def _held(step, holders):
    """Tell whether one of ``holders``, shapes with their boxes and corners,
    touches ``step``."""

    box = step.BoundBox
    box.enlarge(TOUCH)
    near = [holder for holder in holders if box.intersect(holder[1])]
    # The one reaching farthest into its box most likely holds it.
    near.sort(key=lambda item: box.intersected(item[1]).DiagonalLength, reverse=True)
    # A housing or a notch mostly has a corner on the step, told much sooner
    # than the distance.
    try:
        return (
            len(step.Solids) == 1
            and any(
                box.isInside(corner) and step.isInside(corner, TOUCH, True)
                for _shape, _box, corners in near
                for corner in corners
            )
        ) or any(step.distToShape(shape)[0] < TOUCH for shape, _box, _corners in near)
    except (Part.OCCError, FreeCAD.Base.CADKernelError, RuntimeError):
        # Not known: say nothing.
        return True


def _board_or_none(build, *args, reasons=None, film=False):
    """Return the board ``build`` makes, or None where it comes out empty or the
    kernel or a check on the way refuses it: that leaves the others. ``reasons``
    takes why. A film of a board counts as empty but where ``film`` allows it."""

    reason = "it comes out empty"
    try:
        shape = build(*args)
        if shape is not None and not shape.isNull() and (film or not _is_film(shape)):
            return shape
    except (Part.OCCError, FreeCAD.Base.CADKernelError, ValueError) as error:
        FreeCAD.Console.PrintLog(traceback.format_exc())
        reason = _first_line(error)
    if reasons is not None:
        reasons.append(reason)
    return None


def _side_label(flight, side):
    return (
        translate("BIM", "{} left") if side == "Left" else translate("BIM", "{} right")
    ).format(flight.Label)


def _name_sides(stair, status, sides):
    """Add ``status`` with the names of ``sides`` to the stair's, and tell the
    reason of each in the report view."""

    if not sides:
        return
    stair.GeometryStatus = status.format(stair.GeometryStatus, ", ".join(sides))
    reasons = "; ".join(f"{name}: {reason}" for name, reason in sides.items())
    FreeCAD.Console.PrintWarning(f"{stair.Label}: {stair.GeometryStatus} ({reasons})\n")


def _unmade_status():
    return translate("BIM", "{}; no board could be made on: {}")


# Two boards all but in line would meet farther than this from the nosing
# they share: they are taken as parallel.
SEAM_MAXIMUM_DISTANCE = 100000.0

# A board's line farther than this from its flight's side, or turned by more
# degrees against it, is not the flight's.
ASTRAY_DISTANCE = 100.0
ASTRAY_ANGLE = 1.0

# A handrail span shorter than this at either end of a side is not built: two
# posts that close are one newel. The neighbouring span's post serves it.
HANDRAIL_MINIMUM_END_SPAN = 200.0


def _stringer_run_plane(sections, side, width, on_most=False):
    """Return a flat board plane and its selected side-rail line.

    ``on_most`` takes the line most of the sections across the board end on,
    not the first one's: beside a sharp corner some end past it, on the far
    side of the stair's outline.
    """

    candidates = [
        section for section in sections if section.locked_to_flight
    ] or list(sections)
    counts = {}
    for section in candidates:
        key = (
            round(section.tangent[0], 6),
            round(section.tangent[1], 6),
        )
        counts[key] = counts.get(key, 0) + 1
    tangent_key = max(counts, key=counts.get)
    reference = min(
        candidates,
        key=lambda section: (
            section.tangent[0] - tangent_key[0]
        ) ** 2
        + (section.tangent[1] - tangent_key[1]) ** 2,
    )
    length = math.hypot(*tangent_key)
    direction = (
        tangent_key[0] / max(length, 1e-9),
        tangent_key[1] / max(length, 1e-9),
    )
    normal = (-direction[1], direction[0])
    if on_most:
        along = [
            section for section in candidates if math.dist(section.tangent, direction) < 1e-4
        ] or [reference]
        lines = [
            normal[0] * point[0] + normal[1] * point[1]
            for point in (getattr(section, side.lower()) for section in along)
        ]
        reference = max(
            zip(along, lines), key=lambda item: sum(abs(item[1] - line) < 1.0 for line in lines)
        )[0]
    selected_origin = (
        reference.left if side == "Left" else reference.right
    )
    right_origin = selected_origin
    if side == "Left":
        right_origin = (
            selected_origin[0] - normal[0] * width,
            selected_origin[1] - normal[1] * width,
        )
    return (
        (right_origin, direction),
        (selected_origin, direction),
    )


def _straight_flight_plane(flights, flight_index, layouts, sections, side):
    """Return the board plane and side-rail line of a straight flight's run.

    A straight flight's board lies on its side, known from its layout. The
    sections square to the flight give the same line; without any, as when
    balancing turns every nosing of a short flight, a guess from the others
    would tilt the board. The last of them is the next flight's first one,
    which may be square to that one alone.
    """

    flight = flights[flight_index]
    if str(flight.FlightType) == "Straight" and not has_askew_landing(flights):
        if any(str(before.FlightType) != "Straight" for before in flights[:flight_index]):
            return _nosing_ends_plane(flights, flight_index, layouts, sections, side)
        if flight_index < len(layouts):
            lines = _layout_stringer_run_plane(layouts[flight_index], side)
            # Rounded as the direction of a landing in line with it, see
            # ``_landing_direction``.
            x, y = (round(value, 6) for value in lines[0][1])
            length = math.hypot(x, y)
            return tuple((origin, (x / length, y / length)) for origin, _exact in lines)
    # The boards of a landing turning askew lie along the flight before it. The
    # next flight's, on their right line, would end at those: some at the wrong
    # place, some not at all.
    # The layouts do not follow a circular flight or the turns of a landing.
    laid_end_to_end = all(
        str(before.FlightType) == "Straight" for before in flights[: flight_index + 1]
    )
    if (
        str(flight.FlightType) == "Straight"
        and flight_index < len(layouts)
        and (
            _has_endpoint_angle(flight)
            or not any(
                section.locked_to_flight
                and (section.flight_index == flight_index or not laid_end_to_end)
                for section in sections
            )
        )
    ):
        return _layout_stringer_run_plane(layouts[flight_index], side)
    width = _steps_width(flights, flight_index, layouts)
    if str(flight.FlightType) == "Straight landing" and flights_end_square(flights):
        return _square_landing_plane(flight, sections, side, width)
    return _stringer_run_plane(sections, side, width, has_landings_met_square(flights))


def _nosing_ends_plane(flights, flight_index, layouts, sections, side):
    """Return what ``_straight_flight_plane`` does behind a landing or circular
    flight: the layouts do not follow those. The flight's path gives
    the direction, rounded as ``_stringer_run_plane`` does, and the line is the
    one most of the flight's own nosings end on, the one nearest the path's
    where as many end on others: winders end on the neighbours' sides too. One
    nosing alone tells nothing: there the path's side is the line.
    """

    _specs, path = _tangent_path_primitives(_flight_path_specs(flights))
    step = path[flight_index]
    direction = tuple(round(value, 6) for value in step["tangent"])
    length = math.hypot(*direction)
    direction = (direction[0] / length, direction[1] / length)
    normal = (-direction[1], direction[0])

    def across(point):
        return normal[0] * point[0] + normal[1] * point[1]

    beside = across(step["start"]) + step["width"] / (2.0 if side == "Left" else -2.0)
    points = [
        getattr(section, side.lower())
        for section in sections
        if section.flight_index == flight_index
    ]
    ends = [across(point) for point in points]

    def shared(end):
        return sum(abs(end - other) < 1.0 for other in ends)

    line = max(ends, key=lambda end: (shared(end), -abs(end - beside)), default=beside)
    if shared(line) < 2:
        line = beside
    origin = (normal[0] * line, normal[1] * line)
    right = line - (_steps_width(flights, flight_index, layouts) if side == "Left" else 0.0)
    return ((normal[0] * right, normal[1] * right), direction), (origin, direction)


def _path_side(flights, flight_index, side):
    """Return where a side of a flight starts, its direction and its length, by
    the flights' path."""

    _specs, path = _tangent_path_primitives(_flight_path_specs(flights))
    step = path[flight_index]
    along = step["tangent"]
    half = step["width"] / (2.0 if side == "Left" else -2.0)
    start = step.get("face_start", step["start"])
    return (start[0] - along[1] * half, start[1] + along[0] * half), along, step["length"]


def _board_line_astray(flights, flight_index, layouts, sections, side):
    """Return how a straight flight's board is away from its side, as a text,
    or None where it lies along it: beside the flight's path, or where its
    nosings end, which a stair crossing itself moves. With a landing turning
    askew, landings count too."""

    askew = has_askew_landing(flights)
    straight = str(flights[flight_index].FlightType) == "Straight"
    if not straight and (not askew or str(flights[flight_index].FlightType) != "Straight landing"):
        return None
    _plane, (origin, direction) = _straight_flight_plane(
        flights, flight_index, layouts, sections, side
    )
    if any(str(flight.FlightType) != "Straight" for flight in flights):
        start, along, _length = _path_side(flights, flight_index, side)
    elif flight_index < len(layouts):
        start, along = _layout_stringer_run_plane(layouts[flight_index], side)[1]
    else:
        return None
    turned = math.degrees(
        math.atan2(
            along[0] * direction[1] - along[1] * direction[0],
            along[0] * direction[0] + along[1] * direction[1],
        )
    )
    if abs(turned) > ASTRAY_ANGLE:
        return f"turned by {abs(turned):.0f} degrees"
    if not askew:
        ends = [start] + [
            getattr(section, side.lower())
            for section in sections
            if section.flight_index == flight_index
        ]
    elif straight:
        # A single nosing may end on a line the board is on by mistake.
        ends = [_nosing_ends_plane(flights, flight_index, layouts, sections, side)[1][0]]
    else:
        ends = [start]
    aside = min(
        abs((end[0] - origin[0]) * direction[1] - (end[1] - origin[1]) * direction[0])
        for end in ends
    )
    # There a board may follow the side of a landing little narrower than its flight.
    limit = ASTRAY_DISTANCE / 2.0 if askew else ASTRAY_DISTANCE
    return f"{aside:.0f} mm aside" if aside > limit else None


def _board_ends_astray(flights, flight_index, side, points):
    """Return how far a flight's board runs on past the flight beside a landing
    turning askew, as a text, or None. ``points`` are the board's corners in
    the stair's space."""

    beside = {index for index in range(len(flights)) if joins_askew(flights, index)}
    at_start = flight_index and beside & {flight_index - 1, flight_index}
    at_end = flight_index < len(flights) - 1 and beside & {flight_index, flight_index + 1}
    if not at_start and not at_end or str(flights[flight_index].FlightType).startswith("Circular"):
        return None
    start, along, length = _path_side(flights, flight_index, side)
    reach = [
        (point.x - start[0]) * along[0] + (point.y - start[1]) * along[1] for point in points
    ]
    if at_start and min(reach, default=0.0) < -ASTRAY_DISTANCE:
        return f"begins {-min(reach):.0f} mm too early"
    if at_end and max(reach, default=0.0) > length + ASTRAY_DISTANCE:
        return f"ends {max(reach) - length:.0f} mm too late"
    return None


def _landing_direction(flight, sections):
    """Return the direction a straight landing runs in, from its first
    section, which a flight beside it gives when it is entered from a side.

    It is rounded as ``_stringer_run_plane`` does: the lines of a board in
    line with it would meet anywhere along them otherwise.
    """

    ahead = sections[0].tangent
    angle = {"From left": 1.0, "From right": -1.0}.get(str(flight.EntryDirection), 0.0)
    angle *= math.radians(abs(_quantity_value(flight.Angle)))
    direction = (
        round(ahead[0] * math.cos(angle) - ahead[1] * math.sin(angle), 6),
        round(ahead[0] * math.sin(angle) + ahead[1] * math.cos(angle), 6),
    )
    length = max(math.hypot(*direction), 1e-9)
    return (direction[0] / length, direction[1] / length)


def _square_landing_plane(flight, sections, side, depth):
    """Return what ``_stringer_run_plane`` does for a straight landing
    ``depth`` across whose turns are square.

    Its first section stands across it, or lies along its near edge where it
    is entered from a side: the flight before it stops there. The last one
    may lie along an edge as well.
    """

    direction = _landing_direction(flight, sections)
    # Where the stair enters it: on its near edge, its left line, where it
    # turns left, else on the middle line. It need not be as wide as a flight.
    entry = sections[0].center
    to_left = {"From left": 0.0, "From right": depth}.get(str(flight.EntryDirection), depth / 2.0)
    left, right = (
        (entry[0] - direction[1] * across, entry[1] + direction[0] * across)
        for across in (to_left, to_left - depth)
    )
    return (right, direction), (left if side == "Left" else right, direction)


def _turned_side(flights, index):
    """Return the side the stair turns to where the flight at ``index``
    begins, ``None`` where it goes straight on or begins itself.

    A square landing's entry and exit say it for its ends, a flight's
    rotation for any other corner.
    """

    if not 0 < index < len(flights):
        return None
    before, flight = flights[index - 1], flights[index]
    if not flights_end_square(flights):
        turn = str(flight.Rotation)
    elif "Straight landing" in (str(before.FlightType), str(flight.FlightType)):
        # Of two landings in a row, either may turn there.
        turn = " ".join(
            str(getattr(landing, direction))
            for landing, direction in ((before, "ExitDirection"), (flight, "EntryDirection"))
            if str(landing.FlightType) == "Straight landing"
        )
    else:
        turn = str(flight.Rotation)
    return next((side for side in ("Left", "Right") if side.lower() in turn.lower()), None)


def _steps_width(flights, flight_index, layouts):
    """Return the width of a flight's steps: its layout's, within the
    flight's own width beside its boards and posts."""

    if flight_index < len(layouts):
        return max(float(layouts[flight_index]["width"]), 0.01)
    return max(_quantity_value(flights[flight_index].Width), 0.01)


def _layout_stringer_run_plane(layout, side):
    """Return the exact side plane from a straight flight layout."""

    heading = math.radians(float(layout["heading"]))
    direction = (math.cos(heading), math.sin(heading))
    normal = (-direction[1], direction[0])
    width = max(float(layout["width"]), 0.01)
    placement = layout["placement"]
    right_origin = (placement.Base.x, placement.Base.y)
    selected_origin = right_origin
    if side == "Left":
        selected_origin = (
            right_origin[0] + normal[0] * width,
            right_origin[1] + normal[1] * width,
        )
    return (
        (right_origin, direction),
        (selected_origin, direction),
    )


def _line_intersection(first, second):
    first_origin, first_direction = first
    second_origin, second_direction = second
    denominator = (
        first_direction[0] * second_direction[1]
        - first_direction[1] * second_direction[0]
    )
    if abs(denominator) < 1e-9:
        return None
    difference = (
        second_origin[0] - first_origin[0],
        second_origin[1] - first_origin[1],
    )
    distance = (
        difference[0] * second_direction[1]
        - difference[1] * second_direction[0]
    ) / denominator
    return (
        first_origin[0] + first_direction[0] * distance,
        first_origin[1] + first_direction[1] * distance,
    )


def _stringer_center_offset(profile):
    """Return how far a board's centre line lies in from its rail line."""

    thickness = max(float(profile["Thickness"]), 0.01)
    overlap = float(profile["StepOverlap"])
    return (
        overlap - thickness / 2.0
        if profile["StringerType"] == "Housed stringer"
        else overlap + thickness / 2.0
    )


def _stringer_center_line(rail_line, side, profile):
    """Return the plan centerline of a straight stringer board."""

    origin, direction = rail_line
    inward = (
        (direction[1], -direction[0])
        if side == "Left"
        else (-direction[1], direction[0])
    )
    center_offset = _stringer_center_offset(profile)
    return (
        (
            origin[0] + inward[0] * center_offset,
            origin[1] + inward[1] * center_offset,
        ),
        direction,
    )


def _seam_of_lines(lines, flight_runs, run_index, side):
    """Return where the lines of a run and the next one meet, or ``None``
    where they are parallel, or so nearly that no board reaches there."""

    seam = _line_intersection(lines[run_index], lines[run_index + 1])
    shared = getattr(flight_runs[run_index][1][-1], side.lower())
    if seam is None or math.dist(seam, shared) > SEAM_MAXIMUM_DISTANCE:
        return None
    return seam


def _shift_line_point(point, line, distance):
    direction = line[1]
    return (
        point[0] + direction[0] * distance,
        point[1] + direction[1] * distance,
    )


def _planar_stringer_runs(
    flight_runs,
    flights,
    side,
    profiles=None,
    layouts=None,
):
    """Keep each straight-flight board planar and butt adjacent boards."""

    profiles = profiles or {}
    layouts = layouts or []
    planes = {}
    center_lines = {}
    for run_index, (flight_index, sections) in enumerate(flight_runs):
        if str(flights[flight_index].FlightType).startswith("Straight"):
            planes[run_index] = _straight_flight_plane(
                flights, flight_index, layouts, sections, side
            )
            if flight_index in profiles:
                center_lines[run_index] = _stringer_center_line(
                    planes[run_index][1],
                    side,
                    profiles[flight_index],
                )
    rail_lines = {run_index: plane[1] for run_index, plane in planes.items()}
    square_landings = flights_end_square(flights)
    result = []
    seamed = {}
    landings = {}
    for run_index, (flight_index, sections) in enumerate(flight_runs):
        flight = flights[flight_index]
        if not str(flight.FlightType).startswith("Straight"):
            result.append((flight_index, sections))
            continue

        start_seam = None
        end_seam = None
        butts_previous, butts_following = _run_butts_neighbours(
            flight_runs, flights, run_index
        )
        if butts_previous:
            previous_index = flight_runs[run_index - 1][0]
            previous_profile = profiles.get(previous_index)
            current_profile = profiles.get(flight_index)
            if previous_profile and current_profile:
                center_seam = _seam_of_lines(center_lines, flight_runs, run_index - 1, side)
                if center_seam is not None:
                    start_seam = _shift_line_point(
                        center_seam,
                        center_lines[run_index],
                        previous_profile["Thickness"] / 2.0,
                    )
            else:
                start_seam = _seam_of_lines(rail_lines, flight_runs, run_index - 1, side)
                if start_seam is not None:
                    start_seam = _shift_line_point(
                        start_seam,
                        planes[run_index][1],
                        -_bearing_under_landing(
                            flights, flight_index, previous_index, side, profiles
                        ),
                    )
        if butts_following:
            following_index = flight_runs[run_index + 1][0]
            current_profile = profiles.get(flight_index)
            following_profile = profiles.get(following_index)
            if current_profile and following_profile:
                center_seam = _seam_of_lines(center_lines, flight_runs, run_index, side)
                if center_seam is not None:
                    end_seam = _shift_line_point(
                        center_seam,
                        center_lines[run_index],
                        following_profile["Thickness"] / 2.0,
                    )
            else:
                end_seam = _seam_of_lines(rail_lines, flight_runs, run_index, side)
                if end_seam is not None:
                    end_seam = _shift_line_point(
                        end_seam,
                        planes[run_index][1],
                        _bearing_under_landing(
                            flights, flight_index, following_index, side, profiles
                        ),
                    )

        # The riser shared by two boards is projected onto their seam. When
        # it really crosses this board, keep it there as a nosing as well.
        sections = list(sections)
        if end_seam is not None and _section_on_rail(
            sections[-1], side, planes[run_index][1]
        ):
            edge = sections[-1]
            start, direction = getattr(edge, side.lower()), planes[run_index][1][1]
            beside_landing = square_landings and any(
                _is_landing_flight(flights[index])
                for index in (flight_index, flight_runs[run_index + 1][0])
            )
            if beside_landing and (
                (end_seam[0] - start[0]) * direction[0] + (end_seam[1] - start[1]) * direction[1]
            ) > 1.0:
                # Beside a landing the board climbs on to the seam, past the
                # edge the flight stops at.
                sections[-1] = replace(edge, level_to_next=False)
                sections.append(edge)
            elif (
                not beside_landing
                or not _is_landing_flight(flight)
                or profiles.get(flight_index, {}).get("StringerType") != "Notched stringer"
            ):
                # A landing's own notched board ends there, without a riser.
                sections.append(edge)
        # The top of the step the board begins on: behind that riser when it
        # crosses this board too, else the riser's own.
        start_step = sections[0].top_elevation
        if start_seam is not None and _section_on_rail(
            sections[0], side, planes[run_index][1]
        ):
            sections.insert(0, sections[0])
            start_step = flight_runs[run_index - 1][1][-2].top_elevation
        board_line = planes[run_index][0]
        right_origin, direction = board_line
        result.append(
            (
                flight_index,
                planar_stringer_sections(
                    sections,
                    side,
                    right_origin,
                    math.degrees(math.atan2(direction[1], direction[0])),
                    _steps_width(flights, flight_index, layouts),
                    start_seam,
                    end_seam,
                    (
                        profiles[flight_index].get("Nosing", 0.0)
                        if profiles.get(flight_index, {}).get(
                            "StringerType"
                        )
                        == "Housed stringer"
                        else 0.0
                    ),
                ),
            )
        )
        seamed[len(result) - 1] = (start_seam is not None, end_seam is not None, start_step)
        if square_landings and _is_landing_flight(flight):
            landings[len(result) - 1] = flight_runs[run_index][1][0].top_elevation
    _blend_stringer_seams(result, seamed, landings, side)
    return result


def _bearing_under_landing(flights, flight_index, landing_index, side, profiles):
    """Return how far a flight's notched board runs on under the landing
    beside it, a square one which has no board of its own there to lie on.

    Only on the side the stair turns to, and without a newel at the corner:
    the other side's board runs under the whole landing.
    """

    landing = flights[landing_index]
    profile = profiles.get(flight_index)
    if (
        profile is None
        or landing_index in profiles
        or profile["StringerType"] != "Notched stringer"
        or str(landing.FlightType) != "Straight landing"
        or not flights_end_square(flights)
        or _turned_side(flights, max(flight_index, landing_index)) != side
        or any(
            bool(getattr(flights[index], f"{side}HandrailEnabled", False))
            for index in (flight_index, landing_index)
        )
    ):
        return 0.0
    return min(
        max(profile["StepOverlap"], 0.0) + profile["Thickness"],
        _quantity_value(landing.Width) / 2.0,
    )


def _run_butts_neighbours(flight_runs, flights, run_index):
    """Return whether a run's board butts the previous and following board.

    Adjacent straight flights share a seam where their side boards meet.
    """

    flight_index = flight_runs[run_index][0]

    def straight_neighbour(neighbour_run_index, step):
        if not 0 <= neighbour_run_index < len(flight_runs):
            return False
        neighbour_index = flight_runs[neighbour_run_index][0]
        return neighbour_index == flight_index + step and str(
            flights[neighbour_index].FlightType
        ).startswith("Straight")

    return (
        straight_neighbour(run_index - 1, -1),
        straight_neighbour(run_index + 1, 1),
    )


def _endpoint_boundary_boards(
    flight_runs,
    flights,
    run_index,
    planar_sections,
    side,
    footprint,
    include_post_sections=False,
):
    """Return the boards of a flight with a turning entry or exit.

    The boards follow the footprint around the entry or exit turn. Where the
    flight butts a neighbouring straight flight, they start or end at the
    seam ``_planar_stringer_runs`` placed in ``planar_sections``, as the
    neighbour's board does, instead of at the shared nosing. That nosing can
    lie far from the corner when a winder spans it.
    """

    sections = list(flight_runs[run_index][1])
    butts_previous, butts_following = _run_butts_neighbours(
        flight_runs, flights, run_index
    )
    start_seam = end_seam = None
    if planar_sections and butts_previous:
        start_seam = getattr(planar_sections[0], side.lower())
        sections = list(flight_runs[run_index - 1][1][:-1]) + sections
    if planar_sections and butts_following:
        end_seam = getattr(planar_sections[-1], side.lower())
        sections = sections + list(flight_runs[run_index + 1][1][1:])
    return boundary_stringer_runs(
        sections,
        side,
        footprint,
        include_post_sections=include_post_sections,
        start_seam=start_seam,
        end_seam=end_seam,
    )


def _section_on_rail(section, side, rail_line):
    origin, direction = rail_line
    point = section.left if side == "Left" else section.right
    return abs(
        direction[0] * (point[1] - origin[1])
        - direction[1] * (point[0] - origin[0])
    ) < 1.0


def _blend_stringer_seams(runs, seamed, landings, side):
    """Give two boards meeting at a seam one common, interpolated height, or
    beside a landing its own: ``landings`` has it for the runs that are one.
    Between two landings it is the second one's where the first one's board
    runs on past the edge they share, else the first one's.

    The seam lies between the last nosing of one board and the first nosing
    of the next. Using the elevation of the shared riser there instead would
    raise a sharp peak over a winder spanning the corner.
    """

    def distance(first, second):
        first = first.left if side == "Left" else first.right
        second = second.left if side == "Left" else second.right
        return math.dist(first, second)

    for index in range(len(runs) - 1):
        if not seamed.get(index, (False, False))[1] or not seamed.get(
            index + 1, (False, False)
        )[0]:
            continue
        before = runs[index][1]
        after = runs[index + 1][1]
        if len(before) < 2 or len(after) < 2:
            continue
        incoming = distance(before[-2], before[-1])
        outgoing = distance(after[0], after[1])
        if incoming + outgoing < 1e-6:
            continue
        low = before[-2].top_elevation
        high = after[1].top_elevation
        following = landings.get(index + 1)
        elevation = landings.get(index, following)
        if following is not None and low > following - 1e-6:
            elevation = following
        if elevation is None:
            elevation = low + (high - low) * incoming / (incoming + outgoing)
        before[-1] = replace(
            before[-1], top_elevation=elevation, profile_nosing_aligned=True
        )
        after[0] = replace(
            after[0],
            top_elevation=elevation,
            step_elevation=seamed[index + 1][2],
            profile_nosing_aligned=True,
        )


def _stringer_parts_for_flights(
    group,
    stair,
    role,
    flight_runs,
    flights,
    allow_structure_changes,
):
    """Match generated stringers to source flights without losing overrides."""

    existing = _generated_parts(group, stair, role)
    unused = list(existing)
    result = []
    for flight_index, _sections in flight_runs:
        source_flight = flights[flight_index]
        part = next(
            (
                candidate
                for candidate in unused
                if "SourceFlight" in candidate.PropertiesList
                and candidate.SourceFlight == source_flight
            ),
            None,
        )
        if part is None:
            part = next(
                (
                    candidate
                    for candidate in unused
                    if int(getattr(candidate, "FlightIndex", 0))
                    == flight_index + 1
                ),
                None,
            )
        if part is None and allow_structure_changes:
            part = stair.Document.addObject(
                "Part::Feature", f"{stair.Name}_{role}"
            )
            _set_generated_properties(part, stair, role)
            group.addObject(part)
        if part is None:
            continue
        if part in unused:
            unused.remove(part)
        _add_link_property(
            part,
            "App::PropertyLinkGlobal",
            "SourceFlight",
            "Stair Designer",
            "Source flight for this stringer",
            editor_mode=2,
        )
        part.SourceFlight = source_flight
        result.append(part)

    if allow_structure_changes:
        for part in unused:
            group.removeObject(part)
            stair.Document.removeObject(part.Name)
    return result


def _stringer_board_parts(group, stair, side, part, count, allow_structure_changes):
    """Return the parts holding a flight side's boards besides its main one.

    A flight whose entry or exit turns is built from several boards, each a
    piece of timber of its own. The flight's stringer part keeps the main
    board, and the overrides; each other board is a part following it.
    """

    role = f"{side}StringerBoard"
    parts = [
        candidate
        for candidate in _generated_parts(group, stair, role)
        if getattr(candidate, "SourceFlight", None) == part.SourceFlight
    ]
    parts.sort(key=lambda candidate: int(getattr(candidate, "BoardIndex", 0)))
    while allow_structure_changes and len(parts) < count:
        board = stair.Document.addObject("Part::Feature", f"{stair.Name}_{role}")
        _set_generated_properties(board, stair, role)
        group.addObject(board)
        parts.append(board)
    for board in parts:
        _add_link_property(
            board,
            "App::PropertyLinkGlobal",
            "SourceFlight",
            "Stair Designer",
            "Source flight for this stringer board",
            editor_mode=2,
        )
        _add_property(
            board,
            "App::PropertyInteger",
            "BoardIndex",
            "Stair Designer",
            "Position of this board along its flight side",
            0,
            editor_mode=2,
        )
        for name, type_id in (
            ("Side", "App::PropertyString"),
            ("StringerType", "App::PropertyString"),
            ("Thickness", "App::PropertyLength"),
            ("StepOverlap", "App::PropertyDistance"),
        ):
            _add_property(board, type_id, name, "Stringer", f"Stringer {name}", editor_mode=1)
            setattr(board, name, getattr(part, name))
        board.SourceFlight = part.SourceFlight
        board.FlightIndex = part.FlightIndex
        board.Index = part.Index
    return parts


def _remove_generated_parts(group, stair, parts):
    for part in parts:
        group.removeObject(part)
        stair.Document.removeObject(part.Name)


def _flight_side_stringers(stringers, flight, side):
    """Return the stringer parts of a flight side: its main part first."""

    parts = [
        part
        for part in stringers
        if getattr(part, "SourceFlight", None) == flight
        and str(getattr(part, "Side", "")) == side
    ]
    parts.sort(key=lambda part: str(getattr(part, "StairDesignerRole", "")).endswith("Board"))
    return parts


def _set_stringer_part_properties(
    part,
    stair,
    source_flight,
    side,
    stringer_type,
    defaults,
):
    """Create and synchronize one stringer's per-property overrides."""

    _add_property(
        part,
        "App::PropertyString",
        "Side",
        "Stringer",
        "Side of the source flight",
        side,
        editor_mode=1,
    )
    _add_property(
        part,
        "App::PropertyString",
        "StringerType",
        "Stringer",
        "Construction type inherited from the stair",
        stringer_type,
        editor_mode=1,
    )
    part.Side = side
    part.StringerType = stringer_type
    part.SourceFlight = source_flight

    definitions = (
        (
            "Thickness",
            "App::PropertyLength",
            "OverrideThickness",
            "Override the default stringer thickness",
        ),
        (
            "Width",
            "App::PropertyLength",
            "OverrideWidth",
            "Override the default or automatic stringer width",
        ),
        (
            "StepOverlap",
            "App::PropertyDistance",
            "OverrideStepOverlap",
            "Override the default step overlap",
        ),
        (
            "NosingOffset",
            "App::PropertyLength",
            "OverrideNosingPosition",
            "Override the default position above the nosings",
        ),
        (
            "UndersideOffset",
            "App::PropertyLength",
            "OverrideUndersidePosition",
            "Override the default timber left under the step housings",
        ),
    )
    for name, type_id, override_name, description in definitions:
        _add_property(
            part,
            "App::PropertyBool",
            override_name,
            "Stringer overrides",
            description,
            False,
        )
        _add_property(
            part,
            type_id,
            name,
            "Stringer overrides",
            f"Effective stringer {name.lower()}",
            defaults[name],
        )
        overridden = bool(getattr(part, override_name))
        if not overridden:
            setattr(part, name, defaults[name])
        part.setEditorMode(name, 0 if overridden else 1)

    directions = ["Perpendicular", "Vertical"]
    for name, override_name, description in (
        (
            "NosingOffsetDirection",
            "OverrideNosingPosition",
            "Direction used for the position above nosings",
        ),
        (
            "UndersideOffsetDirection",
            "OverrideUndersidePosition",
            "Direction used for the position below steps",
        ),
    ):
        added = _add_property(
            part,
            "App::PropertyEnumeration",
            name,
            "Stringer overrides",
            description,
        )
        current_direction = defaults[name] if added else str(getattr(part, name))
        setattr(part, name, directions)
        overridden = bool(getattr(part, override_name))
        if not overridden:
            current_direction = defaults[name]
        setattr(
            part,
            name,
            current_direction if current_direction in directions else "Perpendicular",
        )
        part.setEditorMode(name, 0 if overridden else 1)

    for name, override_name, description, override_description in (
        (
            "StartCornerBlock",
            "OverrideStartCornerBlock",
            "Board keeping the corner block where the start board of a side "
            "entry meets this flight's stringer",
            "Override the default board keeping the corner block at the side entry",
        ),
        (
            "EndCornerBlock",
            "OverrideEndCornerBlock",
            "Board keeping the corner block at the top of this flight's "
            "stringer, where it meets the next flight's stringer or the end "
            "board of a side exit",
            "Override the default board keeping the corner block at the top",
        ),
    ):
        _add_property(
            part,
            "App::PropertyBool",
            override_name,
            "Stringer overrides",
            override_description,
            False,
        )
        added = _add_property(
            part,
            "App::PropertyEnumeration",
            name,
            "Stringer overrides",
            description,
        )
        current_owner = defaults["CornerBlock"] if added else str(getattr(part, name))
        setattr(part, name, list(CORNER_BLOCK_OWNERS))
        overridden = bool(getattr(part, override_name))
        if not overridden:
            current_owner = defaults["CornerBlock"]
        setattr(
            part,
            name,
            current_owner if current_owner in CORNER_BLOCK_OWNERS else CORNER_BLOCK_OWNERS[0],
        )
        part.setEditorMode(name, 0 if overridden else 1)


def _show_corner_block_settings(part, corners):
    """Show a stringer's corner block settings for the ``corners`` its
    boards turn, ``"Start"`` and ``"End"``, and hide the others."""

    for corner in ("Start", "End"):
        name = f"{corner}CornerBlock"
        override_name = f"Override{name}"
        if corner in corners:
            part.setEditorMode(override_name, 0)
            part.setEditorMode(name, 0 if getattr(part, override_name) else 1)
        else:
            part.setEditorMode(override_name, 2)
            part.setEditorMode(name, 2)


def _newel_at_corner(flights, flight_index, side, at_end, short_flights=()):
    """Tell whether the corner a flight's side starts from, or ends on with
    ``at_end``, is a newel post's.

    A handrail has a post wherever its side turns, so the newel is there
    when this side of the flight has a handrail, or this side of the flight
    it meets at that corner. A short board, of the ``short_flights``, is
    built to end on the newel its winders converge on: the corner at its
    end is a newel's with or without a handrail.
    """

    met = flight_index + (1 if at_end else -1)
    if (flight_index if at_end else met) in short_flights:
        return True
    return any(
        bool(getattr(flights[index], f"{side}HandrailEnabled", False))
        for index in (flight_index, met)
        if 0 <= index < len(flights)
    )


def _bear_fans_without_newels(boards, side, at_start, at_end, between):
    """Leave the treads converging on a corner of a turned entry or exit to
    the boards where no newel stands on it.

    ``boundary_stringer_runs`` gives the nosings sharing a corner to a newel.
    Without one there, at the boards' start (``at_start`` tells of a newel),
    at their end (``at_end``) or where two of them meet (``between``), the
    boards carry those treads themselves: following the other nosings alone,
    they would pass above or below them.
    """

    ends = [getattr(boards[0][0], side.lower()), getattr(boards[-1][-1], side.lower())]

    def newel_at(point):
        for end, newel in zip(ends, (at_start, at_end)):
            if math.dist(point, end) < 1e-6:
                return newel
        return between

    return [
        [
            replace(section, profile_at_newel=False)
            if section.profile_at_newel and not newel_at(getattr(section, side.lower()))
            else section
            for section in board
        ]
        for board in boards
    ]


def _carry_inner_corner_fans(boards, side, at_start, at_end, reach, rise):
    """Hand the fan treads at an inner corner to the newel standing there.

    On the inner side of a turn the winders converge on the corner. Where a
    newel stands there, at the boards' start with ``at_start`` and at their
    end with ``at_end``, the nosings within ``reach`` of the corner, the
    newel's size, are carried by it as at a flight's end newel: they do not
    bend the board's upper edge, nor sink its lower one. Without a newel the
    boards carry those treads themselves, and meet at the corner.

    A short board between two newels may be left with a few winders' nosings
    close together, a ``rise`` each apart. Following those alone it would
    climb to metres above the stair, so it keeps them all.
    """

    def climbs_too_steeply(sections):
        left = [
            (getattr(section, side.lower()), top)
            for section, top in zip(sections, _stringer_elevations(sections, rise))
            if not section.profile_at_newel
        ]
        if len(left) < 2:
            return False
        run = max(math.dist(left[0][0], point) for point, _top in left)
        return left[-1][1] - left[0][1] > 2.0 * PROFILE_MAXIMUM_PITCH * run

    def carry(sections, from_end):
        if not sections:
            return sections
        points = [getattr(section, side.lower()) for section in sections]
        corner = points[-1] if from_end else points[0]
        return [
            replace(section, profile_at_newel=True)
            if math.dist(point, corner) < reach
            else section
            for section, point in zip(sections, points)
        ]

    carried = list(boards)
    if at_start and carried:
        carried[0] = carry(carried[0], False)
    if at_end and carried:
        carried[-1] = carry(carried[-1], True)
    return [
        whole if climbs_too_steeply(board) else board for whole, board in zip(boards, carried)
    ]


def _main_board_index(boards, sections, side):
    """Return which of a flight side's ``boards`` runs along the flight,
    whose side ``sections`` follow it: the others turn the corners of a side
    entry, before it, and of a side exit, after it."""

    def along(points):
        span = (points[-1][0] - points[0][0], points[-1][1] - points[0][1])
        length = math.hypot(*span)
        return (span[0] / length, span[1] / length) if length > 1e-9 else (0.0, 0.0)

    def points(board):
        return [getattr(section, side.lower()) for section in board]

    direction = along(points(sections))
    return max(
        range(len(boards)),
        key=lambda index: sum(a * b for a, b in zip(along(points(boards[index])), direction)),
        default=0,
    )


def _board_length(sections, side):
    """Return the length in plan of a board along ``side`` of ``sections``,
    along the circle where the side runs round one: straight across, a board
    most of the way round would be next to nothing."""

    points = [getattr(section, side.lower()) for section in sections]
    circular = _circular_stringer_data(sections, side, 0.01, 0.0, False)
    if circular is not None:
        profile = circular["profile"]
        radii = [math.dist(point, profile.center[:2]) for point in points]
        radius = sum(radii) / len(radii)
        if all(abs(found - radius) <= max(radius, 1.0) * 1e-5 for found in radii):
            return abs(profile.sweep) * radius
    return math.dist(points[0], points[-1])


def _side_length(flights, flight_index, sections, side):
    """Return the length of a flight's side, a square landing's along it:
    turned to one side and back to the other, the flights end at opposite
    edges of the landing."""

    flight = flights[flight_index]
    if str(flight.FlightType) != "Straight landing" or not flights_end_square(flights):
        return _board_length(sections, side)
    start, end = (getattr(section, side.lower()) for section in (sections[0], sections[-1]))
    along = _landing_direction(flight, sections)
    return abs((end[0] - start[0]) * along[0] + (end[1] - start[1]) * along[1])


def _shorter_than_a_going(stair, flights, flight_index, sections, side):
    """Tell whether a flight side with a housed board, or a square landing's
    with any, is shorter than one going of the stair.

    Notched, a landing's short side needs no board where the stair turns to
    it: those of the flights run on under it. Elsewhere it has one, unless it
    has no length.
    """

    flight = flights[flight_index]
    square_landing = str(flight.FlightType) == "Straight landing" and flights_end_square(flights)
    stringer_type = str(getattr(flight, f"{side}StringerType"))
    if stringer_type != "Housed stringer" and not (
        stringer_type == "Notched stringer" and square_landing
    ):
        return False
    length = _side_length(flights, flight_index, sections, side)
    if stringer_type == "Notched stringer" and side not in (
        _turned_side(flights, flight_index),
        _turned_side(flights, flight_index + 1),
    ):
        return length < _quantity_value(stair.StringerThickness)
    return length < _quantity_value(stair.TreadWidth)


def _beside_square_landing(flights, flight_index):
    """Tell whether a flight begins or ends at a landing, all of the stair's
    turning square."""

    def is_landing(corner):
        if not 0 < corner < len(flights):
            return False
        before, flight = flights[corner - 1], flights[corner]
        if str(before.FlightType) == str(flight.FlightType) == "Straight":
            return str(flight.TurnType) == "Landing" and landings_turn_square(
                [("Straight landing", _quantity_value(flight.Angle))]
            )
        return "Straight landing" in (str(before.FlightType), str(flight.FlightType))

    return flights_end_square(flights) and (
        is_landing(flight_index) or is_landing(flight_index + 1)
    )


def _climbs_square_to_its_risers(stair, sections, side):
    """Tell whether each step of ``sections``, landings aside, runs along
    ``side`` square to both its risers, no steeper than a board can."""

    steps = [
        (front, rear) for front, rear in zip(sections, sections[1:]) if not front.landing_to_next
    ]
    for front, rear in steps:
        start = getattr(front, side.lower())
        end = getattr(rear, side.lower())
        going = math.dist(start, end)
        if going * PROFILE_MAXIMUM_PITCH < _quantity_value(stair.RiserHeight):
            return False
        along = ((end[0] - start[0]) / going, (end[1] - start[1]) / going)
        if any(
            math.dist(along, section.tangent) > 1e-4 for section in (front, rear)
        ):
            return False
    return bool(steps)


def _within_joined_newel(flights, flight_index, sections, side):
    """Tell whether the handrail posts at both ends of a flight's side are
    one newel, reaching over the whole side: so short a span between two
    others takes no rail."""

    return (
        0 < flight_index < len(flights) - 1
        and all(
            bool(getattr(flights[index], f"{side}HandrailEnabled", False))
            for index in (flight_index - 1, flight_index, flight_index + 1)
        )
        and _board_length(sections, side) < HANDRAIL_MINIMUM_END_SPAN
    )


def _too_short_to_house(stair, flights, flight_index, sections, side):
    """Tell whether a flight side is too short for a regular housed board.

    A side shorter than one going runs from the first riser to a corner
    newel, and the winders converging on that newel end a few centimetres
    in front of it. A board of the regular width following their nosings
    would climb almost vertically. The stair's first flight gets a short
    board standing on the floor there, see
    ``make_short_housed_stringer_shape``; elsewhere the newels at both ends
    of the side carry those steps.

    Beside a square landing the steps can lie square to such a side: no
    newel is near them, and a regular board carries them, unless the side's
    two newels are one. Behind a rounded first step, that one does not count.
    """

    if not _shorter_than_a_going(stair, flights, flight_index, sections, side):
        return False
    if not _beside_square_landing(flights, flight_index):
        return True
    if flight_index == 0 and first_step_rounded(stair, side):
        sections = sections[1:]
    return not _climbs_square_to_its_risers(stair, sections, side) or _within_joined_newel(
        flights, flight_index, sections, side
    )


def _housed_start_extension(stair, flight, stringer_type):
    """Return how far the first flight's board runs before its first riser.

    A housed board holds the first tread up to its nosing tip, so its length
    beyond the first step counts from there. A notched board carries the
    tread from below and the nosing overhangs it. A flight entering from the
    side starts at the newel its fan treads converge on, which stays there.
    """

    if str(flight.EntryDirection) != "Straight":
        # The steps reach the floor beyond the boards' plan; the board
        # across the flight's start runs to the first riser there.
        return _turned_opening(stair, flight, True)
    extension = _quantity_value(stair.StringerStartExtension)
    if stringer_type == "Housed stringer":
        extension += _quantity_value(stair.Nosing)
    return extension


def _housed_end_extension(stair, flight, side, stringer_type):
    """Return how far the last flight's last board runs past its end.

    A flight turning at its exit wraps its outer side around the top: that
    side's last board runs across the flight and ends at the final riser,
    with the last tread's nosing overhanging it as the first tread's does at
    the bottom. A housed board holds that nosing too. The final riser stands
    at the floor, beyond the boards' plan by the turned side's room.
    """

    extension = _quantity_value(stair.StringerEndExtension)
    exit_direction = str(flight.ExitDirection)
    if exit_direction != "Straight" and side.lower() not in exit_direction.lower():
        extension += _turned_opening(stair, flight, False)
        if stringer_type == "Housed stringer":
            extension += _quantity_value(stair.Nosing)
    return extension


class StairStringerMixin:
    """Implementation methods grouped by responsibility."""

    def _runs_out_across(self, flight_index, side, points):
        """Return how far ``points`` of a board, in the stair's space, reach
        across its flight, or None where they stay beside its line."""

        if (flight_index, side) not in self._board_lines:
            return None
        ((x, y), along), limit = self._board_lines[flight_index, side]
        out = max(abs((p.x - x) * along[1] - (p.y - y) * along[0]) for p in points)
        return out if out > limit else None

    def _failed_boards(self, stair, boards):
        """Return why finished ``boards``, pairs of a part and its shape, are
        left out, by the names of the parts: the joints have left them as good
        as empty, or they run out across their flight. Beside a landing turning
        askew those stay and are named, see ``_name_boards_astray``."""

        to_stair_space = _child_placement(stair).inverse()
        askew = has_askew_landing(get_flights(stair))
        failed = {}
        for part, shape in boards:
            if getattr(part, "GeneratedBy", "") != stair.Name:
                continue
            if _is_film(shape):
                failed[part.Name] = "it comes out empty"
            elif not askew:
                points = [to_stair_space.multVec(vertex.Point) for vertex in shape.Vertexes]
                out = self._runs_out_across(part.FlightIndex - 1, part.Side, points)
                if out:
                    failed[part.Name] = f"it runs out {out:.0f} mm across"
        return failed

    def _leave_out_boards(self, stair, failed=None):
        """Take away the boards ``_failed_boards`` finds, ``failed`` or all there
        are, and name the sides then without one. A side of no length misses
        none."""

        boards = [
            part
            for part in (stair.StringersGroup.Group if stair.StringersGroup else [])
            if getattr(part, "GeneratedBy", "") == stair.Name and not part.Shape.isNull()
        ]
        if failed is None:
            failed = self._failed_boards(stair, [(part, part.Shape) for part in boards])
        flights = get_flights(stair)
        sides = {}
        parts = {part.Name: part for part in boards}
        for name, reason in failed.items():
            part = parts[name]
            part.Shape = Part.Shape()
            _clear_wedges(part)
            if (part.FlightIndex - 1, part.Side) not in self._sides_without_length and all(
                (other.FlightIndex, other.Side) != (part.FlightIndex, part.Side)
                for other in boards
                if other.Name not in failed
            ):
                label = _side_label(flights[part.FlightIndex - 1], part.Side)
                sides[label] = reason
                self._sides_unmade.add((part.FlightIndex - 1, part.Side))
        _name_sides(stair, _unmade_status(), sides)

    def _name_loose_steps(self, stair):
        """Name in the status the steps of a flight no board and no post holds
        on a side a board could not be made on. It takes the finished parts."""

        if not self._sides_unmade:
            return

        def made(group):
            return [
                part
                for part in (group.Group if group else [])
                if getattr(part, "GeneratedBy", "") == stair.Name and not part.Shape.isNull()
            ]

        treads = [part for part in made(stair.StepsGroup) if part.StairDesignerRole == "Tread"]
        members = [
            part
            for part in made(stair.StringersGroup) + made(stair.HandrailsGroup)
            if part.StairDesignerRole not in ("HandrailTopRail", "HandrailPicket")
        ]
        for side, status in (
            ("Left", translate("BIM", "{}; nothing holds these steps on the left side: {}")),
            ("Right", translate("BIM", "{}; nothing holds these steps on the right side: {}")),
        ):
            holders = [
                (part.Shape, part.Shape.BoundBox, [vertex.Point for vertex in part.Shape.Vertexes])
                for part in members
                if part.Side == side
            ]
            loose = [
                str(part.Index)
                for part in treads
                if (part.FlightIndex - 1, side) in self._sides_unmade
                # Its rounded end stands free.
                and not (part.Index == 1 and first_step_rounded(stair, side))
                and not _held(part.Shape, holders)
            ]
            if loose:
                stair.GeometryStatus = status.format(stair.GeometryStatus, ", ".join(loose))

    def _name_boards_astray(self, stair):
        """Name in the status the boards that do not lie along their flight. It
        takes the finished parts: joints change where a board begins."""

        flights = get_flights(stair)
        to_stair_space = _child_placement(stair).inverse()
        corners = {}
        for part in stair.StringersGroup.Group if stair.StringersGroup else []:
            if getattr(part, "GeneratedBy", "") == stair.Name and not part.Shape.isNull():
                corners.setdefault((part.Side, part.FlightIndex - 1), []).extend(
                    to_stair_space.multVec(vertex.Point) for vertex in part.Shape.Vertexes
                )
                if part.Shape.Volume < 0.0:
                    self._boards_astray[part.FlightIndex - 1, part.Side] = "inside out"
        astray = {}
        for (side, flight_index), points in sorted(corners.items()):
            found = self._boards_astray.get((flight_index, side)) or _board_ends_astray(
                flights, flight_index, side, points
            )
            if not found:
                out = self._runs_out_across(flight_index, side, points)
                found = out and f"runs out {out:.0f} mm across"
            if found:
                astray[_side_label(flights[flight_index], side)] = found
        _name_sides(
            stair, translate("BIM", "{}; these boards do not lie along their flight: {}"), astray
        )

    def _update_stringer_joinery(self, stair):
        """Cut housings, tenons and mortises once all members exist."""

        group = stair.StringersGroup
        # Without boards the steps still meet the handrail posts: they are
        # joined to them all the same.
        stringers = [
            part
            for part in (group.Group if group else [])
            if not part.Shape.isNull() and part.Shape.Volume > 1e-6
        ]
        stringers.sort(key=lambda part: (int(getattr(part, "FlightIndex", 0)), part.Name))
        posts = []
        steps = []
        housed = []
        members = []
        # The tenons the boards are mortised for, by index into ``housed``.
        # They come in stair space, the parts' shapes in the document's.
        mortise_cutters = {}
        picket_cutters = getattr(self, "_picket_mortise_cutters", {})
        to_document = _child_placement(stair)
        if stair.StepsGroup:
            steps = [
                part
                for part in stair.StepsGroup.Group
                if getattr(part, "StairDesignerRole", "") in ("Tread", "Riser")
                and not part.Shape.isNull()
            ]
            housed.extend(part.Shape for part in steps)
            members.extend(steps)
        if stair.HandrailsGroup:
            for part in stair.HandrailsGroup.Group:
                role = getattr(part, "StairDesignerRole", "")
                if part.Shape.isNull():
                    continue
                if role == "HandrailPost":
                    posts.append(part)
                elif role == "HandrailPicket":
                    cutter = picket_cutters.get(part.Name)
                    if cutter is not None:
                        mortise_cutters[len(housed)] = (
                            cutter
                            if to_document.isIdentity()
                            else cutter.transformed(to_document.toMatrix(), True)
                        )
                    housed.append(part.Shape)
                    members.append(part)
        slots = None
        if getattr(stair, "StringerOpenHousings", False):
            slots = {
                "boards": [
                    index
                    for index, part in enumerate(stringers)
                    if str(getattr(part, "StringerType", "")) == "Housed stringer"
                    # A short board stands on the floor in front of its
                    # newel: nothing slides into it from behind or below.
                    and part.Name not in getattr(self, "_short_stringers", ())
                ],
                "treads": [
                    index
                    for index, part in enumerate(steps)
                    if part.StairDesignerRole == "Tread"
                ],
                "risers": [
                    index
                    for index, part in enumerate(steps)
                    if part.StairDesignerRole == "Riser"
                ],
                "wedged": bool(getattr(stair, "StringerWedgedHousings", False)),
            }
        unfitted = []
        stringer_shapes, post_shapes, housed_shapes = make_stair_joinery(
            [part.Shape for part in stringers],
            [part.Shape for part in posts],
            housed,
            getattr(self, "_newel_step_cutters", ()),
            slots,
            finger_joints=str(getattr(stair, "StringerJointType", "")) == "Finger joint",
            # The steps enter a newel as deep as a board, see
            # ``_newel_post_squares``.
            housing_depth=_quantity_value(stair.StringerStepOverlap),
            mortise_cutters=mortise_cutters,
            unfitted=unfitted,
        )
        failed = self._failed_boards(stair, zip(stringers, stringer_shapes))
        if failed:
            # The others are joined as if these had never been there.
            self._leave_out_boards(stair, failed)
            self._update_stringer_joinery(stair)
            return
        if unfitted:
            stair.GeometryStatus = translate(
                "BIM", "{}; does not fit around the posts: {}"
            ).format(
                stair.GeometryStatus, ", ".join(members[index].Label for index in unfitted)
            )
        for index, (part, shape) in enumerate(zip(stringers, stringer_shapes)):
            _set_global_shape(part, shape)
            # The wedges its housings take, for the bill of materials:
            # (length, tapered length, width) of each.
            found = (slots or {}).get("wedges", {}).get(index, [])
            for kind in ("Tread", "Riser"):
                name = f"{kind}Wedges"
                sizes = [
                    FreeCAD.Vector(wedge["length"], wedge["taper_length"], wedge["width"])
                    for wedge in found
                    if wedge["kind"] == kind
                ]
                if sizes or name in part.PropertiesList:
                    _add_property(
                        part,
                        "App::PropertyVectorList",
                        name,
                        "Stringer",
                        f"Length, tapered length and width of the {kind.lower()} wedges",
                        editor_mode=1,
                    )
                    setattr(part, name, sizes)
        for part, shape in zip(posts, post_shapes):
            _set_global_shape(part, shape)
        # Steps crossing a post come back notched around it.
        for part, original, shape in zip(steps, housed, housed_shapes):
            if shape is not original:
                _set_global_shape(part, shape)

    def _update_stringers(
        self,
        stair,
        layouts,
        balanced_sections,
        balanced_footprint,
        riser_height,
        allow_structure_changes,
    ):
        # The parts built as short boards, for the joinery.
        self._short_stringers = set()
        self._sides_without_length = set()
        self._boards_astray = {}
        self._sides_unmade = set()
        # The lines of the straight flights' boards, with how far those may
        # reach from them.
        self._board_lines = {}
        # The parts whose boards meet another's at a corner block, by name,
        # for the handrail posts standing there.
        self._corner_partners = {}
        flights = get_flights(stair)
        any_enabled = any(
            str(getattr(flight, f"{side}StringerType")) != "None"
            for flight in flights
            for side in ("Left", "Right")
        )
        group = stair.StringersGroup
        if not any_enabled:
            if group and allow_structure_changes:
                self._remove_stringers_group(stair)
            return
        if not group and allow_structure_changes:
            group = _make_component_group(
                stair, "StringersGroup", "Stringers", "stringers"
            )
        if not group:
            return
        group.PanelSection = "stringers"
        group.Proxy.Section = "stringers"

        if balanced_sections:
            flight_runs = stringer_flight_runs(
                balanced_sections,
                [str(flight.FlightType) for flight in flights],
            )
        elif len(layouts) == 1:
            layout = layouts[0]
            flight_runs = [
                (
                    0,
                    straight_stringer_sections(
                        layout["metrics"],
                        layout["width"],
                        layout["tread_goings"],
                        layout["section_top_elevations"],
                    ),
                )
            ]
        else:
            flight_runs = []
        if not flight_runs:
            return

        first_flight_index = flight_runs[0][0]
        last_flight_index = flight_runs[-1][0]
        defaults = {
            "Thickness": _quantity_value(stair.StringerThickness),
            "Width": _quantity_value(stair.StringerWidth),
            "StepOverlap": _quantity_value(stair.StringerStepOverlap),
            "NosingOffset": _quantity_value(stair.StringerNosingOffset),
            "UndersideOffset": _quantity_value(stair.StringerUndersideOffset),
            "UndersideOffsetDirection": str(stair.StringerUndersideOffsetDirection),
            "NosingOffsetDirection": str(
                stair.StringerNosingOffsetDirection
            ),
            "CornerBlock": str(stair.StringerCornerBlock),
        }
        # The treads a housed board holds, in the stair space it is built in.
        # A riser stands on the tread below, whose underside lies deeper.
        to_stair_space = _child_placement(stair).inverse().toMatrix()
        housed_steps = []
        if stair.StepsGroup:
            for step in stair.StepsGroup.Group:
                if (
                    str(getattr(step, "StairDesignerRole", "")) == "Tread"
                    and not step.Shape.isNull()
                ):
                    # A tread of a straight flight is built in its flight's
                    # own space and placed from there: only the stair's
                    # placement is taken off, not the tread's.
                    shape = step.Shape.copy()
                    shape.transformShape(to_stair_space)
                    housed_steps.append(shape)
        # The sides without the board they are meant to have, and those whose
        # board does not drop under its deepest housings, each with the reason.
        unmade = {}
        shallow = {}
        for side_index, side in enumerate(("Left", "Right"), start=1):
            role = f"{side}Stringer"
            source_runs = []
            # The first step's rounded end stands free, see
            # ``_round_first_step``.
            rounded = first_step_rounded(stair, side)
            # The flights whose side gets a short board on the floor.
            short_flights = set()
            for flight_index, sections in flight_runs:
                flight = flights[flight_index]
                if str(getattr(flight, f"{side}StringerType")) == "None":
                    continue
                if _too_short_to_house(stair, flights, flight_index, sections, side):
                    if (
                        flight_index != first_flight_index
                        or rounded
                        or str(flight.EntryDirection) != "Straight"
                    ):
                        # The newels at its ends carry the side's steps.
                        continue
                    short_flights.add(flight_index)
                elif (
                    rounded
                    and flight_index == first_flight_index
                    and len(sections) < 3
                ):
                    # Nothing is left of the side behind the rounded step.
                    continue
                source_runs.append((flight_index, sections))
            if not source_runs:
                if allow_structure_changes:
                    _resize_generated_parts(group, stair, role, 0)
                    _resize_generated_parts(group, stair, f"{side}StringerBoard", 0)
                continue

            parts = _stringer_parts_for_flights(
                group,
                stair,
                role,
                source_runs,
                flights,
                allow_structure_changes,
            )
            profiles = {}
            for (flight_index, _sections), part in zip(
                source_runs, parts
            ):
                stringer_type = str(
                    getattr(
                        flights[flight_index],
                        f"{side}StringerType",
                    )
                )
                _set_stringer_part_properties(
                    part,
                    stair,
                    flights[flight_index],
                    side,
                    stringer_type,
                    defaults,
                )
                profiles[flight_index] = {
                    "Thickness": _quantity_value(part.Thickness),
                    "StepOverlap": _quantity_value(part.StepOverlap),
                    "StringerType": stringer_type,
                    "Nosing": _quantity_value(stair.Nosing),
                }

            prepared_runs = _planar_stringer_runs(
                flight_runs,
                flights,
                side,
                profiles,
                layouts,
            )
            for flight_index, sections in source_runs:
                found = _board_line_astray(flights, flight_index, layouts, sections, side)
                if found:
                    self._boards_astray[flight_index, side] = found
                flight = flights[flight_index]
                # At a side entry or exit boards do run across the flight.
                if (
                    str(flight.FlightType),
                    str(flight.EntryDirection),
                    str(flight.ExitDirection),
                ) == ("Straight",) * 3:
                    profile = profiles[flight_index]
                    line = (
                        _nosing_ends_plane if has_askew_landing(flights) else _straight_flight_plane
                    )
                    self._board_lines[flight_index, side] = (
                        line(flights, flight_index, layouts, sections, side)[1],
                        max(
                            2.0 * ASTRAY_DISTANCE,
                            profile["Thickness"] + profile["StepOverlap"] + ASTRAY_DISTANCE,
                        ),
                    )
            side_runs = [
                (
                    flight_index,
                    # Behind a rounded first step the board starts at the
                    # second riser.
                    sections[1:]
                    if rounded and flight_index == first_flight_index
                    else sections,
                )
                for flight_index, sections in prepared_runs
                if flight_index in profiles
            ]
            labels = {
                ("Left", "Housed stringer"): translate(
                    "BIM", "Left housed stringer"
                ),
                ("Right", "Housed stringer"): translate(
                    "BIM", "Right housed stringer"
                ),
                ("Left", "Notched stringer"): translate(
                    "BIM", "Left notched stringer"
                ),
                ("Right", "Notched stringer"): translate(
                    "BIM", "Right notched stringer"
                ),
            }
            pieces = []
            # The corner at each piece's upper end, named on its part.
            upper_corners = []
            for (flight_index, sections), part in zip(
                side_runs, parts
            ):
                stringer_type = profiles[flight_index]["StringerType"]
                thickness = _quantity_value(part.Thickness)
                width = _quantity_value(part.Width)
                overlap = _quantity_value(part.StepOverlap)
                start_extension = (
                    _housed_start_extension(stair, flights[flight_index], stringer_type)
                    if flight_index == first_flight_index
                    else 0.0
                )
                end_extension = (
                    _housed_end_extension(stair, flights[flight_index], side, stringer_type)
                    if flight_index == last_flight_index
                    else 0.0
                )
                flight = flights[flight_index]
                # A newel stands at a corner of this side where a handrail
                # runs on it.
                newel_at_start = _newel_at_corner(
                    flights, flight_index, side, False, short_flights
                )
                newel_at_end = _newel_at_corner(
                    flights, flight_index, side, True, short_flights
                )
                boards = [sections]
                if (
                    balanced_footprint is not None
                    and str(flight.FlightType) == "Straight"
                    and (
                        (flight_index == 0 and str(flight.EntryDirection) != "Straight")
                        or (
                            flight_index == len(flights) - 1
                            and str(flight.ExitDirection) != "Straight"
                        )
                    )
                ):
                    run_index = next(
                        index
                        for index, (run_flight, _run) in enumerate(flight_runs)
                        if run_flight == flight_index
                    )
                    boards = _endpoint_boundary_boards(
                        flight_runs,
                        flights,
                        run_index,
                        sections,
                        side,
                        balanced_footprint,
                    )
                    if boards:
                        boards = _bear_fans_without_newels(
                            boards,
                            side,
                            newel_at_start,
                            newel_at_end,
                            bool(getattr(flight, f"{side}HandrailEnabled", False)),
                        )
                boards = _carry_inner_corner_fans(
                    boards,
                    side,
                    # The flight turns towards this side at its start, or the
                    # next one does at the end of this one. A turned entry or
                    # exit opening on this side has its newel there too.
                    newel_at_start
                    and (
                        _turned_side(flights, flight_index) == side
                        or (
                            flight_index == 0
                            and side.lower() in str(flight.EntryDirection).lower()
                        )
                    ),
                    newel_at_end
                    and (
                        _turned_side(flights, flight_index + 1) == side
                        or (
                            flight_index == len(flights) - 1
                            and side.lower() in str(flight.ExitDirection).lower()
                        )
                    ),
                    max(
                        _quantity_value(stair.HandrailPostWidth),
                        _quantity_value(stair.HandrailPostThickness),
                    ),
                    _quantity_value(stair.RiserHeight),
                )

                def board_shape(
                    board_index,
                    supports=(),
                    start_block=None,
                    end_block=None,
                    # Bound now: the boards are rebuilt for their corner
                    # blocks once every flight's boards exist.
                    boards=boards,
                    part=part,
                    flight_index=flight_index,
                    stringer_type=stringer_type,
                    short=flight_index in short_flights,
                    thickness=thickness,
                    width=width,
                    overlap=overlap,
                    start_extension=start_extension,
                    end_extension=end_extension,
                ):
                    board = boards[board_index]
                    if short:
                        return make_short_housed_stringer_shape(
                            board,
                            riser_height,
                            side,
                            thickness,
                            overlap,
                            start_extension,
                            _quantity_value(part.NosingOffset),
                            _quantity_value(stair.Nosing),
                            housed_steps,
                            # The newel stands half its size and half a
                            # board before the corner, and carries the treads
                            # starting within half its size of its face.
                            max(
                                _quantity_value(stair.HandrailPostWidth),
                                _quantity_value(stair.HandrailPostThickness),
                            )
                            + thickness / 2.0,
                        )
                    if stringer_type == "Housed stringer":
                        # Only the stair's last board may end on a tread
                        # with no riser behind it.
                        final_riser = (
                            bool(stair.EndWithRiser)
                            or flight_index != last_flight_index
                            or board_index != len(boards) - 1
                        )
                        if not final_riser and (board[-1].top_elevation or 0.0) > (
                            upper_floor_elevation(stair) + 1e-6
                        ):
                            # A plain flight's sections go up by a rise each,
                            # the rear edge of this tread too: it is the upper
                            # floor and lies level.
                            board = [
                                *board[:-1],
                                replace(board[-1], top_elevation=board[-2].top_elevation),
                            ]
                        return make_housed_stringer_shape(
                            board,
                            riser_height,
                            side,
                            thickness,
                            width,
                            overlap,
                            start_extension if board_index == 0 else 0.0,
                            end_extension if board_index == len(boards) - 1 else 0.0,
                            _quantity_value(part.NosingOffset),
                            str(part.NosingOffsetDirection),
                            _quantity_value(stair.Nosing),
                            # Shorter than one going, it has no room to
                            # follow its nosings.
                            single_pitch=_board_length(board, side)
                            < _quantity_value(stair.TreadWidth),
                            supports=supports,
                            underside_offset=_quantity_value(part.UndersideOffset),
                            underside_direction=str(part.UndersideOffsetDirection),
                            final_riser=final_riser,
                            start_block=start_block,
                            end_block=end_block,
                        )
                    riser_clearance = (
                        _quantity_value(stair.RiserThickness) if stair.RisersEnabled else 0.0
                    )
                    return make_notched_stringer_shape(
                        board,
                        riser_height,
                        _quantity_value(stair.StepThickness),
                        side,
                        thickness,
                        width,
                        overlap,
                        end_extension if board_index == len(boards) - 1 else 0.0,
                        riser_clearance,
                        # Under a winder's cut the board keeps the timber
                        # it has under a regular step's.
                        throat=notched_stringer_throat(
                            riser_height,
                            _quantity_value(flights[flight_index].TreadWidth),
                            _quantity_value(stair.StepThickness),
                            width,
                            riser_clearance,
                        ),
                    )

                reasons = []
                built = [
                    # The joints may still add to a film.
                    _board_or_none(board_shape, index, reasons=reasons, film=True)
                    for index in range(len(boards))
                ]
                built = [Part.Shape() if shape is None else shape for shape in built]
                side_label = _side_label(flight, side)
                # A side of no length has no board, and misses none. Its own
                # nosings tell: on a line across the flight all meet in a point.
                nosings = dict(source_runs)[flight_index]
                has_length = len(nosings) > 1 and _board_length(nosings, side) >= 1.0
                if not has_length:
                    self._sides_without_length.add((flight_index, side))
                if any(
                    len(board) > 1 and _board_length(board, side) >= 1.0
                    for shape, board in zip(built or [Part.Shape()], boards or [sections])
                    if shape.isNull()
                ) or (
                    has_length and all(shape.isNull() for shape in built)
                ):
                    unmade[side_label] = next(iter(reasons), "it comes out empty")
                    self._sides_unmade.add((flight_index, side))
                supports = [()] * len(boards)
                if (
                    stringer_type == "Housed stringer"
                    and flight_index not in short_flights
                    and not stair.StringerCustomWidth
                    and not part.OverrideWidth
                ):
                    # The automatic width follows a regular flight. Where
                    # winders turning a corner or converging on a newel house
                    # a step deeper, the lower edge drops under it instead of
                    # the whole board widening.
                    supports = [
                        housed_board_supports(
                            shape,
                            board,
                            side,
                            thickness,
                            overlap,
                            housed_steps,
                            # Half a newel post: it carries the fan treads.
                            max(
                                _quantity_value(stair.HandrailPostWidth),
                                _quantity_value(stair.HandrailPostThickness),
                            )
                            / 2.0,
                        )
                        for shape, board in zip(built, boards)
                    ]
                    if any(supports):
                        reasons = []
                        for index, plain in enumerate(built):
                            if plain.isNull():
                                continue
                            shape = _board_or_none(
                                board_shape,
                                index,
                                supports[index],
                                reasons=None if _is_film(plain) else reasons,
                            )
                            built[index] = plain if shape is None else shape
                        if reasons:
                            shallow[side_label] = reasons[0]
                # The boards before the one running along the flight turn
                # the side entry's corner, the start corner, into it; it
                # and the boards after it turn the end corner, at a side
                # exit or where the next flight's board begins.
                along_flight = _main_board_index(boards, sections, side)
                for index, (board, shape) in enumerate(zip(boards, built)):
                    if shape.isNull():
                        continue
                    pieces.append(
                        {
                            "part": part,
                            "sections": board,
                            "shape": shape,
                            "housed": stringer_type == "Housed stringer",
                            "thickness": thickness,
                            "penetration": overlap,
                            # The corner at its upper end is the next
                            # flight's too; one inside the flight's own side,
                            # at a side entry or exit, is this flight's alone.
                            "newel": newel_at_end
                            if index == len(boards) - 1
                            else bool(getattr(flight, f"{side}HandrailEnabled", False)),
                            "build": functools.partial(
                                _board_or_none, board_shape, index, supports[index]
                            ),
                        }
                    )
                    upper_corners.append("Start" if index < along_flight else "End")
                if flight_index in short_flights:
                    self._short_stringers.add(part.Name)
                part.Label = (
                    f"{translate('BIM', 'Flight')} {flight_index + 1}: "
                    f"{labels[(side, stringer_type)]}"
                )
                part.Index = flight_index * 2 + side_index
                part.FlightIndex = flight_index + 1
                if FreeCAD.GuiUp:
                    part.ViewObject.ShapeColor = (0.46, 0.27, 0.12)

            # Consecutive housed boards turning a corner meet on a level
            # block, once all are built: at an inner corner only where no
            # newel carries the joint. Each corner's setting is kept on the
            # stringer of its lower board.
            turned = level_board_corners(
                pieces,
                side,
                {
                    index
                    for index, (piece, corner) in enumerate(zip(pieces, upper_corners))
                    if str(getattr(piece["part"], f"{corner}CornerBlock"))
                    == CORNER_BLOCK_OWNERS[1]
                },
            )
            for part in parts:
                _show_corner_block_settings(
                    part,
                    {
                        upper_corners[index]
                        for index in turned
                        if pieces[index]["part"] is part
                    },
                )
            # Each board is a piece of timber of its own: the flight's part
            # keeps the largest, its other boards get parts of their own.
            used_boards = []
            # The part each piece ends up in.
            holders = {}
            for _run, part in zip(side_runs, parts):
                indices = [index for index, piece in enumerate(pieces) if piece["part"] is part]
                shapes = [pieces[index]["shape"] for index in indices]
                main = max(range(len(shapes)), key=lambda i: shapes[i].Volume) if shapes else 0
                others = [(i, shape) for i, shape in enumerate(shapes) if i != main]
                board_parts = _stringer_board_parts(
                    group, stair, side, part, len(others), allow_structure_changes
                )
                holders.update((index, part) for index in indices)
                if len(board_parts) < len(others):
                    # The boards cannot get parts now: keep them in one.
                    board_parts = []
                    part.Shape = (
                        shapes[0].multiFuse(shapes[1:]).removeSplitter()
                        if len(shapes) > 1
                        else shapes[0] if shapes else Part.Shape()
                    )
                else:
                    part.Shape = shapes[main] if shapes else Part.Shape()
                part.Placement = _child_placement(stair)
                # The joinery gives them back, if it gets that far.
                for board in (part, *board_parts):
                    _clear_wedges(board)
                for board_index, ((index, shape), board) in enumerate(zip(others, board_parts)):
                    holders[indices[index]] = board
                    board.BoardIndex = board_index + 1
                    board.Shape = shape
                    board.Placement = _child_placement(stair)
                    board.Label = (
                        f"{part.Label}, "
                        + (
                            translate("BIM", "start board")
                            if index < main
                            else translate("BIM", "end board")
                        )
                    )
                    if FreeCAD.GuiUp:
                        board.ViewObject.ShapeColor = (0.46, 0.27, 0.12)
                    used_boards.append(board)
            # A post over a corner stands on the board keeping its block,
            # which may be the next or the previous flight's: the handrails
            # look for it among the boards meeting at the corner.
            for index in turned:
                lower, upper = holders.get(index), holders.get(index + 1)
                if lower is not None and upper is not None and lower is not upper:
                    self._corner_partners.setdefault(lower.Name, set()).add(upper.Name)
                    self._corner_partners.setdefault(upper.Name, set()).add(lower.Name)
            if allow_structure_changes:
                _remove_generated_parts(
                    group,
                    stair,
                    [
                        board
                        for board in _generated_parts(group, stair, f"{side}StringerBoard")
                        if board not in used_boards
                    ],
                )
        _name_sides(stair, _unmade_status(), unmade)
        _name_sides(
            stair,
            translate("BIM", "{}; the board is not deep enough under its steps on: {}"),
            shallow,
        )

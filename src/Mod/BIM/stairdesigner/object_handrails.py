# SPDX-License-Identifier: LGPL-2.1-or-later

"""Handrail component generation and synchronization."""

import math

import FreeCAD
import Part

from .geometry_core import balanced_section_top
from .geometry_handrails import (
    handrail_picket_fractions,
    fit_handrail_to_nosings,
    make_handrail_path,
    handrail_plumb_depth,
    handrail_top_at_post,
    handrail_picket_foot_penetration,
    make_handrail_picket_foot_cutter,
    make_handrail_picket_head_cutter,
    make_handrail_picket_shape,
    make_handrail_top_rail_shape,
    make_handrail_vertical_member_shape,
    sample_handrail_path,
)
from .geometry_joinery import (
    MORTISE_WALL,
    fitted,
    make_handrail_joinery,
    mortise_steps_for_pickets,
)
from .geometry_profiles import rail_profile_depth, rail_underside_is_flat
from .geometry_steps import _local_step_expansion_faces, _section_band_faces
from .geometry_stringer_path import (
    straight_stringer_sections,
    stringer_flight_runs,
)

QT_TRANSLATE_NOOP = FreeCAD.Qt.QT_TRANSLATE_NOOP
translate = FreeCAD.Qt.translate

from .object_components import (
    _make_component_group,
    _set_generated_properties,
)

from .object_stringers import (
    HANDRAIL_MINIMUM_END_SPAN,
    _endpoint_boundary_boards,
    _flight_side_stringers,
    _housed_end_extension,
    _housed_start_extension,
    _line_intersection,
    _planar_stringer_runs,
    _seam_of_lines,
    _shorter_than_a_going,
    _side_length,
    _straight_flight_plane,
    _stringer_center_line,
    _stringer_center_offset,
)

from .object_utils import (
    _add_link_property,
    _add_property,
    _child_placement,
    _quantity_value,
    _set_global_shape,
    first_step_rounded,
    get_flights,
    has_landings_met_square,
    upper_floor_elevation,
)

def _newel_overhang_shift(sample, side, stringer, offset, width):
    """Return the plan vector from a post's outer face to the step ends.

    A notched board lies under the steps, which overhang its outer face by
    the step overlap. A post on the board reaching at least that face carries
    the step ends, so the overhang beside it is trimmed back to the post.
    ``None`` when the post already covers the step ends or stands inside
    the board line, where the steps rightly pass outside it.
    """

    if stringer is None:
        return None
    tangent_length = max(math.hypot(*sample["tangent"]), 1e-9)
    tangent = (
        sample["tangent"][0] / tangent_length,
        sample["tangent"][1] / tangent_length,
    )
    outward = (-tangent[1], tangent[0]) if side == "Left" else (tangent[1], -tangent[0])
    # Square posts are ``width`` across the rail; for circular ones it is the
    # diameter.
    gap = offset - width / 2.0
    if gap <= 1e-6 or gap > _quantity_value(stringer.StepOverlap) + 1e-6:
        return None
    return (outward[0] * gap, outward[1] * gap)


# Where a member's foot is probed for what lies under it, as shares of its reach
# along and across: its middle and its corners, or for a board, which is
# narrower than a post, between them too.
_FOOT_CORNERS = ((0.0, 0.0), (-1.0, -1.0), (-1.0, 1.0), (1.0, -1.0), (1.0, 1.0))
_FOOT_GRID = tuple((u / 2.0, v / 2.0) for u in range(-2, 3) for v in range(-2, 3))


def _tops_under(shapes, point, tangent, along, across, places=_FOOT_CORNERS):
    """Return the tops of ``shapes`` under the ``places`` of a member's foot.

    The foot stands at plan ``point`` and reaches ``along`` each way along
    ``tangent`` and ``across`` each way square to it.
    """

    tangent_length = max(math.hypot(*tangent), 1e-9)
    tangent = (tangent[0] / tangent_length, tangent[1] / tangent_length)
    normal = (-tangent[1], tangent[0])
    # Just inside the foot's outline, so that a step it only touches does
    # not count.
    along = max(along - 0.5, 0.0)
    across = max(across - 0.5, 0.0)
    tops = []
    for u, v in places:
        x = point[0] + tangent[0] * u * along + normal[0] * v * across
        y = point[1] + tangent[1] * u * along + normal[1] * v * across
        probe = Part.makeLine(FreeCAD.Vector(x, y, -100000.0), FreeCAD.Vector(x, y, 100000.0))
        for shape in shapes:
            bounds = shape.BoundBox
            if not (bounds.XMin - 1e-6 <= x <= bounds.XMax + 1e-6) or not (
                bounds.YMin - 1e-6 <= y <= bounds.YMax + 1e-6
            ):
                continue
            found = [vertex.Point.z for vertex in shape.common(probe).Vertexes]
            if found:
                tops.append(max(found))
    return tops


def _step_top_under(steps, point, tangent, along, across):
    """Return the highest top of ``steps`` under a member's foot, or ``None``
    (see ``_tops_under``). A foot over the edge of a step is measured on that
    step, the higher one: it stands on it.
    """

    return max(_tops_under(steps, point, tangent, along, across), default=None)


def _post_foot(steps, boards, support, point, tangent, along, across):
    """Return the level a wooden stair's post stands on where no board of its
    own rail carries it (see ``_tops_under``).

    That is ``support``, the level the rail is laid out from, where a step
    under the foot has it. At a landing's corner it lies between the landing
    and the next step, where the post would hang over the landing: the post
    stands on the highest step lower than it, or on one of the ``boards``
    standing higher there, as the next flight's does at an inner corner.
    """

    tops = _tops_under(steps, point, tangent, along, across)
    lower = [top for top in tops if top < support]
    if not lower or any(abs(top - support) < 0.5 for top in tops):
        return support
    found = _tops_under(boards, point, tangent, along, across, _FOOT_GRID)
    return max(lower + [min(top, support) for top in found])


def _convex_hull(points):
    points = sorted(set(points))
    if len(points) < 3:
        return points

    def cross(origin, first, second):
        return (first[0] - origin[0]) * (second[1] - origin[1]) - (
            first[1] - origin[1]
        ) * (second[0] - origin[0])

    lower = []
    upper = []
    for point in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 1e-9:
            lower.pop()
        lower.append(point)
    for point in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 1e-9:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def _newel_step_cutter(post, shifts, footprint=None):
    """Return the region between ``post`` and the step ends it carries.

    ``shifts`` are the plan vectors from the post's outer faces to the step
    ends, one per board meeting the post; a corner newel has two. With the
    stair ``footprint`` the region keeps out of the steps lying deeper inside
    the outline than the overhang: beside a newel at an inner corner, past
    the end of one flight's side, the other flight's steps are not overhang.
    """

    bounds = post.BoundBox
    section = [
        (round(point.x, 9), round(point.y, 9))
        for edge in post.Edges
        if edge.BoundBox.ZMax < bounds.ZMin + 1e-6
        for point in edge.discretize(24)
    ]
    offsets = [(0.0, 0.0)]
    for shift in shifts:
        offsets += [(x + shift[0], y + shift[1]) for x, y in offsets]
    hull = _convex_hull(
        [(x + dx, y + dy) for x, y in section for dx, dy in offsets]
    )
    if len(hull) < 3:
        return None
    wire = Part.makePolygon(
        [FreeCAD.Vector(x, y, bounds.ZMin) for x, y in hull + hull[:1]]
    )
    height = FreeCAD.Vector(0.0, 0.0, bounds.ZLength)
    try:
        cutter = Part.Face(wire).extrude(height).cut(post)
        if footprint is not None and not footprint.isNull() and footprint.Faces:
            gap = max(math.hypot(*shift) for shift in shifts)
            # Everything deeper than the overhang inside the outline is tread.
            # Sharp joins keep the full corner square at an inner corner.
            core = footprint.makeOffset2D(-gap, 2)
            core.translate(FreeCAD.Vector(0.0, 0.0, bounds.ZMin - footprint.BoundBox.ZMin))
            cutter = cutter.cut(core.extrude(height))
    except (Part.OCCError, ValueError):
        return None
    return cutter if not cutter.isNull() and cutter.Volume > 1e-3 else None


_POST_OVERRIDES = "Post overrides"


def _set_post_properties(post, stair):
    """Give a handrail post its own settings, which a rebuild applies: down
    to the floor or longer below, and its own height above the top rail.
    Not overridden, the height follows the stair's."""

    _add_property(
        post,
        "App::PropertyBool",
        "ExtendToFloor",
        _POST_OVERRIDES,
        "Takes this post down to the floor the stair stands on",
        False,
    )
    _add_property(
        post,
        "App::PropertyLength",
        "ExtraLengthBelow",
        _POST_OVERRIDES,
        "Lengthens this post downwards past where it ends by default, never past the floor",
        0.0,
    )
    _add_property(
        post,
        "App::PropertyBool",
        "OverrideHeightAboveTopRail",
        _POST_OVERRIDES,
        "Gives this post its own height above the top rail",
        False,
    )
    _add_property(
        post,
        "App::PropertyLength",
        "HeightAboveTopRail",
        _POST_OVERRIDES,
        "Height of this post above the top rail",
        _quantity_value(stair.HandrailPostAboveTopRail),
    )
    overridden = bool(post.OverrideHeightAboveTopRail)
    if not overridden:
        post.HeightAboveTopRail = _quantity_value(stair.HandrailPostAboveTopRail)
    post.setEditorMode("HeightAboveTopRail", 0 if overridden else 1)


def _post_settings(group, stair, flight, side, element_index):
    """Return how the post at ``element_index`` of ``flight``'s ``side`` is
    set, from its part: whether it goes down to the floor, its extra length
    below, and its height above the top rail. The stair's, for a post not
    made yet."""

    above = _quantity_value(stair.HandrailPostAboveTopRail)
    post = next(
        (
            child
            for child in group.Group
            if getattr(child, "GeneratedBy", "") == stair.Name
            and str(getattr(child, "StairDesignerRole", "")) == "HandrailPost"
            and getattr(child, "SourceFlight", None) == flight
            and str(getattr(child, "Side", "")) == side
            and int(getattr(child, "ElementIndex", -1)) == element_index
        ),
        None,
    )
    if post is None:
        return False, 0.0, above
    if getattr(post, "OverrideHeightAboveTopRail", False):
        above = _quantity_value(post.HeightAboveTopRail)
    return (
        bool(getattr(post, "ExtendToFloor", False)),
        _quantity_value(getattr(post, "ExtraLengthBelow", 0.0)),
        above,
    )


def _sync_handrail_parts(
    group,
    stair,
    desired,
    allow_structure_changes,
):
    """Synchronize individual top rails, posts, and pickets by source flight."""

    existing = [
        child
        for child in group.Group
        if getattr(child, "GeneratedBy", "") == stair.Name
        and str(getattr(child, "StairDesignerRole", "")).startswith(
            "Handrail"
        )
    ]
    unused = list(existing)
    role_order = {
        "HandrailTopRail": 0,
        "HandrailPost": 1,
        "HandrailPicket": 2,
    }
    for item in desired:
        part = next(
            (
                candidate
                for candidate in unused
                if str(getattr(candidate, "StairDesignerRole", ""))
                == item["role"]
                and getattr(candidate, "SourceFlight", None)
                == item["flight"]
                and str(getattr(candidate, "Side", "")) == item["side"]
                and int(getattr(candidate, "ElementIndex", -1))
                == item["element_index"]
            ),
            None,
        )
        if part is None and allow_structure_changes:
            part = stair.Document.addObject(
                "Part::Feature", f"{stair.Name}_{item['role']}"
            )
            _set_generated_properties(part, stair, item["role"])
            group.addObject(part)
        if part is None:
            continue
        if part in unused:
            unused.remove(part)
        item["name"] = part.Name
        _add_link_property(
            part,
            "App::PropertyLinkGlobal",
            "SourceFlight",
            "Handrail",
            "Source flight for this handrail component",
            editor_mode=2,
        )
        _add_property(
            part,
            "App::PropertyString",
            "Side",
            "Handrail",
            "Side of the source flight",
            item["side"],
            editor_mode=1,
        )
        _add_property(
            part,
            "App::PropertyInteger",
            "ElementIndex",
            "Handrail",
            "Zero-based index within this component type",
            item["element_index"],
            editor_mode=1,
        )
        part.SourceFlight = item["flight"]
        part.Side = item["side"]
        part.ElementIndex = item["element_index"]
        if item["role"] == "HandrailPost":
            _set_post_properties(part, stair)
        flights = get_flights(stair)
        flight_index = flights.index(item["flight"]) + 1
        part.Index = (
            flight_index * 10000
            + (0 if item["side"] == "Left" else 5000)
            + role_order[item["role"]] * 1000
            + item["element_index"]
        )
        part.FlightIndex = flight_index
        part.Label = item["label"]
        part.Shape = item["shape"]
        part.Placement = _child_placement(stair)
        if FreeCAD.GuiUp:
            if str(stair.StairType) == "Concrete":
                part.ViewObject.ShapeColor = (
                    (0.68, 0.70, 0.72)
                    if item["role"] == "HandrailTopRail"
                    else (0.56, 0.58, 0.61)
                )
            else:
                part.ViewObject.ShapeColor = (
                    (0.35, 0.20, 0.08)
                    if item["role"] == "HandrailTopRail"
                    else (0.42, 0.25, 0.10)
                )

    if allow_structure_changes:
        for part in unused:
            group.removeObject(part)
            stair.Document.removeObject(part.Name)


class StairHandrailMixin:
    """Implementation methods grouped by responsibility."""

    def _update_handrail_joinery(self, stair):
        """Tenon the top rails into their posts, house the pickets in the
        rails and mortise the treads for the picket feet standing in them,
        once all handrail members exist. Boards and posts are cut for the
        pickets by the stair joinery."""

        group = stair.HandrailsGroup
        if not group:
            return
        members = {"HandrailTopRail": [], "HandrailPost": [], "HandrailPicket": []}
        for part in group.Group:
            role = getattr(part, "StairDesignerRole", "")
            if role in members and not part.Shape.isNull():
                members[role].append(part)
        pickets = [part.Shape for part in members["HandrailPicket"]]
        # What each rail is cut for: the picket itself, or the trench its
        # head lies in. The trenches come in stair space, the parts' shapes
        # in the document's.
        trenches = getattr(self, "_picket_rail_cutters", {})
        to_document = _child_placement(stair)
        rail_cutters = [
            (
                part.Shape
                if part.Name not in trenches
                else (
                    trenches[part.Name]
                    if to_document.isIdentity()
                    else trenches[part.Name].transformed(to_document.toMatrix(), True)
                )
            )
            for part in members["HandrailPicket"]
        ]
        if str(stair.StairType) == "Concrete":
            self._fit_cast_stair_members(stair, members["HandrailPost"], members["HandrailPicket"])
        steps = [
            part
            for part in (stair.StepsGroup.Group if stair.StepsGroup else [])
            if str(getattr(part, "StairDesignerRole", "")) in ("Tread", "Riser")
            and not part.Shape.isNull()
        ]
        if pickets and steps:
            originals = [part.Shape for part in steps]
            for part, original, shape in zip(
                steps, originals, mortise_steps_for_pickets(originals, pickets)
            ):
                if shape is not original:
                    _set_global_shape(part, shape)
        rails, posts = members["HandrailTopRail"], members["HandrailPost"]
        if not rails:
            return
        rail_shapes, post_shapes = make_handrail_joinery(
            [part.Shape for part in rails],
            [part.Shape for part in posts],
            rail_cutters,
        )
        for part, shape in zip(rails + posts, rail_shapes + post_shapes):
            if not shape.isSame(part.Shape):
                _set_global_shape(part, shape)

    def _fit_cast_stair_members(self, stair, posts, pickets):
        """Fit the posts and pickets of a cast stair to its concrete, and
        the treads and risers dressing it around them.

        A wooden stair's steps are let into its posts by the stair joinery;
        the boards on a cast stair rest on the concrete and are cut out for
        what stands there.
        """

        concrete = stair.ConcreteGeometry
        if concrete and not concrete.Shape.isNull():
            for part in posts + pickets:
                shape = fitted(part.Shape, [concrete.Shape])
                if not shape.isSame(part.Shape):
                    _set_global_shape(part, shape)
        around = [part.Shape for part in posts]
        # The picket feet are mortised into the treads afterwards.
        around = {"Tread": around, "Riser": around + [part.Shape for part in pickets]}
        unfitted = []
        for part in stair.StepsGroup.Group if stair.StepsGroup else []:
            role = str(getattr(part, "StairDesignerRole", ""))
            if role not in around or part.Shape.isNull():
                continue
            left_out = []
            shape = fitted(part.Shape, around[role], left_out)
            if not shape.isSame(part.Shape):
                _set_global_shape(part, shape)
            if any(other is post for other in left_out for post in around["Tread"]):
                unfitted.append(part.Label)
        if unfitted:
            # As a wooden stair's, see ``_update_stringer_joinery``.
            stair.GeometryStatus = translate(
                "BIM", "{}; does not fit around the posts: {}"
            ).format(stair.GeometryStatus, ", ".join(unfitted))

    def _update_handrails(
        self,
        stair,
        layouts,
        balanced_sections,
        balanced_footprint,
        balanced_plan_shapes,
        riser_height,
        allow_structure_changes,
    ):
        # Regions beside the newels that the steps must not overhang; the
        # joinery trims the steps to them.
        self._newel_step_cutters = []
        # What a board is mortised for under a picket standing on it by a
        # tenon, by the picket's name, in stair space: the tenon alone.
        self._picket_mortise_cutters = {}
        # What a rail is trenched with over a picket whose whole head is
        # too wide for a mortise in it, by the picket's name, in stair
        # space.
        self._picket_rail_cutters = {}
        # How many picket feet stop short of the step housings in their
        # board, for the stair's status.
        self._shortened_picket_feet = 0
        flights = get_flights(stair)
        any_enabled = any(
            bool(getattr(flight, f"{side}HandrailEnabled", False))
            for flight in flights
            for side in ("Left", "Right")
        )
        group = stair.HandrailsGroup
        if not any_enabled:
            if group and allow_structure_changes:
                self._remove_handrails_group(stair)
            return
        if not group and allow_structure_changes:
            group = _make_component_group(
                stair, "HandrailsGroup", "Handrails", "handrails"
            )
        if not group:
            return
        group.PanelSection = "handrails"
        group.Proxy.Section = "handrails"

        if balanced_sections:
            flight_runs = stringer_flight_runs(
                balanced_sections,
                [str(flight.FlightType) for flight in flights],
            )
        elif len(layouts) == 1:
            flight_runs = [
                (
                    0,
                    straight_stringer_sections(
                        layouts[0]["metrics"],
                        layouts[0]["width"],
                        layouts[0]["tread_goings"],
                        layouts[0]["section_top_elevations"],
                    ),
                )
            ]
        else:
            flight_runs = []
        if not flight_runs:
            return

        stringers = (
            list(stair.StringersGroup.Group)
            if stair.StringersGroup
            else []
        )
        steps = (
            [
                (str(getattr(part, "StairDesignerRole", "")), part.Shape)
                for part in stair.StepsGroup.Group
                if not part.Shape.isNull()
            ]
            if stair.StepsGroup
            else []
        )
        # The treads a picket stands on where no board's top edge carries it:
        # over a notched board, with no board at all, or on a cast stair they
        # dress.
        tread_shapes = [shape for role, shape in steps if role == "Tread"]
        # The treads and risers housed in the boards: a picket's foot
        # stops short of their housings.
        step_shapes = [shape for role, shape in steps if role in ("Tread", "Riser")]
        step_thickness = _quantity_value(stair.StepThickness)
        rail_shape = str(stair.HandrailTopRailShape)
        rail_width = _quantity_value(stair.HandrailTopRailWidth)
        rail_thickness = _quantity_value(stair.HandrailTopRailThickness)
        picket_shape = str(stair.HandrailPicketShape)
        picket_width = _quantity_value(stair.HandrailPicketWidth)
        picket_thickness = _quantity_value(
            stair.HandrailPicketThickness
        )
        picket_path_size = (
            picket_width
            if picket_shape == "Circular"
            else picket_thickness
        )
        # A tenoned picket's flat shoulders can only bear on a rail whose
        # underside is flat across them. Under one rounded across the
        # picket, they would stand off it or bite into it: the head enters
        # whole, as a slight picket's does.
        picket_head_tenoned = rail_underside_is_flat(
            rail_shape, rail_width, rail_thickness, picket_width
        )
        post_shape = str(stair.HandrailPostShape)
        post_cap = str(getattr(stair, "HandrailPostCap", "Flat"))
        post_width = _quantity_value(stair.HandrailPostWidth)
        post_thickness = _quantity_value(stair.HandrailPostThickness)
        post_path_size = (
            post_width if post_shape == "Circular" else post_thickness
        )
        global_offset = _quantity_value(stair.HandrailOffset)
        # The nosings the rail's height is measured from stand this far in
        # front of the riser lines the rail is laid out on.
        step_nosing = (
            max(_quantity_value(stair.Nosing), 0.0)
            if str(stair.StairType) == "Wood" or stair.StepsEnabled
            else 0.0
        )
        desired = []
        post_positions = {}
        post_records = []
        first_flight_index = flight_runs[0][0]
        last_flight_index = flight_runs[-1][0]
        concrete_support_faces = []
        if (
            str(stair.StairType) == "Concrete"
            and balanced_sections
            and balanced_plan_shapes
        ):
            for index, plan_shape in enumerate(balanced_plan_shapes):
                elevation = balanced_section_top(
                    balanced_sections[index],
                    index,
                    riser_height,
                )
                concrete_support_faces.extend(
                    (face, elevation)
                    for face in plan_shape.Faces
                )
            if stair.EndWithRiser:
                # The plan may number its last section with the last tread:
                # the stair still ends on the upper floor.
                terminal_elevation = max(
                    balanced_section_top(
                        balanced_sections[-1],
                        len(balanced_sections) - 1,
                        riser_height,
                    ),
                    upper_floor_elevation(stair),
                )
                concrete_support_faces.extend(
                    (face, terminal_elevation)
                    for face in _local_step_expansion_faces(
                        balanced_sections[-1],
                        balanced_sections[-1],
                        balanced_footprint,
                        0.0,
                        max(
                            _quantity_value(stair.ConcreteThickness),
                            0.01,
                        ),
                    )
                )
                concrete_support_faces.extend(
                    (face, terminal_elevation)
                    for face in _section_band_faces(
                        balanced_sections[-1],
                        balanced_footprint,
                        -min(
                            0.1,
                            max(
                                balanced_footprint.BoundBox.DiagonalLength
                                * 1e-6,
                                0.01,
                            ),
                        ),
                    )
                )
        end_square = has_landings_met_square(flights)
        prepared_handrail_runs = {}
        corner_post_points = {}
        # How far in the rails of landings without a board of their own run.
        in_line_offsets = {}
        # Where these corners were with the rails on the boards' own lines.
        corner_board_points = {}
        for prepared_side in ("Left", "Right"):
            side_profiles = {}
            for part in stringers:
                if str(getattr(part, "Side", "")) != prepared_side:
                    continue
                source_flight = getattr(part, "SourceFlight", None)
                if source_flight not in flights:
                    continue
                side_profiles[flights.index(source_flight)] = {
                    "Thickness": _quantity_value(part.Thickness),
                    "StepOverlap": _quantity_value(part.StepOverlap),
                    "StringerType": str(part.StringerType),
                    "Nosing": _quantity_value(stair.Nosing),
                }
            prepared_handrail_runs[prepared_side] = {
                flight_index: prepared_sections
                for flight_index, prepared_sections in (
                    _planar_stringer_runs(
                        flight_runs,
                        flights,
                        prepared_side,
                        side_profiles or None,
                        layouts,
                    )
                )
            }
            if side_profiles:
                center_lines = {}
                board_lines = {}
                for run_index, (flight_index, sections) in enumerate(
                    flight_runs
                ):
                    if not str(flights[flight_index].FlightType).startswith("Straight"):
                        continue
                    plane = _straight_flight_plane(
                        flights, flight_index, layouts, sections, prepared_side
                    )
                    profile = side_profiles.get(flight_index)
                    if (
                        profile is None
                        and end_square
                        and str(flights[flight_index].FlightType) == "Straight landing"
                    ):
                        # The rail of a flight in line with it goes on over it.
                        for neighbour, turn in (
                            (flight_index - 1, flights[flight_index].EntryDirection),
                            (flight_index + 1, flights[flight_index].ExitDirection),
                        ):
                            if str(turn) == "Straight" and neighbour in side_profiles:
                                profile = side_profiles[neighbour]
                                in_line_offsets[prepared_side, flight_index] = (
                                    _stringer_center_offset(profile)
                                )
                                break
                    # Without a board, the rail runs on the steps' side.
                    center_line = (
                        _stringer_center_line(plane[1], prepared_side, profile)
                        if profile is not None
                        else plane[1]
                    )
                    board_lines[run_index] = center_line
                    origin, direction = center_line
                    inward = (
                        (direction[1], -direction[0])
                        if prepared_side == "Left"
                        else (-direction[1], direction[0])
                    )
                    center_lines[run_index] = (
                        (
                            origin[0] + inward[0] * global_offset,
                            origin[1] + inward[1] * global_offset,
                        ),
                        direction,
                    )
                for run_index in range(len(flight_runs) - 1):
                    if (
                        run_index not in center_lines
                        or run_index + 1 not in center_lines
                    ):
                        continue
                    incoming_index = flight_runs[run_index][0]
                    outgoing_index = flight_runs[run_index + 1][0]
                    if incoming_index + 1 != outgoing_index:
                        continue
                    junction = _seam_of_lines(center_lines, flight_runs, run_index, prepared_side)
                    board_junction = _seam_of_lines(
                        board_lines, flight_runs, run_index, prepared_side
                    )
                    if junction is None or board_junction is None:
                        continue
                    for key in (
                        (prepared_side, incoming_index, 1),
                        (prepared_side, outgoing_index, 0),
                    ):
                        corner_post_points[key] = junction
                        corner_board_points[key] = board_junction

        rail_runs = []
        for flight_run_index, (flight_index, sections) in enumerate(flight_runs):
            flight = flights[flight_index]
            endpoint = (
                balanced_footprint is not None
                and str(flight.FlightType) == "Straight"
                and (
                    (flight_index == 0 and str(flight.EntryDirection) != "Straight")
                    or (
                        flight_index == len(flights) - 1 and str(flight.ExitDirection) != "Straight"
                    )
                )
            )
            for side in ("Left", "Right"):
                runs = (
                    _endpoint_boundary_boards(
                        flight_runs,
                        flights,
                        flight_run_index,
                        prepared_handrail_runs.get(side, {}).get(flight_index),
                        side,
                        balanced_footprint,
                        include_post_sections=True,
                    )
                    if endpoint
                    else [sections]
                )
                rail_runs.extend(
                    (flight_index, side, run, index, len(runs), endpoint)
                    for index, run in enumerate(runs)
                )
        prepared_runs = []
        for flight_index, side, sections, run_index, run_count, endpoint in rail_runs:
            flight = flights[flight_index]
            if not bool(getattr(flight, f"{side}HandrailEnabled", False)):
                continue
            prepared_sections = prepared_handrail_runs.get(side, {}).get(flight_index, sections)
            # A side too short for a regular board is measured from its
            # first riser to its corner, whatever stands there.
            short_span = (
                _side_length(flights, flight_index, sections, side)
                if not endpoint and _shorter_than_a_going(stair, flights, flight_index, sections, side)
                else None
            )
            if (
                not endpoint
                and flight_index == first_flight_index
                and first_step_rounded(stair, side)
            ):
                # Behind a rounded first step the rail starts at the second
                # riser, as the board does.
                sections = sections[1:]
                prepared_sections = prepared_sections[1:]
            stringer = next(iter(_flight_side_stringers(stringers, flight, side)), None)
            center_offset = in_line_offsets.get((side, flight_index), 0.0)
            if stringer is not None:
                thickness = _quantity_value(stringer.Thickness)
                overlap = _quantity_value(stringer.StepOverlap)
                center_offset = (
                    overlap - thickness / 2.0
                    if str(stringer.StringerType) == "Housed stringer"
                    else overlap + thickness / 2.0
                )
            path_sections = sections if endpoint else prepared_sections
            post_tops = None
            if (
                endpoint
                and stringer is not None
                and str(stringer.StringerType) == "Housed stringer"
            ):
                points = [getattr(section, side.lower()) for section in path_sections]
                first = 0
                last = len(points) - 1
                while first < last and math.dist(points[first + 1], points[0]) < 1e-7:
                    first += 1
                while last > first and math.dist(points[last - 1], points[-1]) < 1e-7:
                    last -= 1
                if first or last < len(points) - 1:
                    height = _quantity_value(stair.HandrailHeightAboveNosing)
                    post_tops = (
                        max(section.top_elevation for section in path_sections[: first + 1])
                        + height,
                        max(section.top_elevation for section in path_sections[last:]) + height,
                    )
                    # The rail follows the board between the newels. Fan
                    # elevations determine post height, not the rail pitch.
                    path_sections = path_sections[first : last + 1]
            start_extension = (
                # The first post stands on the board's front end.
                _housed_start_extension(stair, flight, str(stringer.StringerType))
                if stringer is not None
                and str(stringer.StringerType) == "Housed stringer"
                and flight_index == first_flight_index
                and run_index == 0
                else 0.0
            )
            end_extension = (
                # The last post stands on the board's far end.
                _housed_end_extension(stair, flight, side, str(stringer.StringerType))
                if stringer is not None
                and flight_index == last_flight_index
                and run_index == run_count - 1
                else 0.0
            )
            path = make_handrail_path(
                path_sections,
                riser_height,
                side,
                center_offset + global_offset,
                _quantity_value(stair.HandrailHeightAboveNosing),
                start_extension,
                end_extension,
                step_nosing,
            )
            if path is None:
                continue
            path["last_run"] = run_index == run_count - 1
            if endpoint:
                fit_handrail_to_nosings(path, path_sections, side)
            if post_tops is not None:
                path["post_tops"] = post_tops
            path["span"] = path["length"] if short_span is None else short_span
            path["start_extension"] = start_extension
            path["end_extension"] = end_extension
            prepared_runs.append(
                (flight_index, side, sections, run_index, endpoint, stringer, center_offset, path)
            )

        floor_flights = {}
        shared_post_shifts = []
        # The plan points of two posts that are one newel, see below.
        joined_newels = []
        for side in ("Left", "Right"):
            indices = [index for index, run in enumerate(prepared_runs) if run[1] == side]
            dropped = set()
            for ordered in (indices, indices[::-1]):
                for position, index in enumerate(ordered[:-1]):
                    following = ordered[position + 1]
                    if (
                        following in dropped
                        or prepared_runs[index][-1]["span"] >= HANDRAIL_MINIMUM_END_SPAN
                        or prepared_runs[index][0] == prepared_runs[following][0]
                    ):
                        break
                    dropped.add(index)
            end_dropped = set(dropped)
            # A span as short between two others leaves its two posts as
            # close: they are one newel, reaching over both, which the
            # rails on either side enter. The span takes no rail.
            for position in range(1, len(indices) - 1):
                index = indices[position]
                if (
                    index in dropped
                    or indices[position - 1] in dropped
                    or indices[position + 1] in dropped
                    or prepared_runs[index][-1]["span"] >= HANDRAIL_MINIMUM_END_SPAN
                    or prepared_runs[index][0]
                    in (prepared_runs[indices[position - 1]][0], prepared_runs[indices[position + 1]][0])
                ):
                    continue
                flight_index, _side, _sections, _run, _endpoint, stringer, offset, path = (
                    prepared_runs[index]
                )
                ends = []
                for end in (0, 1):
                    sample = sample_handrail_path(path, float(end))
                    corner_point = corner_post_points.get((side, flight_index, end))
                    if corner_point is not None:
                        sample = dict(sample)
                        sample["point"] = corner_point
                    ends.append(tuple(sample["point"][:2]))
                    shift = _newel_overhang_shift(
                        sample, side, stringer, offset + global_offset, post_width
                    )
                    if shift is not None:
                        shared_post_shifts.append((ends[-1], shift))
                joined_newels.append(tuple(ends))
                dropped.add(index)
            if end_square:
                # Alone on a landing's side that has no length, a rail has
                # nothing to guard.
                alone = [
                    index
                    for index in indices
                    if index not in dropped
                    and str(flights[prepared_runs[index][0]].FlightType) == "Straight landing"
                    and prepared_runs[index][-1]["span"] < post_path_size
                    and not any(
                        abs(prepared_runs[other][0] - prepared_runs[index][0]) == 1
                        for other in indices
                        if other not in dropped
                    )
                ]
                dropped.update(alone)
            kept = [index for index in indices if index not in dropped]
            # A landing as long as the flights are wide has no length on the
            # side it is turned to: the rails beside it end at one newel, though
            # it has no span to drop, or no board to say where that would end.
            for index, following in zip(kept, kept[1:]) if end_square else ():
                between = prepared_runs[index][0] + 1
                if prepared_runs[following][0] != between + 1:
                    continue
                ends = tuple(
                    tuple(
                        corner_post_points.get(
                            (side, prepared_runs[run][0], end),
                            sample_handrail_path(prepared_runs[run][-1], float(end))["point"],
                        )[:2]
                    )
                    for run, end in ((index, 1), (following, 0))
                )
                if math.dist(*ends) < (
                    HANDRAIL_MINIMUM_END_SPAN
                    if bool(getattr(flights[between], f"{side}HandrailEnabled", False))
                    else post_path_size
                ):
                    joined_newels.append(ends)
            if kept and kept[0] != indices[0]:
                # The first kept span starts at the stair's first post.
                floor_flights[side] = prepared_runs[kept[0]][0]
            # The steps of a dropped span still overhang the post it shares
            # with the kept spans.
            for index in end_dropped:
                flight_index, _side, _sections, _run, _endpoint, stringer, offset, path = (
                    prepared_runs[index]
                )
                end = 1 if index < kept[0] else 0
                sample = sample_handrail_path(path, float(end))
                corner_point = corner_post_points.get((side, flight_index, end))
                if corner_point is not None:
                    sample = dict(sample)
                    sample["point"] = corner_point
                shift = _newel_overhang_shift(
                    sample, side, stringer, offset + global_offset, post_width
                )
                if shift is not None:
                    shared_post_shifts.append((tuple(sample["point"][:2]), shift))
            prepared_runs = [
                run for index, run in enumerate(prepared_runs) if index not in dropped
            ]

        # A corner newel stands where the two boards' centre lines cross, which
        # is short of where each side's line meets the other flight's. A
        # rail ending in that newel ends at its centre, so that it enters it
        # by the set depth, from both sides alike. It keeps its line: only
        # its end moves along it.
        for flight_index, side, _sections, _run, _endpoint, _stringer, _offset, path in prepared_runs:
            if path["kind"] != "Linear":
                continue
            origin, tangent, length = path["start"], path["tangent"], path["length"]
            inward = (tangent[1], -tangent[0]) if side == "Left" else (-tangent[1], tangent[0])
            ends = {}
            for end, key in ((0, "start"), (1, "end")):
                corner = corner_post_points.get((side, flight_index, end))
                if corner is None:
                    continue
                # One of a flight's several rails ends elsewhere. Which does
                # not depend on the rails' offset, though the corner moves
                # along the rail with it: it is told on the boards' lines.
                board_end = [path[key][axis] - inward[axis] * global_offset for axis in (0, 1)]
                board_corner = corner_board_points[side, flight_index, end]
                if math.dist(board_end, board_corner) < post_path_size:
                    ends[key] = sum(
                        (corner[axis] - origin[axis]) * tangent[axis] for axis in (0, 1)
                    )
            if not ends or ends.get("end", length) - ends.get("start", 0.0) < 1e-6:
                continue
            tops = path["top_elevations"]
            first_top = tops[0]
            slope = (tops[-1] - first_top) / length if length > 1e-9 else 0.0
            for key, station in ends.items():
                path[key] = (
                    origin[0] + tangent[0] * station,
                    origin[1] + tangent[1] * station,
                )
                tops[0 if key == "start" else -1] = first_top + slope * station
            path["length"] = math.dist(path["start"], path["end"])

        # Fit every board first, then join rails at a common corner elevation.
        # Independently raised rails otherwise leave a step beside a short post.
        for first, second in zip(prepared_runs, prepared_runs[1:]):
            if first[:2] != second[:2] or not (first[4] and second[4]):
                continue
            incoming, outgoing = first[-1], second[-1]
            joint = _line_intersection(
                (incoming["start"], incoming["tangent"]), (outgoing["start"], outgoing["tangent"])
            )
            if joint is not None:
                incoming["end"] = joint
                outgoing["start"] = joint
                for path in (incoming, outgoing):
                    path["length"] = math.dist(path["start"], path["end"])
            if "post_tops" in incoming:
                elevation = incoming["top_elevations"][-1]
            elif "post_tops" in outgoing:
                elevation = outgoing["top_elevations"][0]
            else:
                elevation = max(incoming["top_elevations"][-1], outgoing["top_elevations"][0])
            incoming["top_elevations"][-1] = elevation
            outgoing["top_elevations"][0] = elevation

        for (
            flight_index,
            side,
            sections,
            run_index,
            endpoint,
            stringer,
            center_offset,
            path,
        ) in prepared_runs:
            flight = flights[flight_index]
            junction_path = make_handrail_path(
                sections,
                riser_height,
                side,
                center_offset + global_offset,
                _quantity_value(stair.HandrailHeightAboveNosing),
                nosing=step_nosing,
            )
            path_slope = (
                (path["top_elevations"][-1] - path["top_elevations"][0]) / path["length"]
                if path["length"] > 1e-9
                else 0.0
            )
            # The rail's underside, where the pickets enter it, plumb under
            # its top line.
            rail_depth = handrail_plumb_depth(
                rail_profile_depth(rail_shape, rail_width, rail_thickness), path_slope
            )
            top_rail_shape = make_handrail_top_rail_shape(
                path,
                rail_shape,
                rail_width,
                rail_thickness,
                _quantity_value(stair.HandrailTopRailPostPenetration),
                post_path_size,
            )
            side_label = translate("BIM", side.lower())
            desired.append(
                {
                    "role": "HandrailTopRail",
                    "flight": flight,
                    "side": side,
                    "element_index": run_index,
                    "shape": top_rail_shape,
                    "label": (
                        f"{translate('BIM', 'Flight')} "
                        f"{flight_index + 1}: {side_label} "
                        f"{translate('BIM', 'top rail')}"
                    ),
                }
            )

            # A flight side can be built from several boards. A post over
            # one of their corners also stands on the board meeting them
            # there, which keeps the corner block when it runs through.
            boards = _flight_side_stringers(stringers, flight, side)
            partners = {
                name
                for part in boards
                for name in getattr(self, "_corner_partners", {}).get(part.Name, ())
            }
            boards = [
                part
                for part in boards
                + [part for part in stringers if part.Name in partners and part not in boards]
                if not part.Shape.isNull()
            ]

            def stringer_span(sample, along=0.0):
                if not boards:
                    return None
                tangent = sample["tangent"]
                inward = (tangent[1], -tangent[0]) if side == "Left" else (-tangent[1], tangent[0])
                point = (
                    sample["point"][0] - inward[0] * global_offset + tangent[0] * along,
                    sample["point"][1] - inward[1] * global_offset + tangent[1] * along,
                )
                probe = Part.makeLine(
                    FreeCAD.Vector(point[0], point[1], -100000.0),
                    FreeCAD.Vector(point[0], point[1], 100000.0),
                )
                elevations = [
                    vertex.Point.z
                    for board in boards
                    for vertex in board.Shape.common(probe).Vertexes
                ]
                if not elevations:
                    return None
                return min(elevations), max(elevations)

            def stringer_seat(sample, reach):
                """Return ``(elevation, slope)`` of the boards' top edge under
                a picket reaching ``reach`` each way along the rail, or
                ``None`` where the picket has no straight edge to be cut to:
                over the steps of a notched board, or past a board's end.
                """

                spans = [stringer_span(sample, along) for along in (-reach, 0.0, reach)]
                if any(span is None for span in spans):
                    return None
                rear, middle, front = (span[1] for span in spans)
                chord = (rear + front) / 2.0
                if abs(middle - chord) > reach / 2.0:
                    return None
                # The picket's flat shoulder stands on the high points of
                # a faired edge, its two ends or its middle, and bridges
                # the rest: under one picket that is a fraction of a
                # millimetre. Nothing is pared from the board for it, a
                # shaving no joiner takes and the kernel cannot cut.
                return max(middle, chord), (front - rear) / (2.0 * reach)

            def concrete_support(
                sample,
                member_shape,
                member_width,
                member_thickness,
            ):
                """Return the top of the highest step under a member of the
                given section, or ``None``. One without a thickness is
                taken across the rail alone, through its middle.
                """

                if not concrete_support_faces:
                    return None
                tangent_length = max(math.hypot(*sample["tangent"]), 1e-9)
                tangent = (
                    sample["tangent"][0] / tangent_length,
                    sample["tangent"][1] / tangent_length,
                )
                inward = (tangent[1], -tangent[0]) if side == "Left" else (-tangent[1], tangent[0])
                half_width = max(float(member_width) / 2.0, 0.01)
                if str(member_shape) == "Circular":
                    radius = max(half_width - 0.01, 0.0)
                    diagonal = radius / math.sqrt(2.0)
                    offsets = (
                        (0.0, 0.0),
                        (radius, 0.0),
                        (-radius, 0.0),
                        (0.0, radius),
                        (0.0, -radius),
                        (diagonal, diagonal),
                        (diagonal, -diagonal),
                        (-diagonal, diagonal),
                        (-diagonal, -diagonal),
                    )
                    if member_thickness is None:
                        offsets = offsets[:3]
                else:
                    half_depth = max(
                        float(member_thickness or 0.0) / 2.0,
                        0.01,
                    )
                    lateral = max(half_width - 0.01, 0.0)
                    longitudinal = max(half_depth - 0.01, 0.0)
                    offsets = tuple(
                        (normal_offset, tangent_offset)
                        for normal_offset in (
                            -lateral,
                            0.0,
                            lateral,
                        )
                        for tangent_offset in (
                            -longitudinal,
                            0.0,
                            longitudinal,
                        )
                    )
                elevations = []
                for normal_offset, tangent_offset in offsets:
                    point = (
                        sample["point"][0]
                        + inward[0] * normal_offset
                        + tangent[0] * tangent_offset,
                        sample["point"][1]
                        + inward[1] * normal_offset
                        + tangent[1] * tangent_offset,
                    )
                    probe = FreeCAD.Vector(point[0], point[1], 0.0)
                    for face, elevation in concrete_support_faces:
                        bounds = face.BoundBox
                        if (
                            point[0] < bounds.XMin - 1e-6
                            or point[0] > bounds.XMax + 1e-6
                            or point[1] < bounds.YMin - 1e-6
                            or point[1] > bounds.YMax + 1e-6
                        ):
                            continue
                        if face.isInside(probe, 1e-6, True):
                            elevations.append(elevation)
                return max(elevations) if elevations else None

            for post_index, fraction in enumerate((0.0, 1.0)):
                sample = sample_handrail_path(path, fraction)
                attachment_sample = sample
                # The first of a flight side's rails starts, and the last one
                # ends, at the corner shared with the next flight; the others
                # meet at the corner of a turned entry or exit.
                at_flights_corner = path["last_run"] if post_index else run_index == 0
                corner_point = (
                    corner_post_points.get((side, flight_index, post_index))
                    if at_flights_corner
                    else None
                )
                if corner_point is not None:
                    sample = dict(sample)
                    sample["point"] = corner_point
                junction_sample = sample_handrail_path(junction_path or path, fraction)
                position_key = (
                    round(junction_sample["point"][0], 6),
                    round(junction_sample["point"][1], 6),
                )
                # A flight that turns at its entry or exit butts its
                # neighbour at their common seam, where that neighbour has
                # already placed its post.
                newel_shift = _newel_overhang_shift(
                    sample, side, stringer, center_offset + global_offset, post_width
                )
                placed_post = post_positions.get(position_key) or next(
                    (
                        record
                        for record in post_records
                        if math.dist(sample["point"][:2], record["point"]) < 1e-6
                    ),
                    None,
                )
                # The post stands above the rail where the rail is highest
                # in it: at its face, under a rail climbing away from it.
                post_tangent_length = max(math.hypot(*sample["tangent"]), 1e-9)
                post_tangent = (
                    sample["tangent"][0] / post_tangent_length,
                    sample["tangent"][1] / post_tangent_length,
                )

                def post_top(post):
                    if post_shape == "Circular":
                        reach = post_width / 2.0
                    else:
                        along = abs(
                            post["tangent"][0] * post_tangent[0]
                            + post["tangent"][1] * post_tangent[1]
                        )
                        across = abs(
                            post["tangent"][0] * post_tangent[1]
                            - post["tangent"][1] * post_tangent[0]
                        )
                        reach = (along * post_thickness + across * post_width) / 2.0
                    return max(
                        handrail_top_at_post(
                            path,
                            post_index,
                            post["point"] if path["kind"] == "Linear" else None,
                            reach,
                            _quantity_value(stair.HandrailTopRailPostPenetration),
                            post_path_size,
                        ),
                        path.get("post_tops", (sample["top"],) * 2)[post_index],
                    ) + post["above"]

                if placed_post is not None:
                    if newel_shift is not None:
                        placed_post["shifts"].append(newel_shift)
                    placed_post["top"] = max(placed_post["top"], post_top(placed_post))
                    if placed_post.get("no_board"):
                        # Placed by a rail without a board, on the steps; this
                        # rail's board ends in it all the same.
                        span = stringer_span(attachment_sample)
                        if span:
                            placed_post["no_board"] = False
                            member = placed_post["member"]
                            member["bottom"] = min(
                                member["bottom"],
                                max(
                                    span[0]
                                    - _quantity_value(stair.HandrailPostBelowStringer)
                                    - placed_post["extra_below"],
                                    0.0,
                                ),
                            )
                            member["blocks"] = (
                                max(
                                    member["blocks"][0],
                                    span[1] + max(float(riser_height), post_width, post_thickness) + 20.0,
                                ),
                                member["blocks"][1],
                            )
                    continue
                element_index = run_index * 2 + post_index
                to_floor, extra_below, above = _post_settings(
                    group, stair, flight, side, element_index
                )
                placed_post = {
                    "point": tuple(sample["point"][:2]),
                    "tangent": post_tangent,
                    "above": above,
                    "shifts": [
                        shift
                        for point, shift in shared_post_shifts
                        if math.dist(point, sample["point"][:2]) < 1e-6
                    ],
                }
                if newel_shift is not None:
                    placed_post["shifts"].append(newel_shift)
                post_positions[position_key] = placed_post
                post_records.append(placed_post)
                span = stringer_span(attachment_sample)
                local_concrete_support = concrete_support(
                    sample,
                    post_shape,
                    post_width,
                    post_thickness,
                )
                first_floor_post = (
                    run_index == 0
                    and post_index == 0
                    and flight_index == floor_flights.get(side, 0)
                )
                if first_floor_post:
                    bottom = 0.0
                elif str(stair.StairType) == "Wood" and span:
                    # A board resting on the floor does not take the post
                    # through it.
                    bottom = max(
                        span[0] - _quantity_value(stair.HandrailPostBelowStringer), 0.0
                    )
                elif local_concrete_support is not None:
                    bottom = local_concrete_support
                elif str(stair.StairType) == "Wood":
                    bottom = _post_foot(
                        tread_shapes,
                        [
                            part.Shape
                            for part in stringers
                            if str(getattr(part, "Side", "")) == side
                            and str(part.StringerType) == "Housed stringer"
                            and not part.Shape.isNull()
                        ],
                        sample["support"],
                        sample["point"],
                        sample["tangent"],
                        post_path_size / 2.0,
                        post_width / 2.0,
                    )
                else:
                    bottom = sample["support"]
                # The post's own settings: the floor is the lowest it goes.
                bottom = 0.0 if to_floor else max(bottom - extra_below, 0.0)
                placed_post["top"] = post_top(placed_post)
                placed_post["no_board"] = str(stair.StairType) == "Wood" and not span
                placed_post["extra_below"] = extra_below
                # A worked post stays square where its joints are cut: up
                # past the boards, and down from under the rail, by a rise
                # for the neighbouring flight's board and rail.
                block = max(float(riser_height), post_width, post_thickness) + 20.0
                # Built once every rail entering it is known.
                placed_post["member"] = {
                    "point": sample["point"],
                    "tangent": sample["tangent"],
                    "bottom": bottom,
                    "blocks": (
                        (span[1] if span else bottom) + block,
                        sample["top"] - rail_depth - block,
                    ),
                }
                placed_post["part"] = {
                    "role": "HandrailPost",
                    "flight": flight,
                    "side": side,
                    "element_index": element_index,
                    "shape": None,
                    "label": (
                        f"{translate('BIM', 'Flight')} "
                        f"{flight_index + 1}: {side_label} "
                        f"{translate('BIM', 'post')} "
                        f"{post_index + 1}"
                    ),
                }
                desired.append(placed_post["part"])

            fractions = handrail_picket_fractions(
                path["length"],
                post_path_size,
                picket_path_size,
                _quantity_value(stair.HandrailPicketMaximumSpacing),
            )
            picket_reach = picket_path_size / 2.0
            # Set in far enough, the rail's pickets pass beside the board and
            # stand on the steps.
            beside_board = (
                stringer is not None
                and global_offset - picket_width / 2.0
                >= _quantity_value(stringer.Thickness) / 2.0 - 1e-6
            )
            for picket_index, fraction in enumerate(fractions):
                sample = sample_handrail_path(path, fraction)
                local_concrete_support = concrete_support(
                    sample,
                    picket_shape,
                    picket_width,
                    # A picket over the front of a step is fixed through its
                    # middle: it stands on the step under that, and is cut
                    # out where it reaches over the next.
                    None,
                )
                # The picket's foot: on the board's top edge and cut to it
                # where that runs straight, else level, as on a step. It
                # stands on whichever is higher under it, the board or a
                # tread: over a notched board, or with none, it is let into
                # the tread, which the joinery mortises for it.
                foot_tenoned = False
                if str(stair.StairType) == "Wood":
                    penetration = _quantity_value(stair.HandrailPicketStringerPenetration)
                    seat = None if beside_board else stringer_seat(sample, picket_reach)
                    span = (
                        None if beside_board or seat is not None else stringer_span(sample)
                    )
                    tread_top = _step_top_under(
                        tread_shapes,
                        sample["point"],
                        sample["tangent"],
                        picket_reach,
                        picket_width / 2.0,
                    )
                    board_top = seat[0] if seat is not None else (span[1] if span else None)
                    # A notched board lies under its treads, though its edge,
                    # before the joinery cuts it for them, still stands above a
                    # landing next to it. Without risers it keeps that edge, and
                    # past the last step it runs on by itself.
                    under_treads = (
                        stringer is not None
                        and bool(stair.RisersEnabled)
                        and str(stringer.StringerType) == "Notched stringer"
                        and path["length"] * (1.0 - fraction) >= path["end_extension"]
                    )
                    if tread_top is not None and (
                        under_treads or board_top is None or tread_top > board_top
                    ):
                        # Never through the tread: it keeps a wall under
                        # the mortise.
                        foot = (
                            tread_top,
                            0.0,
                            min(penetration, max(step_thickness - MORTISE_WALL, 0.0)),
                        )
                    elif seat is not None or span:
                        foot_tenoned = seat is not None
                        foot = (seat[0], seat[1]) if foot_tenoned else (span[1], 0.0)
                        # Into the board no deeper than the timber over the
                        # step housings in it: the mortise keeps a wall to
                        # them, as two mortises in one post do.
                        depth = handrail_picket_foot_penetration(
                            sample["point"],
                            sample["tangent"],
                            foot + (penetration,),
                            picket_shape,
                            picket_width,
                            picket_thickness,
                            foot_tenoned,
                            step_shapes,
                        )
                        if depth < penetration - 1e-9:
                            self._shortened_picket_feet += 1
                        foot += (depth,)
                    elif beside_board and path["length"] * fraction < path["start_extension"]:
                        # Along the board's lengthening, on the floor.
                        foot = (0.0, 0.0, 0.0)
                    elif (
                        beside_board
                        and path["length"] * (1.0 - fraction) < path["end_extension"]
                    ):
                        foot = (upper_floor_elevation(stair), 0.0, 0.0)
                    else:
                        foot = (sample["support"], 0.0, penetration)
                else:
                    # The treads dressing the stair reach out in front of the
                    # concrete.
                    support = _step_top_under(
                        tread_shapes,
                        sample["point"],
                        sample["tangent"],
                        0.0,
                        picket_width / 2.0,
                    )
                    if support is None:
                        support = local_concrete_support
                    if support is None:
                        support = sample["support"]
                    foot = (support, 0.0, 0.0)
                picket = (
                    sample["point"],
                    sample["tangent"],
                    foot,
                    # Its head: cut to the rail's underside.
                    (
                        sample["top"] - rail_depth,
                        path_slope,
                        # Never through the rail: it keeps a wall over the
                        # mortise.
                        min(
                            _quantity_value(stair.HandrailPicketTopRailPenetration),
                            max(
                                rail_profile_depth(rail_shape, rail_width, rail_thickness)
                                - MORTISE_WALL,
                                0.0,
                            ),
                        ),
                    ),
                    picket_shape,
                    picket_width,
                    picket_thickness,
                )
                tenons = (foot_tenoned, picket_head_tenoned)
                picket_solid = make_handrail_picket_shape(*picket, tenons=tenons)
                desired.append(
                    {
                        "role": "HandrailPicket",
                        "flight": flight,
                        "side": side,
                        "element_index": run_index * 10000 + picket_index,
                        "shape": picket_solid,
                        # The board is mortised for the foot's tenon
                        # alone: its shoulders stand on the edge.
                        "mortise_cutter": (
                            make_handrail_picket_foot_cutter(
                                picket_solid, *picket, tenons=tenons
                            )
                            if foot_tenoned
                            else None
                        ),
                        "rail_cutter": make_handrail_picket_head_cutter(
                            *picket,
                            tenons,
                            rail_shape,
                            rail_width,
                            rail_thickness,
                        ),
                        "label": (
                            f"{translate('BIM', 'Flight')} "
                            f"{flight_index + 1}: {side_label} "
                            f"{translate('BIM', 'picket')} "
                            f"{picket_index + 1}"
                        ),
                    }
                )
        # The two posts of one newel are made one, over both: as long along
        # the line joining them as both together, and as wide across it as
        # either. A round newel takes both in its circle.
        for ends in joined_newels:
            pair = [
                next(
                    (record for record in post_records if math.dist(record["point"], end) < 1e-3),
                    None,
                )
                for end in ends
            ]
            if None in pair or pair[0] is pair[1]:
                continue
            first, second = pair
            reach = math.dist(first["point"], second["point"])
            if reach < 1e-6:
                continue
            direction = (
                (second["point"][0] - first["point"][0]) / reach,
                (second["point"][1] - first["point"][1]) / reach,
            )
            if post_shape == "Circular":
                along = across = post_width
            else:
                cosine = abs(direction[0] * first["tangent"][0] + direction[1] * first["tangent"][1])
                sine = abs(direction[0] * first["tangent"][1] - direction[1] * first["tangent"][0])
                along = cosine * post_thickness + sine * post_width
                across = sine * post_thickness + cosine * post_width
            members = (first["member"], second["member"])
            first["member"] = {
                "point": (
                    (first["point"][0] + second["point"][0]) / 2.0,
                    (first["point"][1] + second["point"][1]) / 2.0,
                ),
                "tangent": direction,
                "bottom": min(member["bottom"] for member in members),
                "blocks": (
                    max(member["blocks"][0] for member in members),
                    min(member["blocks"][1] for member in members),
                ),
                "thickness": reach + along,
                "width": reach + along if post_shape == "Circular" else across,
            }
            first["top"] = max(first["top"], second["top"])
            first["shifts"].extend(second["shifts"])
            post_records.remove(second)
            desired[:] = [item for item in desired if item is not second["part"]]
        for record in post_records:
            member = record["member"]
            record["shape"] = record["part"]["shape"] = make_handrail_vertical_member_shape(
                member["point"],
                member["tangent"],
                member["bottom"],
                record["top"],
                post_shape,
                member.get("width", post_width),
                member.get("thickness", post_thickness),
                blocks=member["blocks"],
                cap=post_cap,
            )
        self._newel_step_cutters = [
            cutter
            for cutter in (
                _newel_step_cutter(record["shape"], record["shifts"], balanced_footprint)
                for record in post_records
                if record["shifts"] and "shape" in record
            )
            if cutter is not None
        ]
        _sync_handrail_parts(
            group,
            stair,
            desired,
            allow_structure_changes,
        )
        self._picket_mortise_cutters = {
            item["name"]: item["mortise_cutter"]
            for item in desired
            if item.get("mortise_cutter") is not None and "name" in item
        }
        self._picket_rail_cutters = {
            item["name"]: item["rail_cutter"]
            for item in desired
            if item.get("rail_cutter") is not None and "name" in item
        }

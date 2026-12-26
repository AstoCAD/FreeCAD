# SPDX-License-Identifier: LGPL-2.1-or-later

"""Joints between stringers, newel posts, treads, risers and pickets.

The generated parts first overlap or merely touch. This module turns those
contacts into manufactured joints: stringers are trimmed at posts and tenoned
into them, abutting stringers are tenoned or finger-jointed into each other,
and every tread, riser and picket end is housed into the board or post that
carries it. A step enters a post no deeper than a board and is notched
around the rest of it. Top rails are tenoned into their posts and
mortised for their pickets, as the boards
are: a picket comes with its ends cut to both and, where it is large enough,
with its tenons. The resulting solids can be drawn on their own with all
their cuts.
"""

import math

import FreeCAD
import Part

# Proportions of a stub tenon relative to the member it is cut from: a
# third of its thickness, and never under the 12 mm BS 585-1 asks of a
# string's tenon.
TENON_THICKNESS_RATIO = 1.0 / 3.0
TENON_MINIMUM_THICKNESS = 12.0
TENON_SHOULDER_RATIO = 0.15
TENON_MINIMUM_SHOULDER = 15.0
TENON_MAXIMUM_DEPTH = 60.0
TENON_DEPTH_RATIO = 2.0 / 3.0
# A tenon shorter than this is not cut.
TENON_MINIMUM_DEPTH = 5.0
# Two mortises in one post keep at least this much timber between them.
MORTISE_WALL = 5.0
# A rail's tenon into a post leaves this share of the rail's depth as a
# shoulder above and below it.
RAIL_SHOULDER_RATIO = 0.25
_TOLERANCE = 1e-4
# A cut removing no more than this share of a member may have failed.
_MISSED_CUT_RATIO = 1e-4
# Pieces smaller than both limits are offcuts, not parts of a member.
DEBRIS_VOLUME = 50000.0
DEBRIS_RATIO = 0.01
# The fingers of a finger joint are about as tall as their board is thick,
# the usual proportion of a box joint, and at least one runs between two
# shoulders.
FINGER_HEIGHT_RATIO = 1.0
FINGER_MINIMUM_COUNT = 3
# The end a butting board leaves beyond the board it meets is an offcut, up
# to this share of the board.
BUTT_OFFCUT_RATIO = 0.1
# A round post housing a step keeps at least this share of its section.
ROUND_POST_CORE = 1.0 / 3.0
ROUND_POST_FLATS = 24
# Slope of the wedges locking the steps into open housings.
WEDGE_TAPER = 0.1


def _solid_count(shape):
    return len(shape.Solids)


def _clean(shape):
    try:
        cleaned = shape.removeSplitter()
    except (Part.OCCError, ValueError):
        return shape
    return cleaned if cleaned.isValid() else shape


def _overlaps(first, second):
    if not first.BoundBox.intersect(second.BoundBox):
        return False
    try:
        return first.common(second).Volume > _TOLERANCE
    except (Part.OCCError, ValueError):
        return False


def _touches(first, second):
    bounds = FreeCAD.BoundBox(first.BoundBox)
    bounds.enlarge(0.01)
    if not bounds.intersect(second.BoundBox):
        return False
    return first.distToShape(second)[0] < 1e-3


def _depth_through(shape, origin, direction):
    """Return the material depth of ``shape`` along ``direction``."""

    probe = Part.makeLine(origin, origin + direction * 100000.0)
    try:
        inside = shape.common(probe)
    except (Part.OCCError, ValueError):
        return 0.0
    edges = sorted(
        inside.Edges,
        key=lambda edge: (edge.CenterOfMass - origin).Length,
    )
    return edges[0].Length if edges else 0.0


def _contact_faces(member, other):
    """Return ``(face, outward normal)`` of member faces lying on ``other``.

    Only vertical planar faces are considered: stringers are always cut
    plumb where they meet a post or another board.
    """

    contacts = []
    for face in member.Faces:
        if face.Surface.TypeId != "Part::GeomPlane":
            continue
        bounds = FreeCAD.BoundBox(face.BoundBox)
        bounds.enlarge(0.01)
        if not bounds.intersect(other.BoundBox):
            continue
        center = face.CenterOfMass
        u, v = face.Surface.parameter(center)
        normal = face.normalAt(u, v)
        if abs(normal.z) > 1e-6:
            continue
        if not face.isInside(center, 1e-6, True):
            continue
        if other.distToShape(Part.Vertex(center))[0] > 1e-4:
            continue
        if not other.isInside(center + normal * 0.5, 1e-6, False):
            continue
        contacts.append((face, normal))
    return contacts


def _tenon_from_face(face, normal, depth):
    """Extrude a centred stub tenon from a plumb end face."""

    across = FreeCAD.Vector(-normal.y, normal.x, 0.0)
    center = face.CenterOfMass
    offsets = [(vertex.Point - center).dot(across) for vertex in face.Vertexes]
    width = max(offsets) - min(offsets)
    middle = (max(offsets) + min(offsets)) / 2.0
    bottom = face.BoundBox.ZMin
    top = face.BoundBox.ZMax
    height = top - bottom
    thickness = max(width * TENON_THICKNESS_RATIO, TENON_MINIMUM_THICKNESS)
    shoulder = max(height * TENON_SHOULDER_RATIO, TENON_MINIMUM_SHOULDER)
    if thickness >= width - 1e-6 or height - 2.0 * shoulder < TENON_MINIMUM_THICKNESS:
        return None

    def point(offset, elevation):
        base = center + across * (middle + offset)
        return FreeCAD.Vector(base.x, base.y, elevation)

    half = thickness / 2.0
    rectangle = Part.Face(
        Part.makePolygon(
            [
                point(-half, bottom + shoulder),
                point(half, bottom + shoulder),
                point(half, top - shoulder),
                point(-half, top - shoulder),
                point(-half, bottom + shoulder),
            ]
        )
    )
    try:
        footprint = rectangle.common(face)
    except (Part.OCCError, ValueError):
        return None
    if not footprint.Faces or footprint.Area < rectangle.Area * 0.5:
        return None
    return footprint.Faces[0].extrude(normal * depth)


def _fingers_from_face(face, normal, depth):
    """Extrude the fingers of a finger joint from a plumb end face.

    The face is divided up its height into an odd number of courses, about
    as tall as the board is thick. Every other course runs on as a finger;
    the first and the last do not, so the board it enters keeps the top and
    the bottom of the joint. The fingers pass right through that board,
    ``depth`` thick, as on a corner; let into a board lying on along them,
    as at a joint in line, they are as long as their own board is thick.
    """

    across = FreeCAD.Vector(-normal.y, normal.x, 0.0)
    offsets = [vertex.Point.dot(across) for vertex in face.Vertexes]
    width = max(offsets) - min(offsets)
    bottom = face.BoundBox.ZMin
    height = face.BoundBox.ZMax - bottom
    if width < 1e-6 or height < FINGER_MINIMUM_COUNT * 5.0:
        return None
    count = max(FINGER_MINIMUM_COUNT, int(round(height / (width * FINGER_HEIGHT_RATIO))))
    count += 1 - count % 2
    course = height / count
    length = depth if depth <= 3.0 * width else width
    try:
        prism = face.extrude(normal * length)
        bounds = prism.BoundBox
        fingers = []
        for index in range(1, count, 2):
            layer = Part.makeBox(
                bounds.XLength + 2.0,
                bounds.YLength + 2.0,
                course,
                FreeCAD.Vector(bounds.XMin - 1.0, bounds.YMin - 1.0, bottom + index * course),
            )
            fingers.extend(prism.common(layer).Solids)
    except (Part.OCCError, ValueError):
        return None
    if not fingers:
        return None
    return fingers[0] if len(fingers) == 1 else Part.makeCompound(fingers)


def _tenon_into(member, other, fingers=False):
    """Return a tenon from ``member`` into ``other``, or ``None``.

    With ``fingers`` it is the fingers of a finger joint instead, see
    ``_fingers_from_face``.
    """

    tenons = []
    for face, normal in _contact_faces(member, other):
        depth = _tenon_depth(other, face, normal, fingers)
        tenon = _face_tenon(face, normal, depth, other, fingers)
        if tenon is not None:
            tenons.append(tenon)
    if not tenons:
        return None
    return tenons[0] if len(tenons) == 1 else tenons[0].multiFuse(tenons[1:])


def _tenon_depth(other, face, normal, fingers=False):
    """Return how far the tenon from ``face`` may enter ``other``.

    A stub tenon takes ``TENON_DEPTH_RATIO`` of the depth of ``other``
    behind the face, up to ``TENON_MAXIMUM_DEPTH``; fingers run right
    through.
    """

    depth = _depth_through(other, face.CenterOfMass, normal)
    if not fingers:
        depth = min(TENON_MAXIMUM_DEPTH, depth * TENON_DEPTH_RATIO)
    return depth


def _face_tenon(face, normal, depth, other, fingers=False):
    """Return the tenon ``depth`` long from ``face`` into ``other``, or ``None``."""

    if depth < TENON_MINIMUM_DEPTH:
        return None
    tenon = (
        _fingers_from_face(face, normal, depth)
        if fingers
        else _tenon_from_face(face, normal, depth)
    )
    if tenon is None:
        return None
    try:
        tenon = tenon.common(other)
    except (Part.OCCError, ValueError):
        return None
    return tenon if tenon.Volume > _TOLERANCE else None


def _within_wall(tenon, others):
    """Whether ``tenon`` comes closer than ``MORTISE_WALL`` to any of ``others``."""

    for other in others:
        bounds = FreeCAD.BoundBox(tenon.BoundBox)
        bounds.enlarge(MORTISE_WALL)
        if bounds.intersect(other.BoundBox) and (
            tenon.distToShape(other)[0] < MORTISE_WALL - 1e-6
        ):
            return True
    return False


def _post_tenon(face, normal, post, placed):
    """Return the tenon from a board's ``face`` into ``post``, or ``None``.

    It is a stub tenon as ``_tenon_into`` makes it, measured into the post
    before any mortise is cut. Where a tenon already ``placed`` in the post
    lies in its path, it stops ``MORTISE_WALL`` short of it: the longest
    plain tenon that does, found to a twentieth of a millimetre. Shorter
    than ``TENON_MINIMUM_DEPTH`` there is none.
    """

    depth = _tenon_depth(post, face, normal)
    tenon = _face_tenon(face, normal, depth, post)
    if tenon is None or not _within_wall(tenon, placed):
        return tenon
    clear, blocked = 0.0, depth
    while blocked - clear > 0.05:
        length = (clear + blocked) / 2.0
        candidate = _face_tenon(face, normal, length, post)
        if candidate is None or not _within_wall(candidate, placed):
            clear = length
        else:
            blocked = length
    return _face_tenon(face, normal, clear, post)


def _join(member, tenon):
    try:
        joined = _clean(member.fuse(tenon))
    except (Part.OCCError, ValueError):
        return member
    if joined.isValid() and _solid_count(joined) == _solid_count(member):
        return joined
    return member


def _sound_cut(shape, tools):
    """Return ``shape`` less ``tools``, or ``None`` when the cut fails."""

    try:
        result = _clean(shape.cut(tools))
    except (Part.OCCError, ValueError):
        return None
    if result.isNull() or not result.isValid() or not result.Solids:
        return None
    return result


def _cuts_nothing(shape, result, tools):
    """Tell whether ``result``, ``shape`` less ``tools``, still has all of
    its material though a tool runs into it: some boards the kernel returns
    whole and sound when it is given many tools at once."""

    return abs(shape.Volume - result.Volume) <= _MISSED_CUT_RATIO * shape.Volume and any(
        _overlaps(result, tool) for tool in tools
    )


def _cut(shape, tools, keep_pieces=True):
    """Cut ``tools`` from ``shape``.

    With ``keep_pieces`` false the cut may not split the member: only its
    largest original number of solids is kept. A housing cut separating a
    piece means a step runs right through the board, and that piece would
    stand proud of the step.
    """

    tools = [tool for tool in tools if shape.BoundBox.intersect(tool.BoundBox)]
    if not tools:
        return shape
    result = _sound_cut(shape, tools)
    if len(tools) > 1 and (result is None or _cuts_nothing(shape, result, tools)):
        # Many tools at once may defeat the kernel where each alone does
        # not: a board would lose all its housings to one of them.
        result = shape
        for tool in tools:
            once = _sound_cut(result, [tool])
            if once is not None:
                result = once
        if result is shape:
            result = None
    if result is None:
        return shape
    expected = len(shape.Solids)
    if not keep_pieces and len(result.Solids) > expected:
        kept = sorted(result.Solids, key=lambda solid: solid.Volume, reverse=True)
        kept = kept[:expected]
        return kept[0] if len(kept) == 1 else Part.makeCompound(kept)
    return _without_debris(result, expected)


def _without_debris(shape, expected):
    """Drop slivers left between neighbouring cuts, e.g. beside a post."""

    solids = shape.Solids
    if len(solids) <= expected:
        return shape
    largest = max(solid.Volume for solid in solids)
    kept = [
        solid
        for solid in solids
        if solid.Volume > DEBRIS_VOLUME and solid.Volume > largest * DEBRIS_RATIO
    ]
    if not kept or len(kept) == len(solids):
        return shape
    return kept[0] if len(kept) == 1 else Part.makeCompound(kept)


def _butted(shape, expected):
    """Drop the end a butting board leaves beyond the board it meets.

    A board running a little past the one it butts is cut at it, which can
    leave its last few centimetres standing free on the far side: an
    offcut. A board cut into larger pieces crosses the other one instead,
    and is returned as cut.
    """

    solids = sorted(shape.Solids, key=lambda solid: solid.Volume, reverse=True)
    if len(solids) <= expected:
        return shape
    kept, offcuts = solids[:expected], solids[expected:]
    if sum(solid.Volume for solid in offcuts) > BUTT_OFFCUT_RATIO * shape.Volume:
        return shape
    return kept[0] if len(kept) == 1 else Part.makeCompound(kept)


def fitted(member, others, left_out=None):
    """Return ``member`` cut around each of ``others`` it runs into.

    A cut that would part it is left out, and what it was for added to
    ``left_out``.
    """

    for other in others:
        if not _overlaps(member, other):
            continue
        trimmed = _cut(member, [other])
        if _solid_count(trimmed) == _solid_count(member):
            member = trimmed
        elif left_out is not None:
            left_out.append(other)
    return member


def _piece_count(shape, tools):
    """Return how many solids cutting ``tools`` from ``shape`` leaves.

    Unlike ``_cut`` it counts every piece, however small.
    """

    tools = [tool for tool in tools if shape.BoundBox.intersect(tool.BoundBox)]
    if not tools:
        return _solid_count(shape)
    try:
        return _solid_count(shape.cut(tools))
    except (Part.OCCError, ValueError):
        return _solid_count(shape)


def _plan_region(shape, z):
    """Return the horizontal section of ``shape`` at ``z`` as faces, or ``None``."""

    try:
        wires = [wire for wire in shape.slice(FreeCAD.Vector(0.0, 0.0, 1.0), z) if wire.isClosed()]
        if not wires:
            return None
        region = Part.makeFace(wires, "Part::FaceMakerBullseye")
    except (Part.OCCError, ValueError):
        return None
    return region if region.Faces and region.Area > _TOLERANCE else None


def _section_level(member, bottom, top):
    """Return the height to take a plan section of ``member`` at, between
    ``bottom`` and ``top``.

    A section in the plane of a level face, such as the floor of a picket's
    mortise half way down a tread, is not defined. It is taken in the
    middle of the tallest band between two such faces, the lowest of equal
    ones: under the mortises a tread has its whole outline.
    """

    levels = {bottom, top}
    for face in member.Faces:
        if face.Surface.TypeId != "Part::GeomPlane":
            continue
        if abs(abs(face.Surface.Axis.z) - 1.0) > 1e-9:
            continue
        level = face.Surface.Position.z
        if bottom + _TOLERANCE < level < top - _TOLERANCE:
            levels.add(level)
    levels = sorted(levels)
    low, high = max(
        zip(levels, levels[1:]), key=lambda band: round(band[1] - band[0], 6)
    )
    return (low + high) / 2.0


def _round_post_flats(section):
    """Return the polygon around the ``section`` of a round post, its sides
    touching it, or ``None`` for another post.
    """

    edges = section.Edges
    if len(edges) != 1 or edges[0].Curve.TypeId != "Part::GeomCircle":
        return None
    circle = edges[0].Curve
    half = math.pi / ROUND_POST_FLATS
    radius = circle.Radius / math.cos(half)
    corners = [
        circle.Center
        + FreeCAD.Vector(math.cos(angle), math.sin(angle), 0.0) * radius
        for angle in ((2 * index + 1) * half for index in range(ROUND_POST_FLATS))
    ]
    return Part.Face(Part.makePolygon(corners + corners[:1]))


def _housed_into_post(member, post, depth):
    """Return ``member`` entering ``post`` no deeper than ``depth``.

    The depth is taken in plan, square to the post's faces, from where the
    member meets them: the part of the member outside the post, grown by
    ``depth`` with square corners, is what of the post it may occupy. The
    rest of the post is cut out of the member. Steps and posts are plumb,
    so one section of the part they share stands for all of it, see
    ``_section_level``. A member the cut would split, one passing the post
    on both sides, is notched around the whole post instead.
    A round post is taken as a ring of flats, which the outline beside it
    can be grown from; a step reaching so far around it that its housing
    leaves less than ``ROUND_POST_CORE`` of the post is notched too.
    ``None`` is returned where the member cannot be cut to the post at all.
    """

    def notched():
        around = _cut(member, [post])
        return None if around is member else around

    try:
        inside = member.common(post)
    except (Part.OCCError, ValueError):
        return member
    if inside.Volume <= _TOLERANCE:
        return member
    bounds = inside.BoundBox
    middle = _section_level(member, bounds.ZMin, bounds.ZMax)
    section = _plan_region(member, middle)
    post_section = _plan_region(post, middle)
    if section is None or post_section is None:
        return notched()
    beyond = post_section
    try:
        flats = _round_post_flats(post_section)
        outside = section.cut(flats or post_section)
        if depth > 0.0 and outside.Faces and outside.Area > _TOLERANCE:
            reach = Part.makeCompound(outside.Faces).makeOffset2D(depth, 2)
            beyond = post_section.cut(reach)
            if flats and beyond.Area < ROUND_POST_CORE * post_section.Area:
                return notched()
        if not beyond.Faces or beyond.Area <= _TOLERANCE:
            return member
        beyond.translate(FreeCAD.Vector(0.0, 0.0, bounds.ZMin - 1.0 - middle))
        cutter = beyond.extrude(FreeCAD.Vector(0.0, 0.0, bounds.ZLength + 2.0)).common(post)
    except (Part.OCCError, FreeCAD.Base.CADKernelError, ValueError):
        return notched()
    housed = _cut(member, [cutter])
    if _solid_count(housed) > _solid_count(member) or (
        housed is member and _overlaps(member, cutter)
    ):
        return notched()
    return housed


def make_step_joinery(
    treads, risers, tread_into_riser=False, riser_into_tread=False, riser_into_lower_tread=False
):
    """Return ``(treads, risers)`` let into each other.

    Both are mappings of shapes by the number of their step: a riser stands
    under the front of the tread of its number, at the back of the one
    before. With ``tread_into_riser`` a riser takes the back of the tread
    before it, which runs into it; one going through leaves the riser
    standing on it. With ``riser_into_tread`` a riser's top enters the tread
    above, with ``riser_into_lower_tread`` its foot the tread before it. A
    cut that would part a member is left out.
    """

    treads, risers = dict(treads), dict(risers)
    for number, riser in risers.items():
        above, before = treads.get(number), treads.get(number - 1)
        if riser_into_tread and above is not None:
            treads[number] = fitted(above, [riser])
        if before is None:
            continue
        if riser_into_lower_tread:
            treads[number - 1] = fitted(before, [riser])
        elif tread_into_riser and _overlaps(riser, before):
            trimmed = _butted(_cut(riser, [before]), _solid_count(riser))
            if _solid_count(trimmed) == _solid_count(riser):
                risers[number] = trimmed
    return treads, risers


def make_stair_joinery(
    stringers,
    posts,
    housed,
    step_cutters=(),
    slots=None,
    finger_joints=False,
    housing_depth=0.0,
    mortise_cutters=None,
    unfitted=None,
):
    """Return joined ``(stringers, posts, housed)`` shapes.

    ``slots`` opens the step housings of some boards at the back, see
    ``housing_slots``: a mapping with the ``boards`` indices to open, the
    ``treads`` and ``risers`` indices into ``housed``, and ``wedged``. It
    gets back the wedges each board takes, under ``wedges``, by index.

    ``stringers`` and ``posts`` are lists of solids in one coordinate system;
    ``housed`` are the treads, risers and pickets whose ends must be let into
    those members. Stringers are processed in order, so an earlier board
    is tenoned into a later one where both are cut square; where their
    tenons into one post would meet, the earlier board's keeps its full
    length and the later one's stops ``MORTISE_WALL`` short of it.
    A housed member enters a post no deeper than ``housing_depth`` from
    where it meets the post and is returned notched around the rest of it.
    ``step_cutters`` are the regions beside newels that step ends overhang;
    housed members are trimmed back out of them. With ``finger_joints``
    boards meeting each other interlock by fingers running through the
    board they meet, which a router cuts along with the board's outline,
    instead of a stub tenon; a post still takes a tenon.
    ``mortise_cutters`` maps the index of a housed member standing on a
    board by a tenon, a picket, to that tenon carried back into it: the
    boards and posts are mortised for the tenon alone, the member's
    shoulders bearing on their faces.
    The indices of the housed members a post parts, or which could not be
    cut to one, are added to the list ``unfitted``.
    """

    stringers = list(stringers)
    posts = list(posts)
    # The posts as made, before any joint: a step's housing depth is
    # measured from their faces.
    bare_posts = list(posts)

    # A post at a board end carries it: trim the board to the post face and
    # tenon it in. A post standing part way along a board is notched over it.
    post_joints = []
    for index, stringer in enumerate(stringers):
        for post_index, post in enumerate(posts):
            if not _overlaps(stringer, post):
                continue
            trimmed = _cut(stringer, [post])
            if _solid_count(trimmed) == _solid_count(stringer):
                stringers[index] = stringer = trimmed
                post_joints.append((index, post_index))
            else:
                posts[post_index] = _cut(post, [stringer])
    # Every tenon is measured into its post before any mortise is cut, and
    # the tenons into one post are sized in board order: a later board's
    # tenon stops a mortise wall short of the earlier ones in its path.
    tenons = []
    for post_index, post in enumerate(posts):
        placed = []
        for index, joint_post in post_joints:
            if joint_post != post_index:
                continue
            for face, normal in _contact_faces(stringers[index], post):
                tenon = _post_tenon(face, normal, post, placed)
                if tenon is not None:
                    placed.append(tenon)
                    tenons.append((index, post_index, tenon))
    for index, post_index, tenon in tenons:
        stringers[index] = _join(stringers[index], tenon)
        posts[post_index] = _cut(posts[post_index], [tenon])

    # Boards meeting each other at a seam, without a post between them.
    for index, stringer in enumerate(stringers):
        for other_index in range(index + 1, len(stringers)):
            other = stringers[other_index]
            if _overlaps(stringer, other):
                # Crossing boards: the later one butts against the earlier.
                trimmed = _butted(_cut(other, [stringer]), _solid_count(other))
                if _solid_count(trimmed) == _solid_count(other):
                    stringers[other_index] = other = trimmed
            if not _touches(stringer, other):
                continue
            source, target = index, other_index
            tenon = _tenon_into(stringer, other, finger_joints)
            if tenon is None:
                source, target = other_index, index
                tenon = _tenon_into(other, stringer, finger_joints)
            if tenon is None:
                continue
            stringers[source] = _join(stringers[source], tenon)
            stringers[target] = _cut(stringers[target], [tenon])
            stringer = stringers[index]

    housed = list(housed)
    as_given = list(housed)
    # Step ends die into the newel instead of overhanging its outer face.
    for cutter in step_cutters:
        for index, member in enumerate(housed):
            if _overlaps(cutter, member):
                housed[index] = _cut(member, [cutter])
    # A step is housed into a post as into a board: no deeper than the
    # housing depth from where it meets the post, and notched around the
    # rest of it, e.g. a newel standing under the tread ends of a notched
    # stringer, or the winders converging on an inner newel.
    uncut = set()
    for post_index, post in enumerate(posts):
        bare = bare_posts[post_index]
        crossing = [index for index, member in enumerate(housed) if _overlaps(bare, member)]
        for index in crossing:
            entering_step = _housed_into_post(housed[index], bare, housing_depth)
            if entering_step is None:
                uncut.add(index)
            else:
                housed[index] = entering_step
        # Should the housings still cut the post apart, e.g. a thin post
        # housed from both sides, the steps taking most of it are notched
        # around it entirely until it stays whole. Every piece counts here:
        # none may be lost as an offcut.
        crossing = [index for index in crossing if _overlaps(post, housed[index])]
        crossing.sort(key=lambda index: post.common(housed[index]).Volume, reverse=True)
        while crossing and _piece_count(
            post, [housed[index] for index in crossing]
        ) > _solid_count(post):
            index = crossing.pop(0)
            housed[index] = _cut(housed[index], [bare])
    # What a post cuts off the end of a step, standing loose behind it, is
    # an offcut: no board is housed for it.
    housed = [
        member if member is given else _butted(member, _solid_count(given))
        for member, given in zip(housed, as_given)
    ]
    if unfitted is not None:
        unfitted.extend(
            index
            for index, (member, given) in enumerate(zip(housed, as_given))
            if index in uncut
            or (member is not given and _solid_count(member) != _solid_count(given))
        )

    # What each member is let in by: itself, or its tenon alone. A member
    # trimmed above no longer is the one its tenon was handed in for.
    entering = [
        (mortise_cutters or {}).get(index, member) if member is given else member
        for index, (member, given) in enumerate(zip(housed, as_given))
    ]
    slots = slots or {}
    stringers = [
        _cut(
            stringer,
            entering
            + (
                housing_slots(
                    stringer,
                    [housed[step] for step in slots.get("treads", ())],
                    [housed[step] for step in slots.get("risers", ())],
                    slots.get("wedged", False),
                    slots.setdefault("wedges", {}).setdefault(index, []),
                    bare_posts,
                )
                if index in slots.get("boards", ())
                else []
            ),
            keep_pieces=False,
        )
        for index, stringer in enumerate(stringers)
    ]
    posts = [_cut(post, entering, keep_pieces=False) for post in posts]
    return stringers, posts, housed


def _rail_tenon(inside, normal, section=None, post=None, length=None):
    """Return the tenon a rail keeps of the part of it ``inside`` a post.

    The rail entered the post along ``normal``. Its tenon follows the
    rail's own pitch and is as long as the rail went in, or ``length``
    where that is shorter: a third of the rail's width, never under the
    minimum, and half its depth, which leaves a shoulder all round to hide
    the mortise. The width is the rail's own, taken from ``section``, a
    slice of the rail just outside the post: a rail wider than its post is
    clipped to it inside. The mortise leaves the ``post`` at least the
    minimum shoulder of timber on either side of the tenon; where that
    leaves no room for the thinnest tenon there is none.
    """

    angle = -math.degrees(math.atan2(normal.y, normal.x))

    def aligned_bounds(shape):
        # The exact box: the plain one reaches past a member with curved
        # faces, and the probes below, set from it, would miss the rail.
        copy = shape.copy()
        copy.rotate(FreeCAD.Vector(), FreeCAD.Vector(0.0, 0.0, 1.0), angle)
        return copy, copy.optimalBoundingBox(False)

    aligned, bounds = aligned_bounds(inside)
    rail_bounds = (
        aligned_bounds(section)[1] if section is not None and section.Solids else bounds
    )
    width = rail_bounds.YLength
    middle = rail_bounds.Center.y
    thickness = max(width * TENON_THICKNESS_RATIO, TENON_MINIMUM_THICKNESS)
    if thickness >= width - 1e-6:
        return None
    if post is not None:
        post_bounds = aligned_bounds(post)[1]
        room = min(middle - post_bounds.YMin, post_bounds.YMax - middle) - TENON_MINIMUM_SHOULDER
        thickness = min(thickness, 2.0 * room)
        if thickness < TENON_MINIMUM_THICKNESS - 1e-6:
            return None
    end = bounds.XMax + 1.0
    if length is not None:
        if length < TENON_MINIMUM_DEPTH:
            return None
        end = min(end, bounds.XMin + length)
    across = FreeCAD.Vector(-normal.y, normal.x, 0.0)
    corners = [
        normal * along + across * (middle + side * thickness / 2.0)
        + FreeCAD.Vector(0.0, 0.0, bounds.ZMin - 1.0)
        for along, side in (
            (bounds.XMin - 1.0, -1.0),
            (end, -1.0),
            (end, 1.0),
            (bounds.XMin - 1.0, 1.0),
        )
    ]
    # The rail's depth where it meets the post, taken plumb. Deeper in, a
    # round rail ends square to its own pitch and thins out to nothing.
    along = bounds.XMin + min(0.5, bounds.XLength / 2.0)
    depth = aligned.common(
        Part.makeLine(
            FreeCAD.Vector(along, middle, bounds.ZMin - 1.0),
            FreeCAD.Vector(along, middle, bounds.ZMax + 1.0),
        )
    ).Length
    shoulder = depth * RAIL_SHOULDER_RATIO
    if shoulder < 1.0:
        return None
    try:
        slab = Part.Face(Part.makePolygon(corners + corners[:1])).extrude(
            FreeCAD.Vector(0.0, 0.0, bounds.ZLength + 2.0)
        )
        core = inside.translated(FreeCAD.Vector(0.0, 0.0, -shoulder)).common(
            inside.translated(FreeCAD.Vector(0.0, 0.0, shoulder))
        )
        tenon = core.common(slab)
    except (Part.OCCError, ValueError):
        return None
    if len(tenon.Solids) != 1 or tenon.Volume <= _TOLERANCE:
        return None
    return tenon.Solids[0]


def _rail_contacts(rail, post):
    """Return ``(face, normal, point)`` of the faces of a cut ``rail`` lying
    on ``post``, ``normal`` level and pointing into the post.

    Flat faces are found as ``_contact_faces`` finds them. On a round post
    the rail's end is the post's curved face: its normal is taken at the
    middle of the face, at ``point``.
    """

    found = [(face, normal, face.CenterOfMass) for face, normal in _contact_faces(rail, post)]
    for face in rail.Faces:
        if face.Surface.TypeId == "Part::GeomPlane":
            continue
        bounds = FreeCAD.BoundBox(face.BoundBox)
        bounds.enlarge(0.01)
        if not bounds.intersect(post.BoundBox):
            continue
        first_u, last_u, first_v, last_v = face.ParameterRange
        u, v = (first_u + last_u) / 2.0, (first_v + last_v) / 2.0
        point = face.valueAt(u, v)
        normal = face.normalAt(u, v)
        if abs(normal.z) > 1e-6 or not face.isInside(point, 1e-6, True):
            continue
        if post.distToShape(Part.Vertex(point))[0] > 1e-4:
            continue
        normal = FreeCAD.Vector(normal.x, normal.y, 0.0)
        normal.normalize()
        if not post.isInside(point + normal * 0.5, 1e-6, False):
            normal = -normal
            if not post.isInside(point + normal * 0.5, 1e-6, False):
                continue
        found.append((face, normal, point))
    return found


def _rail_section(rail, point, normal):
    """Return the slice of ``rail`` 1 mm thick just outside the post face
    it enters along ``normal`` at ``point``, or ``None``."""

    across = FreeCAD.Vector(-normal.y, normal.x, 0.0)
    reach = 1000.0
    base = point - normal * 2.0 - FreeCAD.Vector(0.0, 0.0, reach)
    corners = [
        base - across * reach,
        base + across * reach,
        base + across * reach + FreeCAD.Vector(0.0, 0.0, 2.0 * reach),
        base - across * reach + FreeCAD.Vector(0.0, 0.0, 2.0 * reach),
    ]
    try:
        section = rail.common(
            Part.Face(Part.makePolygon(corners + corners[:1])).extrude(normal * 1.0)
        )
    except (Part.OCCError, ValueError):
        return None
    return section if section.Solids else None


def _beyond_face(piece, section, normal):
    """Return the block beyond the flat post face a rail enters along
    ``normal``: as deep as ``piece``, the rail inside the post, and as wide
    as ``section``, the rail's own section, with room above and below."""

    angle = math.degrees(math.atan2(normal.y, normal.x))
    aligned = []
    for shape in (piece, section):
        copy = shape.copy()
        copy.rotate(FreeCAD.Vector(), FreeCAD.Vector(0.0, 0.0, 1.0), -angle)
        aligned.append(copy.optimalBoundingBox(False))
    inside, rail = aligned
    reach = 1000.0
    block = Part.makeBox(
        inside.XLength + 1.0,
        rail.YLength + 2.0,
        rail.ZLength + 2.0 * reach,
        FreeCAD.Vector(inside.XMin, rail.YMin - 1.0, rail.ZMin - reach),
    )
    block.rotate(FreeCAD.Vector(), FreeCAD.Vector(0.0, 0.0, 1.0), angle)
    return block


def _placed_rail_tenon(piece, normal, section, post, placed):
    """Return the tenon a rail keeps of ``piece``, the part of it inside
    ``post``, or ``None``, as ``_rail_tenon`` makes it.

    ``placed`` are the rail tenons already let into the post. Where one of
    them lies in its path, entering from the opposite face or from the
    next one round a corner, it stops ``MORTISE_WALL`` short of it: the
    longest that does, found to a twentieth of a millimetre. Shorter than
    ``TENON_MINIMUM_DEPTH`` there is none.
    """

    def made(length=None):
        tenon = _rail_tenon(piece, normal, section, post, length)
        if tenon is None:
            return None
        try:
            tenon = tenon.common(post)
        except (Part.OCCError, ValueError):
            return None
        return tenon if tenon.Volume > _TOLERANCE else None

    tenon = made()
    if tenon is None or not _within_wall(tenon, placed):
        return tenon
    low, high = _range(piece, normal)
    clear, blocked = 0.0, high - low
    while blocked - clear > 0.05:
        length = (clear + blocked) / 2.0
        candidate = made(length)
        if candidate is None or not _within_wall(candidate, placed):
            clear = length
        else:
            blocked = length
    return made(clear) if clear >= TENON_MINIMUM_DEPTH else None


def make_handrail_joinery(rails, posts, pickets):
    """Return jointed ``(rails, posts)`` shapes.

    The generated rails run into their posts and the pickets into the
    rails. A rail entering a post is cut back to the post's face and keeps
    a tenon as long as it went in, which the post is mortised for; a rail
    running right through a post is left alone. Every picket head, its
    tenon or the whole of it, is let into the rail above it. All shapes are
    in one coordinate system.

    A rail meets a round post on its curved face as on a flat one, and one
    wider than its post is cut square at the post's face all across. Two
    rails entering one post, from opposite faces or round a corner, keep
    ``MORTISE_WALL`` of timber between their tenons, as boards do: the
    later tenon stops that far short of the earlier one, which leaves the
    rail's shoulder where it is.
    """

    rails = list(rails)
    posts = list(posts)
    # The rail tenons let into each post so far.
    placed = [[] for _post in posts]
    for index, rail in enumerate(rails):
        for post_index, post in enumerate(posts):
            if not _overlaps(rail, post):
                continue
            try:
                inside = rail.common(post)
            except (Part.OCCError, ValueError):
                continue
            trimmed = _cut(rail, [post])
            if trimmed is rail or _solid_count(trimmed) != _solid_count(rail):
                continue
            # Each piece of the rail inside the post came in by one face,
            # the one across the rail, where its section is the smallest: a
            # rail wider than the post lies on the post's sides as well.
            entries = {}
            for face, normal, point in _rail_contacts(trimmed, post):
                piece_index = next(
                    (
                        number
                        for number, solid in enumerate(inside.Solids)
                        if solid.distToShape(face)[0] < 1e-3
                    ),
                    None,
                )
                if piece_index is None:
                    continue
                section = _rail_section(rail, point, normal)
                size = math.inf if section is None else section.Volume
                if piece_index not in entries or size < entries[piece_index][0]:
                    entries[piece_index] = (size, face, normal, section)
            for piece_index, (_size, face, normal, section) in sorted(
                entries.items(), key=lambda item: item[0]
            ):
                piece = inside.Solids[piece_index]
                if face.Surface.TypeId == "Part::GeomPlane" and section is not None:
                    # A rail wider than its post is cut square at the face
                    # all across: it does not run on beside the post.
                    trimmed = _cut(trimmed, [_beyond_face(piece, section, normal)])
                tenon = _placed_rail_tenon(piece, normal, section, post, placed[post_index])
                if tenon is None:
                    continue
                trimmed = _join(trimmed, tenon)
                posts[post_index] = post = _cut(post, [tenon])
                placed[post_index].append(tenon)
            rails[index] = rail = trimmed
    rails = [_cut(rail, pickets, keep_pieces=False) for rail in rails]
    # Beside a round post the corners of two rails can still meet: the later
    # rail gives way.
    for index in range(1, len(rails)):
        rails[index] = fitted(rails[index], rails[:index])
    return rails, posts


def mortise_steps_for_pickets(steps, pickets):
    """Return treads and risers mortised for the picket feet let into them.

    A picket that no board's top edge carries, over a notched board or
    with no board at all, stands on a tread and enters it by its set
    depth; the tread is cut to take it, and a riser grooved into the tread
    so deep that it meets the foot there. A step no picket enters is
    returned as it was.
    """

    return [_cut(step, pickets, keep_pieces=False) for step in steps]


def _vertical_planes(shape, minimum_area=0.0):
    """Yield ``(face, normal)`` for the plumb planar faces of ``shape``."""

    for face in shape.Faces:
        if face.Surface.TypeId != "Part::GeomPlane" or face.Area < minimum_area:
            continue
        normal = FreeCAD.Vector(face.Surface.Axis)
        if abs(normal.z) > 1e-6:
            continue
        normal.normalize()
        yield face, normal


def _housing_frame(stringer, housing):
    """Return ``(along, normal, face_offset)`` of the board face a housing
    opens on, or ``None``.

    The housing is the part of a step inside the board: one of its faces
    lies on the board's inner face.
    """

    board_faces = list(_vertical_planes(stringer, 100.0))
    for face, normal in sorted(
        _vertical_planes(housing), key=lambda item: item[0].Area, reverse=True
    ):
        offset = face.CenterOfMass.dot(normal)
        for board_face, board_normal in board_faces:
            if abs(abs(normal.dot(board_normal)) - 1.0) > 1e-6:
                continue
            if abs(board_face.CenterOfMass.dot(normal) - offset) > 1e-4:
                continue
            return FreeCAD.Vector(-normal.y, normal.x, 0.0), normal, offset
    return None


def _range(shape, direction):
    values = [vertex.Point.dot(direction) for vertex in shape.Vertexes]
    return min(values), max(values)


def housing_slots(stringer, treads, risers, wedged=False, wedges=None, posts=()):
    """Return the cuts opening a housed board's step housings at the back.

    Each tread's housing runs on up the board, level with the tread's top,
    until it leaves the board's lower edge, so that the tread slides in from
    behind the stair. Its floor starts under the tread at the riser below
    and, ``wedged``, falls away by ``WEDGE_TAPER`` towards the back for a
    wedge driven in under the tread. Each riser's housing runs on down to
    the lower edge, so that the riser slides up into it from under the
    stair; ``wedged``, it also widens downwards behind the riser, and runs
    on down at that width, for a wedge driven up behind it. The cuts follow
    each step through the board, an angled balanced riser included, and
    stay within the housing depth.

    ``wedged``, the wedges these housings take are added to ``wedges``: a
    dict per wedge with the ``kind`` of step, its overall ``length``, the
    ``taper_length`` over which it thickens to its ``width``, and the
    ``depth`` of the housing it fills.

    Past its end the board may go on as a tenon inside one of ``posts``, its
    newels. No cut is made there: nothing can be driven in.
    """

    def housings(steps, found_steps=None):
        found = []
        for step in steps:
            if not stringer.BoundBox.intersect(step.BoundBox):
                continue
            try:
                housing = step.common(stringer)
            except (Part.OCCError, ValueError):
                continue
            if housing.Volume <= _TOLERANCE:
                continue
            frame = _housing_frame(stringer, housing)
            # A riser clipping the board's end opens on that end, not on
            # the board's face: it takes the board's frame afterwards.
            if frame is not None or found_steps is not None:
                found.append((housing, frame))
                if found_steps is not None:
                    found_steps.append(step)
        return found

    tread_housings = housings(treads)
    riser_steps = []
    riser_housings = housings(risers, riser_steps)
    if not tread_housings:
        return []

    def same_face(first, second):
        return (
            abs(first[1].dot(second[1]) - 1.0) < 1e-6
            and abs(first[2] - second[2]) < 1e-4
        )

    def opens_on(housing, frame):
        # A riser may lie on more faces of the board than the one its own
        # frame is taken from, as at the board's end.
        _along, normal, offset = frame
        return any(
            abs(abs(face_normal.dot(normal)) - 1.0) < 1e-6
            and abs(face.CenterOfMass.dot(normal) - offset) < 1e-4
            for face, face_normal in _vertical_planes(housing)
        )

    def outside_posts(pieces):
        def inside(piece, post):
            return (
                piece.BoundBox.intersect(post.BoundBox)
                and piece.common(post).Volume > 0.999 * piece.Volume
            )

        return [piece for piece in pieces if not any(inside(piece, post) for post in posts)]

    def uphill(frame):
        # Treads further along the board stand higher: the back of a tread
        # is up the board.
        points = [
            (housing.BoundBox.Center.dot(frame[0]), housing.BoundBox.Center.z)
            for housing, other in tread_housings
            if same_face(frame, other)
        ]
        if len(points) < 2:
            return None
        mean_u = sum(u for u, _z in points) / len(points)
        mean_z = sum(z for _u, z in points) / len(points)
        trend = sum((u - mean_u) * (z - mean_z) for u, z in points)
        return 1.0 if trend > 0.0 else -1.0

    # The board's face: the one most treads open on.
    board_frame = max(
        (frame for _housing, frame in tread_housings),
        key=lambda frame: sum(same_face(frame, other) for _housing, other in tread_housings),
    )

    stringer_bounds = stringer.BoundBox
    reach = stringer_bounds.DiagonalLength
    cuts = []

    def prism(frame, sign, housing, outline):
        along, normal, offset = frame
        low, high = _range(housing, normal)
        # Clear the board face the housing opens on.
        if abs(low - offset) < abs(high - offset):
            low -= 1.0
        else:
            high += 1.0
        base = normal * low

        def point(u, z):
            return base + along * (sign * u) + FreeCAD.Vector(0.0, 0.0, z)

        face = Part.Face(Part.makePolygon([point(u, z) for u, z in outline + outline[:1]]))
        solid = face.extrude(normal * (high - low))
        try:
            pieces = solid.common(stringer).Solids
        except (Part.OCCError, ValueError):
            return []
        # Only the cut running on from the housing: past the lower edge the
        # outline may pass through the board again further up.
        kept = [piece for piece in pieces if piece.distToShape(housing)[0] < 1e-3]
        kept = outside_posts(kept)
        cuts.extend(kept)
        return kept

    for housing, frame in tread_housings:
        sign = uphill(frame)
        if sign is None:
            continue
        along = frame[0] * sign
        front, back = _range(housing, along)
        bottom = housing.BoundBox.ZMin
        top = housing.BoundBox.ZMax
        # The floor starts at the back of the riser standing under the
        # tread, or at the tread's front without one.
        start = front
        for riser, other in riser_housings:
            riser_front, riser_back = _range(riser, along)
            if (
                other is not None
                and opens_on(riser, frame)
                # Let into the tread or ending short of it, but not the
                # one standing on it.
                and riser.BoundBox.ZMin < bottom - 2.0
                and riser.BoundBox.ZMax < top + 2.0
                and front - 1.0 < riser_back < back + 1.0
            ):
                start = max(start, riser_back)
        end = start + reach
        taper = WEDGE_TAPER if wedged else 0.0
        kept = prism(
            frame,
            sign,
            housing,
            [(start, top), (end, top), (end, bottom - taper * (end - start)), (start, bottom)],
        )
        if wedged and kept and wedges is not None:
            # Driven in from behind under the tread, as long as the slot.
            length = max(_range(piece, along)[1] for piece in kept) - start
            low, high = _range(housing, frame[1])
            if length > 1.0:
                wedges.append(
                    {
                        "kind": "Tread",
                        "length": length,
                        "taper_length": length,
                        "width": WEDGE_TAPER * length,
                        "depth": high - low,
                    }
                )

    lowest = stringer_bounds.ZMin - 10.0
    for (housing, frame), riser in zip(riser_housings, riser_steps):
        sign = uphill(frame) if frame is not None else None
        if sign is None:
            # Opening on the board's end, or a face no tread opens on.
            frame = board_frame
            sign = uphill(frame)
        if sign is None:
            continue
        bottom = housing.BoundBox.ZMin
        top = housing.BoundBox.ZMax
        section = _plan_section(riser, (bottom + top) / 2.0)
        if section is None:
            continue
        # The riser's own frame: a balanced riser crosses the board at an
        # angle, and its cuts must follow it through the board.
        longest = max(section.OuterWire.Edges, key=lambda edge: edge.Length)
        length_direction = longest.Vertexes[-1].Point - longest.Vertexes[0].Point
        length_direction.z = 0.0
        if length_direction.Length < 1e-6:
            continue
        length_direction.normalize()
        behind = FreeCAD.Vector(-length_direction.y, length_direction.x, 0.0)
        if behind.dot(frame[0] * sign) < 0.0:
            behind = -behind
        back = max(vertex.Point.dot(behind) for vertex in section.Vertexes)
        # Only where the riser is housed in this board: past its end the
        # riser may die into a newel holding the board's tenon.
        footprint = _plan_section(housing, (bottom + top) / 2.0)
        if footprint is None:
            continue
        first, last = _range(footprint, length_direction)
        middle = footprint.CenterOfMass
        # Clear the board face the housing opens on.
        if not stringer.isInside(
            middle + length_direction * (first - 1.0 - middle.dot(length_direction)),
            1e-6,
            True,
        ):
            first -= 1.0
            outward = -length_direction
        else:
            last += 1.0
            outward = length_direction
        wedge = WEDGE_TAPER * (top - bottom) if wedged else 0.0
        tools = []
        if wedged:
            # Behind the riser, widening downwards, and on down the opening
            # at that width: the wedge is driven up from under the stair.
            outline = [(0.0, top), (wedge, bottom), (wedge, lowest), (0.0, lowest)]

            def point(across, z):
                return (
                    behind * (back + across)
                    + length_direction * first
                    + FreeCAD.Vector(0.0, 0.0, z)
                )

            face = Part.Face(Part.makePolygon([point(u, z) for u, z in outline + outline[:1]]))
            tools.append(face.extrude(length_direction * (last - first)))
        # Open down to the lower edge, all the way: the riser slides up into
        # its housing from under the stair.
        for shift in (FreeCAD.Vector(), outward):
            opening = footprint.translated(
                FreeCAD.Vector(0.0, 0.0, top - footprint.BoundBox.ZMin) + shift
            )
            tools.append(opening.extrude(FreeCAD.Vector(0.0, 0.0, lowest - top)))
        made = []
        for tool in tools:
            try:
                made.extend(tool.common(stringer).Solids)
            except (Part.OCCError, ValueError):
                continue
        made = outside_posts(made)
        cuts.extend(made)
        if wedged and made and wedges is not None:
            # Tapered behind the riser, then straight down the opening to
            # the lower edge, where it is driven from.
            reach_down = min(piece.BoundBox.ZMin for piece in made)
            wedges.append(
                {
                    "kind": "Riser",
                    "length": top - reach_down,
                    "taper_length": top - bottom,
                    "width": wedge,
                    "depth": last - first - 1.0,
                }
            )
    return cuts


def _plan_section(step, z):
    """Return the horizontal section of a plumb step at ``z``, or ``None``."""

    try:
        wires = step.slice(FreeCAD.Vector(0.0, 0.0, 1.0), z)
        faces = [Part.Face(wire) for wire in wires if wire.isClosed()]
    except (Part.OCCError, ValueError):
        return None
    return max(faces, key=lambda face: face.Area) if faces else None

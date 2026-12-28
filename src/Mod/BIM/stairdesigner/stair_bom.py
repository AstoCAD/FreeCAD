# SPDX-License-Identifier: LGPL-2.1-or-later

"""Bill of materials: the timber stock a stair's members are cut from.

Every stringer, tread and riser is a flat member. Its stock is a plank of
the member's thickness, long and wide enough for the smallest rectangle
around its outline. A stringer part made of several boards fused at a
corner is listed board by board. Treads wider than the planks they are
glued up from are cut into plank-wide strips running along the tread.
"""

import csv
import io
import math
from dataclasses import dataclass, field

import FreeCAD
import Part

from .geometry_joinery import TENON_MAXIMUM_DEPTH
from .stair_nesting import point_in_outline, points_beyond, polygon_area

translate = FreeCAD.Qt.translate

# Planar faces smaller than this share of a part's largest face do not make
# a board of their own: end cuts, housings, tenons.
_BOARD_FACE_RATIO = 0.1
# A board's faces are at least this many times wider than it is thick.
_BOARD_WIDTH_RATIO = 3.0
_ROUNDING = 1.0
# Cylinders whose axes and radii are nearer than this are the same one.
_SAME_CYLINDER = 1e-3
# How near to each other (mm) the corners two faces of one side share may lie.
_SAME_CORNER = 1e-2
# One side's housings outweigh the other's by at least this share of them all
# to tell which side of a board goes up.
_EVEN_OPENING = 0.02
# How far (mm) the straight pieces drawn for a curved edge may leave it. A
# listed size falls short by no more, and lists round to whole millimetres.
_CURVE_DEVIATION = 0.09
# Stretches a curved edge is first looked at in, to tell how closely it bends.
_CURVE_SAMPLES = 16
# A face reaching no further (mm) than this past an outline is not joined to
# it, unless it lies past its box. It lies above the deviation: the faces
# along one curved edge would else all be fused, which takes the kernel long.
_OUTLINE_REACH = 0.15
# How far (mm) a part may reach past the box of its outline: its listed size.
_BOX_REACH = 0.05
# A face covering less (mm2) is taken for one seen edge-on.
_LEAST_SEEN = 1e-4
# Nothing is cut that covers less (mm2) or is narrower (mm) than this.
_LEAST_CUT = 1.0
_NARROWEST_CUT = 0.1
# Narrowest plank treads are glued up from; narrower ones would cut a
# tread into an absurd number of strips.
MINIMUM_PLANK_WIDTH = 50.0
# Narrowest strip a tread is glued up with, where its width allows.
MINIMUM_STRIP_WIDTH = 40.0


def _planar_faces(shape):
    for face in shape.Faces:
        # A board between two curves may have flat sides that are splines.
        if face.Surface.TypeId != "Part::GeomPlane" and not face.Surface.isPlanar(1e-4):
            continue
        u, v = face.Surface.parameter(face.CenterOfMass)
        normal = face.normalAt(u, v)
        normal.normalize()
        yield face, normal


def _is_straight(edge):
    try:
        return edge.Curve.TypeId == "Part::GeomLine"
    except TypeError:
        # An edge at a point, as a cone's tip, has no curve.
        return False


def _sampled_points(edge):
    """Return points evenly along ``edge``, its ends for a straight one, that
    straight pieces between them stay well within ``_CURVE_DEVIATION`` of it.

    The kernel's own ways measure in the middle of a piece only: an S-shaped
    edge crosses its chord there, and came out as one straight line.
    """

    ends = [vertex.Point for vertex in edge.Vertexes]
    if len(ends) == 2 and _is_straight(edge):
        return ends
    try:
        edge.Curve
    except TypeError:
        return ends
    begin, end = edge.ParameterRange

    def sampled(count):
        return [edge.valueAt(begin + (end - begin) * index / count) for index in range(count + 1)]

    points = sampled(_CURVE_SAMPLES)
    # Between three samples a curve bows by an eighth of how far the middle
    # one lies from the others' mean, taken twice.
    bow = max(
        (before + after - point * 2.0).Length / 8.0
        for before, point, after in zip(points, points[1:], points[2:])
    )
    finer = math.sqrt(bow / _CURVE_DEVIATION * 4.0)
    if finer > 1.0:
        points = sampled(math.ceil(_CURVE_SAMPLES * finer))
    return points


def _thinned(points):
    """Return as few of ``points``, sampled along an edge, as keep straight
    pieces between them within ``_CURVE_DEVIATION`` of it."""

    if len(points) == 2:
        return points
    # Taken the same way whichever way the edge runs, for the faces on both
    # sides of it to get the same points.
    if tuple(points[-1]) < tuple(points[0]):
        points = points[::-1]
    kept = {0, len(points) - 1}
    spans = [(0, len(points) - 1)]
    while spans:
        first, last = spans.pop()
        if last - first < 2:
            continue
        start = points[first]
        chord = points[last] - start
        length = chord.Length
        if length > 1e-6:
            distances = [
                (point - start).cross(chord).Length / length for point in points[first + 1 : last]
            ]
        else:
            distances = [(point - start).Length for point in points[first + 1 : last]]
        furthest = max(distances)
        if furthest > _CURVE_DEVIATION:
            middle = first + 1 + distances.index(furthest)
            kept.add(middle)
            spans += [(first, middle), (middle, last)]
    return [points[index] for index in sorted(kept)]


def _outline_points(shape):
    return [point for edge in shape.Edges for point in _thinned(_sampled_points(edge))]


def _frame(normal):
    """Return two axes completing ``normal`` to a right-handed frame."""

    helper = FreeCAD.Vector(0.0, 0.0, 1.0)
    if abs(normal.dot(helper)) > 0.9:
        helper = FreeCAD.Vector(1.0, 0.0, 0.0)
    first = helper.cross(normal)
    first.normalize()
    second = normal.cross(first)
    second.normalize()
    return first, second


def _one_way(normal):
    """Return the same one of ``normal`` and its opposite for both: the one
    pointing up or, when level, along Y, or X."""

    first = next((value for value in (normal.z, normal.y, normal.x) if abs(value) > 1e-6), 1.0)
    return normal if first > 0.0 else -normal


def _convex_hull(points):
    points = sorted(set(points))
    if len(points) < 3:
        return points

    def cross(origin, first, second):
        return (first[0] - origin[0]) * (second[1] - origin[1]) - (
            first[1] - origin[1]
        ) * (second[0] - origin[0])

    lower = []
    for point in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0.0:
            lower.pop()
        lower.append(point)
    upper = []
    for point in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0.0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def _extents(points, angle):
    """Return ``(length, width)`` of ``points`` along ``angle`` and across."""

    cosine, sine = math.cos(angle), math.sin(angle)
    along = [x * cosine + y * sine for x, y in points]
    across = [-x * sine + y * cosine for x, y in points]
    return max(along) - min(along), max(across) - min(across)


def _minimum_rectangle(points):
    """Return ``(angle, length, width)`` of the smallest rectangle around
    2D ``points``, its length along ``angle``."""

    hull = _convex_hull(points)
    best = None
    for first, second in zip(hull, hull[1:] + hull[:1]):
        angle = math.atan2(second[1] - first[1], second[0] - first[0])
        length, width = _extents(hull, angle)
        if length < width:
            angle += math.pi / 2.0
            length, width = width, length
        if best is None or length * width < best[1] * best[2] - 1e-9:
            best = (angle, length, width)
    return best


def _board_pieces(shape, made=0.0):
    """Return ``(piece, normal)`` for each flat board of a member.

    Boards are told apart by the direction of their large faces. A part
    with one such direction is one board; otherwise each board is the part
    within its own faces' slab, sharing the corner where boards meet.
    ``made`` is how thick its boards are made, when known: under a third of
    it lies no board, but a tenon's cheek or what a groove leaves.
    """

    faces = list(_planar_faces(shape))
    if not faces:
        return []
    largest = max(face.Area for face, _normal in faces)
    directions = []
    for face, normal in sorted(faces, key=lambda item: item[0].Area, reverse=True):
        if face.Area < largest * _BOARD_FACE_RATIO:
            break
        if any(abs(abs(normal.dot(other)) - 1.0) < 1e-6 for _face, other, _depth in directions):
            continue
        depth = _depth_under(shape, face, normal)
        # A board's face is much wider than the board is thick; a tread's
        # front edge is not a board of its own.
        first, second = _frame(normal)
        _angle, _length, width = _minimum_rectangle(
            [(point.dot(first), point.dot(second)) for point in _outline_points(face)]
        )
        if depth > max(made / 3.0, 1e-6) and width > _BOARD_WIDTH_RATIO * depth:
            directions.append((face, normal, depth))
    if len(directions) <= 1:
        normal = directions[0][1] if directions else max(faces, key=lambda item: item[0].Area)[1]
        return [(shape, normal)]

    pieces = []
    for face, normal, thickness in directions:
        slab = _slab(shape, normal, face.CenterOfMass.dot(normal), thickness)
        try:
            piece = shape.common(slab)
        except (Part.OCCError, ValueError):
            continue
        if piece.Volume > 1e-6:
            pieces.append((piece, normal))
    return pieces or [(shape, directions[0][1])]


def _depth_under(shape, face, normal):
    """Return the material depth under ``face``, the board thickness.

    Sampled at several points of the face: the most common depth, as a
    sample may fall on a housing or run along a crossing board.
    """

    u0, u1, v0, v1 = face.ParameterRange
    points = []
    for i in range(1, 6):
        for j in range(1, 6):
            u = u0 + (u1 - u0) * i / 6.0
            v = v0 + (v1 - v0) * j / 6.0
            point = face.valueAt(u, v)
            if face.isInside(point, 1e-6, True):
                points.append(point)
    depths = [
        round(depth, 1) for depth in _probe_depths(shape, points, normal) if depth is not None
    ]
    if not depths:
        return 0.0
    return max(set(depths), key=depths.count)


# A probe starts this far above its face, so as to cross it.
_PROBE_START = 0.01


def _probe_depths(shape, points, normal):
    """Return how deep the material of ``shape`` goes under each of
    ``points``, on a face of it facing ``normal``: the length of the first
    stretch of a line going in under the point that lies in the shape or
    on its faces. ``None`` where there is none.

    The stretches are told from where the lines cross the shape's faces,
    all the lines in one section. Cutting the shape with each line in turn
    told the same, and took most of the time of a bill of materials.
    """

    if not points:
        return []
    solids = shape.Solids
    if not solids:
        return [None] * len(points)
    reach = shape.BoundBox.DiagonalLength + 1.0
    probes = [
        Part.makeLine(point + normal * _PROBE_START, point - normal * reach) for point in points
    ]
    try:
        cuts = [shape.section(Part.makeCompound(probes))]
    except (Part.OCCError, ValueError):
        cuts = []
        for probe in probes:
            try:
                cuts.append(shape.section(probe))
            except (Part.OCCError, ValueError):
                continue
    first, second = _frame(normal)
    places = [(point.dot(first), point.dot(second), point.dot(normal)) for point in points]

    def found(position):
        """Return the probe ``position`` lies on and its depth there."""

        a, b = position.dot(first), position.dot(second)
        for index, (pa, pb, level) in enumerate(places):
            if abs(a - pa) < 1e-3 and abs(b - pb) < 1e-3:
                return index, level - position.dot(normal)
        return None, 0.0

    # The first crossing under each point ends the stretch under it.
    depths = [None] * len(points)
    # A probe's start may run along a face that rises from its point: a
    # stretch of its own, the first one.
    starts = [False] * len(points)
    for cut in cuts:
        for vertex in cut.Vertexes:
            index, depth = found(vertex.Point)
            if index is not None and depth > 1e-6:
                if depths[index] is None or depth < depths[index]:
                    depths[index] = depth
        for edge in cut.Edges:
            index, depth = found(edge.CenterOfMass)
            if index is not None and depth < 0.0:
                starts[index] = True
    if len(solids) > 1:
        # Or lie in another solid, set against the point's own.
        for index, point in enumerate(points):
            above = point + normal * (_PROBE_START / 2.0)
            if any(solid.isInside(above, 1e-7, False) for solid in solids):
                starts[index] = True
    return [_PROBE_START if start else depth for start, depth in zip(starts, depths)]


def _grain_angle(shape, normal, first, second):
    """Return the direction of the longest straight edge across ``normal``."""

    best = None
    for edge in shape.Edges:
        if not _is_straight(edge):
            continue
        direction = edge.Vertexes[-1].Point - edge.Vertexes[0].Point
        if direction.Length < 1e-6 or abs(direction.normalize().dot(normal)) > 1e-6:
            continue
        if best is None or edge.Length > best[0]:
            best = (edge.Length, math.atan2(direction.dot(second), direction.dot(first)))
    return None if best is None else best[1]


@dataclass
class FlatPiece:
    """One flat piece of timber laid on its machined face's back.

    ``outline`` is its 2D outline, grain along X, in the positive quadrant;
    ``pockets`` are ``(depth, outline)`` of the housings cut into its upper
    face, in the same coordinates; ``back_pockets`` those cut into its
    underside, a tenon's lower cheek, seen from above with their depth
    from the underside. ``edge_slots`` are ``(near, far, outline)`` of the
    slots cut into its edge, as a baluster's mortise, with timber left above
    and below them: they lie between ``near`` and ``far`` from its upper
    face. ``nosing_low`` tells a tread's nosing, the edge its strips are
    laid from, runs along its lower side.

    ``source`` is the stair part the piece is a board of, and ``frame``
    tells how it lies in that part's shape: the point its outline is
    measured from, its X and its Y axis there, as vectors. Seen along
    their cross product, towards the part, the board shows as ``outline``.
    A board bent round an axis has no ``frame``: its outline is unrolled,
    and ``bent`` tells it is laminated or cut from a block, not from a plank.

    ``size`` is the length and width of the whole board, which may reach a
    hair past its outline. ``hulled`` tells the outline goes straight round
    the board, over its notches, as no closer one was found to hold it all.
    """

    kind: str
    label: str
    thickness: float
    outline: list
    pockets: list = field(default_factory=list)
    back_pockets: list = field(default_factory=list)
    nosing_low: bool = True
    source: object = None
    frame: tuple = None
    bent: bool = False
    size: tuple = None
    hulled: bool = False
    edge_slots: list = field(default_factory=list)

    @property
    def length(self):
        if self.size:
            return self.size[0]
        return max(x for x, _y in self.outline) - min(x for x, _y in self.outline)

    @property
    def width(self):
        if self.size:
            return self.size[1]
        return max(y for _x, y in self.outline) - min(y for _x, y in self.outline)


def _walked(wire):
    """Return ``(edge, start)`` for each edge of ``wire`` in turn, ``start``
    the point it is come to at."""

    starts = [vertex.Point for vertex in wire.OrderedVertexes]
    if len(starts) >= len(wire.Edges):
        return list(zip(wire.OrderedEdges, starts))
    # The kernel stops early on the way round some closed wires.
    edges = Part.sortEdges(wire.Edges)[0]
    ends = [(edge.Vertexes[0].Point, edge.Vertexes[-1].Point) for edge in edges]
    start, end = ends[0]
    if len(ends) > 1 and min(start.distanceToPoint(point) for point in ends[1]) < min(
        end.distanceToPoint(point) for point in ends[1]
    ):
        start, end = end, start
    walked = [(edges[0], start)]
    for edge, (first, last) in zip(edges[1:], ends[1:]):
        if first.distanceToPoint(end) > last.distanceToPoint(end):
            first, last = last, first
        walked.append((edge, first))
        end = last
    return walked


def _wire_points(wire, project):
    points = []
    for edge, start in _walked(wire):
        along = _thinned(_sampled_points(edge))
        if (along[0] - start).Length > (along[-1] - start).Length:
            along.reverse()
        # The next edge begins with this one's end.
        points.extend(along[:-1])
    flat = [project(point) for point in points]
    if len(flat) > 1 and math.dist(flat[0], flat[-1]) < 1e-6:
        flat.pop()
    return flat


def _polygon_face(points):
    vectors = [FreeCAD.Vector(x, y, 0.0) for x, y in points]
    return Part.Face(Part.makePolygon(vectors + vectors[:1]))


def _face_outline(face):
    """Return the corners of a flat polygon ``face``."""

    return [(start.x, start.y) for _edge, start in _walked(face.OuterWire)]


def _corners_and_middles(face):
    """Return the corners of a flat polygon ``face`` and its sides' middles."""

    corners = _face_outline(face)
    return corners + [
        ((x0 + x1) / 2.0, (y0 + y1) / 2.0)
        for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1])
    ]


def _past_box(points, outline):
    """Tell whether any of ``points`` lies past the box of ``outline``."""

    return any(
        max(point[axis] for point in points) > max(point[axis] for point in outline) + _BOX_REACH
        or min(point[axis] for point in points) < min(point[axis] for point in outline) - _BOX_REACH
        for axis in (0, 1)
    )


def _along_sides(face, step=2.0):
    """Return points along the sides of a flat polygon ``face``, no more than
    ``step`` apart, its corners and the middles of its sides among them."""

    corners = _face_outline(face)
    points = []
    for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1]):
        count = 2 * max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / step / 2.0))
        points.extend(
            (x0 + (x1 - x0) * index / count, y0 + (y1 - y0) * index / count)
            for index in range(count)
        )
    return points


def _joined(face, others):
    """Return the largest face ``face`` makes with the ``others``: ``face``
    itself where the kernel makes nothing of them."""

    try:
        merged = face.fuse(others).removeSplitter()
    except (Part.OCCError, ValueError):
        return face
    return max([face, *merged.Faces], key=lambda item: item.Area)


def _seen_faces(piece, up, project):
    """Return what each face of ``piece`` covers seen against ``up``, as
    faces in the plane ``project`` flattens to, all turned the same way.

    Faces seen edge-on cover nothing and are left out.
    """

    seen = []
    for face in piece.Faces:
        if face.Surface.TypeId == "Part::GeomPlane":
            u, v = face.Surface.parameter(face.CenterOfMass)
            if abs(face.normalAt(u, v).dot(up)) < 1e-6:
                continue
        points = _wire_points(face.OuterWire, project)
        area = 0.5 * sum(
            x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1])
        )
        if abs(area) < _LEAST_SEEN:
            continue
        if area < 0.0:
            # A face turned away is seen from behind.
            points.reverse()
        try:
            flat = _polygon_face(points)
        except (Part.OCCError, ValueError):
            continue
        # Seen nearly edge-on, a bent face may cross itself.
        if abs(area) >= 1.0 or flat.isValid():
            seen.append(flat)
    return seen


def _to_cut(shape):
    """Return the faces of a flat ``shape`` large enough to be cut."""

    return [
        face
        for face in shape.Faces
        if face.Area >= _LEAST_CUT and 2.0 * face.Area >= _NARROWEST_CUT * face.Length
    ]


def _clear_of(outline, box):
    """Tell whether all of ``box`` lies outside ``outline``."""

    left, low, right, high = box
    for (x0, y0), (x1, y1) in zip(outline, outline[1:] + outline[:1]):
        if max(x0, x1) <= left or min(x0, x1) >= right or max(y0, y1) <= low or min(y0, y1) >= high:
            continue
        sides = [
            (x1 - x0) * (y - y0) - (y1 - y0) * (x - x0) for x in (left, right) for y in (low, high)
        ]
        if min(sides) < 0.0 < max(sides):
            return False
    return not point_in_outline(((left + right) / 2.0, (low + high) / 2.0), outline)


def _under_timber(cheek, cheeks, up, project):
    """Return what of a flat face ``cheek`` lies free to the side it faces and
    what lies between it and another of ``cheeks``, with timber beyond.

    The faces come as ``(face, turned, level, points, box)``: whether they
    face up, 1.0, or down, -1.0, how high they lie along ``up``, their outline
    in plan and the box round it. Returns ``(outlines, [(level, outline)])``,
    with the level of the other face.
    """

    face, turned, level, points, box = cheek

    def rounded(corners):
        return {(round(x, 3), round(y, 3)) for x, y in corners}

    def plan(face, points):
        holes = [
            _polygon_face(_wire_points(wire, project))
            for wire in face.Wires
            if not wire.isSame(face.OuterWire)
        ]
        return _polygon_face(points).cut(holes) if holes else _polygon_face(points)

    facing = []
    for other in cheeks:
        away = (other[2] - level) * turned
        if other[1] == turned or away < 1e-3:
            continue
        # Most lie elsewhere on the board: told without a boolean operation.
        if not _clear_of(points, other[4]) and not _clear_of(other[3], box):
            facing.append((away, other))
    # The nearest first: beyond it nothing faces this one.
    facing.sort(key=lambda item: item[0])
    free = None
    covered = []
    for _away, (other, _turned, other_level, outline, _box) in facing:
        if free is None:
            if len(face.Wires) == len(other.Wires) == 1 and rounded(points) == rounded(outline):
                # A mortise's two cheeks, as most are.
                return [], [(other_level, points)]
        try:
            free = free or plan(face, points)
            parts = _to_cut(free.common(plan(other, outline)))
            if parts:
                free = free.cut(parts)
        except (Part.OCCError, ValueError):
            continue
        covered.extend((other_level, _face_outline(part)) for part in parts)
    if not covered:
        return [points], []
    return [_face_outline(part) for part in _to_cut(free)], covered


def _tread_going(part):
    """Return the direction a tread is walked up, as its shape is placed;
    ``None`` for a tread made before treads recorded it."""

    going = getattr(part, "GoingDirection", None)
    if going is None or going.Length < 1e-6:
        return None
    return part.Placement.Rotation.multVec(going)


def _flatten(kind, label, piece, normal, going=None):
    """Return the ``FlatPiece`` of one board of a member.

    ``going`` is the direction a tread is walked up, when known: its nosing
    and so its grain run square to it.
    """

    parallel = [
        (face, face_normal, face.CenterOfMass.dot(normal))
        for face, face_normal in _planar_faces(piece)
        if abs(abs(face_normal.dot(normal)) - 1.0) < 1e-6
    ]
    if not parallel:
        return None
    levels = [level for _face, _normal, level in parallel]
    top, bottom = max(levels), min(levels)
    if top - bottom < 1e-6:
        # A sliver, with no face opposite this one.
        levels = [vertex.Point.dot(normal) for vertex in piece.Vertexes]
        top, bottom = max(levels), min(levels)
    # Housing floors lie between the faces; they face the side the
    # housings open on, which goes up.
    floors = [item for item in parallel if bottom + 0.5 < item[2] < top - 0.5]
    if floors:
        opening = sum(face.Area * face_normal.dot(normal) for face, face_normal, _level in floors)
        if abs(opening) <= _EVEN_OPENING * sum(face.Area for face, _normal, _level in floors):
            # Cut as much from either side, as a board with tenons only: a
            # hair must not turn it over when the stair barely changes.
            up = _one_way(normal)
        else:
            up = normal if opening > 0.0 else -normal
    elif kind == "Tread":
        # The walked face up, clear of clamps and holding tabs' marks below.
        up = normal if normal.z >= 0.0 else -normal
    else:
        up = normal
    # A tread's grain follows its nosing, whichever of its edges is longest:
    # a winder's back edge often is. Its nosing goes to the low side.
    flat_going = None
    if kind == "Tread" and going is not None:
        flat_going = going - up * going.dot(up)
        if flat_going.Length < 1e-6:
            flat_going = None
    sampled = [_sampled_points(edge) for edge in piece.Edges]
    reached = [point for points in sampled for point in _thinned(points)]
    if flat_going is not None:
        flat_going.normalize()
        along = flat_going.cross(up)
        across = up.cross(along)
    else:
        first, second = _frame(up)
        if kind == "Tread":
            angle = _grain_angle(piece, up, first, second)
        else:
            angle = None
        if angle is None:
            # The smallest rectangle lies along a side of the board's hull: a
            # curve drawn with as few as its outline has may miss it by 10 mm.
            angle, _length, _width = _minimum_rectangle(
                [
                    (point.dot(first), point.dot(second))
                    for points in sampled
                    for point in points
                ]
            )
        along = first * math.cos(angle) + second * math.sin(angle)
        across = up.cross(along)

    def project(point):
        return (point.dot(along), point.dot(across))

    # The outline is what all its faces cover, seen from above: normally
    # its full face, which the others lie within. A board with its ends cut
    # on the bevel, as a winder's riser, reaches past it under its other
    # face and its end cuts.
    faces = sorted(_seen_faces(piece, up, project), key=lambda face: face.Area, reverse=True)
    if not faces:
        return None
    largest = faces[0]
    outline = _face_outline(largest)
    # Their corners and the middles of their sides, each looked up once, in
    # the plane: asking the face of each took most of the time of flattening
    # a board. The floor of a groove running out through the board's edge
    # has its corners on the outline, only its open side lies beyond it.
    marks = [_corners_and_middles(face) for face in faces[1:]]
    beyond = set(points_beyond(set().union(*marks), outline, _OUTLINE_REACH))
    outside = [
        face
        for face, points in zip(faces[1:], marks)
        if not beyond.isdisjoint(points) or _past_box(points, outline)
    ]
    sides = []
    if outside:
        # All at once, then one by one what still reaches past the outline:
        # the kernel may make nothing of them all, as of a grooved tread with
        # round ends. A face the outline has come to cover is left out: a
        # board's many small ones would take the kernel long, or for ever.
        # Along all its sides: one can cross a notch of the outline between
        # its corners and its middle. Again while the outline grows: a face
        # may only touch it once another one has joined them. Faces that do
        # not fuse leave the outline of the largest face.
        union = _joined(largest, outside)
        sides = [(face, _along_sides(face)) for face in outside]
        covered = _face_outline(union)
        # Each pass but the last joins one of them at least.
        for _pass in outside:
            area = union.Area
            waiting, sides = sides, []
            for face, points in waiting:
                if points_beyond(points, covered, _OUTLINE_REACH):
                    union = _joined(union, [face])
                    covered = _face_outline(union)
                    sides.append((face, points))
            if union.Area <= area + 1e-6:
                break
        if union.Area > largest.Area + 1e-6:
            outline = covered
    # What lies past the outline is cut off, or another part is laid there:
    # where the faces did not fuse, it goes round the whole part instead.
    reached = {project(point) for point in reached}
    hulled = bool(points_beyond(reached.difference(outline), outline, _OUTLINE_REACH)) or any(
        points_beyond(points, outline, _OUTLINE_REACH) for _face, points in sides
    )
    if hulled:
        outline = _convex_hull(reached)
    x0 = min(x for x, _y in outline)
    y0 = min(y for _x, y in outline)
    reached.update(outline)
    size = tuple(
        max(point[axis] for point in reached) - min(point[axis] for point in reached)
        for axis in (0, 1)
    )
    outline = [(x - x0, y - y0) for x, y in outline]
    surface = max(face.CenterOfMass.dot(up) for face, _n, _l in parallel)
    underside = min(face.CenterOfMass.dot(up) for face, _n, _l in parallel)
    pockets = []
    back_pockets = []
    edge_slots = []

    def laid(points):
        return [(x - x0, y - y0) for x, y in points]

    cheeks = []
    for face, face_normal, _level in floors:
        points = _wire_points(face.OuterWire, project)
        xs, ys = zip(*points)
        cheeks.append(
            (
                face,
                1.0 if face_normal.dot(up) > 0.0 else -1.0,
                face.CenterOfMass.dot(up),
                points,
                (min(xs), min(ys), max(xs), max(ys)),
            )
        )
    for cheek in cheeks:
        # A floor faces the side it is cut from: a tenon has a cheek on
        # each side, the second one machined with the board turned over.
        # With timber over it, it is a side of a slot in the edge, no pocket.
        _face, turned, level, _points, _box = cheek
        free, covered = _under_timber(cheek, cheeks, up, project)
        if turned > 0.0:
            pockets.extend((round(surface - level, 2), laid(points)) for points in free)
            edge_slots.extend(
                (round(surface - other, 2), round(surface - level, 2), laid(points))
                for other, points in covered
            )
        else:
            # Its slots are found from their other side.
            back_pockets.extend((round(level - underside, 2), laid(points)) for points in free)
    nosing_low = True
    if kind == "Tread" and flat_going is None:
        # Not told where it is walked up: taken for its longest edge.
        lines = [edge for edge in piece.Edges if _is_straight(edge)]
        if lines:
            centre = project(max(lines, key=lambda edge: edge.Length).CenterOfMass)[1] - y0
            nosing_low = centre <= (max(y for _x, y in outline)) / 2.0
    return FlatPiece(
        kind,
        label,
        top - bottom,
        outline,
        pockets,
        back_pockets,
        nosing_low,
        frame=(along * x0 + across * y0, along, across),
        size=size,
        hulled=hulled,
        edge_slots=edge_slots,
    )


def _upright_cylinders(shape):
    """Return the ``(x, y, radius, faces)`` of each upright cylinder the
    ``shape`` has faces on, ``x`` and ``y`` telling where its axis stands."""

    found = []
    for face in shape.Faces:
        surface = face.Surface
        if surface.TypeId != "Part::GeomCylinder" or abs(abs(surface.Axis.z) - 1.0) > 1e-9:
            continue
        place = (surface.Center.x, surface.Center.y, surface.Radius)
        for cylinder in found:
            if math.dist(place, cylinder[:3]) < _SAME_CYLINDER:
                cylinder[3].append(face)
                break
        else:
            found.append((*place, [face]))
    return found


def _unrolled_faces(faces, bearing):
    """Return the outline of each of the ``faces`` of a board's side as
    ``(angle, height)`` points, the angles running on along each outline
    and from one face to the next.

    ``bearing(x, y)`` tells which way a point lies from the board's axis.
    Near a full turn a board covers more than one in plan, its ends one
    above the other, so where a point lies does not tell how many turns on.
    """

    turn = 2.0 * math.pi

    def nearest(angle, reference):
        return angle + round((reference - angle) / turn) * turn

    corners = []
    unrolled = []
    for face in faces:
        points = _wire_points(face.OuterWire, lambda point: (point.x, point.y, point.z))
        angles = []
        for px, py, _pz in points:
            angle = bearing(px, py)
            angles.append(nearest(angle, angles[-1]) if angles else angle)
        unrolled.append([(angle, point[2]) for angle, point in zip(angles, points)])
        # The angle at each corner, by which the faces are put together.
        found = []
        for vertex in face.OuterWire.Vertexes:
            place = tuple(vertex.Point)
            _apart, angle = min((math.dist(place, point), a) for a, point in zip(angles, points))
            found.append((place, angle))
        corners.append(found)

    def turns_apart(first, second):
        for place, angle in corners[first]:
            for other, other_angle in corners[second]:
                if math.dist(place, other) < _SAME_CORNER:
                    return round((angle - other_angle) / turn) * turn
        return None

    shifts = {}
    for start in range(len(faces)):
        if start in shifts:
            continue
        shifts[start] = 0.0
        reached = [start]
        while reached:
            known = reached.pop()
            for index in range(len(faces)):
                apart = None if index in shifts else turns_apart(known, index)
                if apart is not None:
                    shifts[index] = shifts[known] + apart
                    reached.append(index)
    return [
        [(angle + shifts[index], height) for angle, height in outline]
        for index, outline in enumerate(unrolled)
    ]


def _unrolled_past(shape, outlines, bearing, radius):
    """Return the outline of each face of ``shape`` reaching past a board's
    side, unrolled at ``radius`` as ``outlines``, laid out beside it."""

    around = 2.0 * math.pi * radius
    known = [point for outline in outlines for point in outline]
    (low, foot), (high, head) = min(known), max(known)
    slope = (head - foot) / (high - low)

    def unrolled(points):
        """Lay ``points`` out as many turns on as the board, which climbs
        steadily, is at their height."""

        found = []
        for px, py, pz in points:
            x = bearing(px, py) * radius
            if found:
                x += round((found[-1][0] - x) / around) * around
            found.append((x, pz))
        x, y = found[0]

        def apart(turn):
            along = x + turn * around
            return abs(y - foot - slope * (along - low)) + max(low - along, along - high, 0.0)

        turned = min(range(-2, 3), key=apart) * around
        return [(x + turned, y) for x, y in found]

    # Corners at either end of an edge towards the axis lie at one point.
    laid = {
        place: unrolled([place])[0] for place in {tuple(v.Point) for v in shape.Vertexes}
    }
    left = set(laid.values())
    for outline in outlines:
        left = set(points_beyond(left, outline, _BOX_REACH))
    places = {place for place, point in laid.items() if point in left}
    return [
        unrolled(_wire_points(face.OuterWire, tuple))
        for face in shape.Faces
        if any(tuple(vertex.Point) in places for vertex in face.Vertexes)
    ]


def _joined_outline(sides, others):
    """Return the outline of the one face the ``sides`` of a board and the
    ``others`` beside them make together, ``None`` where they do not."""

    faces = []
    for index, corners in enumerate([*sides, *others]):
        # Seen edge-on, a face shows no area to join.
        if polygon_area(corners) > 1.0:
            face = _polygon_face(corners)
            if not face.isValid():
                if index < len(sides):
                    # Straightened, it would lose its notches.
                    return None
                # An end hollowed for a round post crosses itself seen so.
                corners = _convex_hull(corners)
                face = _polygon_face(corners)
            # Faces facing opposite ways do not become one.
            if face.normalAt(0.0, 0.0).z < 0.0:
                face = _polygon_face(corners[::-1])
            faces.append(face)
    whole = faces[0].fuse(faces[1:]).removeSplitter() if len(faces) > 1 else faces[0]
    return _face_outline(whole.Faces[0]) if len(whole.Faces) == 1 else None


def _bent_board(kind, label, shape):
    """Return the ``FlatPiece`` of a board bent round an upright axis, as a
    circular flight's housed stringer is; ``None`` for any other shape.

    It lies flat in no plane. Its outline is its side unrolled at its outer
    radius, the size of the outermost layer it is laminated from, and its
    thickness what lies between its two sides. The tenons on its ends belong
    to it; its housings are not drawn.
    """

    def area(faces):
        return sum(face.Area for face in faces)

    cylinders = _upright_cylinders(shape)
    if not cylinders:
        return None
    x, y = max(cylinders, key=lambda cylinder: area(cylinder[3]))[:2]
    # The floors of its housings lie between its sides, round the same axis.
    layers = sorted(
        (
            (radius, faces)
            for cx, cy, radius, faces in cylinders
            if math.dist((cx, cy), (x, y)) < _SAME_CYLINDER
        ),
        key=lambda layer: layer[0],
    )
    inner, outer = layers[0], layers[-1]
    thickness = outer[0] - inner[0]
    # A straight board notched round a post is mostly flat.
    flat = area(face for face, _normal in _planar_faces(shape))
    if thickness < _SAME_CYLINDER or sum(area(faces) for _radius, faces in layers) <= flat:
        return None
    # The side most of which is left, the one without housings, tells the outline.
    side = max((inner, outer), key=lambda layer: area(layer[1]) / layer[0])[1]

    def bearing(px, py):
        return math.atan2(py - y, px - x)

    outlines = [
        [(angle * outer[0], height) for angle, height in outline]
        for outline in _unrolled_faces(side, bearing)
    ]
    # Its flat ends do not run towards the axis, and carry tenons.
    ends = _unrolled_past(shape, outlines, bearing, outer[0])
    points = [point for outline in outlines + ends for point in outline]
    angle, length, width = _minimum_rectangle(points)
    # Its size, and all of it, stands where its faces do not join.
    outline = [(0.0, 0.0), (length, 0.0), (length, width), (0.0, width)]
    try:
        joined = _joined_outline(outlines, ends)
    except (Part.OCCError, ValueError):
        joined = None
    hulled = joined is None or bool(points_beyond(set(points), joined, _OUTLINE_REACH))
    if not hulled:
        cosine, sine = math.cos(angle), math.sin(angle)
        outline = [(px * cosine + py * sine, py * cosine - px * sine) for px, py in joined]
    x0 = min(px for px, _py in outline)
    y0 = min(py for _px, py in outline)
    return FlatPiece(
        kind,
        label,
        thickness,
        [(px - x0, py - y0) for px, py in outline],
        bent=True,
        size=(length, width),
        hulled=hulled,
    )


def _made_thickness(part):
    """Return how thick a stringer ``part`` is made, 0 where it does not tell."""

    made = getattr(part, "Thickness", None)
    return float(getattr(made, "Value", made or 0.0))


def _riser_normal(shape, normal, made):
    """Return the direction the riser ``shape`` is ``made`` thick along:
    ``normal``, or that of another face where it is not. Beside a landing a
    riser may be cut to a sliver, the cut larger than what is left of its
    faces."""

    corners = [vertex.Point for vertex in shape.Vertexes]

    def is_made(direction):
        levels = [corner.dot(direction) for corner in corners]
        return abs(max(levels) - min(levels) - made) < 0.01

    if is_made(normal):
        return normal
    faces = sorted(_planar_faces(shape), key=lambda item: item[0].Area, reverse=True)
    return next((other for _face, other in faces if is_made(other)), normal)


def _slab(shape, normal, level, thickness):
    """Return the ``thickness`` of space under the plane facing ``normal`` at
    ``level``, reaching past ``shape`` all round."""

    first, second = _frame(normal)
    size = shape.BoundBox.DiagonalLength * 2.0
    center = shape.BoundBox.Center
    corner = (
        normal * (level - thickness)
        - first * size / 2.0
        - second * size / 2.0
        + first * center.dot(first)
        + second * center.dot(second)
    )
    corners = [
        corner,
        corner + first * size,
        corner + first * size + second * size,
        corner + second * size,
        corner,
    ]
    return Part.Face(Part.makePolygon(corners)).extrude(normal * thickness)


def _tenon_stands_out(shape, normal, made):
    """Tell whether ``shape`` is a board ``made`` thick, its sides facing
    ``normal``, that only tenons stand out of sideways."""

    if len(shape.Solids) != 1:
        # A scrap apart from the board is no tenon.
        return False
    face, facing = max(
        (item for item in _planar_faces(shape) if abs(abs(item[1].dot(normal)) - 1.0) < 1e-6),
        key=lambda item: item[0].Area,
    )
    if abs(_depth_under(shape, face, facing) - made) > 0.5:
        return False
    try:
        outside = shape.cut(_slab(shape, facing, face.CenterOfMass.dot(facing), made)).Solids
    except (Part.OCCError, ValueError):
        return False

    def reach(solid, direction):
        places = [vertex.Point.dot(direction) for vertex in solid.Vertexes]
        return max(places) - min(places)

    # No tenon is longer than this, seen from above, whichever way it runs, and
    # none stand out of both sides.
    longest = TENON_MAXIMUM_DEPTH + 0.5
    level = facing.cross(FreeCAD.Vector(0.0, 0.0, 1.0))
    return (
        bool(outside)
        and reach(shape, facing) <= made + longest
        and all(reach(solid, level) <= longest for solid in outside)
    )


def _warnings(stair, piece):
    """Return what to warn of about ``piece``: that it is cut without its
    notches, or not listed as thick as its part is made."""

    shape = piece.source.Shape
    found = []
    if piece.hulled:
        if len(shape.Solids) > 1:
            message = translate(
                "BIM",
                "{}: a piece of it lies apart from the rest. It is laid out and cut with straight"
                " lines round them all, without any notches. Check it before cutting it.",
            )
        else:
            message = translate(
                "BIM",
                "{}: no outline was found that holds all of it. It is laid out and cut with"
                " straight lines round it, without any notches. Check it before cutting it.",
            )
        found.append(message.format(piece.label))
    made = _made_thickness(piece.source)
    if piece.kind != "Stringer" or made <= 0.0 or abs(piece.thickness - made) <= 0.5:
        return found
    # A curved board lies flat in no plane its tenons could stand out of.
    tenon = False
    if piece.frame is not None and getattr(stair, "StringerJoinery", True):
        _origin, along, across = piece.frame
        tenon = _tenon_stands_out(shape, along.cross(across), made)
    if tenon:
        message = translate(
            "BIM",
            "{}: listed {:.0f} mm long, {:.0f} mm wide and {:.0f} mm thick, as a tenon stands"
            " out sideways from the board, which is {:.0f} mm thick. Check its size before"
            " cutting it.",
        )
    else:
        message = translate(
            "BIM",
            "{}: listed {:.0f} mm long, {:.0f} mm wide and {:.0f} mm thick, but it is made"
            " {:.0f} mm thick. Check its size before cutting it.",
        )
    found.append(
        message.format(piece.label, piece.length, piece.width, piece.thickness, made)
    )
    return found


def _warn_once(stair, pieces):
    """Give the warnings about ``pieces``, each once while it holds and not
    with every list made of ``stair``."""

    found = [
        (piece.source.Name, message) for piece in pieces for message in _warnings(stair, piece)
    ]
    given = getattr(stair.Proxy, "_bom_warnings", ())
    for warning in found:
        if warning not in given:
            FreeCAD.Console.PrintWarning(warning[1] + "\n")
    stair.Proxy._bom_warnings = found


def flat_pieces(stair):
    """Return the ``FlatPiece`` of every board of the stair's members.

    A stringer part made of several boards fused at a corner gives one
    piece per board, each labelled with its rank. One bent round a circular
    flight gives the piece it is unrolled to.
    """

    pieces = []
    for kind, part in _members(stair):
        bent = _bent_board(kind, part.Label, part.Shape) if kind == "Stringer" else None
        if bent is not None:
            bent.source = part
            pieces.append(bent)
            continue
        boards = _board_pieces(part.Shape, _made_thickness(part))
        if kind != "Stringer":
            # Only stringers are made of several boards: the narrow strip a
            # groove for a riser leaves along a tread's nosing is not one.
            boards = [(part.Shape, normal) for _piece, normal in boards[:1]]
        if kind == "Riser":
            made = stair.RiserThickness.Value
            boards = [(shape, _riser_normal(shape, normal, made)) for shape, normal in boards]
        for index, (piece, normal) in enumerate(boards):
            name = f"{part.Label} ({index + 1}/{len(boards)})" if len(boards) > 1 else part.Label
            flat = _flatten(
                kind, name, piece, normal, _tread_going(part) if kind == "Tread" else None
            )
            if flat is not None:
                flat.source = part
                pieces.append(flat)
    _warn_once(stair, pieces)
    pieces.extend(wedge_pieces(stair))
    return pieces


# No wedge gets thinner than this at its thick end: too thin to be made.
MINIMUM_WEDGE_WIDTH = 2.0


def wedge_pieces(stair):
    """Return the wedges the stair's wedged housings take, as ``FlatPiece``,
    those too small to be made left out.

    Each is drawn on its side: its tip at the origin, thickening along X
    to its full width, then straight on to its driven end. It is as thick
    as its housing is deep, cut from any stock at least that thick and
    planed down.
    """

    pieces = []
    group = getattr(stair, "StringersGroup", None)
    for part in group.Group if group else ():
        depth = getattr(part, "StepOverlap", None)
        thickness = float(getattr(depth, "Value", depth or 0.0))
        for kind, label in (
            ("Tread", translate("BIM", "tread wedge")),
            ("Riser", translate("BIM", "riser wedge")),
        ):
            for index, size in enumerate(getattr(part, f"{kind}Wedges", []) or [], start=1):
                length, taper, width = size.x, min(size.y, size.x), size.z
                if width < MINIMUM_WEDGE_WIDTH:
                    continue
                outline = [(0.0, 0.0), (length, 0.0), (length, width)]
                if taper < length - 0.01:
                    outline.append((taper, width))
                pieces.append(
                    FlatPiece("Wedge", f"{part.Label}: {label} {index}", thickness, outline)
                )
    return pieces


def _pockets_within(pockets, face, x0, y0):
    """Return the parts of ``pockets``, or of slots, lying within ``face``,
    measured from ``(x0, y0)``."""

    found = []
    for *depths, points in pockets:
        try:
            parts = _polygon_face(points).common(face).Faces
        except (Part.OCCError, ValueError):
            continue
        for part in parts:
            if part.Area >= 1.0:
                found.append((*depths, [(x - x0, y - y0) for x, y in _face_outline(part)]))
    return found


def _strip_lines(total, plank_width):
    """Return where a tread ``total`` wide is cut into strips, from its
    nosing: full planks, the last strip completing the tread.

    A last strip under ``MINIMUM_STRIP_WIDTH`` is made up to it from the
    strip before, that one from the one before it, and so on.
    """

    # Within half a millimetre the last strip is left out.
    count = max(1, math.ceil((total - 0.5) / plank_width))
    lines = [min(index * plank_width, total) for index in range(count + 1)]
    if lines[-1] - lines[-2] < MINIMUM_STRIP_WIDTH:
        least = min(MINIMUM_STRIP_WIDTH, total / count)
        for index in range(1, count):
            lines[index] = min(lines[index], total - (count - index) * least)
    return lines


def tread_strips(piece, plank_width):
    """Cut a tread into strips laid from its nosing, at most as wide as
    its planks.

    Returns the strips as ``FlatPiece`` of kind ``Tread strip``, the last
    one completing the tread; the tread itself when it fits one plank. Its
    housings, as a baluster's mortise, are cut with it.
    """

    # Only a tread no wider than the plank is laid whole: within half a
    # millimetre over it, it is one strip.
    if piece.width <= plank_width + 1e-6:
        return [piece]
    shape = _polygon_face(piece.outline)
    total = piece.width
    strips = []
    lines = _strip_lines(total, plank_width)
    for near, far in zip(lines, lines[1:]):
        low, high = (near, far) if piece.nosing_low else (total - far, total - near)
        band = _polygon_face(
            [(-1.0, low), (piece.length + 1.0, low), (piece.length + 1.0, high), (-1.0, high)]
        )
        try:
            common = shape.common(band)
        except (Part.OCCError, ValueError):
            common = None
        for face in common.Faces if common is not None else ():
            if face.Area < 1.0:
                continue
            outline = _face_outline(face)
            x0 = min(x for x, _y in outline)
            y0 = min(y for _x, y in outline)
            strips.append(
                FlatPiece(
                    "Tread strip",
                    piece.label,
                    piece.thickness,
                    [(x - x0, y - y0) for x, y in outline],
                    _pockets_within(piece.pockets, face, x0, y0),
                    _pockets_within(piece.back_pockets, face, x0, y0),
                    nosing_low=True,
                    source=piece.source,
                    edge_slots=_pockets_within(piece.edge_slots, face, x0, y0),
                )
            )
    for index, strip in enumerate(strips, start=1):
        strip.label = f"{piece.label} ({index}/{len(strips)})"
    return strips


def _round(value):
    return round(value / _ROUNDING) * _ROUNDING


def _members(stair):
    """Yield ``(kind, part)`` for the stair's timber members."""

    group = getattr(stair, "StringersGroup", None)
    if group:
        for part in group.Group:
            if str(getattr(part, "StairDesignerRole", "")).endswith(("Stringer", "StringerBoard")):
                if not part.Shape.isNull():
                    yield "Stringer", part
    group = getattr(stair, "StepsGroup", None)
    if group:
        for part in group.Group:
            role = str(getattr(part, "StairDesignerRole", ""))
            if role in ("Tread", "Riser") and not part.Shape.isNull():
                yield role, part


def _check_plank_width(plank_width):
    plank_width = float(plank_width or 0.0)
    if 1e-6 < plank_width < MINIMUM_PLANK_WIDTH:
        raise ValueError(f"plank width must be 0 or at least {MINIMUM_PLANK_WIDTH:.0f} mm")
    return plank_width


def cut_pieces(pieces, plank_width=0.0):
    """Return ``pieces`` with the treads wider than ``plank_width`` cut
    into the strips they are glued up from. Zero keeps whole treads."""

    plank_width = _check_plank_width(plank_width)
    result = []
    for piece in pieces:
        if piece.kind == "Tread" and plank_width > 1e-6:
            result.extend(tread_strips(piece, plank_width))
        else:
            result.append(piece)
    return result


def stair_stock(stair, plank_width=0.0, pieces=None):
    """Return the stock rows of a stair.

    Each row is a dict: ``kind`` (Stringer, Tread, Riser, Tread strip),
    ``thickness``, ``length``, ``width`` in mm, rounded up to the
    millimetre, ``quantity``, the ``parts`` it serves, and the
    ``stock_width`` of the plank it is cut from. Identical sizes are
    grouped; ``sources`` are the stair's parts a row's items are boards
    of, none for wedges. ``bent`` tells they are bent boards, whose size is
    that of their side unrolled. With a ``plank_width``, treads are cut from planks
    that wide, and those wider than it are listed as the strips they are
    glued up from.
    ``pieces`` are the stair's ``flat_pieces`` when already known.
    """

    plank_width = _check_plank_width(plank_width)
    if pieces is None:
        pieces = flat_pieces(stair)
    grouped = {}

    def add(piece):
        key = (
            piece.kind,
            _round(math.ceil(piece.thickness - 0.05)),
            _round(math.ceil(piece.length - 0.05)),
            _round(math.ceil(piece.width - 0.05)),
            piece.bent,
        )
        grouped.setdefault(key, []).append(piece)

    def stock_width(kind, width):
        if kind in ("Tread", "Tread strip") and plank_width > 1e-6:
            return max(width, plank_width)
        return width

    for piece in cut_pieces(pieces, plank_width):
        add(piece)

    order = {"Stringer": 0, "Tread": 1, "Tread strip": 2, "Riser": 3, "Wedge": 4}
    rows = []
    for (kind, thickness, length, width, bent), found in sorted(
        grouped.items(),
        key=lambda item: (order.get(item[0][0], 9), -item[0][1], -item[0][2], -item[0][3]),
    ):
        sources = []
        for piece in found:
            if piece.source is not None and not any(piece.source is other for other in sources):
                sources.append(piece.source)
        rows.append(
            {
                "kind": kind,
                "thickness": thickness,
                "length": length,
                "width": width,
                "quantity": len(found),
                "pieces": found,
                "parts": [piece.label for piece in found],
                "sources": sources,
                "stock_width": stock_width(kind, width),
                "bent": bent,
            }
        )
    return rows


def stock_totals(rows):
    """Return ``(thickness, width, total length)`` of plank per stock size.

    The lengths add up end to end, without saw kerf or offcut allowance.
    Wedges come from offcuts and are left out.
    """

    totals = {}
    for row in rows:
        if row["kind"] == "Wedge":
            continue
        key = (row["thickness"], row["stock_width"])
        totals[key] = totals.get(key, 0.0) + row["length"] * row["quantity"]
    return [
        (thickness, width, length)
        for (thickness, width), length in sorted(totals.items(), reverse=True)
    ]


def stock_csv(rows, assignment=None):
    """Return the stock rows as CSV text.

    ``assignment`` gives the names of the materials each kind of member may
    be cut from, see ``stair_materials``. The pieces of a row share their
    size, not always their shape: ``Shapes`` tells how many there are.
    """

    from .stair_drawing import shape_count

    assignment = assignment or {}

    def materials(kind):
        return material_names(assignment.get("Tread" if kind == "Tread strip" else kind))

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Part",
            "Quantity",
            "Thickness (mm)",
            "Length (mm)",
            "Width (mm)",
            "Items",
            "Material",
            "Shapes",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                f"{row['kind']} (curved)" if row.get("bent") else row["kind"],
                row["quantity"],
                f"{row['thickness']:.0f}",
                f"{row['length']:.0f}",
                f"{row['width']:.0f}",
                ", ".join(row["parts"]),
                ", ".join(materials(row["kind"])),
                shape_count(row["pieces"]),
            ]
        )
    writer.writerow([])
    writer.writerow(["Plank thickness (mm)", "Plank width (mm)", "Total length (mm)"])
    for thickness, width, length in stock_totals(rows):
        writer.writerow([f"{thickness:.0f}", f"{width:.0f}", f"{length:.0f}"])
    return buffer.getvalue()


MEMBER_KINDS = ("Stringer", "Tread", "Riser", "Wedge")


def kind_label(kind, bent=False):
    """Return the name of a kind of piece, in the user's language."""

    if bent and kind == "Stringer":
        return translate("BIM", "Curved stringer")
    return {
        "Stringer": translate("BIM", "Stringer"),
        "Tread": translate("BIM", "Tread"),
        "Tread strip": translate("BIM", "Tread strip"),
        "Riser": translate("BIM", "Riser"),
        "Wedge": translate("BIM", "Wedge"),
    }.get(kind, kind)


_MATERIAL_PROPERTIES = {
    "Stringer": "BomStringerMaterials",
    "Tread": "BomTreadMaterials",
    "Riser": "BomRiserMaterials",
    "Wedge": "BomWedgeMaterials",
}


def material_names(given):
    """Return the names of the materials a kind of member is ``given``:
    one name or several, without blanks or repeats, in their order."""

    if isinstance(given, str):
        given = [given]
    names = []
    for name in given or ():
        name = str(name)
        if name and name not in names:
            names.append(name)
    return names


DEFAULT_CUT_SPACING = 5.0


@dataclass
class Material:
    """Stock a member is cut from: planks or panels of one size.

    Its thickness is that of the parts it is given: parts of another
    thickness get stock of their own.
    """

    name: str
    length: float
    width: float
    # Left between parts on the stock: saw kerf or cutter diameter.
    spacing: float = DEFAULT_CUT_SPACING


def stair_materials(stair):
    """Return the stair's stock materials and which one each kind uses.

    Returns ``(materials, assignment)``: the ``Material`` list and a dict
    from member kind to the names of the materials it may be cut from.
    """

    names = list(getattr(stair, "BomMaterialNames", []) or [])
    count = len(names)

    def values(name, default=0.0):
        found = list(getattr(stair, name, []) or [])
        return (found + [default] * count)[:count]

    materials = [
        Material(name, length, width, spacing)
        for name, length, width, spacing in zip(
            names,
            values("BomMaterialLengths"),
            values("BomMaterialWidths"),
            values("BomMaterialSpacings", DEFAULT_CUT_SPACING),
        )
    ]
    assignment = {
        kind: material_names(getattr(stair, prop, None))
        for kind, prop in _MATERIAL_PROPERTIES.items()
    }
    return materials, assignment


def set_stair_materials(stair, materials, assignment):
    """Store ``materials`` and the ``assignment`` of kinds on the stair:
    for each kind, the name of its material or those of its materials."""

    stair.BomMaterialNames = [material.name for material in materials]
    stair.BomMaterialLengths = [float(material.length) for material in materials]
    stair.BomMaterialWidths = [float(material.width) for material in materials]
    stair.BomMaterialSpacings = [float(material.spacing) for material in materials]
    for kind, prop in _MATERIAL_PROPERTIES.items():
        setattr(stair, prop, material_names(assignment.get(kind)))


def default_materials(stair, pieces=()):
    """Return starting materials: one per member kind.

    Common solid-wood plank sizes, made long and wide enough for the
    stringers and risers among ``pieces``; treads are glued up from
    narrower planks. The user sets their own.
    """

    def fitting(kind, size, minimum, step):
        sizes = [size(piece) for piece in pieces if piece.kind == kind]
        largest = max(sizes, default=0.0)
        return max(minimum, math.ceil((largest + 1.0) / step) * step)

    materials = [
        Material(
            translate("BIM", "Stringer planks"),
            fitting("Stringer", lambda piece: piece.length, 4000.0, 500.0),
            fitting("Stringer", lambda piece: piece.width, 300.0, 50.0),
        ),
        Material(translate("BIM", "Tread planks"), 3000.0, 300.0),
        Material(
            translate("BIM", "Riser planks"),
            3000.0,
            fitting("Riser", lambda piece: piece.width, 200.0, 10.0),
        ),
    ]
    assignment = {kind: [material.name] for kind, material in zip(MEMBER_KINDS, materials)}
    # The stringer planks leave the most room around their parts.
    assignment["Wedge"] = [materials[0].name]
    return materials, assignment


@dataclass
class MaterialLayout:
    """The stock of one material and thickness, and the parts laid out on it."""

    material: Material
    thickness: float
    stocks: list
    unplaced: list


def _choose_materials(group, allowed, cut, pack):
    """Return the material each piece of ``group`` is cut from, by ``id``.

    ``allowed`` gives each piece's materials, ``cut(piece, material)`` the
    parts it is cut into there and ``pack(material, pieces)`` their layout.
    Each piece starts on the first of its materials it fits. Pieces then
    move to another of their materials only where that takes fewer stocks
    in all: those of one stock filling the room left on the other
    material's, or all those of one material together.
    """

    def fits(piece, material):
        return all(
            part.length <= material.length + 1e-6 and part.width <= material.width + 1e-6
            for part in cut(piece, material)
        )

    choice = {}
    for piece in group:
        options = allowed[id(piece)]
        choice[id(piece)] = next(
            (material for material in options if fits(piece, material)), options[0]
        )
    if all(len(allowed[id(piece)]) < 2 for piece in group):
        return choice

    def on(material, chosen):
        return [piece for piece in group if chosen[id(piece)] is material]

    def used(chosen):
        found = []
        for piece in group:
            if chosen[id(piece)] not in found:
                found.append(chosen[id(piece)])
        return found

    def taken(material, chosen):
        """Return the parts ``material`` leaves out and the stocks it takes."""

        found, unplaced = pack(material, on(material, chosen))
        return len(unplaced), len(found)

    def cost(chosen):
        """Return the parts left out and the stocks taken: fewer is better."""

        counts = [taken(material, chosen) for material in used(chosen)]
        return sum(left for left, _stocks in counts), sum(stocks for _left, stocks in counts)

    def movable(pieces, target):
        return [
            piece
            for piece in pieces
            if any(material is target for material in allowed[id(piece)])
            and fits(piece, target)
        ]

    def trials(chosen):
        """Yield the choices one move away from ``chosen``."""

        for source in used(chosen):
            mine = on(source, chosen)
            targets = []
            for piece in mine:
                for material in allowed[id(piece)]:
                    if material is not source and material not in targets:
                        targets.append(material)
            if not targets:
                continue
            stocks, _unplaced = pack(source, mine)
            owner = {id(part): piece for piece in mine for part in cut(piece, source)}
            for stock in sorted(stocks, key=lambda stock: stock.used):
                there = {}
                for item in stock.placed:
                    piece = owner.get(id(item.part))
                    if piece is not None:
                        there[id(piece)] = piece
                for target in targets:
                    # Into the room the target's stocks have left, the
                    # largest first: no stock is opened for them.
                    trial = dict(chosen)
                    room = taken(target, trial)
                    moved = False
                    for piece in sorted(
                        movable(there.values(), target),
                        key=lambda piece: piece.length * piece.width,
                        reverse=True,
                    ):
                        trial[id(piece)] = target
                        if taken(target, trial) > room:
                            trial[id(piece)] = source
                        else:
                            moved = True
                    if moved:
                        yield trial
            for target in targets:
                found = movable(mine, target)
                if found:
                    trial = dict(chosen)
                    trial.update((id(piece), target) for piece in found)
                    yield trial

    best = cost(choice)
    improved = True
    while improved:
        improved = False
        for trial in trials(choice):
            found = cost(trial)
            if found < best:
                choice, best, improved = trial, found, True
                break
    return choice


def stair_layout(materials, assignment, pieces, flip=True):
    """Lay the stair's ``pieces`` out on the stock of their materials.

    ``assignment`` gives each kind of member the name of its material, or
    those of the materials it may be cut from. Treads wider than their
    material are cut into strips first. Kinds sharing a material share its
    stock, as long as they are as thick: each thickness gets stock of its
    own, parts spaced by the material's cut spacing. A kind with several
    materials is cut from the first one its parts fit, and its parts go to
    another only where that saves stock. Wedges only fill the room the
    other parts leave on the thickest stock of their materials, where that
    is as thick as they are, never needing stock of their own. With ``flip``, parts without housings may
    be turned over, laid on their other face, when that saves stock in
    all: not for stock with one finished face. Returns ``(layouts,
    unassigned)``: a ``MaterialLayout`` per material and thickness used,
    with the parts too large for its stock, and the pieces whose kind has
    no material.
    """

    def cost(found):
        layouts, _unassigned = found
        return (
            sum(len(layout.stocks) for layout in layouts),
            sum(len(layout.unplaced) for layout in layouts),
        )

    plain = _stair_layout(materials, assignment, pieces, False)
    if not flip:
        return plain
    over = _stair_layout(materials, assignment, pieces, True)
    return over if cost(over) < cost(plain) else plain


def _stair_layout(materials, assignment, pieces, flip):
    """Lay the pieces out as ``stair_layout`` tells, those without housings
    turned over wherever they fit better so with ``flip``."""

    from .stair_nesting import lay_out

    by_name = {}
    for material in materials:
        if material.length > 0.0 and material.width > 0.0:
            by_name.setdefault(material.name, material)
    allowed = {}
    members = []
    unassigned = []
    for piece in pieces:
        kind = "Tread" if piece.kind == "Tread strip" else piece.kind
        found = [
            by_name[name] for name in material_names(assignment.get(kind)) if name in by_name
        ]
        if found:
            allowed[id(piece)] = found
            members.append(piece)
        else:
            unassigned.append(piece)

    cuts = {}

    def cut(piece, material):
        key = (id(piece), material.name)
        if key not in cuts:
            if piece.kind == "Tread" and material.width >= MINIMUM_PLANK_WIDTH:
                cuts[key] = tread_strips(piece, material.width)
            else:
                cuts[key] = [piece]
        return cuts[key]

    def may_flip(part):
        # Housings are cut from the face they open on: that one stays up.
        return not part.pockets and not part.back_pockets and not part.edge_slots

    def lay(material, chosen, fillers=()):
        return lay_out(
            [(part, part.outline) for piece in chosen for part in cut(piece, material)],
            material.length,
            material.width,
            material.spacing,
            [(piece, piece.outline) for piece in fillers],
            may_flip if flip else None,
        )

    packed = {}

    def pack(material, chosen):
        key = (material.name, tuple(id(piece) for piece in chosen))
        if key not in packed:
            packed[key] = lay(material, chosen)
        return packed[key]

    wedges = [piece for piece in members if piece.kind == "Wedge"]
    by_thickness = {}
    for piece in members:
        if piece.kind != "Wedge":
            by_thickness.setdefault(round(piece.thickness, 1), []).append(piece)
    choice = {}
    for group in by_thickness.values():
        choice.update(_choose_materials(group, allowed, cut, pack))

    stocked = [
        material
        for material in by_name.values()
        if any(found is material for found in choice.values())
    ]
    # A wedge fills the room left on each of its materials in turn.
    places = {
        id(wedge): [material for material in stocked if material in allowed[id(wedge)]]
        for wedge in wedges
    }
    placed = set()
    layouts = []
    for material in by_name.values():
        if material not in stocked:
            # Only wedges: nothing else of the material to fill.
            loose = [
                wedge
                for wedge in wedges
                if not places[id(wedge)] and allowed[id(wedge)][0] is material
            ]
            if loose:
                layouts.append(MaterialLayout(material, 0.0, [], loose))
            continue
        fillers = [
            wedge
            for wedge in wedges
            if id(wedge) not in placed and material in places[id(wedge)]
        ]
        for thickness in sorted(by_thickness, reverse=True):
            chosen = [piece for piece in by_thickness[thickness] if choice[id(piece)] is material]
            if not chosen:
                continue
            if fillers:
                thin = [wedge for wedge in fillers if wedge.thickness <= thickness + 0.1]
                stocks, unplaced = lay(material, chosen, thin)
                unplaced = unplaced + [
                    wedge for wedge in fillers if not any(wedge is other for other in thin)
                ]
                placed.update(id(item.part) for stock in stocks for item in stock.placed)
                # Those finding no room here may find some on their next
                # material; they are left out on their last one.
                unplaced = [
                    piece
                    for piece in unplaced
                    if piece.kind != "Wedge" or places[id(piece)][-1] is material
                ]
                fillers = []
            else:
                stocks, unplaced = pack(material, chosen)
            layouts.append(MaterialLayout(material, thickness, stocks, unplaced))
    return layouts, unassigned

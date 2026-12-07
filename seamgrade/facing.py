"""Generate a same-size neckline facing from one selected neck-arc segment.

The facing's sewing span is the exact sampled sub-arc of the original graded
neck edge (the same polyline the walk ruler measures).  Its inner side is a
mitered offset at the requested facing width.  When that offset cannot close
into one simple, cuttable strip - classically at a sharp bend whose radius is
smaller than the facing width - the failure is reported with the exact arc
station and coordinates, and only that facing is blocked.  Valid facings come
back as ordinary :class:`seamgrade.model.Piece`/``CutPiece`` data plus a walk
pair so the existing seam walk and the SVG sheet use them directly.
"""

from dataclasses import dataclass
import math

from seamgrade.fabrication.cutting import (
    CutError,
    CutNotch,
    EPSILON,
    build as cut_build,
    intersects,
    outward,
    rim_distance,
    segments,
    signed_area,
)
from seamgrade.fit.walking import Station, Walk
from seamgrade.grade.geometry import Trace, add, scale, sub
from seamgrade.model import FacingSpec, Match, Side


# Miter denominator below this matches the cutter's "too sharp a corner" rule.
MITER_MIN_DENOM = 0.02
# A bend tighter than this fraction of the facing width is the usual root
# cause of an offset that folds back on itself.
_BEND_EPS = 1e-6


class FacingError(CutError):
    """The selected neck segment cannot produce a single cuttable facing."""

    def __init__(self, problem: "FacingProblem"):
        self.problem = problem
        super().__init__(problem.message)


@dataclass(frozen=True)
class FacingLocation:
    """Where on the original neck arc a facing problem occurs."""

    piece: str
    edge: str
    fraction: float
    distance_mm: float
    point: tuple[float, float]
    kind: str
    detail: str
    radius_mm: float | None = None
    width_mm: float | None = None


@dataclass(frozen=True)
class FacingProblem:
    location: FacingLocation
    message: str

    @property
    def kind(self) -> str:
        return self.location.kind


@dataclass
class FacingResult:
    spec: FacingSpec
    size: str
    ok: bool
    arc: tuple[tuple[float, float], ...]
    arc_stations: tuple[float, ...]
    source_distances: tuple[float, ...]
    inner: tuple[tuple[float, float], ...]
    ring: tuple[tuple[float, float], ...]
    problem: FacingProblem | None = None
    piece: object | None = None
    graded: object | None = None
    cut: object | None = None
    match: Match | None = None
    walk: Walk | None = None

    @property
    def span_length(self) -> float:
        return self.arc_stations[-1] if self.arc_stations else 0.0

    def require(self) -> "FacingResult":
        if not self.ok:
            raise FacingError(self.problem)
        return self


def _dist(a, b) -> float:
    return math.dist(a, b)


def arc_segment(trace: Trace, spec: FacingSpec):
    """Slice a resolved edge trace at the spec's arc-length fractions."""
    length = trace.length
    d0, d1 = spec.start * length, spec.end * length
    first, _ = trace.at(d0)
    last, _ = trace.at(d1)
    points = [first]
    source_distances = [d0]
    for point, station in zip(trace.points, trace.stations):
        if d0 + 1e-9 < station < d1 - 1e-9:
            points.append(point)
            source_distances.append(station)
    points.append(last)
    source_distances.append(d1)

    kept_points, kept_sources = [], []
    for point, source_distance in zip(points, source_distances):
        if not kept_points or _dist(kept_points[-1], point) > 1e-8:
            kept_points.append(point)
            kept_sources.append(source_distance)
    stations = [0.0]
    for index in range(1, len(kept_points)):
        stations.append(stations[-1] + _dist(kept_points[index - 1], kept_points[index]))
    return (tuple(kept_points), tuple(stations), tuple(kept_sources), length)


def _vertex_radius(arc, index: int) -> float:
    if index <= 0 or index >= len(arc) - 1:
        return math.inf
    a, b, c = arc[index - 1], arc[index], arc[index + 1]
    cross = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
    if cross <= 1e-9:
        return math.inf
    return (_dist(a, b) * _dist(b, c) * _dist(c, a)) / (2.0 * cross)


def _offset_strip(arc, width: float, ring_sign: int, inward: bool):
    """Miter-offset the arc into the facing's inner edge and assemble the ring."""
    segment_count = len(arc) - 1
    normals = []
    for index in range(segment_count):
        a, b = arc[index], arc[index + 1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        run = math.hypot(dx, dy)
        if run <= EPSILON:
            raise CutError("Collapsed neck segment")
        tangent = (dx / run, dy / run)
        outside = outward(tangent, ring_sign)
        normal = (-outside[0], -outside[1]) if inward else outside
        normals.append(normal)

    inner = []
    vertices = []
    for index, point in enumerate(arc):
        if index == 0:
            normal = normals[0]
            denominator = 1.0
            offset = (point[0] + normal[0] * width, point[1] + normal[1] * width)
        elif index == segment_count:
            normal = normals[-1]
            denominator = 1.0
            offset = (point[0] + normal[0] * width, point[1] + normal[1] * width)
        else:
            before, after = normals[index - 1], normals[index]
            bisector = (before[0] + after[0], before[1] + after[1])
            denominator = 1.0 + before[0] * after[0] + before[1] * after[1]
            offset = (point[0] + bisector[0] * width / denominator,
                      point[1] + bisector[1] * width / denominator)
        inner.append(offset)
        vertices.append({"index": index, "point": point, "denom": denominator,
                         "radius": _vertex_radius(arc, index)})

    # Arc forward (P0..Pn), end cap to Qn, inner edge reversed (Qn..Q0),
    # closing cap Q0->P0.
    ring = tuple(arc) + (inner[-1],) + tuple(reversed(inner[:-1]))
    return tuple(inner), ring, vertices


def _scan_ring(ring):
    """Same topology rules as cutting.check_ring, but return a local defect."""
    if len(ring) < 3 or abs(signed_area(ring)) <= EPSILON:
        return {"kind": "empty", "segment": None, "other": None,
                "message": "The facing outline has no area"}
    pairs = segments(ring)
    for index, (a, b) in enumerate(pairs):
        if _dist(a, b) <= EPSILON:
            return {"kind": "collapsed", "segment": index, "other": None,
                    "message": "The facing outline contains a collapsed segment"}
        previous = sub(a, ring[index - 1])
        current = sub(b, a)
        turn = previous[0] * current[1] - previous[1] * current[0]
        along = previous[0] * current[0] + previous[1] * current[1]
        if abs(turn) <= EPSILON and along < 0:
            return {"kind": "doubles-back", "segment": index, "other": None,
                    "message": "The facing outline doubles back on itself"}
    for index, (a, b) in enumerate(pairs):
        for other in range(index + 2, len(pairs) - (index == 0)):
            c, d = pairs[other]
            if intersects(a, b, c, d):
                return {"kind": "crossing", "segment": index, "other": other,
                        "message": "The facing inner edge crosses itself"}
    return None


def _ring_vertex_arc_index(ring_size: int, vertex_index: int, arc_size: int) -> int:
    """Map a vertex of the assembled strip ring back to an arc vertex index."""
    m = arc_size - 1
    if vertex_index <= m:
        return min(vertex_index, m)
    if vertex_index == m + 1:
        return m
    return max(0, (2 * m + 1) - vertex_index)


def _segment_arc_index(segment_index: int, arc_size: int) -> tuple[int, int]:
    """Map a strip-ring segment to the two arc vertex indices it relates to."""
    m = arc_size - 1
    if segment_index < m:
        return segment_index, segment_index + 1
    if segment_index == m:
        return m, m
    if segment_index == 2 * m + 1:
        return 0, 0
    k = segment_index - (m + 1)
    return m - k, m - k - 1


def _location(spec: FacingSpec, source_length: float, source_distances, arc,
              arc_index: int, kind: str, detail: str, radius=None) -> FacingLocation:
    arc_index = min(max(arc_index, 0), len(arc) - 1)
    distance = source_distances[arc_index]
    point = arc[arc_index]
    return FacingLocation(piece=spec.piece, edge=spec.edge,
                          fraction=distance / source_length if source_length else 0.0,
                          distance_mm=distance, point=(float(point[0]), float(point[1])),
                          kind=kind, detail=detail, radius_mm=radius, width_mm=spec.width)


def _describe_location(location: FacingLocation) -> str:
    return (f"{location.piece}/{location.edge} at arc fraction {location.fraction:.3f} "
            f"({location.distance_mm:.1f} mm from the edge start, "
            f"point ({location.point[0]:.1f}, {location.point[1]:.1f}))")


def _problem_for_analysis(spec, source_length, source_distances, arc, vertices,
                          defect, miter_index=None, build_error=None) -> FacingProblem:
    tight = min((v for v in vertices if math.isfinite(v["radius"])),
                key=lambda v: v["radius"], default=None)
    bend = tight if tight is not None and tight["radius"] < spec.width - _BEND_EPS else None

    if build_error is not None:
        # The strip itself was topologically fine; the allowance offset rejected
        # a corner. Locate the sharpest ring corner for the report.
        if miter_index is not None:
            location = _location(spec, source_length, source_distances, arc,
                                 miter_index, "miter-too-sharp",
                                 f"miter denominator {vertices[miter_index]['denom']:.3f}",
                                 radius=vertices[miter_index]["radius"])
        elif bend is not None:
            location = _location(spec, source_length, source_distances, arc,
                                 bend["index"], "bend-too-tight",
                                 f"bend radius {bend['radius']:.1f} mm", radius=bend["radius"])
        else:
            location = _location(spec, source_length, source_distances, arc,
                                 len(arc) // 2, "allowance-rejected", str(build_error))
        message = (f"Facing {spec.name!r} cannot be cut: {build_error} at "
                   f"{_describe_location(location)}.")
        return FacingProblem(location, message)

    if defect is not None:
        if bend is not None:
            location = _location(
                spec, source_length, source_distances, arc, bend["index"],
                "bend-too-tight",
                f"bend radius {bend['radius']:.1f} mm is below facing width {spec.width:g} mm; "
                f"the offset inner edge folds and crosses ({defect['message'].lower()})",
                radius=bend["radius"])
            message = (f"Facing {spec.name!r} is not one cuttable piece: the inner side "
                       f"cannot close into a single shape at {_describe_location(location)}; "
                       f"the sharp bend radius {bend['radius']:.1f} mm is narrower than the "
                       f"{spec.width:g} mm facing width, so the offset crosses itself "
                       f"({defect['message'].lower()}). Ease this neck arc and regenerate.")
            return FacingProblem(location, message)
        seg = defect.get("segment")
        arc_i = _segment_arc_index(seg, len(arc))[0] if seg is not None else len(arc) // 2
        location = _location(spec, source_length, source_distances, arc, arc_i,
                             defect["kind"], defect["message"])
        message = (f"Facing {spec.name!r} is not one cuttable piece: {defect['message']} "
                   f"near {_describe_location(location)}.")
        return FacingProblem(location, message)

    if miter_index is not None:
        vertex = vertices[miter_index]
        location = _location(spec, source_length, source_distances, arc, miter_index,
                             "miter-too-sharp",
                             f"miter denominator {vertex['denom']:.3f} "
                             f"(minimum {MITER_MIN_DENOM})", radius=vertex["radius"])
        message = (f"Facing {spec.name!r} cannot offset its inner edge at "
                   f"{_describe_location(location)}: the bend is too sharp for the "
                   f"{spec.width:g} mm width.")
        return FacingProblem(location, message)

    location = _location(spec, source_length, source_distances, arc, len(arc) // 2,
                         "unusable-shape", "the facing strip failed validation")
    return FacingProblem(location, f"Facing {spec.name!r} could not form a usable strip.")


def _build_facing_piece(spec: FacingSpec, arc, inner, size: str):
    """Assemble the ephemeral facing Piece and its GradedPiece.

    The neck span is a chain of the exact sampled arc segments; the GradedPiece
    additionally exposes the whole chain as one ``neck`` trace used by the walk
    pair and the two registration notches.
    """
    from seamgrade.grade.geometry import flatten
    from seamgrade.grading import GradedPiece
    from seamgrade.model import Edge, Notch, Piece

    m = len(arc) - 1
    points = {f"p-{i}": point for i, point in enumerate(arc)}
    points.update({f"q-{i}": point for i, point in enumerate(inner)})

    edges = [Edge(id=f"neck-{i}", start=f"p-{i}", end=f"p-{i + 1}") for i in range(m)]
    edges.append(Edge(id="cap-end", start=f"p-{m}", end=f"q-{m}"))
    for k in range(m):
        edges.append(Edge(id=f"inner-{k}", start=f"q-{m - k}", end=f"q-{m - k - 1}"))
    edges.append(Edge(id="cap-start", start="q-0", end="p-0"))

    notches = (Notch(spec.mark_start, "neck", 0.0),
               Notch(spec.mark_end, "neck", 1.0))
    piece = Piece(id=spec.id, name=spec.name, points=points, edges=tuple(edges),
                  notches=notches, allowance=spec.allowance)

    traces = {}
    for edge in piece.edges:
        a, b = points[edge.start], points[edge.end]
        polyline = flatten(a, points[edge.control], b) if edge.control else (a, b)
        traces[edge.id] = Trace.measure(polyline)
    traces["neck"] = Trace.measure(arc)
    graded = GradedPiece(piece=piece, size=size, points=dict(points), traces=traces)
    return piece, graded


def build_result(spec: FacingSpec, project, size: str, pieces=None) -> FacingResult:
    """Build one facing for ``size`` from the project's current graded geometry.

    Geometry failure is returned as ``ok=False`` with a localized problem; it is
    never raised for an unusable arc.  Specification errors raise ValueError.
    """
    from seamgrade.grade.geometry import resolve

    if size not in project.sizes:
        raise ValueError(f"Unknown size {size!r}")
    if pieces is None:
        pieces = resolve(project, size)
    if spec.piece not in pieces:
        raise ValueError(f"Facing source piece {spec.piece!r} is not in the project")
    source = pieces[spec.piece]
    if spec.edge not in source.traces:
        raise ValueError(f"Facing source edge {spec.piece}/{spec.edge} is unknown")

    arc, stations, source_distances, source_length = arc_segment(
        source.traces[spec.edge], spec)
    base = FacingResult(spec=spec, size=size, ok=False, arc=arc, arc_stations=stations,
                        source_distances=source_distances, inner=(), ring=())

    if len(arc) < 2 or stations[-1] <= EPSILON:
        location = _location(spec, source_length, source_distances, arc or ((0.0, 0.0),),
                             0, "segment-collapsed", "selected span has no length")
        base.problem = FacingProblem(
            location, f"Facing {spec.name!r}: the selected neck segment has no length.")
        return base

    ring_sign = 1 if signed_area(source.ring()) > 0 else -1
    try:
        inner, ring, vertices = _offset_strip(arc, spec.width, ring_sign, spec.inward)
    except CutError as exc:
        location = _location(spec, source_length, source_distances, arc, 0,
                             "collapsed", str(exc))
        base.inner, base.ring = (), ()
        base.problem = FacingProblem(location, f"Facing {spec.name!r}: {exc} at "
                                               f"{_describe_location(location)}.")
        return base

    base.inner, base.ring = inner, ring
    defect = _scan_ring(ring)
    miter_index = None
    for vertex in vertices:
        if vertex["denom"] <= MITER_MIN_DENOM:
            miter_index = vertex["index"]
            break

    if defect is not None or miter_index is not None:
        base.problem = _problem_for_analysis(
            spec, source_length, source_distances, arc, vertices, defect, miter_index)
        return base

    piece, graded = _build_facing_piece(spec, arc, inner, size)
    try:
        cut = cut_build(graded)
    except CutError as exc:
        # Locate an allowance-stage failure on the assembled strip ring.
        scan_defect = _scan_ring(ring)
        if scan_defect is not None:
            base.problem = _problem_for_analysis(
                spec, source_length, source_distances, arc, vertices, scan_defect,
                build_error=str(exc))
        else:
            corner_index = _find_sharp_ring_corner(ring)
            arc_index = (_ring_vertex_arc_index(len(ring), corner_index, len(arc))
                         if corner_index is not None else len(arc) // 2)
            location = _location(spec, source_length, source_distances, arc, arc_index,
                                 "allowance-rejected", str(exc))
            base.problem = FacingProblem(
                location, f"Facing {spec.name!r} cannot be cut: {exc} at "
                          f"{_describe_location(location)}.")
        base.piece, base.graded, base.cut = piece, graded, None
        return base

    length = stations[-1]
    match = Match(id=f"facing-walk-{spec.id}", name=f"{spec.name} seam",
                  left=Side(spec.piece, spec.edge, spec.start, spec.end),
                  right=Side(spec.id, "neck"), reverse=False, tolerance=spec.tolerance)
    walk = Walk(match, length, length,
                (Station(spec.mark_start, 0.0, 0.0),
                 Station(spec.mark_end, length, length)))
    return FacingResult(spec=spec, size=size, ok=True, arc=arc, arc_stations=stations,
                         source_distances=source_distances, inner=inner, ring=ring,
                         piece=piece, graded=graded, cut=cut, match=match, walk=walk)


def _find_sharp_ring_corner(ring, min_denom=MITER_MIN_DENOM):
    """Mirror cutting.offset_ring's corner denominator test on a ring."""
    pair_count = len(ring)
    normals = []
    for index, (a, b) in enumerate(segments(ring)):
        dx, dy = b[0] - a[0], b[1] - a[1]
        run = math.hypot(dx, dy)
        if run <= EPSILON:
            return index
        normals.append(outward((dx / run, dy / run),
                               1 if signed_area(ring) > 0 else -1))
    for corner in range(pair_count):
        before, after = normals[corner - 1], normals[corner]
        denominator = 1 + before[0] * after[0] + before[1] * after[1]
        if denominator < min_denom:
            return corner
    return None


def alignment_marks(spec: FacingSpec, source_graded, source_cut) -> tuple[CutNotch, ...]:
    """Rust registration strokes on the original neck arc at the span ends."""
    trace = source_graded.traces[spec.edge]
    sign = 1 if signed_area(source_cut.seam) > 0 else -1
    marks = []
    for name, fraction in ((spec.mark_start, spec.start), (spec.mark_end, spec.end)):
        point, tangent = trace.at(trace.length * fraction)
        direction = outward(tangent, sign)
        allowance = source_graded.piece.allowance
        if allowance > EPSILON:
            distance = rim_distance(point, direction, source_cut.contour)
            rim = add(point, scale(direction, distance))
            tip = add(rim, scale(direction, -min(3.0, distance / 2.0)))
        else:
            rim = point
            tip = sub(point, scale(direction, 3.0))
        marks.append(CutNotch(name=name, edge=spec.edge, stitch_point=point,
                              tip=tip, rim=rim))
    return tuple(marks)


def make_spec(project, *, piece: str, edge: str, start: float = 0.0, end: float = 1.0,
              width: float = 30.0, allowance: float = 10.0, tolerance: float = 1.0,
              inward: bool = True, spec_id: str | None = None, name: str | None = None,
              mark_start: str | None = None, mark_end: str | None = None) -> FacingSpec:
    """Create a validated :class:`FacingSpec`, choosing a unique id/name."""
    if piece not in project.pieces:
        raise ValueError(f"Unknown source piece {piece!r}")
    piece_record = project.pieces[piece]
    if not any(item.id == edge for item in piece_record.edges):
        raise ValueError(f"Unknown source edge {piece}/{edge}")
    start = float(start)
    end = float(end)
    if not 0.0 <= start < end <= 1.0:
        raise ValueError("Facing segment fractions must satisfy 0 <= start < end <= 1")
    width = float(width)
    if not 1.0 <= width <= 300.0:
        raise ValueError("Facing width must be between 1 and 300 mm")
    allowance = float(allowance)
    if not 0.0 <= allowance <= 60.0:
        raise ValueError("Facing allowance must be between 0 and 60 mm")
    tolerance = float(tolerance)
    if not 0.0 <= tolerance <= 100.0:
        raise ValueError("Facing tolerance must be between 0 and 100 mm")
    existing = {item.id for item in project.facings}
    if spec_id is None:
        counter = 1
        while f"facing-{counter}" in existing:
            counter += 1
        spec_id = f"facing-{counter}"
    elif spec_id in existing:
        raise ValueError(f"Facing id {spec_id!r} already exists")
    default_name = f"{piece_record.name} · {edge} facing"
    return FacingSpec(
        id=spec_id, name=(name or default_name).strip() or default_name,
        piece=piece, edge=edge, start=start, end=end, width=width,
        allowance=allowance, tolerance=tolerance, inward=bool(inward),
        mark_start=(mark_start or "Neck start"), mark_end=(mark_end or "Neck end"))


def add_spec(project, spec: FacingSpec):
    """Return a project copy carrying the facing specification."""
    from dataclasses import replace

    if any(item.id == spec.id for item in project.facings):
        raise ValueError(f"Facing id {spec.id!r} already exists")
    return replace(project, facings=(*project.facings, spec))


def generate_facing(project, size: str, spec: FacingSpec | None = None, **options) -> FacingResult:
    """High-level entry point: select a neck segment and build its same-size facing.

    Pass an existing :class:`FacingSpec`, or keyword selection arguments
    (``piece``, ``edge``, ``start``, ``end``, ``width``, ...).  The returned
    :class:`FacingResult` never raises for an unusable arc; inspect ``ok`` and
    ``problem.location`` for the blocked position.
    """
    if spec is None:
        spec = make_spec(project, **options)
    return build_result(spec, project, size)


# Descriptive aliases for callers that prefer the task vocabulary.
make_facing = generate_facing
create_facing = generate_facing
build_neck_facing = generate_facing

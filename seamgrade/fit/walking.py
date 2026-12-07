"""Walk both sewn edges from the corresponding start ends."""

from dataclasses import dataclass

from seamgrade.grade.geometry import Trace
from seamgrade.grading import GradedPiece
from seamgrade.model import Match, Point, Side


def side_span(trace: Trace, side: Side) -> tuple[float, float, float]:
    """Return (full length, span start distance, span end distance) in mm."""
    length = trace.length
    start = min(max(side.start, 0.0), 1.0) * length
    end = min(max(side.end, 0.0), 1.0) * length
    if end < start:
        start, end = end, start
    return length, start, end


def slice_trace(trace: Trace, start_fraction: float = 0.0, end_fraction: float = 1.0) -> Trace:
    """Cut a trace at arc-length fractions, keeping every interior vertex."""
    length = trace.length
    d0 = min(max(start_fraction, 0.0), 1.0) * length
    d1 = min(max(end_fraction, 0.0), 1.0) * length
    if d1 < d0:
        d0, d1 = d1, d0
    first, _ = trace.at(d0)
    last, _ = trace.at(d1)
    points = [first]
    for point, station in zip(trace.points, trace.stations):
        if d0 + 1e-9 < station < d1 - 1e-9:
            points.append(point)
    points.append(last)
    return Trace.measure(points)


def notch_distances(piece: GradedPiece, side: Side, reverse=False):
    trace = piece.traces[side.edge]
    length, start, end = side_span(trace, side)
    span = end - start
    distances = {}
    for notch in piece.piece.notches:
        if notch.edge != side.edge:
            continue
        distance = notch.fraction * length
        if distance < start - 1e-6 or distance > end + 1e-6:
            continue
        local = distance - start
        distances[notch.name] = span - local if reverse else local
    return distances


@dataclass(frozen=True)
class Station:
    name: str
    left: float | None
    right: float | None

    @property
    def difference(self):
        if self.left is None or self.right is None:
            return None
        return self.right - self.left


@dataclass(frozen=True)
class Walk:
    match: Match
    left_length: float
    right_length: float
    stations: tuple[Station, ...]

    @property
    def difference(self):
        return self.right_length - self.left_length

    @property
    def fits(self):
        limit = self.match.tolerance + 1e-8
        return (min(self.left_length, self.right_length) > 0
                and abs(self.difference) <= limit
                and all(row.difference is not None and abs(row.difference) <= limit
                        for row in self.stations))


def compare(match: Match, pieces: dict[str, GradedPiece]) -> Walk:
    left, right = pieces[match.left.piece], pieces[match.right.piece]
    left_trace, right_trace = left.traces[match.left.edge], right.traces[match.right.edge]
    _, left_start, left_end = side_span(left_trace, match.left)
    _, right_start, right_end = side_span(right_trace, match.right)
    a = notch_distances(left, match.left)
    b = notch_distances(right, match.right, match.reverse)
    ordered = sorted(a.keys() | b.keys(), key=lambda key: (a.get(key, b.get(key)), key))
    return Walk(match, left_end - left_start, right_end - right_start,
                tuple(Station(name, a.get(name), b.get(name)) for name in ordered))


def walk_positions(match: Match, pieces: dict[str, GradedPiece], distance: float) -> tuple[Point, Point]:
    left = pieces[match.left.piece].traces[match.left.edge]
    right = pieces[match.right.piece].traces[match.right.edge]
    _, l0, l1 = side_span(left, match.left)
    _, r0, r1 = side_span(right, match.right)
    left_span, right_span = l1 - l0, r1 - r0
    left_distance = min(max(distance, 0.0), left_span)
    right_distance = min(max(distance, 0.0), right_span)
    left_point = left.at(l0 + left_distance)[0]
    if match.reverse:
        right_point = right.at(r1 - right_distance)[0]
    else:
        right_point = right.at(r0 + right_distance)[0]
    return left_point, right_point


def walk_span_points(piece: GradedPiece, side: Side, reverse: bool = False) -> tuple[Point, ...]:
    """Polyline of a paired span in walking direction (for canvas overlays)."""
    sub = slice_trace(piece.traces[side.edge], side.start, side.end)
    points = sub.points
    return tuple(reversed(points)) if reverse else points

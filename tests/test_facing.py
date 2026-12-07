"""Tests for arc-following same-size neck facings.

Covers the task contract:
* a facing is generated from a selected arc span and follows the graded arc
  exactly (endpoints + arc length);
* its sewing span and the two registration marks are derived from the arc and
  drive the existing span-aware walk ruler;
* an offset that cannot close into one cuttable strip is blocked with the exact
  problem location, and only that facing is removed from the sheet;
* editing the neck arc back to a workable curve rebuilds the facing, walk and
  SVG sheet automatically;
* specifications persist through the version-1 JSON round trip and the shipped
  sample still has no facings.
"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from seamgrade import grading, model, patterns, walking
from seamgrade.facing import FacingError, add_spec, alignment_marks, build_result, make_spec

NS = {"s": "http://www.w3.org/2000/svg"}
SAMPLE = Path(__file__).resolve().parents[1] / "seamgrade" / "samples" / "lantern.json"


def neck_project(control=(50.0, -200.0), sizes=("M",), deltas=None, notches=()):
    """One closed bodice: neck A(0,0)->B(100,0) via quadratic control C.

    The body rectangle sits on +y; for a control at (50, cy) the neck bows
    toward cy (negative y is a deep scoop whose tight bend faces the interior
    offset side when cy is strongly negative).
    """
    points = {
        "a": (0.0, 0.0),
        "b": (100.0, 0.0),
        "c": control,
        "br": (100.0, 160.0),
        "bl": (0.0, 160.0),
    }
    edges = [
        model.Edge("neck", "a", "b", control="c"),
        model.Edge("right", "b", "br"),
        model.Edge("hem", "br", "bl"),
        model.Edge("left", "bl", "a"),
    ]
    piece = model.Piece(id="bodice", name="Neck bodice", points=points,
                        edges=tuple(edges), notches=tuple(notches), allowance=10.0)
    return model.Project(name="Neck test", base="M", sizes=tuple(sizes),
                         pieces={"bodice": piece}, deltas=deltas or {}, matches=())


def svg_groups(svg_text):
    root = ET.fromstring(svg_text)
    return root, [group.attrib.get("data-piece")
                  for group in root.findall("s:g", NS)]


class FacingArcTests(unittest.TestCase):
    def test_selected_span_endpoints_and_length_follow_graded_arc(self):
        project = neck_project(control=(50.0, -30.0))
        spec = make_spec(project, piece="bodice", edge="neck",
                         start=0.25, end=0.75, width=20.0)
        graded = grading.resolve(project, "M")
        source_trace = graded["bodice"].traces["neck"]
        result = build_result(spec, project, "M", graded)
        self.assertTrue(result.ok, result.problem.message if result.problem else "?")

        d0, d1 = 0.25 * source_trace.length, 0.75 * source_trace.length
        p0, _ = source_trace.at(d0)
        p1, _ = source_trace.at(d1)
        self.assertAlmostEqual(result.arc[0][0], p0[0], places=8)
        self.assertAlmostEqual(result.arc[0][1], p0[1], places=8)
        self.assertAlmostEqual(result.arc[-1][0], p1[0], places=8)
        self.assertAlmostEqual(result.arc[-1][1], p1[1], places=8)
        # The sliced polyline chains exactly the arc-length interval.
        self.assertAlmostEqual(result.span_length, d1 - d0, places=6)
        self.assertGreaterEqual(len(result.arc), 2)
        # Every arc sample is a point of the resolved source trace interval.
        self.assertAlmostEqual(result.source_distances[0], d0, places=8)
        self.assertAlmostEqual(result.source_distances[-1], d1, places=8)

    def test_facing_carries_two_arc_marks_and_a_fitting_span_walk(self):
        project = neck_project(control=(50.0, -30.0))
        spec = make_spec(project, piece="bodice", edge="neck",
                         start=0.2, end=0.8, width=18.0,
                         mark_start="Front notch", mark_end="Back notch")
        result = build_result(spec, project, "M")
        self.assertTrue(result.ok, result.problem.message if result.problem else "?")

        notch_specs = result.piece.notches
        self.assertEqual([n.name for n in notch_specs], ["Front notch", "Back notch"])
        self.assertEqual([n.edge for n in notch_specs], ["neck", "neck"])
        self.assertEqual([n.fraction for n in notch_specs], [0.0, 1.0])
        # The cut piece converts them to physical rust strokes on the neck trace.
        cut_names = [n.name for n in result.cut.notches]
        self.assertEqual(cut_names, ["Front notch", "Back notch"])
        for notch in result.cut.notches:
            self.assertGreater(math_dist(notch.tip, notch.rim), 0.0)

        walk = result.walk
        self.assertIsNotNone(walk)
        self.assertTrue(walk.fits)
        self.assertEqual(walk.match.left, model.Side("bodice", "neck", 0.2, 0.8))
        self.assertEqual(walk.match.right, model.Side(spec.id, "neck"))
        self.assertEqual(walk.match.tolerance, spec.tolerance)
        self.assertEqual([s.name for s in walk.stations],
                         ["Front notch", "Back notch"])
        self.assertAlmostEqual(walk.stations[0].left, 0.0, places=9)
        self.assertAlmostEqual(walk.stations[0].right, 0.0, places=9)
        self.assertAlmostEqual(walk.stations[1].left, result.span_length, places=6)
        self.assertAlmostEqual(walk.stations[1].right, result.span_length, places=6)
        self.assertAlmostEqual(walk.left_length, walk.right_length, places=9)

    def test_walk_ruler_positions_and_overlay_follow_the_sub_span(self):
        project = neck_project(control=(50.0, -30.0))
        spec = make_spec(project, piece="bodice", edge="neck",
                         start=0.25, end=0.75, width=20.0)
        project = add_spec(project, spec)
        proof = patterns.prepare(project, "M")
        self.assertTrue(proof.facing_results[spec.id].ok)
        match = proof.walks[f"facing-walk-{spec.id}"].match
        span = proof.facing_results[spec.id].span_length

        left0, right0 = walking.walk_positions(match, proof.pieces, 0.0)
        self.assertAlmostEqual(left0[0], proof.facing_results[spec.id].arc[0][0], places=6)
        self.assertAlmostEqual(right0[0], proof.facing_results[spec.id].arc[0][0], places=6)
        left1, right1 = walking.walk_positions(match, proof.pieces, span)
        self.assertAlmostEqual(left1[0], proof.facing_results[spec.id].arc[-1][0], places=6)
        self.assertAlmostEqual(right1[0], proof.facing_results[spec.id].arc[-1][0], places=6)

        overlay = walking.walk_span_points(proof.pieces["bodice"], match.left)
        self.assertAlmostEqual(overlay[0][0],
                               proof.facing_results[spec.id].arc[0][0], places=6)
        self.assertAlmostEqual(overlay[-1][0],
                               proof.facing_results[spec.id].arc[-1][0], places=6)
        # The derived facing's own neck trace is exactly the sliced span.
        facing_trace = proof.pieces[spec.id].traces["neck"]
        self.assertAlmostEqual(facing_trace.length, span, places=6)

    def test_span_notch_distances_and_reversal_are_span_local(self):
        notches = (model.Notch("q1", "neck", 0.25), model.Notch("q2", "neck", 0.5))
        project = neck_project(control=(50.0, -30.0), notches=notches)
        graded = grading.resolve(project, "M")
        trace = graded["bodice"].traces["neck"]
        side = model.Side("bodice", "neck", 0.2, 0.8)
        _, start, end = walking.side_span(trace, side)
        span = end - start

        distances = walking.notch_distances(graded["bodice"], side)
        self.assertAlmostEqual(distances["q1"], 0.05 * trace.length, places=6)
        self.assertAlmostEqual(distances["q2"], 0.30 * trace.length, places=6)

        reversed_distances = walking.notch_distances(graded["bodice"], side, reverse=True)
        self.assertAlmostEqual(reversed_distances["q1"],
                               span - 0.05 * trace.length, places=6)
        self.assertAlmostEqual(reversed_distances["q2"],
                               span - 0.30 * trace.length, places=6)

        match = model.Match("span-pair", "Span pair", side, side, False, 1.0)
        walk = walking.compare(match, graded)
        self.assertAlmostEqual(walk.left_length, span, places=6)
        self.assertAlmostEqual(walk.right_length, span, places=6)
        self.assertEqual({s.name for s in walk.stations}, {"q1", "q2"})
        self.assertTrue(walk.fits)


class FacingBlockedTests(unittest.TestCase):
    def setUp(self):
        # Deep sharp scoop: bend radius ~12.5 mm at the apex, width 30 mm
        # offset toward the piece interior folds the inner edge.
        self.project = neck_project(control=(50.0, -200.0))
        self.spec = make_spec(self.project, piece="bodice", edge="neck", width=30.0)

    def test_sharp_bend_is_blocked_with_exact_location_and_never_raises(self):
        result = build_result(self.spec, self.project, "M")
        self.assertFalse(result.ok)
        self.assertIsNone(result.cut)
        self.assertIsNone(result.walk)
        self.assertTrue(result.ring)  # attempted strip retained for the overlay
        self.assertEqual(result.problem.kind, "bend-too-tight")
        location = result.problem.location
        self.assertEqual((location.piece, location.edge), ("bodice", "neck"))
        self.assertAlmostEqual(location.fraction, 0.5, delta=0.01)
        self.assertAlmostEqual(location.distance_mm, 116.17, delta=1.5)
        self.assertAlmostEqual(location.point[0], 50.0, delta=0.5)
        self.assertAlmostEqual(location.point[1], -100.0, delta=2.0)
        self.assertIsNotNone(location.radius_mm)
        self.assertLess(location.radius_mm, self.spec.width)
        self.assertEqual(location.width_mm, 30.0)
        self.assertIn("0.500", result.problem.message)
        self.assertIn("bodice/neck", result.problem.message)
        with self.assertRaises(FacingError) as caught:
            result.require()
        self.assertIs(caught.exception.problem, result.problem)

    def test_prepare_blocks_only_this_facing_but_keeps_sheet_usable(self):
        project = add_spec(self.project, self.spec)
        proof = patterns.prepare(project, "M")

        # The original piece is still valid and exported; no global issue.
        self.assertEqual(proof.issues, {})
        self.assertIn("bodice", proof.cuts)
        self.assertIn("bodice", proof.pieces)
        # The failed facing gets no cut and no walk entry.
        self.assertNotIn(self.spec.id, proof.cuts)
        self.assertNotIn(self.spec.id, proof.pieces)
        self.assertNotIn(f"facing-walk-{self.spec.id}", proof.walks)
        self.assertFalse(proof.facing_results[self.spec.id].ok)

        svg_text = patterns.svg(proof)  # must not raise
        root, groups = svg_groups(svg_text)
        self.assertEqual(groups, ["bodice"])
        blocked = root.findall("s:text[@class='facing-blocked']", NS)
        self.assertEqual(len(blocked), 1)
        note = blocked[0].text or ""
        for token in ("facing-1", "bodice/neck", "f=0.500",
                      "s=116.2mm", "(50.0,-100.0)", "bend-too-tight"):
            self.assertIn(token, note)
        # The sheet still carries the 100 mm scale reference.
        scale = root.find("s:line[@class='scale-reference']", NS)
        self.assertAlmostEqual(float(scale.attrib["x2"]) - float(scale.attrib["x1"]), 100.0)

        with TemporaryDirectory() as directory:
            path = Path(directory) / "sheet.svg"
            patterns.export(proof, path)
            self.assertTrue(path.read_text(encoding="utf-8").startswith("<?xml"))

    def test_sub_span_failure_reports_position_on_original_arc(self):
        spec = make_spec(self.project, piece="bodice", edge="neck",
                         start=0.3, end=0.7, width=30.0)
        result = build_result(spec, self.project, "M")
        self.assertFalse(result.ok)
        location = result.problem.location
        # The tight bend at the arc midpoint lies inside the selected 30-70%
        # stretch and is still reported by its station on the whole neck edge.
        self.assertEqual(result.problem.kind, "bend-too-tight")
        self.assertAlmostEqual(location.fraction, 0.5, delta=0.01)
        self.assertAlmostEqual(location.distance_mm, 116.17, delta=1.5)
        self.assertAlmostEqual(location.point, (50.0, -100.0), delta=(0.5, 2.0))


class FacingRecoveryAndGradingTests(unittest.TestCase):
    def test_easing_the_arc_rebuilds_facing_walk_and_sheet(self):
        spec = make_spec(neck_project(control=(50.0, -200.0)),
                         piece="bodice", edge="neck", width=30.0)
        blocked_project = add_spec(neck_project(control=(50.0, -200.0)), spec)
        bad = patterns.prepare(blocked_project, "M")
        self.assertFalse(bad.facing_results[spec.id].ok)
        self.assertEqual(bad.issues, {})

        # README-style recovery: edit the base neck control Δ/coordinate and
        # apply. The stored recipe is unchanged; the proof rebuilds it.
        recovered = blocked_project.edit_point("M", "bodice", "c", (50.0, -30.0))
        self.assertEqual(len(recovered.facings), 1)
        good = patterns.prepare(recovered, "M")
        result = good.facing_results[spec.id]
        self.assertTrue(result.ok, result.problem.message if result.problem else "?")
        self.assertIn(spec.id, good.cuts)
        walk_id = f"facing-walk-{spec.id}"
        self.assertIn(walk_id, good.walks)
        self.assertTrue(good.walks[walk_id].fits)

        svg_text = patterns.svg(good)
        root, groups = svg_groups(svg_text)
        self.assertIn("bodice", groups)
        self.assertIn(spec.id, groups)
        self.assertEqual(root.findall("s:text[@class='facing-blocked']", NS), [])
        facing_group = root.find(f"s:g[@data-piece='{spec.id}']", NS)
        names = [n.attrib.get("data-name")
                 for n in facing_group.findall("s:polyline[@class='notch']", NS)]
        self.assertEqual(names, ["Neck start", "Neck end"])
        source_group = root.find("s:g[@data-piece='bodice']", NS)
        source_marks = [n.attrib.get("data-name")
                        for n in source_group.findall("s:polyline[@class='notch']", NS)]
        self.assertEqual(source_marks, ["Neck start", "Neck end"])
        # Registration strokes sit exactly at the two selected arc ends.
        marks = alignment_marks(spec, good.pieces["bodice"], good.cuts["bodice"])
        self.assertEqual(len(marks), 2)
        self.assertAlmostEqual(marks[0].stitch_point[0], result.arc[0][0], places=6)
        self.assertAlmostEqual(marks[1].stitch_point[0], result.arc[-1][0], places=6)

    def test_graded_size_uses_that_sizes_arc_and_can_recover_per_size(self):
        # Base M has the sharp scoop (blocked); L carries a delta that eases
        # the same control to the gentle curve (cuttable at the working size).
        project = neck_project(
            control=(50.0, -200.0), sizes=("M", "L"),
            deltas={"L": {"bodice": {"c": (0.0, 170.0)}}})
        spec = make_spec(project, piece="bodice", edge="neck", width=30.0)

        result_m = build_result(spec, project, "M")
        self.assertFalse(result_m.ok)
        self.assertAlmostEqual(result_m.problem.location.point[1], -100.0, delta=2.0)

        result_l = build_result(spec, project, "L")
        self.assertTrue(result_l.ok, result_l.problem.message if result_l.problem else "?")
        # Resolved L control is (50, -30): apex at (50, -7.5), short span.
        self.assertLess(result_l.span_length, 130.0)
        self.assertTrue(result_l.walk.fits)

        proof_l = patterns.prepare(add_spec(project, spec), "L")
        self.assertIn(spec.id, proof_l.cuts)
        self.assertIn(f"facing-walk-{spec.id}", proof_l.walks)
        svg_text = patterns.svg(proof_l)
        root, groups = svg_groups(svg_text)
        self.assertIn(spec.id, groups)
        self.assertEqual(root.findall("s:g[@data-size='L']", NS)[0].attrib["data-size"], "L")

        proof_m = patterns.prepare(add_spec(project, spec), "M")
        self.assertNotIn(spec.id, proof_m.cuts)
        self.assertTrue(proof_m.facing_results[spec.id].problem.kind == "bend-too-tight")


class FacingPersistenceAndValidationTests(unittest.TestCase):
    def test_json_round_trip_preserves_spec_and_project_equality(self):
        project = neck_project(control=(50.0, -30.0))
        spec = make_spec(project, piece="bodice", edge="neck",
                         start=0.125, end=0.875, width=42.0, allowance=12.0,
                         tolerance=2.5, inward=False, spec_id="custom-facing",
                         name="Collar facing", mark_start="A", mark_end="B")
        project = add_spec(project, spec)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            model.save(project, path)
            raw = path.read_text(encoding="utf-8")
            self.assertIn('"facings"', raw)
            loaded = model.load(path)
        self.assertEqual(loaded, project)
        restored = loaded.facings[0]
        self.assertEqual(restored, spec)
        self.assertEqual(restored.start, 0.125)
        self.assertEqual(restored.inward, False)
        self.assertEqual((restored.mark_start, restored.mark_end), ("A", "B"))

    def test_spec_validation_rejects_bad_selection_and_dimensions(self):
        project = neck_project()
        with self.assertRaises(ValueError):
            make_spec(project, piece="ghost", edge="neck")
        with self.assertRaises(ValueError):
            make_spec(project, piece="bodice", edge="missing")
        with self.assertRaises(ValueError):
            make_spec(project, piece="bodice", edge="neck", start=0.5, end=0.5)
        with self.assertRaises(ValueError):
            make_spec(project, piece="bodice", edge="neck", start=-0.1, end=0.5)
        with self.assertRaises(ValueError):
            make_spec(project, piece="bodice", edge="neck", start=0.2, end=1.2)
        with self.assertRaises(ValueError):
            make_spec(project, piece="bodice", edge="neck", width=0.5)
        with self.assertRaises(ValueError):
            make_spec(project, piece="bodice", edge="neck", width=400)
        spec = make_spec(project, piece="bodice", edge="neck", spec_id="f-x")
        project_with = add_spec(project, spec)
        self.assertEqual([item.id for item in project_with.facings], ["f-x"])
        with self.assertRaises(ValueError):
            make_spec(project_with, piece="bodice", edge="neck", spec_id="f-x")
        with self.assertRaises(ValueError):
            add_spec(project_with, spec)
        # Loading a document with a duplicate facing id is rejected.
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dup.json"
            model.save(project_with, path)
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw["facings"].append(dict(raw["facings"][0]))
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(ValueError):
                model.load(path)

    def test_shipped_sample_has_no_facings_and_prepares_unchanged_sheet(self):
        project = model.load(SAMPLE)
        self.assertEqual(project.facings, ())
        proof = patterns.prepare(project, "M")
        self.assertEqual(proof.facing_results, {})
        svg_text = patterns.svg(proof)
        root, groups = svg_groups(svg_text)
        self.assertEqual(len(groups), len(project.pieces))
        self.assertEqual(root.findall("s:text[@class='facing-blocked']", NS), [])


def math_dist(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


if __name__ == "__main__":
    unittest.main()

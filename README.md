# SeamGrade

SeamGrade is a desktop pattern workbench for a stage costume fitting. The included Lantern Jacket is a fictional three-piece workshop sample. All source measurements, cut contours and export dimensions are in millimetres.

## Start

Use Python 3.11 or later with Tcl/Tk 8.6. A desktop session needs a display. On Debian install `python3-tk`. The application uses the Python standard library.

```sh
python3 -B -m seamgrade
```

1. Open the supplied jacket at M. Select **Jacket side** and move the walk slider to see the same sewn distance from each paired start. The back edge runs in the reverse direction. The station table compares both waist and lower-ease marks.
2. Switch to L. The curved jacket-side pair needs review. Select **Jacket back** and **side-curve**. Change its ΔX from −48 to 0 and apply. Both side seams now walk to the same length and the two notch positions agree. S still keeps its own grade.
3. Choose **Save as…** for the edited project and **Export SVG…** for the current size. Open the saved project and select L again to continue the fitting.

The editable points include vertices and quadratic control points. Click handles on the active piece or pick a point from the list. M starts as the base, so its edit fields contain absolute coordinates. The fields for S and L contain independent offsets from the base. M edits shift the shared origin used by both non-base sizes. Pairing edits apply across all sizes. To pair a different edge, choose the sides, choose whether to reverse the second edge, set the tolerance in millimetres and apply. The tolerance applies to absolute seam length difference and each matched mark's distance difference.

The solid export line is the cutting contour, the dashed line is the sewing outline and short rust strokes indicate notches. The SVG has a 100 mm scale reference. Print at 100% on a device capable of the full sheet and measure the reference before tracing fabric. Review findings stay visible on trial sheets. Invalid cut contours block export. Allowances use mitered offsets of sampled curves and may reject geometries with a collapsed edge, crossing or an excessively sharp corner. The project format is versioned JSON with a point table, closed edge ring, notch stations, size offsets and seam pairs.

## Neck facings

Use **Neck facing…** on the main toolbar to derive a same-size facing from one selected stretch of a neck arc. Pick the source piece and neck edge, the start/end percentages measured along the graded arc, the facing width and seam allowance, the walk tolerance and the two registration mark names. The dialog stays open and non-modal, so the grading panel remains available for arc corrections.

The facing's sewing span is the exact sampled sub-arc of the current size's resolved neck edge — the same geometry the walk ruler measures — and its two marks sit at the span ends on both the facing and the source neck. A cuttable facing becomes an ordinary cut piece on the canvas and SVG (with its two notch strokes), adds two matching registration strokes to the source edge, and registers a `facing-walk-…` pairing in the Seam walk selector whose station table and slider follow the selected span.

If the inner mitered offset cannot close into one simple, cuttable strip — classically at a sharp bend whose radius is smaller than the facing width — generation reports the exact problem location: arc fraction and arc-length station from the edge start, coordinates, bend radius versus width and defect kind (`bend-too-tight`, `crossing`, `miter-too-sharp`, …). The failed attempt is drawn as a rust dashed overlay on the neck arc; the dialog table and the sheet's blocked note show the same locators. **Only that facing is withheld from cutting and export** — the rest of the project and sheet stay usable, and a genuinely invalid original piece still blocks export as before. The selection recipe (not the generated geometry) is saved in the project JSON, so after easing the neck curve in the grading panel and applying it, the facing rebuilds automatically for the working size: a previously blocked facing becomes cuttable, the walk selector and station table switch to the new facing, and the next SVG export contains it. Switching sizes rebuilds every facing with that size's own graded deltas.

## Public verification

```sh
python3 -B -m unittest discover -s tests -v
PYTHONPATH=. xvfb-run -a -s '-screen 0 1280x800x24' \
  python3 -B tests/desktop_walkthrough.py --out /tmp/seamgrade-proof
PYTHONPATH=. xvfb-run -a -s '-screen 0 1280x800x24' \
  python3 -B tests/facing_walkthrough.py --out /tmp/seamgrade-facing
```

The Tk commands require Tk, Xvfb and `xauth`. They exercise the Tk controls, substitute only the file picker responses, and write versioned projects and full-scale SVGs to the requested directories. `tests/test_facing.py` covers arc-following spans and marks, span-aware walking, localized scoped blocking, prepare/SVG integration, arc-edit recovery, per-size grading and JSON round trips without a display.

## Production workroom

Open **Workroom** from the main toolbar. Its review-size selector is independent of the pattern editor. Tape checks use the existing graded sewing geometry, and wearer comparison uses measured body dimensions against an explicit ease range. Machine-operation estimates use the actual edge and paired seam lengths.

The fabric marker fits whole physical cutting contours with conservative clearance boxes. Each roll includes its selvage and end reserves. Inspect the listed shortages before exporting a true-scale marker. The printer drawer uses actual millimetres, overlap and matching registration crosses. It can export a single printable SVG tile, a joining index, or a complete browser-printable deck. Print at actual size and confirm the physical scale before cutting.

Fabric conditioning compares measured swatches, the fabric envelope and the current marker. Wardrobe kits allocate identified cut copies to due dates and sizes. Reusable strips use unoccupied rectangles from the marker after clearance. Workroom inputs can be stored separately and reopened. They never edit the baseline seam geometry.

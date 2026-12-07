"""End-to-end Tk walkthrough for the Neck facing workflow under a display.

Drives the real Desk + FacingDialog:
  sharp scoop -> Generate -> scoped block with exact location and red overlay
  -> export blocked sheet (only the source piece + blocked note)
  -> ease the neck control in the grading panel -> facing rebuilds, the walk
     selector/stations/canvas and the exported SVG all use the new facing
  -> sharpen the arc again -> the selector falls back and the sheet blocks
     only the facing once more.

Run:
  PYTHONPATH=. xvfb-run -a -s '-screen 0 1280x800x24' \
    python3 -B tests/facing_walkthrough.py --out /tmp/seamgrade-facing
"""

import argparse
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
import xml.etree.ElementTree as ET

from seamgrade import model
from seamgrade.desk import Desk


NS = {"s": "http://www.w3.org/2000/svg"}
FACING_ID = "facing-1"


def neck_project():
    """Sharp deep scoop whose interior-side 30 mm offset degenerates."""
    points = {
        "a": (0.0, 0.0), "b": (100.0, 0.0), "c": (50.0, -200.0),
        "br": (100.0, 160.0), "bl": (0.0, 160.0),
    }
    edges = [
        model.Edge("neck", "a", "b", control="c"),
        model.Edge("right", "b", "br"),
        model.Edge("hem", "br", "bl"),
        model.Edge("left", "bl", "a"),
    ]
    piece = model.Piece(id="bodice", name="Neck bodice", points=points,
                        edges=tuple(edges), notches=(), allowance=10.0)
    return model.Project(name="Facing walk", base="M", sizes=("M",),
                         pieces={"bodice": piece}, deltas={}, matches=())


def choose(root, box, value):
    box.set(value)
    box.event_generate("<<ComboboxSelected>>")
    root.update()


def button(frame, name):
    for child in frame.winfo_children():
        if isinstance(child, ttk.Button) and child.cget("text") == name:
            return child
        found = button(child, name)
        if found is not None:
            return found
    return None


def svg_pieces(path):
    sheet = ET.parse(path).getroot()
    groups = sheet.findall("s:g", NS)
    return sheet, [group.attrib["data-piece"] for group in groups]


def red_block_polygons(app):
    return [item for item in app.canvas.find_all()
            if app.canvas.type(item) == "polygon"
            and app.canvas.itemcget(item, "outline") == "#b3261e"]


def check(directory):
    directory.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    root.geometry("1150x720")
    try:
        app = Desk(root, neck_project())
        root.update()
        assert root.winfo_ismapped() and len(app.canvas.find_all()) >= 10
        assert app.proof.facing_results == {}

        # --- Open the facing dialog and generate from the default span. ---
        toolbar_button = button(app, "Neck facing…")
        assert toolbar_button is not None
        toolbar_button.invoke()
        root.update()
        dlg = app.facing_dialog
        assert dlg is not None and dlg.winfo_exists()
        assert dlg.source_piece_box.get().endswith("· bodice")
        assert dlg.source_edge_box.get() == "neck"
        assert dlg.start_var.get() == "0" and dlg.end_var.get() == "100"
        dlg.generate_button.invoke()
        root.update()

        result = app.proof.facing_results[FACING_ID]
        assert not result.ok and result.problem.kind == "bend-too-tight"
        location = result.problem.location
        assert abs(location.fraction - 0.5) < 0.01
        assert abs(location.point[0] - 50.0) < 0.5
        assert abs(location.point[1] + 100.0) < 2.0
        assert location.radius_mm < 30.0

        rows = dlg.tree.get_children()
        assert len(rows) == 1
        values = dlg.tree.item(rows[0], "values")
        assert values[3] == "Blocked", values
        assert "f=0.500" in values[4]
        assert "(50.0,-100.0)" in values[4].replace(" ", "")
        assert "CUT BLOCKED (this facing only)" in app.status.get()
        assert red_block_polygons(app), "blocked attempt ring overlay missing"

        # --- The blocked sheet still exports the source piece + the note. ---
        blocked_svg = directory / "facing-blocked.svg"
        with patch("seamgrade.desk.filedialog.asksaveasfilename",
                   return_value=str(blocked_svg)):
            button(app, "Export SVG…").invoke()
        root.update()
        assert blocked_svg.exists()
        sheet, groups = svg_pieces(blocked_svg)
        assert groups == ["bodice"], groups
        notes = sheet.findall("s:text[@class='facing-blocked']", NS)
        assert len(notes) == 1 and "bend-too-tight" in (notes[0].text or "")

        # --- Ease the neck control in the existing grading panel. ---
        choose(root, app.piece_box, app.piece_box["values"][0])
        choose(root, app.point_box, "c")
        app.dx.set("50")
        app.dy.set("-30")
        app.point_button.invoke()
        root.update()

        result = app.proof.facing_results[FACING_ID]
        assert result.ok, result.problem.message if result.problem else "unexpected"
        selected = app.selected_match()
        assert selected is not None and selected.id == f"facing-walk-{FACING_ID}"
        assert app.match_box.get().startswith("Neck bodice · neck facing seam")
        assert app.walk_label.get().startswith("Fits"), app.walk_label.get()
        assert f"{result.span_length:.2f} mm" in app.walk_label.get()
        station_names = [app.stations.item(item, "text")
                         for item in app.stations.get_children()]
        assert station_names == ["Neck start", "Neck end"], station_names
        assert app.slider.cget("state") != "disabled"

        dlg_values = dlg.tree.item(dlg.tree.get_children()[0], "values")
        assert dlg_values[3] == "Cuttable", dlg_values
        assert "now cuttable" in dlg.detail_var.get()
        assert not red_block_polygons(app), "blocked overlay should clear"
        pair_lines = [item for item in app.canvas.find_all()
                      if app.canvas.type(item) == "line"
                      and app.canvas.itemcget(item, "fill") in ("#7b4ea3", "#137d6a")]
        assert pair_lines, "span-aware paired walk overlay missing"

        # Drag the walk ruler; the cursor readout stays in span millimetres.
        app.slider.set(result.span_length / 2)
        root.update()
        assert "mm" in app.cursor_label.cget("text")

        # --- Export the recovered sheet: facing group + two arc marks. ---
        ok_svg = directory / "facing-ok.svg"
        with patch("seamgrade.desk.filedialog.asksaveasfilename",
                   return_value=str(ok_svg)):
            button(app, "Export SVG…").invoke()
        root.update()
        sheet2, groups2 = svg_pieces(ok_svg)
        assert set(groups2) == {"bodice", FACING_ID}, groups2
        assert sheet2.findall("s:text[@class='facing-blocked']", NS) == []
        facing_group = sheet2.find(f"s:g[@data-piece='{FACING_ID}']", NS)
        mark_names = [node.attrib.get("data-name")
                      for node in facing_group.findall("s:polyline[@class='notch']", NS)]
        assert mark_names == ["Neck start", "Neck end"], mark_names
        source_group = sheet2.find("s:g[@data-piece='bodice']", NS)
        source_marks = [node.attrib.get("data-name")
                        for node in source_group.findall("s:polyline[@class='notch']", NS)]
        assert source_marks == ["Neck start", "Neck end"], source_marks

        # --- Sharpen the arc again: live re-block, selector safely resets. ---
        app.dy.set("-200")
        app.point_button.invoke()
        root.update()
        assert not app.proof.facing_results[FACING_ID].ok
        assert app.selected_match() is None
        assert "CUT BLOCKED (this facing only)" in app.status.get()
        assert red_block_polygons(app)

        reblocked_svg = directory / "facing-reblocked.svg"
        with patch("seamgrade.desk.filedialog.asksaveasfilename",
                   return_value=str(reblocked_svg)):
            button(app, "Export SVG…").invoke()
        root.update()
        _, groups3 = svg_pieces(reblocked_svg)
        assert groups3 == ["bodice"], groups3
        sheet3 = ET.parse(reblocked_svg).getroot()
        assert len(sheet3.findall("s:text[@class='facing-blocked']", NS)) == 1

        # --- Reopening the toolbar button focuses the existing dialog. ---
        dlg.refresh()
        root.update()
        button(app, "Neck facing…").invoke()
        root.update()
        assert app.facing_dialog is dlg and dlg.winfo_exists()
        dlg.destroy()
        root.update()

        print(f"Tk {root.tk.call('info', 'patchlevel')} canvas={len(app.canvas.find_all())}")
        print("blocked@f=0.500 (50,-100) -> ease arc -> facing walk Fits + sheet uses "
              "facing -> re-sharpen -> scoped block again")
        print(f"Sheets: {blocked_svg.name}, {ok_svg.name}, {reblocked_svg.name} "
              f"in {directory}")
    finally:
        root.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    check(parser.parse_args().out)

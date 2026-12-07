"""Tk dialog for generating same-size neckline facings from a selected arc."""

import tkinter as tk
from tkinter import ttk

from seamgrade import facing


class FacingDialog(tk.Toplevel):
    """Pick a neck segment and build/monitor its derived facing.

    The facing specification is stored on the project, so the desk's size
    proofs rebuild it whenever the graded neck arc changes.  A bad arc blocks
    only that facing; the dialog keeps the localized reason visible.
    """

    def __init__(self, desk):
        super().__init__(desk.root)
        self.desk = desk
        self.title("Neck facing · SeamGrade")
        self.geometry("760x560")
        self.minsize(680, 460)
        self.transient(desk.root)
        self._announced = set()
        self._build()
        self.refresh()

    def _build(self):
        pad = {"padx": 10, "pady": 3}
        intro = ttk.Label(
            self, wraplength=720,
            text="Choose a neck edge and a span (percent of its arc length). "
                 "The facing sewing span and both alignment marks follow the original "
                 "graded arc at the current size. If the inner offset cannot form one "
                 "cuttable strip, the problem position is reported and only this facing "
                 "is blocked; ease the neck arc in the grading panel and the facing "
                 "rebuilds here, in the walk ruler and on the sheet.")
        intro.pack(anchor="w", **pad)

        form = ttk.Frame(self)
        form.pack(fill="x", padx=10)

        ttk.Label(form, text="Source piece").grid(row=0, column=0, sticky="w", pady=2)
        self.source_piece_box = ttk.Combobox(form, state="readonly", width=34)
        self.source_piece_box.grid(row=0, column=1, sticky="w", padx=(6, 14), pady=2)
        self.source_piece_box.bind("<<ComboboxSelected>>", self._piece_changed)

        ttk.Label(form, text="Neck edge").grid(row=0, column=2, sticky="w", pady=2)
        self.source_edge_box = ttk.Combobox(form, state="readonly", width=26)
        self.source_edge_box.grid(row=0, column=3, sticky="w", padx=6, pady=2)

        self.start_var = tk.StringVar(value="0")
        self.end_var = tk.StringVar(value="100")
        self.width_var = tk.StringVar(value="30")
        self.allowance_var = tk.StringVar(value="10")
        self.tol_var = tk.StringVar(value="1")
        self.mark_a_var = tk.StringVar(value="Neck start")
        self.mark_b_var = tk.StringVar(value="Neck end")
        self.inward_var = tk.BooleanVar(value=True)

        fields = (
            ("Start %", self.start_var, 7),
            ("End %", self.end_var, 7),
            ("Width mm", self.width_var, 8),
            ("Allowance", self.allowance_var, 8),
            ("Walk tol mm", self.tol_var, 6),
        )
        for column, (title, variable, width) in enumerate(fields):
            form.columnconfigure(column, weight=1)
            ttk.Label(form, text=title).grid(row=1, column=column, sticky="w",
                                            padx=(0, 8), pady=(8, 0))
            ttk.Entry(form, textvariable=variable, width=width).grid(
                row=2, column=column, sticky="ew", padx=(0, 8))
        ttk.Label(form, text="Mark A name").grid(row=3, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(form, textvariable=self.mark_a_var, width=18).grid(
            row=4, column=0, sticky="w")
        ttk.Label(form, text="Mark B name").grid(row=3, column=1, sticky="w", pady=(8, 0))
        ttk.Entry(form, textvariable=self.mark_b_var, width=18).grid(
            row=4, column=1, sticky="w")
        ttk.Checkbutton(form, text="Offset toward piece interior (inside neck)",
                        variable=self.inward_var).grid(row=4, column=2, columnspan=3,
                                                        sticky="w", padx=6)

        buttons = ttk.Frame(self)
        buttons.pack(fill="x", padx=10, pady=8)
        self.generate_button = ttk.Button(buttons, text="Generate facing",
                                          command=self.generate)
        self.generate_button.pack(side="left")
        ttk.Button(buttons, text="Refresh", command=self.refresh).pack(side="left", padx=6)
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right")

        self.detail_var = tk.StringVar(value="")
        self.detail = ttk.Label(self, textvariable=self.detail_var, wraplength=720,
                                foreground="#8d402d", justify="left")
        self.detail.pack(anchor="w", padx=10)

        table_frame = ttk.Frame(self)
        table_frame.pack(fill="both", expand=True, padx=10, pady=(6, 10))
        columns = ("source", "span", "width", "state", "place")
        self.tree = ttk.Treeview(table_frame, columns=columns, height=8)
        self.tree.heading("#0", text="Facing")
        self.tree.column("#0", width=190, minwidth=140)
        for key, title, width, anchor in (
                ("source", "Source", 130, "w"),
                ("span", "Span mm", 80, "e"),
                ("width", "Width mm", 80, "e"),
                ("state", "Status", 90, "w"),
                ("place", "Problem location / notes", 300, "w")):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor=anchor, minwidth=60)
        self.tree.tag_configure("blocked", foreground="#8d402d")
        self.tree.tag_configure("ok", foreground="#1f6b43")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self._populate_pieces()

    def _populate_pieces(self):
        project = self.desk.project
        self.piece_ids = tuple(project.pieces)
        self.source_piece_box["values"] = [
            f"{project.pieces[key].name} · {key}" for key in self.piece_ids]
        preferred = next((key for key in self.piece_ids if key in ("back", "bodice")),
                         self.piece_ids[0] if self.piece_ids else None)
        if preferred is not None:
            self.source_piece_box.current(self.piece_ids.index(preferred))
        self._piece_changed()

    def _selected_piece(self):
        index = self.source_piece_box.current()
        if 0 <= index < len(self.piece_ids):
            return self.piece_ids[index]
        return self.piece_ids[0] if self.piece_ids else None

    def _piece_changed(self, event=None):
        piece_id = self._selected_piece()
        if piece_id is None:
            self.source_edge_box["values"] = []
            return
        edge_ids = tuple(edge.id for edge in self.desk.project.pieces[piece_id].edges)
        self.edge_ids = edge_ids
        self.source_edge_box["values"] = edge_ids
        preferred = next((edge for edge in edge_ids if edge in ("top", "neck")),
                         edge_ids[0] if edge_ids else None)
        if preferred is not None:
            self.source_edge_box.current(edge_ids.index(preferred))

    def generate(self):
        try:
            piece_id = self._selected_piece()
            edge_index = self.source_edge_box.current()
            if piece_id is None or not (0 <= edge_index < len(getattr(self, "edge_ids", ()))):
                raise ValueError("Choose a source piece and neck edge")
            edge_id = self.edge_ids[edge_index]
            start = float(self.start_var.get()) / 100.0
            end = float(self.end_var.get()) / 100.0
            spec = facing.make_spec(
                self.desk.project, piece=piece_id, edge=edge_id, start=start, end=end,
                width=float(self.width_var.get()),
                allowance=float(self.allowance_var.get()),
                tolerance=float(self.tol_var.get()),
                inward=bool(self.inward_var.get()),
                mark_start=self.mark_a_var.get().strip() or "Neck start",
                mark_end=self.mark_b_var.get().strip() or "Neck end")
        except (ValueError, tk.TclError) as exc:
            self.detail_var.set(f"Cannot generate facing: {exc}")
            return
        self.desk.add_facing_spec(spec)
        result = self.desk.proof.facing_results.get(spec.id) if self.desk.proof else None
        self.refresh()
        if result is not None:
            if result.ok:
                self.detail_var.set(
                    f"Added {spec.name} for size {result.size}: span {result.span_length:.1f} mm "
                    f"with two arc-following alignment marks; the seam walk and SVG sheet now "
                    f"use it (walk {'Fits' if result.walk.fits else 'Review'}).")
                self._announced.add(spec.id)
            elif result.problem is not None:
                self.detail_var.set("BLOCKED this facing only — " + result.problem.message)

    def refresh(self):
        if not self.winfo_exists():
            return
        project = self.desk.project
        proof = self.desk.proof
        for child in self.tree.get_children():
            self.tree.delete(child)
        newly_ok = []
        for spec in project.facings:
            result = proof.facing_results.get(spec.id) if proof else None
            if result is None:
                state, place, tag = "Pending", "", ""
                span = ""
            elif result.ok:
                state = "Cuttable" if result.walk and result.walk.fits else "Review"
                place = (f"walk Δ {result.walk.difference:+.2f} mm" if result.walk else "")
                tag = "ok"
                span = f"{result.span_length:.1f}"
                if spec.id not in self._announced:
                    newly_ok.append(spec)
            else:
                state = "Blocked"
                loc = result.problem.location if result.problem else None
                if loc is not None:
                    place = (f"f={loc.fraction:.3f} s={loc.distance_mm:.1f}mm "
                             f"({loc.point[0]:.1f},{loc.point[1]:.1f}) {loc.kind}")
                else:
                    place = "geometry rejected"
                tag = "blocked"
                span = f"{result.span_length:.1f}"
            self.tree.insert(
                "", "end", text=f"{spec.name} · {spec.id}",
                values=(f"{spec.piece}/{spec.edge}", span, f"{spec.width:g}",
                        state, place), tags=(tag,))
        # When a previously blocked specification becomes usable after an arc
        # edit, hand the new facing straight to the existing walk ruler.
        for spec in newly_ok:
            self._announced.add(spec.id)
            match_id = f"facing-walk-{spec.id}"
            self.desk.refresh_matches(select=match_id)
            self.detail_var.set(
                f"{spec.name} is now cuttable after the neck-arc edit; the walk ruler "
                f"and pattern sheet use the new facing.")
        if not project.facings:
            self.detail_var.set("No facings yet — choose a neck segment and generate one.")

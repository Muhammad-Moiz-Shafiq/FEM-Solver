"""
commands.py - turns one typed line into a call on the model / solver / plot.

    N,1,0,0        ->  model.n(1, 0, 0)
    SOLVE          ->  solver.solve(model)
    PLDISP         ->  plotter.draw_displacement()

Rules (APDL style):
  * one command per line, arguments separated by commas
  * '!' starts a comment
  * command names and labels are not case sensitive
  * an empty field (N,5,,2) means "use the default" (0 for coordinates)

Every command is listed in COMMANDS with its syntax, a one-line description
and an example. HELP, the Tab completion and the hint line in main.py all
read from that table, so a new command only has to be added once.
"""

import os
import time
from dataclasses import dataclass, field

from rich import box
from rich.console import Console
from rich.table import Table

from fem.elements import LIBRARY, LINE_ELEMENTS, PLANE_ELEMENTS
from fem import checks
from fem.mesh import rect_mesh
from fem.supports import SUPPORT_TYPES, apply_support, support_name
from fem.model import DOF_LABELS, FORCE_TO_DOF, Model
from fem.solver import SolveError, solve


class CommandError(Exception):
    """Bad command or arguments; the message is shown to the user."""


@dataclass
class Spec:
    syntax: str
    description: str
    example: str = ""
    options: list = field(default_factory=list)   # words offered by Tab


ELEMENT_NAMES = list(LIBRARY)
D_LABELS = list(DOF_LABELS) + ["ALL"]
F_LABELS = list(FORCE_TO_DOF)

COMMANDS = {
    # --- preprocessing
    "N":       Spec("N, id, x, y", "create (or move) a node", "N,1,0,0"),
    "E":       Spec("E, n1, n2, ...", "create an element with the active TYPE, MAT, REAL", "E,1,2"),
    "ET":      Spec("ET, id, name", "define element type: ROD, BEAM, CST, Q4", "ET,1,Q4", ELEMENT_NAMES),
    "MP":      Spec("MP, label, mat, value", "material property: EX, PRXY, DENS", "MP,EX,1,70e9",
                    ["EX", "PRXY", "DENS"]),
    "R":       Spec("R, id, v1, v2, ...", "real constants. ROD: AREA.  BEAM: AREA, IZZ, HEIGHT.  "
                    "CST/Q4: THK", "R,1,1e-4"),
    "TYPE":    Spec("TYPE, id", "element type for the next E commands", "TYPE,2"),
    "MAT":     Spec("MAT, id", "material for the next E commands", "MAT,1"),
    "REAL":    Spec("REAL, id", "real constant set for the next E commands", "REAL,2"),
    "RECTMESH": Spec("RECTMESH, x1, x2, y1, y2, nx, ny", "mesh a rectangle with the active TYPE "
                     "(Q4, or CST = 2 per cell)", "RECTMESH,0,10,0,2,20,4"),
    "NSEL":    Spec("NSEL, type, item, comp, vmin, vmax", "select nodes. type S/R/A/ALL/NONE, "
                    "item LOC (X|Y) or NODE", "NSEL,S,LOC,X,0", ["S", "R", "A", "ALL", "NONE",
                                                              "LOC", "NODE", "X", "Y"]),
    "D":       Spec("D, node, label, value", "prescribe displacement: UX, UY, ROTZ, ALL "
                    "(node = ALL for the selected nodes)", "D,1,ALL,0", D_LABELS),
    "F":       Spec("F, node, label, value", "nodal force FX, FY or moment MZ "
                    "(node = ALL for the selected nodes)", "F,2,FY,-1000", F_LABELS),
    "SUPPORT": Spec("SUPPORT, node, type, ...", "named support: FIXED, PIN, ROLLER, ROLLERY, "
                    "SLIDERX, SLIDERY, INCLINED,angle, SPRING,dof,k, FREE (node = ALL for "
                    "selected). SUPPORT alone lists the types", "SUPPORT,1,PIN",
                    list(SUPPORT_TYPES) + ["UX", "UY", "ROTZ"]),
    "BEAMLOAD": Spec("BEAMLOAD, elem, dir, q_i, q_j", "distributed load on a BEAM, force/length, "
                     "linear q_i -> q_j (uniform if q_j blank). dir LY (perpendicular), LX "
                     "(axial), GX, GY (global). elem = ALL for every beam",
                     "BEAMLOAD,ALL,GY,-500", ["LY", "LX", "GX", "GY", "ALL"]),
    "BLDELE":  Spec("BLDELE, elem", "delete distributed loads on a beam (elem = ALL for all)",
                    "BLDELE,ALL", ["ALL"]),
    "SF":      Spec("SF, ALL, PRES, value", "pressure on free edges of CST/Q4 whose nodes are "
                    "selected (+ pushes in). value 0 removes", "SF,ALL,PRES,10", ["ALL", "PRES"]),
    "ACEL":    Spec("ACEL, ax, ay", "acceleration of the model; gravity down = ACEL,0,9.81 "
                    "(as ANSYS). Needs MP,DENS", "ACEL,0,9.81"),
    "DDELE":   Spec("DDELE, node, label", "delete a displacement constraint", "DDELE,1,UY", D_LABELS),
    "FDELE":   Spec("FDELE, node, label", "delete a nodal load", "FDELE,2,FY", F_LABELS + ["ALL"]),
    "NDELE":   Spec("NDELE, id", "delete a node (not used by any element)", "NDELE,5"),
    "EDELE":   Spec("EDELE, id", "delete an element", "EDELE,3"),
    # --- solution
    "CHECK":   Spec("CHECK", "verify the model: inputs, geometry, supports, mechanisms "
                    "(SOLVE runs this too)", "CHECK"),
    "SOLVE":   Spec("SOLVE", "check the model, assemble K, apply constraints, solve", "SOLVE"),
    # --- listing
    "NLIST":   Spec("NLIST", "list nodes", "NLIST"),
    "ELIST":   Spec("ELIST", "list elements", "ELIST"),
    "DLIST":   Spec("DLIST", "list supports and displacement constraints", "DLIST"),
    "FLIST":   Spec("FLIST", "list all loads: nodal, distributed, pressure, gravity", "FLIST"),
    "PRDISP":  Spec("PRDISP", "print nodal displacements", "PRDISP"),
    "PRRSOL":  Spec("PRRSOL", "print reaction forces", "PRRSOL"),
    "PRESOL":  Spec("PRESOL", "print element forces and stresses", "PRESOL"),
    "PRNSOL":  Spec("PRNSOL, U|S", "nodal displacements (U) or averaged nodal stresses (S)",
                    "PRNSOL,S", ["U", "S"]),
    # --- plotting
    "EPLOT":   Spec("EPLOT", "plot the model: nodes, elements, supports, loads", "EPLOT"),
    "PLDISP":  Spec("PLDISP, scale", "plot deformed shape (scale optional, auto if blank)", "PLDISP"),
    "PLSTRESS": Spec("PLSTRESS, comp", "stress plot. comp SEQV (default), SX, SY, SXY, S1, S2; "
                     "lines: axial", "PLSTRESS,SX", ["SEQV", "SX", "SY", "SXY", "S1", "S2"]),
    "/SHOW":   Spec("/SHOW, ON|OFF", "turn the live plot window on or off", "/SHOW,OFF", ["ON", "OFF"]),
    # --- session
    "/INPUT":  Spec("/INPUT, file", "run commands from a file", "/INPUT,truss.inp"),
    "/PREP7":  Spec("/PREP7", "enter preprocessor (prompt label only)", "/PREP7"),
    "/SOLU":   Spec("/SOLU", "enter solution processor (prompt label only)", "/SOLU"),
    "/POST1":  Spec("/POST1", "enter postprocessor (prompt label only)", "/POST1"),
    "FINISH":  Spec("FINISH", "leave the current processor", "FINISH"),
    "/CLEAR":  Spec("/CLEAR", "delete the whole model", "/CLEAR"),
    "HELP":    Spec("HELP, command", "list commands, or show one command's syntax", "HELP,D"),
    "EXIT":    Spec("EXIT", "quit the program", "EXIT"),
}
COMMANDS["HELP"].options = list(COMMANDS)

# Same command under another name.
ALIASES = {"/EXIT": "EXIT", "QUIT": "EXIT", "/EOF": "EXIT"}


def split_line(line):
    """'F, 2, fy, -1000  ! load' -> ('F', ['2', 'fy', '-1000']).
    Returns (None, []) for an empty or comment-only line."""
    line = line.split("!", 1)[0].strip()
    if not line:
        return None, []
    fields = [f.strip() for f in line.split(",")]
    name = fields[0].upper()
    return ALIASES.get(name, name), fields[1:]


def fmt(value):
    """One number format for every table."""
    return f"{value: .5e}"


class CommandProcessor:
    """Keeps the session state (model, current processor, plot) and runs
    commands one line at a time."""

    def __init__(self, model=None, console=None, plotter=None):
        self.model = model if model is not None else Model()
        self.console = console if console is not None else Console()
        self.plotter = plotter
        self.processor = "PREP"            # PREP / SOLU / POST, shown in the prompt
        self.running = True
        self._file_stack = []              # files being read by /INPUT (nesting)

    # ------------------------------------------------------------ messages
    def ok(self, text):
        self.console.print(f"[green]✓[/green] {text}")

    def warn(self, text):
        self.console.print(f"[yellow]⚠ {text}[/yellow]")

    def error(self, text):
        self.console.print(f"[red]✗ {text}[/red]")

    # ------------------------------------------------------------- running
    def execute(self, line):
        """Run one line. Returns True if it worked (or was blank)."""
        name, args = split_line(line)
        if name is None:
            return True
        handler = getattr(self, "cmd_" + name.lstrip("/").upper(), None)
        if name not in COMMANDS or handler is None:
            self.error(f"Unknown command '{name}'. Type HELP for the list.")
            return False
        try:
            handler(args)
            return True
        except (CommandError, SolveError, ValueError) as exc:
            self.error(str(exc))
            self.console.print(f"  [dim]syntax:[/dim] {COMMANDS[name].syntax}"
                               f"    [dim]e.g.[/dim] {COMMANDS[name].example}")
            return False

    def run_file(self, path):
        """/INPUT: run every line of a file; stop at the first error."""
        base = os.path.dirname(self._file_stack[-1]) if self._file_stack else os.getcwd()
        candidates = [path, os.path.join(base, path)]
        found = next((p for p in candidates if os.path.isfile(p)), None)
        if found is None:
            raise CommandError(f"File not found: {path}")
        found = os.path.abspath(found)
        if found in self._file_stack:
            raise CommandError(f"{path} reads itself through /INPUT (endless loop).")

        self._file_stack.append(found)
        try:
            with open(found, encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, 1):
                    if not self.running:
                        break
                    if not self.execute(line):
                        raise CommandError(f"Stopped at {os.path.basename(found)} line {lineno}: "
                                           f"{line.strip()}")
        finally:
            self._file_stack.pop()

    # ------------------------------------------------------- arg helpers
    @staticmethod
    def _arg(args, i, what, kind=float, default=None):
        """Argument i converted to kind. Blank -> default (error if None)."""
        if i >= len(args) or args[i] == "":
            if default is None:
                raise CommandError(f"Missing {what}.")
            return default
        try:
            return kind(args[i])
        except ValueError:
            raise CommandError(f"{what} must be a number, got '{args[i]}'.") from None

    @staticmethod
    def _label(args, i, what, allowed):
        if i >= len(args) or not args[i]:
            raise CommandError(f"Missing {what} ({', '.join(allowed)}).")
        lab = args[i].upper()
        if lab not in allowed:
            raise CommandError(f"{what} must be one of {', '.join(allowed)}, got '{args[i]}'.")
        return lab

    def _changed(self):
        """Model changed: redraw the live plot."""
        if self.plotter is not None:
            self.plotter.draw_model()

    def _need_results(self):
        if self.model.results is None:
            raise CommandError("No results yet (or the model changed). Run SOLVE first.")
        return self.model.results

    def _table(self, title, *columns):
        t = Table(title=title, box=box.ROUNDED, title_style="bold", header_style="bold cyan")
        for c in columns:
            t.add_column(c, justify="right")
        return t

    # ------------------------------------------------------ preprocessing
    def cmd_N(self, args):
        nid = self._arg(args, 0, "node id", int)
        x = self._arg(args, 1, "x", default=0.0)
        y = self._arg(args, 2, "y", default=0.0)
        self.model.n(nid, x, y)
        self.ok(f"Node {nid} at ({x:g}, {y:g})")
        self._changed()

    def cmd_E(self, args):
        nodes = [self._arg(args, i, f"node {i + 1}", int) for i in range(len(args)) if args[i]]
        if not nodes:
            raise CommandError("Missing node numbers.")
        eid = self.model.e(*nodes)
        name = self.model.element_types[self.model.active["TYPE"]]
        self.ok(f"Element {eid} ({name}) on nodes {', '.join(map(str, nodes))}")
        self._changed()

    def cmd_ET(self, args):
        tid = self._arg(args, 0, "type id", int)
        name = self._label(args, 1, "element name", ELEMENT_NAMES)
        self.model.et(tid, name)
        self.ok(f"Element type {tid} = {name}")

    def cmd_MP(self, args):
        lab = self._label(args, 0, "property", ["EX", "PRXY", "DENS"])
        mid = self._arg(args, 1, "material id", int)
        val = self._arg(args, 2, "value")
        self.model.mp(lab, mid, val)
        self.ok(f"Material {mid}: {lab} = {val:g}")

    def cmd_R(self, args):
        rid = self._arg(args, 0, "real constant id", int)
        vals = [self._arg(args, i, f"value {i}") for i in range(1, len(args)) if args[i]]
        if not vals:
            raise CommandError("Give at least one value (ROD: AREA).")
        self.model.r(rid, *vals)
        self.ok(f"Real set {rid} = {', '.join(f'{v:g}' for v in vals)}")

    def cmd_TYPE(self, args):
        self.model.type(self._arg(args, 0, "type id", int))
        self.ok(f"Active TYPE = {self.model.active['TYPE']}")

    def cmd_MAT(self, args):
        self.model.mat(self._arg(args, 0, "material id", int))
        self.ok(f"Active MAT = {self.model.active['MAT']}")

    def cmd_REAL(self, args):
        self.model.real(self._arg(args, 0, "real constant id", int))
        self.ok(f"Active REAL = {self.model.active['REAL']}")

    def _node_list(self, args):
        """First argument: a node id, or ALL for every node."""
        if args and args[0].upper() == "ALL":
            nodes = self.model.selected_nodes()
            if not nodes:
                raise CommandError("No nodes selected (see NSEL).")
            return nodes
        return [self._arg(args, 0, "node id", int)]

    def cmd_D(self, args):
        nodes = self._node_list(args)
        lab = self._label(args, 1, "DOF label", D_LABELS)
        val = self._arg(args, 2, "value", default=0.0)
        for nid in nodes:
            self.model.d(nid, lab, val)
        where = f"{len(nodes)} nodes" if len(nodes) > 1 else f"node {nodes[0]}"
        self.ok(f"{lab} = {val:g} at {where}")
        self._changed()

    def cmd_F(self, args):
        nodes = self._node_list(args)
        lab = self._label(args, 1, "load label", F_LABELS)
        val = self._arg(args, 2, "value")
        for nid in nodes:
            self.model.f(nid, lab, val)
        where = f"{len(nodes)} nodes" if len(nodes) > 1 else f"node {nodes[0]}"
        self.ok(f"{lab} = {val:g} at {where}")
        self._changed()

    def cmd_DDELE(self, args):
        nodes = self._node_list(args)
        lab = self._label(args, 1, "DOF label", D_LABELS)
        labels = DOF_LABELS if lab == "ALL" else (lab,)
        removed = 0
        for nid in nodes:
            for l in labels:
                removed += self.model.constraints.pop((nid, l), None) is not None
        self.model.results = None
        self.ok(f"Deleted {removed} constraint(s)")
        self._changed()

    def cmd_FDELE(self, args):
        nodes = self._node_list(args)
        lab = self._label(args, 1, "load label", F_LABELS + ["ALL"])
        dofs = list(FORCE_TO_DOF.values()) if lab == "ALL" else [FORCE_TO_DOF[lab]]
        removed = 0
        for nid in nodes:
            for dof in dofs:
                removed += self.model.loads.pop((nid, dof), None) is not None
        self.model.results = None
        self.ok(f"Deleted {removed} load(s)")
        self._changed()

    def cmd_NDELE(self, args):
        nid = self._arg(args, 0, "node id", int)
        if nid not in self.model.nodes:
            raise CommandError(f"Node {nid} does not exist.")
        users = [eid for eid, el in self.model.elements.items() if nid in el["nodes"]]
        if users:
            raise CommandError(f"Node {nid} is used by element(s) {users}; delete them first.")
        del self.model.nodes[nid]
        self.model.constraints = {k: v for k, v in self.model.constraints.items() if k[0] != nid}
        self.model.springs = {k: v for k, v in self.model.springs.items() if k[0] != nid}
        self.model.inclined.pop(nid, None)
        self.model.loads = {k: v for k, v in self.model.loads.items() if k[0] != nid}
        self.model.results = None
        self.ok(f"Deleted node {nid}")
        self._changed()

    def cmd_EDELE(self, args):
        eid = self._arg(args, 0, "element id", int)
        if self.model.elements.pop(eid, None) is None:
            raise CommandError(f"Element {eid} does not exist.")
        self.model.beam_loads.pop(eid, None)
        self.model.edge_pressures = {k: v for k, v in self.model.edge_pressures.items()
                                     if k[0] != eid}
        self.model.results = None
        self.ok(f"Deleted element {eid}")
        self._changed()

    # -------------------------------------------------- supports and loads
    def cmd_SUPPORT(self, args):
        if not args or not args[0]:
            t = Table(title="SUPPORT TYPES", box=box.ROUNDED, header_style="bold cyan")
            for c in ("type", "blocks", "reactions", "use"):
                t.add_column(c)
            for name, (dofs, reactions, desc) in SUPPORT_TYPES.items():
                t.add_row(name, ", ".join(dofs) or "-", reactions, desc)
            self.console.print(t)
            self.console.print("  [dim]2D needs >= 3 reactions, not all parallel or through one "
                               "point. PIN+ROLLER = simply supported, FIXED = cantilever.[/dim]")
            return
        nodes = self._node_list(args)
        kind = self._label(args, 1, "support type", list(SUPPORT_TYPES))
        extra = args[2:]
        if kind == "INCLINED":
            extra = [self._arg(args, 2, "angle (deg)", default=0.0)]
        elif kind == "SPRING":
            extra = [self._label(args, 2, "spring DOF", list(DOF_LABELS)),
                     self._arg(args, 3, "stiffness k")]
        for nid in nodes:
            text = apply_support(self.model, nid, kind, *extra)
        where = f"{len(nodes)} nodes" if len(nodes) > 1 else f"node {nodes[0]}"
        self.ok(f"{kind} at {where}: {text}")
        self._changed()

    def _beam_ids(self, arg):
        if arg.upper() == "ALL":
            ids = [eid for eid, el in self.model.elements.items()
                   if self.model.element_types[el["type"]] == "BEAM"]
            if not ids:
                raise CommandError("There are no BEAM elements.")
            return ids
        return [self._arg([arg], 0, "element id", int)]

    def cmd_BEAMLOAD(self, args):
        if not args or not args[0]:
            raise CommandError("Missing element id (or ALL).")
        elems = self._beam_ids(args[0])
        direction = self._label(args, 1, "direction", ["LY", "LX", "GX", "GY"])
        q_i = self._arg(args, 2, "q_i")
        q_j = self._arg(args, 3, "q_j", default=q_i)
        for eid in elems:
            self.model.beamload(eid, direction, q_i, q_j)
        shape = f"{q_i:g}" if q_i == q_j else f"{q_i:g} -> {q_j:g}"
        where = f"{len(elems)} beams" if len(elems) > 1 else f"element {elems[0]}"
        self.ok(f"{direction} load {shape} per length on {where}")
        self._changed()

    def cmd_BLDELE(self, args):
        if not args or not args[0]:
            raise CommandError("Missing element id (or ALL).")
        if args[0].upper() == "ALL":
            self.model.beam_loads.clear()
        else:
            self.model.beam_loads.pop(self._arg(args, 0, "element id", int), None)
        self.model.results = None
        self.ok("Distributed beam load(s) deleted")
        self._changed()

    def cmd_SF(self, args):
        if not args or args[0].upper() != "ALL":
            raise CommandError("Use SF,ALL,PRES,value on the selected nodes (NSEL first).")
        self._label(args, 1, "load label", ["PRES"])
        value = self._arg(args, 2, "pressure")
        n = self.model.sf_pressure(value)
        self.ok(f"Pressure {value:g} on {n} edge(s)" if value else f"Pressure removed from {n} edge(s)")
        self._changed()

    def cmd_ACEL(self, args):
        ax = self._arg(args, 0, "ax", default=0.0)
        ay = self._arg(args, 1, "ay", default=0.0)
        self.model.set_acel(ax, ay)
        self.ok(f"Acceleration ({ax:g}, {ay:g}) -> body force = -density x ({ax:g}, {ay:g})")

    def cmd_RECTMESH(self, args):
        x1, x2, y1, y2 = (self._arg(args, i, w) for i, w in enumerate(["x1", "x2", "y1", "y2"]))
        nx = self._arg(args, 4, "nx", int)
        ny = self._arg(args, 5, "ny", int)
        new_nodes, elems = rect_mesh(self.model, x1, x2, y1, y2, nx, ny)
        name = self.model.element_types[self.model.active["TYPE"]]
        self.ok(f"Meshed {len(elems)} {name} elements ({elems[0]}-{elems[-1]}), "
                f"{new_nodes} new nodes")
        self._changed()

    def cmd_NSEL(self, args):
        mode = self._label(args, 0, "type", ["S", "R", "A", "ALL", "NONE"])
        item = args[1].upper() if len(args) > 1 else ""
        comp = args[2] if len(args) > 2 else ""
        vmin = self._arg(args, 3, "vmin") if mode not in ("ALL", "NONE") else None
        vmax = self._arg(args, 4, "vmax", default=vmin) if vmin is not None else None
        nodes = self.model.nsel(mode, item, comp, vmin, vmax)
        shown = ", ".join(map(str, nodes[:12])) + (" ..." if len(nodes) > 12 else "")
        self.ok(f"{len(nodes)} node(s) selected" + (f": {shown}" if nodes else ""))
        if not nodes:
            self.warn("Nothing selected: D,ALL and F,ALL will fail until you NSEL again.")

    # ----------------------------------------------------------- solution
    def print_issues(self, issues, show_info=False):
        colour = {"ERROR": "red", "WARNING": "yellow", "INFO": "cyan"}
        mark = {"ERROR": "✗", "WARNING": "⚠", "INFO": "i"}
        for i in issues:
            if i.level == "INFO" and not show_info:
                continue
            c = colour[i.level]
            self.console.print(f"[{c}]{mark[i.level]} {i.level} [{i.code}][/{c}] {i.message}")
            if i.hint:
                self.console.print(f"    [dim]→ {i.hint}[/dim]")

    def cmd_CHECK(self, args):
        with self.console.status("[cyan]Checking model...", spinner="dots"):
            issues = checks.check_model(self.model)
        self.print_issues(issues, show_info=True)
        n_err = sum(i.level == "ERROR" for i in issues)
        n_warn = sum(i.level == "WARNING" for i in issues)
        if n_err:
            self.error(f"{n_err} error(s), {n_warn} warning(s): the model cannot be solved.")
        else:
            self.ok(f"Model OK ({n_warn} warning(s)).")

    def cmd_SOLVE(self, args):
        self.processor = "SOLU"
        start = time.perf_counter()
        with self.console.status("[cyan]Checking model...", spinner="dots"):
            issues = checks.check_model(self.model)
        self.print_issues(issues)
        if checks.has_errors(issues):
            self.processor = "PREP"
            raise CommandError("Model check failed: fix the errors above (CHECK shows details).")
        with self.console.status("[cyan]Solving...", spinner="dots"):
            res = solve(self.model)
        dt = time.perf_counter() - start
        for w in res["warnings"]:
            if "DENS" not in w:                  # already reported by the check
                self.warn(w)
        self.print_issues(checks.check_results(self.model, res))
        self.ok(f"Solved {len(res['dof_map']):,} DOF in {dt:.3f} s")
        self.processor = "POST"
        if self.plotter is not None:
            self.plotter.draw_displacement()

    # ------------------------------------------------------------ listing
    def cmd_NLIST(self, args):
        t = self._table(f"NODES ({len(self.model.nodes)})", "node", "x", "y")
        for nid, (x, y) in sorted(self.model.nodes.items()):
            t.add_row(str(nid), fmt(x), fmt(y))
        self.console.print(t)

    def cmd_ELIST(self, args):
        t = self._table(f"ELEMENTS ({len(self.model.elements)})", "elem", "type", "mat", "real", "nodes")
        for eid, el in sorted(self.model.elements.items()):
            name = self.model.element_types.get(el["type"], "?")
            t.add_row(str(eid), f"{el['type']} {name}", str(el["mat"]), str(el["real"]),
                      " ".join(map(str, el["nodes"])))
        self.console.print(t)

    def cmd_DLIST(self, args):
        m = self.model
        nodes = sorted({n for n, _ in m.constraints} | {n for n, _ in m.springs} | set(m.inclined))
        t = self._table("SUPPORTS", "node", "support", "UX", "UY", "ROTZ", "springs / angle")
        for nid in nodes:
            vals = [fmt(m.constraints[(nid, l)]) if (nid, l) in m.constraints else "free"
                    for l in DOF_LABELS]
            extra = ", ".join(f"k_{l}={m.springs[(nid, l)]:g}" for l in DOF_LABELS
                              if (nid, l) in m.springs)
            if nid in m.inclined:
                vals[:2] = ["normal", "fixed"]
                extra = f"surface at {m.inclined[nid]:g} deg"
            t.add_row(str(nid), support_name(m, nid) or "-", *vals, extra or "")
        self.console.print(t)

    def cmd_FLIST(self, args):
        dof_to_force = {v: k for k, v in FORCE_TO_DOF.items()}
        t = self._table("LOADS", "node", "label", "value")
        for (nid, dof), v in sorted(self.model.loads.items()):
            t.add_row(str(nid), dof_to_force[dof], fmt(v))
        self.console.print(t)
        m = self.model
        if m.beam_loads:
            t = self._table("BEAM DISTRIBUTED LOADS (force/length)", "elem", "dir", "q_i", "q_j")
            for eid, items in sorted(m.beam_loads.items()):
                for d, qi, qj in items:
                    t.add_row(str(eid), d, fmt(qi), fmt(qj))
            self.console.print(t)
        if m.edge_pressures:
            t = self._table("EDGE PRESSURES", "elem", "edge nodes", "pressure")
            for (eid, k), p in sorted(m.edge_pressures.items()):
                el = m.elements[eid]
                edges = LIBRARY[m.element_types[el["type"]]].EDGES
                a, b = edges[k]
                t.add_row(str(eid), f"{el['nodes'][a]}-{el['nodes'][b]}", fmt(p))
            self.console.print(t)
        if any(m.acel):
            self.console.print(f"  ACEL = ({m.acel[0]:g}, {m.acel[1]:g})  (gravity acts opposite)")

    def _per_node(self, values, labels):
        """{(node, lab): v} -> rows [node, v_lab1, v_lab2, ...] ('-' if absent)."""
        rows = {}
        for (nid, lab), v in values.items():
            rows.setdefault(nid, {})[lab] = v
        for nid in sorted(rows):
            yield [str(nid)] + [fmt(rows[nid][l]) if l in rows[nid] else "-" for l in labels]

    def cmd_PRDISP(self, args):
        res = self._need_results()
        t = self._table("NODAL DISPLACEMENTS", "node", "UX", "UY", "ROTZ")
        for row in self._per_node(res["displacements"], DOF_LABELS):
            t.add_row(*row)
        disp = res["displacements"]
        umax = max((abs(v) for (n, l), v in disp.items() if l != "ROTZ"), default=0.0)
        self.console.print(t)
        self.console.print(f"  max |translation| = {umax:.5e}")

    def cmd_PRRSOL(self, args):
        res = self._need_results()
        t = self._table("REACTIONS", "node", "FX", "FY", "MZ")
        for row in self._per_node(res["reactions"], DOF_LABELS):
            t.add_row(*row)
        sums = [sum(v for (n, l), v in res["reactions"].items() if l == lab) for lab in DOF_LABELS]
        t.add_section()
        t.add_row("TOTAL", *(fmt(s) for s in sums))
        self.console.print(t)

    def _elements_of(self, kinds):
        res = self.model.results
        for eid, r in sorted(res["elements"].items()):
            name = self.model.element_types[self.model.elements[eid]["type"]]
            if name in kinds:
                yield eid, name, r

    def cmd_PRESOL(self, args):
        self._need_results()
        line = list(self._elements_of(LINE_ELEMENTS))
        if line:
            t = self._table("LINE ELEMENT RESULTS", "elem", "type", "axial N", "shear i",
                            "moment i", "moment j", "M max (at x)", "stress")
            for eid, name, r in line:
                g = lambda k: fmt(r[k]) if k in r else "-"
                mmax = (f"{r['moment_max']: .4e} ({r['x_moment_max']:.3g})"
                        if "moment_max" in r else "-")
                t.add_row(str(eid), name, fmt(r["force"]), g("shear_i"), g("moment_i"),
                          g("moment_j"), mmax, fmt(r["stress"]))
            self.console.print(t)
            self.console.print("  [dim]N + tension.  M + sagging.  ROD stress signed; "
                               "BEAM stress = |N/A| + |M|max c/I (needs HEIGHT, else N/A)[/dim]")
        plane = list(self._elements_of(PLANE_ELEMENTS))
        if plane:
            t = self._table("PLANE ELEMENT STRESSES (centroid)", "elem", "type", "SX", "SY",
                            "SXY", "S1", "S2", "SEQV")
            for eid, name, r in plane:
                t.add_row(str(eid), name, *(fmt(r[k]) for k in ("sx", "sy", "sxy", "s1", "s2", "seqv")))
            self.console.print(t)

    def cmd_PRNSOL(self, args):
        what = self._label(args, 0, "item", ["U", "S"]) if args and args[0] else "U"
        if what == "U":
            return self.cmd_PRDISP([])
        res = self._need_results()
        if not res["nodal_stress"]:
            raise CommandError("No plane elements: nodal stresses exist only for CST / Q4.")
        t = self._table("NODAL STRESSES (averaged)", "node", "SX", "SY", "SXY", "S1", "S2", "SEQV")
        for nid, vals in res["nodal_stress"].items():
            t.add_row(str(nid), *(fmt(v) for v in vals))
        self.console.print(t)
        seqv = [v[5] for v in res["nodal_stress"].values()]
        top = max(res["nodal_stress"], key=lambda n: res["nodal_stress"][n][5])
        self.console.print(f"  max SEQV = {max(seqv):.5e} at node {top}")

    # ----------------------------------------------------------- plotting
    def _need_plotter(self):
        if self.plotter is None:
            raise CommandError("Plotting is off (started with --no-plot).")
        return self.plotter

    def cmd_EPLOT(self, args):
        self._need_plotter().draw_model(force=True)

    def cmd_PLDISP(self, args):
        self._need_results()
        scale = self._arg(args, 0, "scale", default=0.0)
        self._need_plotter().draw_displacement(scale or None, force=True)

    def cmd_PLSTRESS(self, args):
        self._need_results()
        comp = (self._label(args, 0, "component", COMMANDS["PLSTRESS"].options)
                if args and args[0] else "SEQV")
        self._need_plotter().draw_stress(comp, force=True)

    def cmd_SHOW(self, args):
        state = self._label(args, 0, "state", ["ON", "OFF"])
        self._need_plotter().live = state == "ON"
        self.ok(f"Live plot {state}")
        if state == "ON":
            self.plotter.draw_model(force=True)

    # ------------------------------------------------------------ session
    def cmd_INPUT(self, args):
        if not args or not args[0]:
            raise CommandError("Missing file name.")
        path = args[0].strip("'\"")
        if len(args) > 1 and args[1]:               # APDL form /INPUT,name,ext
            path = f"{path}.{args[1]}"
        self.run_file(path)
        self.ok(f"Finished {path}")

    def cmd_PREP7(self, args):
        self.processor = "PREP"

    def cmd_SOLU(self, args):
        self.processor = "SOLU"

    def cmd_POST1(self, args):
        self.processor = "POST"

    def cmd_FINISH(self, args):
        self.processor = "BEGIN"

    def cmd_CLEAR(self, args):
        self.model.clear()
        self.processor = "PREP"
        self.ok("Model cleared")
        self._changed()

    def cmd_EXIT(self, args):
        self.running = False

    def cmd_HELP(self, args):
        if args and args[0]:
            name = ALIASES.get(args[0].upper(), args[0].upper())
            if name not in COMMANDS:
                raise CommandError(f"No command '{args[0]}'.")
            s = COMMANDS[name]
            self.console.print(f"[bold cyan]{name}[/bold cyan] - {s.description}")
            self.console.print(f"  syntax : {s.syntax}")
            self.console.print(f"  example: {s.example}")
            if s.options and name != "HELP":
                self.console.print(f"  options: {', '.join(s.options)}")
            return
        t = Table(box=box.SIMPLE, header_style="bold cyan")
        t.add_column("command")
        t.add_column("syntax")
        t.add_column("does")
        for name, s in COMMANDS.items():
            t.add_row(name, s.syntax, s.description)
        self.console.print(t)
        self.console.print("  [dim]HELP,cmd for one command.  '!' starts a comment.[/dim]")

"""Bridge between the GUI document and the `fem` solver.

    doc --compile_apdl--> APDL lines --fem.CommandProcessor--> fem.Model
        --fem.checks.check_model--> issues --fem.solver.solve--> results

Nothing here imports Qt, so it is unit-tested directly.
"""

import io
import re
import time
from dataclasses import dataclass, field

import numpy as np
from rich.console import Console
from scipy.linalg import eigh

from fem import checks, solver
from fem.commands import CommandProcessor
from fem.elements import LIBRARY, beam as beam_el
from femgui.core.apdl import compile_apdl

ERROR, WARNING, INFO = "ERROR", "WARNING", "INFO"
MECHANISM_CODES = {"RIGID_BODY", "MECHANISM", "TOO_FEW", "UNSTABLE_JOINT", "NO_SUPPORT",
                   "NO_STIFFNESS", "ILL_CONDITIONED"}
MAX_MODE_DOF = 3000


@dataclass
class Issue:
    level: str
    code: str
    message: str
    hint: str = ""
    nodes: list = field(default_factory=list)
    elements: list = field(default_factory=list)

    @property
    def headline(self):
        first = re.split(r"(?<=\.)\s", self.message, maxsplit=1)[0]
        return first if len(first) <= 140 else first[:137].rstrip() + "…"


@dataclass
class Outcome:
    apdl: list
    status: str                 # ok | check_failed | needs_confirmation | apdl_error | solver_error
    issues: list = field(default_factory=list)
    model: object = None        # fem.Model (compiled), also when the check failed
    results: dict = None        # fem results dict when solved
    modes: list = field(default_factory=list)   # mechanism mode shapes
    elapsed: float = 0.0
    log: str = ""

    def count(self, level):
        return sum(i.level == level for i in self.issues)


# ------------------------------------------------------------ id extraction
_LIST = r"(\d+(?:\s*(?:,|\+|=|;)\s*\d+)*)"
_NODE_RE = re.compile(r"\b(?:nodes?(?:\(s\))?|joint)\s+" + _LIST, re.I)
_ELEM_RE = re.compile(r"\b(?:elements?(?:\(s\))?|rods?(?:\(s\))?)\s+" + _LIST, re.I)


def _ints(text):
    return [int(t) for t in re.findall(r"\d+", text)]


def extract_ids(code, message):
    """Node / element ids mentioned in a checks.py message.
    shortcut: parses message text because checks.py returns strings only;
    switch to structured fields if fem adds them."""
    if code == "COINCIDENT":
        return sorted(set(_ints(message.split(":", 1)[1].split(".")[0]))), []
    if code == "DUPLICATE_ELEMENT":
        return [], sorted(set(_ints(message.split(":", 1)[1].split(".")[0])))
    nodes = sorted({n for m in _NODE_RE.finditer(message) for n in _ints(m.group(1))})
    elems = sorted({n for m in _ELEM_RE.finditer(message) for n in _ints(m.group(1))})
    return nodes, elems


def _convert(fem_issues):
    out = []
    for i in fem_issues:
        nodes, elems = extract_ids(i.code, i.message)
        out.append(Issue(i.level, i.code, i.message, i.hint, nodes, elems))
    return out


# --------------------------------------------------------------- GUI checks
def gui_checks(doc):
    """Checks the GUI can explain better than the APDL level can."""
    issues = []
    no_mat = [e for e, el in doc.elements.items() if el["mat"] not in doc.materials]
    no_sec = [e for e, el in doc.elements.items() if el["sec"] not in doc.sections]
    if no_mat:
        issues.append(Issue(ERROR, "UNASSIGNED_MATERIAL",
                            f"Element(s) {_short(no_mat)} have no material yet.",
                            "Pick a material in step 2 (Materials & Sections) and assign it.",
                            elements=no_mat))
    if no_sec:
        issues.append(Issue(ERROR, "UNASSIGNED_SECTION",
                            f"Element(s) {_short(no_sec)} have no section yet.",
                            "Pick a section in step 2 (Materials & Sections) and assign it.",
                            elements=no_sec))
    for bl in doc.beam_loads:
        if not (bl["qi"] or bl["qj"]):
            issues.append(Issue(INFO, "ZERO_BEAMLOAD", f"Beam load on element {bl['elem']} is zero.",
                                "Give it a value or delete it.", elements=[bl["elem"]]))
    return issues


def _short(ids, n=8):
    ids = sorted(ids)
    return ", ".join(map(str, ids[:n])) + (f" ... ({len(ids)} in all)" if len(ids) > n else "")


# ------------------------------------------------------------- execution
def build_model(doc):
    """Run the APDL (without SOLVE) through fem. Returns (model, apdl, log, error)."""
    apdl = compile_apdl(doc, solve=False)
    buf = io.StringIO()
    proc = CommandProcessor(console=Console(file=buf, color_system=None, width=160, force_terminal=False))
    for n, line in enumerate(apdl, 1):
        if not proc.execute(line):
            return proc.model, apdl, buf.getvalue(), f"APDL line {n} failed: {line.strip()}"
    return proc.model, apdl, buf.getvalue(), None


def run(doc, solve=True, force=False):
    """Check (and optionally solve) the document."""
    t0 = time.perf_counter()
    full_apdl = compile_apdl(doc, solve=True)
    issues = gui_checks(doc)
    if any(i.level == ERROR for i in issues):
        return Outcome(full_apdl, "check_failed", issues, elapsed=time.perf_counter() - t0)

    model, _, log, err = build_model(doc)
    if err:
        detail = log.strip().splitlines()
        msg = err + (" — " + " ".join(d.strip() for d in detail[-2:]) if detail else "")
        issues.append(Issue(ERROR, "APDL", msg, "Export the .apdl file and send it to the solver team."))
        return Outcome(full_apdl, "apdl_error", issues, model, log=log, elapsed=time.perf_counter() - t0)

    issues += _convert(checks.check_model(model))
    if any(i.level == ERROR for i in issues):
        modes = []
        if any(i.code in MECHANISM_CODES for i in issues):
            try:
                modes = mechanism_modes(model)
            except Exception:       # never let the animation helper hide the real diagnosis
                modes = []
        return Outcome(full_apdl, "check_failed", issues, model, modes=modes, log=log,
                       elapsed=time.perf_counter() - t0)
    if not solve or (not force and any(i.level == WARNING for i in issues)):
        status = "needs_confirmation" if solve else "ok"
        return Outcome(full_apdl, status, issues, model, log=log, elapsed=time.perf_counter() - t0)

    try:
        res = solver.solve(model)
    except (solver.SolveError, ValueError) as exc:
        issues.append(Issue(ERROR, "SOLVER", str(exc), "This usually means a mechanism; run Check again."))
        return Outcome(full_apdl, "solver_error", issues, model, log=log, elapsed=time.perf_counter() - t0)
    issues += _convert(checks.check_results(model, res))
    for w in res["warnings"]:
        if "DENS" not in w and "not attached" not in w:
            issues.append(Issue(WARNING, "SOLVER_NOTE", w))
    return Outcome(full_apdl, "ok", issues, model, res, log=log, elapsed=time.perf_counter() - t0)


# ------------------------------------------------------------ mechanisms
def mechanism_modes(model, max_modes=3):
    """Zero-energy deformation modes of the supported structure, for the
    mechanism animation. Returns [{"disp": {node: (ux, uy, rz)}, "kind",
    "centre", "moving"}]."""
    dof_map = solver.build_dof_map(model)
    K = solver.assemble_stiffness(model, dof_map)
    sysm = solver.apply_supports(model, dof_map, K)
    Kr, Q, free = sysm["Kr"], sysm["Q"], sysm["free"]
    if free.size == 0 or free.size > MAX_MODE_DOF:
        return []
    K_ff = Kr[free][:, free].toarray()
    diag = np.diag(K_ff).copy()
    S = np.where(diag > 0, 1.0 / np.sqrt(np.abs(diag) + (diag <= 0)), 1.0)
    Ks = S[:, None] * K_ff * S[None, :]
    k = min(free.size, max_modes)
    w, V = eigh(Ks, subset_by_index=[0, k - 1])
    modes = []
    for col in np.flatnonzero(w < checks.ZERO_EIG):
        v = np.zeros(len(dof_map))
        v[free] = V[:, col] * S
        u = Q @ v
        disp = {}
        for (nid, lab), i in dof_map.items():
            d = disp.setdefault(nid, [0.0, 0.0, 0.0])
            d[("UX", "UY", "ROTZ").index(lab)] = u[i]
        tmax = max((np.hypot(d[0], d[1]) for d in disp.values()), default=0.0)
        if tmax <= 0:
            rmax = max(abs(d[2]) for d in disp.values()) or 1.0
            disp = {n: (0.0, 0.0, d[2] / rmax) for n, d in disp.items()}
            modes.append({"disp": disp, "kind": "local", "centre": None,
                          "moving": [n for n, d in disp.items() if abs(d[2]) > 0.05]})
            continue
        disp = {n: tuple(c / tmax for c in d) for n, d in disp.items()}
        modes.append({"disp": disp, **_classify(model, disp)})
    return modes


def _classify(model, disp):
    """Rigid slide / rigid rotation about an instant centre / local mechanism."""
    nodes = sorted(disp)
    xy = np.array([model.nodes[n] for n in nodes])
    uv = np.array([disp[n][:2] for n in nodes])
    xc, yc = xy.mean(axis=0)
    # u = tx - th (y - yc),  v = ty + th (x - xc)
    A = np.zeros((2 * len(nodes), 3))
    A[0::2, 0] = 1.0
    A[1::2, 1] = 1.0
    A[0::2, 2] = -(xy[:, 1] - yc)
    A[1::2, 2] = xy[:, 0] - xc
    b = uv.reshape(-1)
    coef, *_ = np.linalg.lstsq(A, b, rcond=None)
    resid = np.linalg.norm(A @ coef - b) / max(np.linalg.norm(b), 1e-30)
    moving = [n for n, (u, v) in zip(nodes, uv) if np.hypot(u, v) > 0.05]
    if resid > 1e-3:
        return {"kind": "local", "centre": None, "moving": moving}
    tx, ty, th = coef
    size = float(np.ptp(xy, axis=0).max()) or 1.0
    if abs(th) * size < 1e-6 * np.hypot(tx, ty):
        return {"kind": "slide", "centre": None, "moving": nodes, "direction": (tx, ty)}
    return {"kind": "rotation", "centre": (xc - ty / th, yc + tx / th), "moving": nodes}


# ------------------------------------------------------------ post-processing
def element_inputs(model, eid):
    el = model.elements[eid]
    return solver._element_inputs(model, eid, el)


def element_type(model, eid):
    return model.element_types[model.elements[eid]["type"]]


def element_stiffness(model, eid):
    """Element [ke] in global axes and its DOF labels, e.g. ['N1 UX', ...]."""
    module = LIBRARY[element_type(model, eid)]
    xy, mat, real = element_inputs(model, eid)
    k = module.stiffness(xy, mat, real)
    labels = [f"N{n} {d}" for n in model.elements[eid]["nodes"] for d in module.DOFS]
    return k, labels


def beam_local_stiffness(model, eid):
    xy, mat, real = element_inputs(model, eid)
    L, c, s = beam_el._geometry(xy)
    return beam_el.local_stiffness(L, mat["EX"], real[0], real[1]), beam_el.transformation(c, s)


def beam_diagram(model, res, eid, npts=41):
    """Axial N, shear V and moment M (sagging +) along a BEAM, exact for
    linearly varying distributed loads."""
    xy, mat, real = element_inputs(model, eid)
    eload = solver.element_loads(model).get(eid, {})
    L, _, _ = beam_el._geometry(xy)
    px_i, px_j, py_i, py_j = beam_el._local_line_load(xy, mat, real, eload)
    f = res["elements"][eid]["local_end_forces"]
    x = np.linspace(0.0, L, npts)
    N = -f[0] - (px_i * x + (px_j - px_i) * x**2 / (2 * L))
    V = f[1] + py_i * x + (py_j - py_i) * x**2 / (2 * L)
    M = -f[2] + f[1] * x + py_i * x**2 / 2 + (py_j - py_i) * x**3 / (6 * L)
    return x, N, V, M


def node_displacement(res, nid):
    d = res["displacements"]
    return d.get((nid, "UX"), 0.0), d.get((nid, "UY"), 0.0), d.get((nid, "ROTZ"), 0.0)


def node_reaction(res, nid):
    r = res["reactions"]
    keys = [(nid, lab) for lab in ("UX", "UY", "ROTZ")]
    if not any(k in r for k in keys):
        return None
    return tuple(r.get(k, 0.0) for k in keys)


def element_deformed_points(model, res, eid, scale, npts=15):
    module = LIBRARY[element_type(model, eid)]
    xy, _, _ = element_inputs(model, eid)
    dof_map = res["dof_map"]
    idx = [dof_map[(n, lab)] for n in model.elements[eid]["nodes"] for lab in module.DOFS]
    u_e = res["u"][idx]
    if module.NAME == "BEAM":
        return module.deformed_points(xy, u_e, scale, npts)
    return module.deformed_points(xy, u_e, scale)


NODAL_STRESS_INDEX = {"sx": 0, "sy": 1, "sxy": 2, "s1": 3, "s2": 4, "seqv": 5}

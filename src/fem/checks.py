"""
checks.py - physics and geometry verifier. Runs before SOLVE (and on CHECK)
and explains, in engineering words, why a model cannot be solved or why its
answer should not be trusted.

Levels
    ERROR    the model cannot be solved, or the answer would be meaningless.
             SOLVE stops.
    WARNING  it solves, but something is probably not what you meant.
    INFO     counts and notes (shown by CHECK only).

What is checked
---------------
 1. Definitions   material / section data present and physically valid
                  (E > 0, -1 < nu < 0.5, A, I, t > 0, density >= 0)
 2. Element shape zero length; plane elements clockwise, collapsed,
                  twisted (det J <= 0), badly shaped (aspect ratio, angles)
 3. Connectivity  coincident but unjoined nodes, nodes lying on an element
                  without being connected to it, duplicate elements,
                  separate pieces with no support, beam-to-plate hinges
 4. Loads/BCs     nothing loads the model, loads on DOFs that do not exist
                  (moment on a truss joint), loads on supported DOFs,
                  supports on loose nodes, conflicting supports
 5. Counting      Maxwell / Gruebler: truss m + r vs 2j, frame 3m + r vs 3j
                  (necessary for stability, not sufficient)
 6. Truss joints  a joint where every rod lies on one line has no stiffness
                  across that line -> mechanism (the classic "beam modelled
                  with rods" error that gives ANSYS pivot warnings)
 7. Stability     the real test: does K (with supports) have zero-energy
                  modes? Each one is explained as
                    - a rigid-body motion: slides along a direction, or
                      spins about a point (the instant centre), or
                    - an internal mechanism: which nodes / rods move.
 8. Results       equilibrium of loads and reactions, deflection too large
                  for linear theory, strains too large for linear elasticity
"""

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from scipy.linalg import eigh
from scipy.sparse.linalg import eigsh, splu

from fem import solver
from fem.elements import LIBRARY, PLANE_ELEMENTS
from fem.model import DOF_LABELS

ERROR, WARNING, INFO = "ERROR", "WARNING", "INFO"

ZERO_EIG = 1e-9         # eigenvalue of the unit-diagonal-scaled K treated as zero
WEAK_EIG = 1e-6         # below this: solvable but badly conditioned
MAX_DENSE_DOF = 3000    # above this, find low modes with sparse eigsh
MAX_LISTED = 8          # longest list of ids printed in one message


@dataclass
class Issue:
    level: str
    code: str
    message: str
    hint: str = ""


def _cross(a, b):
    """z-component of the 2D cross product a x b (works on arrays of vectors)."""
    a, b = np.asarray(a), np.asarray(b)
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def has_errors(issues):
    return any(i.level == ERROR for i in issues)


def _ids(items):
    items = sorted(items)
    text = ", ".join(map(str, items[:MAX_LISTED]))
    return text + (f" ... ({len(items)} in all)" if len(items) > MAX_LISTED else "")


def _name(model, el):
    return model.element_types.get(el["type"], "?")


def _used_nodes(model):
    return {n for el in model.elements.values() for n in el["nodes"]}


def _size(model):
    if not model.nodes:
        return 1.0
    pts = np.array(list(model.nodes.values()))
    return float(np.ptp(pts, axis=0).max()) or 1.0


def _node_dofs(model):
    """{node: set of DOF labels it has} from the elements attached to it."""
    dofs = {}
    for el in model.elements.values():
        for n in el["nodes"]:
            dofs.setdefault(n, set()).update(LIBRARY[_name(model, el)].DOFS)
    return dofs


# ===================================================================== model
def check_model(model):
    """All pre-solve checks. Returns a list of Issue."""
    issues = []
    if not model.elements:
        issues.append(Issue(ERROR, "NO_ELEMENTS", "The model has no elements.",
                            "Define ET, MP, R, then create elements with E or RECTMESH."))
        return issues
    _check_definitions(model, issues)
    _check_element_shapes(model, issues)
    _check_connectivity(model, issues)
    _check_loads_and_supports(model, issues)
    # The physics checks need valid input; counting does not block them, so
    # a "too few members" result still gets a detailed explanation below.
    input_ok = not has_errors(issues)
    _check_counting(model, issues)
    if input_ok:
        n_before = len(issues)
        _check_truss_joints(model, issues)
        if not has_errors(issues[n_before:]):
            _check_stability(model, issues)
    return issues


# ------------------------------------------------------------ 1. definitions
def _check_definitions(model, issues):
    missing_mat, missing_real = {}, {}
    combos = set()
    for eid, el in model.elements.items():
        if el["mat"] not in model.materials:
            missing_mat.setdefault(el["mat"], []).append(eid)
        if el["real"] not in model.real_constants:
            missing_real.setdefault(el["real"], []).append(eid)
        combos.add((_name(model, el), el["mat"], el["real"]))
    for mid, eids in missing_mat.items():
        issues.append(Issue(ERROR, "NO_MATERIAL", f"Material {mid} is used by element(s) "
                            f"{_ids(eids)} but never defined.", f"MP,EX,{mid},value"))
    for rid, eids in missing_real.items():
        issues.append(Issue(ERROR, "NO_REAL", f"Real constant set {rid} is used by element(s) "
                            f"{_ids(eids)} but never defined.", f"R,{rid},..."))

    seen_mat, seen_real = set(), set()
    for name, mid, rid in sorted(combos):
        mat = model.materials.get(mid)
        if mat is not None and (name, mid) not in seen_mat:
            seen_mat.add((name, mid))
            ex = mat.get("EX")
            if ex is None:
                issues.append(Issue(ERROR, "NO_EX", f"{name} elements use material {mid}, "
                                    "which has no Young's modulus.", f"MP,EX,{mid},value"))
            elif ex <= 0:
                issues.append(Issue(ERROR, "BAD_EX", f"Material {mid}: EX = {ex:g} must be > 0."))
            if name in PLANE_ELEMENTS:
                nu = mat.get("PRXY")
                if nu is None:
                    issues.append(Issue(ERROR, "NO_PRXY", f"{name} needs Poisson's ratio but "
                                        f"material {mid} has none.", f"MP,PRXY,{mid},0.3"))
                elif not -1 < nu < 0.5:
                    issues.append(Issue(ERROR, "BAD_PRXY", f"Material {mid}: PRXY = {nu:g} is "
                                        "outside -1 < nu < 0.5 (plane stress D is invalid)."))
                elif nu > 0.49:
                    issues.append(Issue(WARNING, "NEAR_INCOMPRESSIBLE", f"Material {mid}: PRXY = "
                                        f"{nu:g} is nearly incompressible; CST/Q4 lock and give "
                                        "too-stiff results."))
            if mat.get("DENS", 0.0) < 0:
                issues.append(Issue(ERROR, "BAD_DENS", f"Material {mid}: DENS must be >= 0."))

        real = model.real_constants.get(rid)
        if real is None or (name, rid) in seen_real:
            continue
        seen_real.add((name, rid))
        _check_real(name, rid, real, issues)


def _check_real(name, rid, real, issues):
    def bad(what, value):
        issues.append(Issue(ERROR, "BAD_SECTION", f"Real set {rid} ({name}): {what} = "
                            f"{value:g} must be > 0."))
    if name == "ROD":
        if real[0] <= 0:
            bad("AREA", real[0])
        if len(real) > 1:
            issues.append(Issue(WARNING, "EXTRA_REAL", f"Real set {rid} is used by ROD, which "
                                f"reads only AREA; the other {len(real) - 1} value(s) are ignored.",
                                "Did you mean to give this set to a BEAM?"))
    elif name == "BEAM":
        if len(real) < 2:
            issues.append(Issue(ERROR, "NO_IZZ", f"Real set {rid} is used by BEAM but has no "
                                "IZZ (second moment of area).", f"R,{rid},AREA,IZZ,HEIGHT"))
            return
        if real[0] <= 0:
            bad("AREA", real[0])
        if real[1] <= 0:
            bad("IZZ", real[1])
        if len(real) < 3 or real[2] <= 0:
            issues.append(Issue(INFO, "NO_HEIGHT", f"Real set {rid} (BEAM) has no HEIGHT: "
                                "bending stress cannot be reported, only N/A."))
    else:
        if real[0] <= 0:
            bad("THK (thickness)", real[0])
        if len(real) > 1:
            issues.append(Issue(WARNING, "EXTRA_REAL", f"Real set {rid} is used by {name}, "
                                f"which reads only THK; {len(real) - 1} value(s) ignored."))


# ---------------------------------------------------------- 2. element shape
def _check_element_shapes(model, issues):
    zero_len, clockwise, collapsed, twisted, stretched, sharp = [], [], [], [], [], []
    size = _size(model)
    tol = 1e-12 * size
    for eid, el in model.elements.items():
        name = _name(model, el)
        xy = np.array([model.nodes[n] for n in el["nodes"]], dtype=float)
        if name not in PLANE_ELEMENTS:
            if np.hypot(*(xy[1] - xy[0])) <= tol:
                zero_len.append(eid)
            continue
        # signed area (shoelace): > 0 counter-clockwise
        x, y = xy[:, 0], xy[:, 1]
        area = 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)
        edges = np.roll(xy, -1, axis=0) - xy
        lengths = np.hypot(edges[:, 0], edges[:, 1])
        if abs(area) <= tol * size or lengths.min() <= tol:
            collapsed.append(eid)
            continue
        if area < 0:
            clockwise.append(eid)
            continue
        if name == "Q4":
            # det J at corners: cross product of the two edges at each corner
            cross = [_cross(edges[k], -edges[k - 1]) for k in range(4)]
            if min(cross) <= 0:
                twisted.append(eid)
                continue
        if lengths.max() / lengths.min() > 20:
            stretched.append(eid)
        angles = []
        for k in range(len(xy)):
            a, b = -edges[k - 1], edges[k]
            cosang = np.dot(a, b) / (np.hypot(*a) * np.hypot(*b))
            angles.append(np.degrees(np.arccos(np.clip(cosang, -1, 1))))
        if min(angles) < 10 or max(angles) > 170:
            sharp.append(eid)

    if zero_len:
        issues.append(Issue(ERROR, "ZERO_LENGTH", f"Element(s) {_ids(zero_len)} have zero length "
                            "(both nodes at the same point).", "Move a node or delete the element."))
    if collapsed:
        issues.append(Issue(ERROR, "COLLAPSED", f"Plane element(s) {_ids(collapsed)} have zero "
                            "area (nodes on one line or repeated)."))
    if clockwise:
        issues.append(Issue(ERROR, "CLOCKWISE", f"Plane element(s) {_ids(clockwise)} have their "
                            "nodes numbered clockwise; CST/Q4 need counter-clockwise.",
                            "Reverse the node order in E (E,1,2,3,4 -> E,1,4,3,2)."))
    if twisted:
        issues.append(Issue(ERROR, "TWISTED_Q4", f"Q4 element(s) {_ids(twisted)} are not convex "
                            "or are twisted (bow-tie): det J <= 0 at a corner.",
                            "Check the node order goes round the element, and no angle >= 180 deg."))
    if stretched:
        issues.append(Issue(WARNING, "ASPECT_RATIO", f"Element(s) {_ids(stretched)} have an edge "
                            "ratio above 20: accuracy drops, especially in bending.",
                            "Use more elements along the long side."))
    if sharp:
        issues.append(Issue(WARNING, "BAD_ANGLE", f"Element(s) {_ids(sharp)} have a corner angle "
                            "below 10 or above 170 deg: poor stresses there."))


# ---------------------------------------------------------- 3. connectivity
def _components(model):
    """Groups of elements joined through shared nodes (union-find on nodes)."""
    parent = {}

    def find(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for el in model.elements.values():
        first = find(el["nodes"][0])
        for n in el["nodes"][1:]:
            parent[find(n)] = first
    groups = {}
    for eid, el in model.elements.items():
        groups.setdefault(find(el["nodes"][0]), []).append(eid)
    return list(groups.values())


def _supported_nodes(model):
    return ({n for n, _ in model.constraints} | {n for n, _ in model.springs}
            | set(model.inclined))


def _check_connectivity(model, issues):
    used = _used_nodes(model)
    size = _size(model)
    tol = 1e-8 * size

    loose = set(model.nodes) - used
    if loose:
        issues.append(Issue(INFO, "LOOSE_NODES", f"Node(s) {_ids(loose)} are not attached to any "
                            "element and are ignored."))

    # coincident nodes that are not joined
    buckets = {}
    for n in used:
        x, y = model.nodes[n]
        buckets.setdefault((round(x / tol), round(y / tol)), []).append(n)
    pairs = [tuple(sorted(v)) for v in buckets.values() if len(v) > 1]
    if pairs:
        shown = "; ".join("+".join(map(str, p)) for p in pairs[:MAX_LISTED])
        issues.append(Issue(WARNING, "COINCIDENT", f"Nodes at the same point but not joined: "
                            f"{shown}. The structure is cut there (each side moves on its own).",
                            "Use one node for both elements, or this is a deliberate gap?"))

    # duplicate elements
    seen = {}
    dups = []
    for eid, el in model.elements.items():
        key = (_name(model, el), frozenset(el["nodes"]))
        if key in seen:
            dups.append(f"{seen[key]}={eid}")
        else:
            seen[key] = eid
    if dups:
        issues.append(Issue(WARNING, "DUPLICATE_ELEMENT", f"Elements on the same nodes twice: "
                            f"{', '.join(dups[:MAX_LISTED])}. Their stiffness is counted twice.",
                            "Delete one with EDELE."))

    # nodes lying on an element (segment) without being connected to it
    segments = []
    for eid, el in model.elements.items():
        module = LIBRARY[_name(model, el)]
        pairs_idx = getattr(module, "EDGES", ((0, 1),))
        for a, b in pairs_idx:
            segments.append((eid, el["nodes"][a], el["nodes"][b]))
    ids = np.array(sorted(used))
    if len(segments) * len(ids) <= 4_000_000 and len(ids):
        pts = np.array([model.nodes[n] for n in ids])
        hanging = {}
        for eid, na, nb in segments:
            p, q = np.array(model.nodes[na]), np.array(model.nodes[nb])
            d = q - p
            L2 = d @ d
            if L2 == 0:
                continue
            t = ((pts - p) @ d) / L2
            dist = np.abs(_cross(d, pts - p)) / np.sqrt(L2)
            hit = (t > 1e-6) & (t < 1 - 1e-6) & (dist < tol)
            for n in ids[hit]:
                if n not in model.elements[eid]["nodes"]:
                    hanging.setdefault(int(n), set()).add(eid)
        if hanging:
            shown = "; ".join(f"node {n} on element {_ids(e)}"
                              for n, e in list(hanging.items())[:MAX_LISTED])
            issues.append(Issue(WARNING, "HANGING_NODE", f"Node(s) lie on an element without being "
                                f"connected to it: {shown}. Load does not pass between them there.",
                                "Split that element at the node (two elements sharing the node)."))

    # separate pieces with no support at all
    supported = _supported_nodes(model)
    pieces = _components(model)
    for comp in pieces:
        nodes = {n for e in comp for n in model.elements[e]["nodes"]}
        if not nodes & supported:
            where = "The whole model has" if len(pieces) == 1 else \
                f"The piece made of element(s) {_ids(comp)} has"
            issues.append(Issue(ERROR, "NO_SUPPORT", f"{where} no supports: nothing holds it in "
                                "place, so it can fly off as a rigid body (K is singular).",
                                "Add supports, e.g. SUPPORT,node,PIN plus SUPPORT,node,ROLLER, "
                                "or SUPPORT,node,FIXED."))

    # beam meeting plane elements at a node: plates have no rotation DOF
    node_kinds = {}
    for el in model.elements.values():
        for n in el["nodes"]:
            node_kinds.setdefault(n, set()).add(_name(model, el))
    hinge = [n for n, k in node_kinds.items() if "BEAM" in k and k & PLANE_ELEMENTS]
    if hinge:
        issues.append(Issue(WARNING, "BEAM_PLATE_HINGE", f"BEAM meets CST/Q4 at node(s) "
                            f"{_ids(hinge)}. Plane elements have no rotation, so the beam is only "
                            "pinned to the plate there (no moment passes).",
                            "Connect the beam over two or more plate nodes, or accept a hinge."))


# ---------------------------------------------------------- 4. loads, supports
def _check_loads_and_supports(model, issues):
    dofs = _node_dofs(model)
    used = set(dofs)

    loaded = (model.loads or model.beam_loads or model.edge_pressures or any(model.acel)
              or any(v != 0 for v in model.constraints.values()))
    if not loaded:
        issues.append(Issue(WARNING, "NO_LOAD", "Nothing loads the model (no F, BEAMLOAD, SF, "
                            "ACEL or non-zero D): every result will be zero."))

    moment_on_rod, on_loose, on_support = [], [], []
    for (n, dof), v in model.loads.items():
        if n not in used:
            on_loose.append(n)
        elif dof not in dofs[n]:
            moment_on_rod.append(n)
        elif (n, dof) in model.constraints and v != 0:
            on_support.append(f"{n} {dof}")
    if moment_on_rod:
        issues.append(Issue(ERROR, "MOMENT_ON_ROD", f"Moment (MZ) applied at node(s) "
                            f"{_ids(moment_on_rod)}, but only ROD elements meet there. A rod (truss) "
                            "joint is a frictionless pin: it has no rotation DOF and cannot take a "
                            "moment.", "Use BEAM elements, or apply the moment as a force couple."))
    if on_loose:
        issues.append(Issue(ERROR, "LOAD_ON_LOOSE_NODE", f"Load on node(s) {_ids(on_loose)}, which "
                            "no element is attached to: it would never reach the structure."))
    if on_support:
        issues.append(Issue(WARNING, "LOAD_ON_SUPPORT", f"Load on a supported DOF ({_ids(on_support)}):"
                            " it goes straight into the reaction and does not deform anything."))

    for (n, dof) in model.springs:
        if n in used and dof not in dofs[n]:
            issues.append(Issue(ERROR, "SPRING_NO_DOF", f"Spring on node {n} {dof}, but that node "
                                f"has no {dof} DOF (only {', '.join(sorted(dofs[n]))})."))
    for n in model.inclined:
        if (n, "UX") in model.constraints or (n, "UY") in model.constraints:
            issues.append(Issue(ERROR, "SUPPORT_CONFLICT", f"Node {n} has an inclined roller and a "
                                "D on UX/UY at the same time.", f"SUPPORT,{n},FREE then choose one."))
    support_loose = _supported_nodes(model) - used
    if support_loose:
        issues.append(Issue(WARNING, "SUPPORT_ON_LOOSE_NODE", f"Support on node(s) "
                            f"{_ids(support_loose)}, which no element is attached to: it holds nothing."))
    if any(model.acel):
        no_dens = sorted({el["mat"] for el in model.elements.values()
                          if not model.materials.get(el["mat"], {}).get("DENS")})
        if no_dens:
            issues.append(Issue(WARNING, "ACEL_NO_DENS", f"ACEL is set but material(s) {no_dens} "
                                "have no DENS, so they have no weight.", "MP,DENS,mat,value"))


# --------------------------------------------------------------- 5. counting
def _restraint_count(model, used):
    """Number of independent reactions: blocked DOFs that exist, springs,
    and one per inclined roller."""
    keys = _dof_keys(model)
    r = sum(1 for key in model.constraints if key[0] in used and key in keys)
    r += sum(1 for (n, _) in model.springs if n in used)
    r += sum(1 for n in model.inclined if n in used)
    return r


def _dof_keys(model):
    return {(n, d) for n, ds in _node_dofs(model).items() for d in ds}


def _check_counting(model, issues):
    names = {_name(model, el) for el in model.elements.values()}
    used = _used_nodes(model)
    j, m = len(used), len(model.elements)
    r = _restraint_count(model, used)
    if names == {"ROD"}:
        lhs, rhs, form = m + r, 2 * j, "m + r = 2j"
    elif names == {"BEAM"}:
        lhs, rhs, form = 3 * m + r, 3 * j, "3m + r = 3j"
    else:
        return
    b = lhs - rhs
    text = (f"Counting ({form}): members m = {m}, reactions r = {r}, joints j = {j} -> "
            f"{lhs} vs {rhs}. ")
    if b < 0:
        issues.append(Issue(ERROR, "TOO_FEW", text + f"{-b} member(s) or reaction(s) short: the "
                            "structure is certainly a mechanism.",
                            "Add members (triangulate) or supports."))
    elif b == 0:
        issues.append(Issue(INFO, "DETERMINATE", text + "Statically determinate if it is stable "
                            "(the stability check below decides)."))
    else:
        issues.append(Issue(INFO, "INDETERMINATE", text + f"Statically indeterminate to degree {b} "
                            "if stable. (Counting is necessary, not sufficient.)"))


# ------------------------------------------------------------ 6. truss joints
def _check_truss_joints(model, issues):
    """At a joint where only rods meet, each rod gives stiffness only along
    its own axis e:  k_joint = sum (EA/L) e e^T. If all e are parallel this
    2x2 matrix has a zero eigenvalue: nothing resists motion across the line.
    A support / spring / inclined roller in that direction fixes it."""
    rods_at = {}
    other = set()
    for el in model.elements.values():
        name = _name(model, el)
        for n in el["nodes"]:
            if name == "ROD":
                rods_at.setdefault(n, []).append(el)
            else:
                other.add(n)
    for n, rods in sorted(rods_at.items()):
        if n in other:
            continue
        p = np.array(model.nodes[n])
        M = np.zeros((2, 2))
        for el in rods:
            q = np.array(model.nodes[el["nodes"][1] if el["nodes"][0] == n else el["nodes"][0]])
            e = (q - p) / np.hypot(*(q - p))
            M += np.outer(e, e)
        w, V = np.linalg.eigh(M)
        if w[0] > 1e-4 * w[1]:
            continue                                   # rods at a healthy angle
        weak = V[:, 0]
        blocked = []
        if (n, "UX") in model.constraints or (n, "UX") in model.springs:
            blocked.append((1.0, 0.0))
        if (n, "UY") in model.constraints or (n, "UY") in model.springs:
            blocked.append((0.0, 1.0))
        if n in model.inclined:
            a = np.radians(model.inclined[n])
            blocked.append((-np.sin(a), np.cos(a)))
        if blocked:
            B = np.array(blocked).T
            coef, *_ = np.linalg.lstsq(B, weak, rcond=None)
            if np.linalg.norm(B @ coef - weak) < 1e-6:
                continue
        axis = np.degrees(np.arctan2(V[1, 1], V[0, 1])) % 180
        across = np.degrees(np.arctan2(weak[1], weak[0])) % 180
        if w[0] > 1e-9 * w[1]:
            angle = np.degrees(np.arcsin(np.sqrt(w[0] / w[1])))
            issues.append(Issue(
                WARNING, "NEAR_COLLINEAR",
                f"Joint {n}: the rods meeting here are almost in line (about {angle:.2g} deg "
                f"apart), so the joint is extremely flexible at {across:.0f} deg. It solves, but "
                "the deflection will be huge and small-deflection theory does not apply.",
                "Give the truss real depth, add a bracing rod, or use BEAM elements."))
            continue
        loaded_across = any(m_n == n for (m_n, _) in model.loads)
        what = ("only one rod meets here" if len(rods) == 1
                else f"all {len(rods)} rods meeting here lie on one line")
        issues.append(Issue(
            ERROR, "UNSTABLE_JOINT",
            f"Joint {n}: {what} (at {axis:.0f} deg). A rod only carries force along its own axis, "
            f"so nothing resists the joint moving at {across:.0f} deg: K is singular"
            + (" and the load on this joint has no path to the supports." if loaded_across else "."),
            "Triangulate (add a rod at an angle), support the joint in that direction, or - if "
            "this line of rods is really a beam carrying sideways load - use BEAM elements. "
            "(This is what ANSYS reports as a pivot / singular matrix warning.)"))


# --------------------------------------------------------------- 7. stability
def _rigid_vectors(model, comp, dof_map):
    """Three rigid-body motions of one piece, as full global DOF vectors:
    translate x, translate y, rotate about the piece's centroid."""
    nodes = sorted({n for e in comp for n in model.elements[e]["nodes"]})
    xy = np.array([model.nodes[n] for n in nodes])
    xc, yc = xy.mean(axis=0)
    R = np.zeros((len(dof_map), 3))
    for n, (x, y) in zip(nodes, xy):
        R[dof_map[(n, "UX")], 0] = 1.0
        R[dof_map[(n, "UY")], 1] = 1.0
        R[dof_map[(n, "UX")], 2] = -(y - yc)
        R[dof_map[(n, "UY")], 2] = x - xc
        if (n, "ROTZ") in dof_map:
            R[dof_map[(n, "ROTZ")], 2] = 1.0
    return R, (xc, yc), nodes


def _describe_rigid(model, a, centre, comp, n_pieces):
    """Turn rigid motion coefficients (tx, ty, theta about centre) into words."""
    tx, ty, th = a
    size = _size(model)
    piece = ("The structure" if n_pieces == 1
             else f"The piece made of element(s) {_ids(comp)}")
    if abs(th) * size < 1e-6 * np.hypot(tx, ty):
        ang = round(np.degrees(np.arctan2(ty, tx)), 3) % 180
        direction = {0: "along x", 90: "along y"}.get(round(ang) % 180, f"at {ang:.0f} deg")
        return (f"{piece} can slide {direction} as a rigid body: no support resists that "
                "direction.", "Block it, e.g. turn a ROLLER into a PIN, or add a support whose "
                "reaction acts in that direction.")
    # instant centre: point whose velocity is zero
    px, py = centre[0] - ty / th, centre[1] + tx / th
    at_node = [n for n, (x, y) in model.nodes.items()
               if np.hypot(x - px, y - py) < 1e-6 * size]
    where = f"node {at_node[0]}" if at_node else f"the point ({px:.4g}, {py:.4g})"
    return (f"{piece} can spin about {where} as a rigid body: every reaction passes through "
            "that point, so none of them can stop the rotation.",
            "Add a support whose reaction does not pass through that point (e.g. a ROLLER at "
            "another node), or make the support FIXED.")


def _check_stability(model, issues):
    try:
        dof_map = solver.build_dof_map(model)
        K = solver.assemble_stiffness(model, dof_map)
        sysm = solver.apply_supports(model, dof_map, K)
    except (solver.SolveError, ValueError) as exc:
        issues.append(Issue(ERROR, "ELEMENT_FAILED", str(exc)))
        return
    Kr, Q, free, fixed = sysm["Kr"], sysm["Q"], sysm["free"], sysm["fixed"]
    if free.size == 0:
        issues.append(Issue(INFO, "ALL_FIXED", "Every DOF is constrained: nothing can move."))
        return
    K_ff = Kr[free][:, free]
    diag = K_ff.diagonal()
    names = {i: key for key, i in dof_map.items()}

    zero_diag = [names[free[i]] for i in np.flatnonzero(diag <= 0)]
    if zero_diag:
        shown = ", ".join(f"{n} {lab}" for n, lab in zero_diag[:MAX_LISTED])
        issues.append(Issue(ERROR, "NO_STIFFNESS", f"No element gives stiffness to: {shown}.",
                            "Connect an element there or constrain it."))
        return

    S = 1.0 / np.sqrt(diag)
    Ks = (sp.diags(S) @ K_ff @ sp.diags(S)).tocsc()
    # Fast test first: a healthy model factorises with no tiny pivots.
    try:
        lu = splu(Ks, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0,
                  options={"SymmetricMode": True})
        if np.abs(lu.U.diagonal()).min() > ZERO_EIG:
            # Not singular. Estimate the smallest eigenvalue by inverse
            # iteration (x <- Ks^-1 x), reusing the factorisation: cheap.
            x = np.random.default_rng(0).standard_normal(Ks.shape[0])
            for _ in range(30):
                y = lu.solve(x)
                x = y / np.linalg.norm(y)
            if 1.0 / np.linalg.norm(lu.solve(x)) > WEAK_EIG:
                return
    except RuntimeError:
        pass

    # Something is (nearly) singular: find the soft modes and explain them.
    n = free.size
    k = min(n, 12)
    if n <= MAX_DENSE_DOF:
        w, V = eigh(Ks.toarray(), subset_by_index=[0, k - 1])
    else:
        w, V = eigsh(Ks, k=min(k, n - 2), sigma=-1e-6, which="LM")
        order = np.argsort(w)
        w, V = w[order], V[:, order]
    zero = w < ZERO_EIG
    weak = (w >= ZERO_EIG) & (w < WEAK_EIG)
    Z = V[:, zero]

    if Z.shape[1]:
        _explain_mechanisms(model, dof_map, Q, free, fixed, sysm["springs"], S, Z, issues)
    if weak.any():
        v = V[:, np.flatnonzero(weak)[0]] * S
        top = np.argsort(-np.abs(v))[:4]
        shown = ", ".join(f"{names[free[i]][0]} {names[free[i]][1]}" for i in top)
        issues.append(Issue(WARNING, "ILL_CONDITIONED", f"The model is almost a mechanism "
                            f"(stiffness ratio {w[weak].min():.1e}); weakest around {shown}. "
                            "Results may be inaccurate.",
                            "Usually a very soft part next to a very stiff one, a near-collinear "
                            "joint, or a very soft spring."))


def _explain_mechanisms(model, dof_map, Q, free, fixed, springs, S, Z, issues):
    """Split the zero-energy modes Z (scaled free coordinates) into rigid-body
    motions of pieces and internal mechanisms, and describe each."""
    names = {i: key for key, i in dof_map.items()}
    # Only rigid supports count as holding here: a spring soft enough to give a
    # zero-energy mode is, numerically, no support at all.
    held = np.array(sorted(set(fixed.tolist())), dtype=int)
    pieces = _components(model)
    rigid_cols = []
    for comp in pieces:
        R, centre, _ = _rigid_vectors(model, comp, dof_map)
        Rr = Q.T @ R                                  # into the rotated system
        C = Rr[held] if held.size else np.zeros((0, 3))
        # combinations of the 3 rigid motions that no support resists
        if C.shape[0]:
            _, sv, Vt = np.linalg.svd(C)
            rank = int((sv > 1e-9 * max(sv.max(), 1)).sum())
            free_combos = Vt[rank:].T
        else:
            free_combos = np.eye(3)
        for a in free_combos.T:
            msg, hint = _describe_rigid(model, a, centre, comp, len(pieces))
            issues.append(Issue(ERROR, "RIGID_BODY", msg, hint))
            rigid_cols.append((Rr @ a)[free] / S)     # same coordinates as Z

    n_internal = Z.shape[1] - len(rigid_cols)
    if n_internal <= 0:
        return
    # remove the rigid part of the zero space; what remains is internal
    Zi = Z.copy()
    if rigid_cols:
        Rb, _ = np.linalg.qr(np.column_stack(rigid_cols))
        Zi = Zi - Rb @ (Rb.T @ Zi)
    U, sv, _ = np.linalg.svd(Zi, full_matrices=False)
    for col in range(n_internal):
        v = np.zeros(len(dof_map))
        v[free] = U[:, col] * S
        u = Q @ v
        trans = {}
        rot = {}
        for (n, lab), i in dof_map.items():
            if lab == "ROTZ":
                rot[n] = abs(u[i])
            else:
                trans[n] = trans.get(n, 0.0) + u[i] ** 2
        mx = max(trans.values()) ** 0.5 if trans else 0.0
        moving = [n for n, t in trans.items() if t ** 0.5 > 0.05 * mx] if mx > 0 else []
        swinging = []
        for eid, el in model.elements.items():
            if _name(model, el) != "ROD":
                continue
            a, b = el["nodes"]
            p, q = np.array(model.nodes[a]), np.array(model.nodes[b])
            e = (q - p) / np.hypot(*(q - p))
            du = np.array([u[dof_map[(b, "UX")]] - u[dof_map[(a, "UX")]],
                           u[dof_map[(b, "UY")]] - u[dof_map[(a, "UY")]]])
            if abs(_cross(e, du)) > 0.05 * mx:
                swinging.append(eid)
        if mx > 0:
            msg = (f"Internal mechanism: node(s) {_ids(moving)} can move without stretching any "
                   "element")
            if swinging:
                msg += f"; rod(s) {_ids(swinging)} swing like a linkage"
            msg += "."
            hint = ("A truss panel with 4 or more sides is not rigid: add a diagonal so every "
                    "panel is a triangle. If these rods are meant to bend, use BEAM.")
        else:
            spun = [n for n, r in rot.items() if r > 0.05 * max(rot.values())]
            msg = (f"Internal mechanism: rotation at node(s) {_ids(spun)} is free (nothing "
                   "resists ROTZ there).")
            hint = "A beam end joined only to rods or plates has a free rotation; fix ROTZ or join it to another beam."
        issues.append(Issue(ERROR, "MECHANISM", msg, hint))


# ================================================================== results
def check_results(model, res):
    """Post-solve sanity checks. Returns a list of Issue."""
    issues = []
    dof_map, F = res["dof_map"], res["F"]
    R = res["reactions"]
    applied = np.zeros(3)
    reacted = np.zeros(3)
    for (n, lab), i in dof_map.items():
        x, y = model.nodes[n]
        for vec, val in ((applied, F[i]), (reacted, R.get((n, lab), 0.0))):
            if lab == "UX":
                vec[0] += val
                vec[2] -= y * val
            elif lab == "UY":
                vec[1] += val
                vec[2] += x * val
            else:
                vec[2] += val
    scale = max(np.abs(applied[:2]).max(), np.abs(reacted[:2]).max(), 1e-300)
    size = _size(model)
    err = np.abs(applied + reacted) / np.array([scale, scale, scale * size])
    if err.max() > 1e-6:
        issues.append(Issue(WARNING, "EQUILIBRIUM", f"Loads and reactions do not balance "
                            f"(relative error {err.max():.1e}): the solution is numerically poor.",
                            "Look for an almost-mechanism or very different stiffnesses."))

    disp = res["displacements"]
    umax = max((abs(v) for (n, lab), v in disp.items() if lab != "ROTZ"), default=0.0)
    if umax > 0.05 * size:
        issues.append(Issue(WARNING, "LARGE_DEFLECTION", f"Largest displacement {umax:.3g} is "
                            f"{umax / size:.0%} of the model size. Linear analysis assumes small "
                            "deflections, so these results are not reliable.",
                            "Check units (e.g. E in Pa with lengths in mm), loads and sections."))

    strain_max, where = 0.0, None
    for eid, r in res["elements"].items():
        mat = model.materials[model.elements[eid]["mat"]]
        if "strain" in r and isinstance(r["strain"], tuple):
            s = max(abs(v) for v in r["strain"])
        else:
            s = abs(r["stress"]) / mat["EX"]
        if s > strain_max:
            strain_max, where = s, eid
    if strain_max > 0.005:
        issues.append(Issue(WARNING, "HIGH_STRAIN", f"Strain reaches {strain_max:.2%} (element "
                            f"{where}). Most metals yield below 0.5 %, so linear elasticity does "
                            "not hold.", "Check units and loads, or the part has failed."))
    return issues

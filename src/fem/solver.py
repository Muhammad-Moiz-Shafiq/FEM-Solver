"""
solver.py - one generic linear static solver for every element type.

SOLVE does five steps:

  1. Number the DOFs     each node gets only the DOFs its elements use
                          (a rod-only node has UX, UY; a beam node adds ROTZ)
  2. Assemble K          K[idx, idx] += k_element   for every element
                          (stored sparse: most entries of K are zero)
  3. Build F             nodal forces from F commands
  4. Apply BCs, solve    split DOFs into free (f) and constrained (c):

                          [K_ff K_fc] [u_f]   [F_f]
                          [K_cf K_cc] [u_c] = [F_c + R]

                          u_c is known (D commands), so the top row gives
                              K_ff u_f = F_f - K_fc u_c
  5. Post-process        reactions  R = K u - F   at the constrained DOFs
                          element results from each element's recover()
                          nodal stresses = average of the element corner
                          stresses at each node (plane elements)

Results are stored in model.results (and also returned).
"""

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from fem.elements import LIBRARY, PLANE_ELEMENTS
from fem.elements.plane import derived
from fem.model import DOF_LABELS

# A pivot this small (on K scaled to unit diagonal) means K is singular:
# the structure can move without resistance (a mechanism).
PIVOT_TOLERANCE = 1e-10


class SolveError(Exception):
    """The model cannot be solved (no elements, mechanism, bad load...)."""


# --------------------------------------------------------------- step 1
def build_dof_map(model):
    """Return {(node id, "UX"/"UY"/"ROTZ"): global equation number}.

    Numbered node by node in increasing node id, and inside a node in the
    order UX, UY, ROTZ. Nodes not attached to any element get no DOFs."""
    needed = {nid: set() for nid in model.nodes}
    for el in model.elements.values():
        element = _element_module(model, el)
        for nid in el["nodes"]:
            needed[nid].update(element.DOFS)

    dof_map = {}
    for nid in sorted(needed):
        for label in DOF_LABELS:
            if label in needed[nid]:
                dof_map[(nid, label)] = len(dof_map)
    return dof_map


def _element_module(model, el):
    return LIBRARY[model.element_types[el["type"]]]


def _element_inputs(model, elem_id, el):
    """Gather what an element function needs: coordinates, material, real."""
    if el["mat"] not in model.materials:
        raise SolveError(f"Element {elem_id}: material {el['mat']} is not defined.")
    if el["real"] not in model.real_constants:
        raise SolveError(f"Element {elem_id}: real constant set {el['real']} is not defined.")
    xy = np.array([model.nodes[nid] for nid in el["nodes"]])
    return xy, model.materials[el["mat"]], model.real_constants[el["real"]]


def _element_dofs(model, el, dof_map):
    """Global equation numbers of this element's DOFs, in the same order as
    the rows of its stiffness matrix (node1 DOFS, node2 DOFS, ...)."""
    element = _element_module(model, el)
    return [dof_map[(nid, label)] for nid in el["nodes"] for label in element.DOFS]


# --------------------------------------------------------------- step 2
def assemble_stiffness(model, dof_map):
    """Global stiffness matrix K, sparse (CSR).

    Same as  K[idx, idx] += k  for each element, but done by listing every
    (row, col, value) triple first; duplicates are summed when the sparse
    matrix is built."""
    rows, cols, vals = [], [], []
    for elem_id, el in model.elements.items():
        element = _element_module(model, el)
        xy, mat, real = _element_inputs(model, elem_id, el)
        try:
            k = element.stiffness(xy, mat, real)
        except ValueError as exc:
            raise SolveError(f"Element {elem_id}: {exc}") from None
        idx = np.array(_element_dofs(model, el, dof_map))
        rows.append(np.repeat(idx, len(idx)))
        cols.append(np.tile(idx, len(idx)))
        vals.append(k.ravel())
    ndof = len(dof_map)
    K = sp.coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                      shape=(ndof, ndof))
    return K.tocsr()


# --------------------------------------------------------------- step 3
def element_loads(model):
    """{elem id: eload} for every element that carries a distributed load.
    eload = {"beam": [(dir, qi, qj)...], "pressure": {edge: p}, "accel": (ax, ay)}"""
    loads = {}
    for eid, items in model.beam_loads.items():
        loads.setdefault(eid, {})["beam"] = items
    for (eid, edge), p in model.edge_pressures.items():
        loads.setdefault(eid, {}).setdefault("pressure", {})[edge] = p
    if any(model.acel):
        for eid in model.elements:
            loads.setdefault(eid, {})["accel"] = model.acel
    return {eid: v for eid, v in loads.items() if eid in model.elements}


def assemble_loads(model, dof_map, eloads):
    """Global load vector F: nodal forces (F command) plus the equivalent
    nodal loads of distributed loads, pressure and gravity."""
    F = np.zeros(len(dof_map))
    for (nid, label), value in model.loads.items():
        if (nid, label) not in dof_map:
            # Silently dropping a load would give a wrong answer, so stop.
            raise SolveError(
                f"Load on node {nid} {label}: that DOF does not exist "
                f"(no element at node {nid} uses {label}).")
        F[dof_map[(nid, label)]] += value
    for eid, eload in eloads.items():
        el = model.elements[eid]
        xy, mat, real = _element_inputs(model, eid, el)
        F[_element_dofs(model, el, dof_map)] += _element_module(model, el).load_vector(
            xy, mat, real, eload)
    return F


def inclined_rotation(model, dof_map):
    """Q with u_global = Q u_rotated. At an inclined-roller node the (UX, UY)
    pair is replaced by (u_t along the surface, u_n normal to it):

        t = (cos a, sin a),  n = (-sin a, cos a),    Q_node = [t n] = [[c, -s], [s, c]]

    Everywhere else Q is the identity. Returns (Q, list of rotated-system
    DOF numbers to fix = the normal DOF of each inclined node)."""
    ndof = len(dof_map)
    Q = sp.lil_matrix((ndof, ndof))
    Q.setdiag(1.0)
    normal_dofs = []
    for nid, angle in model.inclined.items():
        if (nid, "UX") not in dof_map:
            continue
        if (nid, "UX") in model.constraints or (nid, "UY") in model.constraints:
            raise SolveError(f"Node {nid} has an inclined roller and a D on UX/UY; "
                             "use one or the other.")
        ix, iy = dof_map[(nid, "UX")], dof_map[(nid, "UY")]
        c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
        Q[ix, ix], Q[ix, iy] = c, -s
        Q[iy, ix], Q[iy, iy] = s, c
        normal_dofs.append(iy)
    return Q.tocsr(), normal_dofs


# --------------------------------------------------------------- step 4
def solve_free(K_ff, rhs, names):
    """Solve K_ff u = rhs, stopping with a clear message if K_ff is singular.

    K is scaled to unit diagonal first (Ks = S K S, S = 1/sqrt(diag K)) so
    the pivot test does not depend on units or on mixing translations with
    rotations. Then  Ks y = S rhs,  u = S y.
    names[i] = (node, label) of free DOF i, used in error messages."""
    diag = K_ff.diagonal()
    zero = [names[i] for i in np.flatnonzero(np.abs(diag) <= 0.0)]
    if zero:
        raise SolveError(f"No stiffness at DOF(s) {zero[:6]}: add a constraint or element.")

    S = 1.0 / np.sqrt(np.abs(diag))
    Ks = sp.diags(S) @ K_ff @ sp.diags(S)
    try:
        # Keep diagonal pivots so the pivots are those of K itself.
        lu = splu(Ks.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0,
                  options={"SymmetricMode": True})
    except RuntimeError:
        raise SolveError("Stiffness matrix is singular: the model is a mechanism or "
                         "not constrained enough (check D commands).") from None

    pivots = np.abs(lu.U.diagonal())
    worst = int(np.argmin(pivots))
    if pivots[worst] < PIVOT_TOLERANCE:
        node, label = names[lu.perm_c[worst]]
        raise SolveError(
            f"Stiffness matrix is singular (near node {node} {label}): the model is a "
            "mechanism or not constrained enough (check rigid-body motion and D commands).")
    return S * lu.solve(S * rhs)


def apply_supports(model, dof_map, K):
    """Add springs, rotate inclined-roller nodes and list the constrained DOFs.

    Returns a dict:
      K        stiffness with springs added (global axes)
      Q        rotation, u_global = Q u_rotated (identity except inclined nodes)
      Kr       Q^T K Q, the stiffness in the rotated system
      springs  {dof: k}
      fixed    constrained DOF numbers (rotated system), u_fixed their values
      free     the other DOF numbers
    Also used by checks.py to look for mechanisms before solving."""
    # Elastic supports: a spring to ground just adds k to K's diagonal.
    springs = {}
    for key, k in model.springs.items():
        if key not in dof_map:
            raise SolveError(f"Spring on node {key[0]} {key[1]}: that DOF does not exist.")
        springs[dof_map[key]] = k
    if springs:
        idx = np.array(list(springs))
        K = K + sp.csr_matrix((np.array(list(springs.values())), (idx, idx)), shape=K.shape)

    # Inclined rollers: work in a rotated system  K' = Q^T K Q,  F' = Q^T F
    Q, normal_dofs = inclined_rotation(model, dof_map)
    Kr = (Q.T @ K @ Q).tocsr()

    # Constrained DOFs and their prescribed values. A constraint on a DOF
    # the node does not have (e.g. D,ALL on a rod node -> ROTZ) is ignored.
    fixed, u_fixed = [], []
    for key, value in model.constraints.items():
        if key in dof_map:
            fixed.append(dof_map[key])
            u_fixed.append(value)
    fixed += normal_dofs
    u_fixed += [0.0] * len(normal_dofs)
    fixed = np.array(fixed, dtype=int)
    free = np.setdiff1d(np.arange(len(dof_map)), fixed)
    return {"K": K, "Q": Q, "Kr": Kr, "springs": springs, "fixed": fixed,
            "u_fixed": np.array(u_fixed), "free": free}


def solve(model):
    if not model.elements:
        raise SolveError("No elements to solve.")

    warnings = []
    dof_map = build_dof_map(model)
    lonely = [nid for nid in model.nodes if not any((nid, lab) in dof_map for lab in DOF_LABELS)]
    if lonely:
        shown = ", ".join(map(str, lonely[:10])) + (" ..." if len(lonely) > 10 else "")
        warnings.append(f"{len(lonely)} node(s) not attached to any element (ignored): {shown}")

    K = assemble_stiffness(model, dof_map)
    eloads = element_loads(model)
    F = assemble_loads(model, dof_map, eloads)
    if any(model.acel):
        no_dens = sorted({el["mat"] for el in model.elements.values()
                          if not model.materials.get(el["mat"], {}).get("DENS")})
        if no_dens:
            warnings.append(f"ACEL is set but material(s) {no_dens} have no DENS: no weight there.")

    sysm = apply_supports(model, dof_map, K)
    K, Kr, Q = sysm["K"], sysm["Kr"], sysm["Q"]
    springs, fixed, u_fixed, free = sysm["springs"], sysm["fixed"], sysm["u_fixed"], sysm["free"]
    Fr = Q.T @ F

    ur = np.zeros(len(dof_map))           # displacements in the rotated system
    ur[fixed] = u_fixed

    if free.size:
        K_ff = Kr[free][:, free]
        K_fc = Kr[free][:, fixed]
        rhs = Fr[free] - K_fc @ u_fixed
        names = {i: key for key, i in dof_map.items()}
        ur[free] = solve_free(K_ff, rhs, [names[i] for i in free])
    u = Q @ ur                            # back to global x, y

    # ------------------------------------------------------------ step 5
    # Reactions: what the supports must push with so every DOF is in balance.
    # Computed in the rotated system (so an inclined roller gives one normal
    # force), then turned back into global FX, FY.
    Rr = Kr @ ur - Fr
    mask = np.zeros(len(dof_map))
    mask[fixed] = 1.0
    R = Q @ (Rr * mask)
    for i, k in springs.items():          # spring force on the structure = -k u
        R[i] += -k * u[i]
    inclined_xy = {dof_map[(n, lab)] for n in model.inclined if (n, "UX") in dof_map
                   for lab in ("UX", "UY")}
    support_dofs = set(fixed.tolist()) | set(springs) | inclined_xy
    displacements, reactions = {}, {}
    for key, i in dof_map.items():
        displacements[key] = u[i]
        if i in support_dofs:
            reactions[key] = R[i]

    element_results = {}
    for elem_id, el in model.elements.items():
        element = _element_module(model, el)
        xy, mat, real = _element_inputs(model, elem_id, el)
        u_e = u[_element_dofs(model, el, dof_map)]
        element_results[elem_id] = element.recover(xy, mat, real, u_e, eloads.get(elem_id))

    model.results = {
        "dof_map": dof_map,
        "K": K,                           # sparse
        "F": F,
        "u": u,
        "displacements": displacements,   # (node, label) -> value
        "reactions": reactions,           # (node, label) -> value
        "elements": element_results,      # elem id -> dict from recover()
        "nodal_stress": average_nodal_stress(model, element_results),
        "warnings": warnings,
    }
    return model.results


def average_nodal_stress(model, element_results):
    """{node: (sx, sy, sxy, s1, s2, seqv)} averaged over the plane elements
    meeting at each node (like ANSYS PRNSOL,S). Empty if no plane elements."""
    sums, counts = {}, {}
    for elem_id, el in model.elements.items():
        if model.element_types[el["type"]] not in PLANE_ELEMENTS:
            continue
        for nid, s in zip(el["nodes"], element_results[elem_id]["nodal"]):
            sums[nid] = sums.get(nid, 0.0) + s
            counts[nid] = counts.get(nid, 0) + 1
    out = {}
    for nid in sorted(sums):
        sx, sy, sxy = sums[nid] / counts[nid]
        out[nid] = (sx, sy, sxy, *derived(sx, sy, sxy))
    return out

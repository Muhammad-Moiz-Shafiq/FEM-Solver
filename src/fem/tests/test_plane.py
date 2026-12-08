"""
CST and Q4 validation.

1. Element checks     symmetric k, 3 rigid-body modes (rank = 2n - 3)
2. Patch test         irregular mesh, linear displacement field on the boundary
                      -> interior nodes and constant stress must be EXACT.
                      This is the standard proof that an element converges.
3. Uniaxial tension   sx = P/(t h), u = sx L / E, lateral contraction -nu*ex
4. Cantilever         mesh convergence of tip deflection towards
                      Timoshenko beam theory (bending + shear)
5. Commands           RECTMESH / NSEL / PRNSOL,S work end to end

Units N, mm, MPa.
"""

import io

import numpy as np
import pytest
from rich.console import Console

from fem.commands import CommandProcessor
from fem.elements import cst, q4
from fem.mesh import rect_mesh
from fem.model import Model
from fem.solver import solve

E, NU, T = 200e3, 0.3, 1.0
MAT = {"EX": E, "PRXY": NU}


def plane_model(name):
    m = Model()
    m.mp("EX", 1, E)
    m.mp("PRXY", 1, NU)
    m.et(1, name)
    m.r(1, T)
    return m


# ------------------------------------------------------------ 1. element
@pytest.mark.parametrize("module, xy", [
    (cst, [[0, 0], [3, 0.5], [1, 2]]),
    (q4, [[0, 0], [2, 0.2], [2.5, 1.8], [-0.3, 1.5]]),
])
def test_element_matrix(module, xy):
    k = module.stiffness(np.array(xy, float), MAT, (T,))
    n = k.shape[0]
    assert np.allclose(k, k.T)
    assert np.linalg.matrix_rank(k, tol=1e-8 * np.abs(k).max()) == n - 3
    for rigid in ([1, 0] * (n // 2), [0, 1] * (n // 2)):
        assert np.allclose(k @ rigid, 0, atol=1e-9 * np.abs(k).max())


def test_clockwise_nodes_rejected():
    with pytest.raises(ValueError):
        cst.stiffness(np.array([[0, 0], [1, 2], [3, 0.5]], float), MAT, (T,))
    with pytest.raises(ValueError):
        q4.stiffness(np.array([[0, 0], [0, 1], [1, 1], [1, 0]], float), MAT, (T,))


# --------------------------------------------------------- 2. patch test
# Linear field: u = a0 + a1 x + a2 y,  v = b0 + b1 x + b2 y
A0, A1, A2, B0, B1, B2 = 1e-3, 2e-3, -1e-3, -2e-3, 1.5e-3, 3e-3


def exact_u(x, y):
    return A0 + A1 * x + A2 * y, B0 + B1 * x + B2 * y


def exact_stress():
    ex, ey, gxy = A1, B2, A2 + B1
    return E / (1 - NU**2) * np.array([ex + NU * ey, ey + NU * ex, (1 - NU) / 2 * gxy])


def patch_model(name):
    """Square 0..10 with 4 irregular interior nodes (MacNeal-Harder style)."""
    m = plane_model(name)
    pts = {1: (0, 0), 2: (10, 0), 3: (10, 10), 4: (0, 10),
           5: (2, 2), 6: (8, 3), 7: (7, 7), 8: (3, 8)}
    for nid, (x, y) in pts.items():
        m.n(nid, x, y)
    quads = [(1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8), (5, 6, 7, 8)]
    for a, b, c, d in quads:
        if name == "Q4":
            m.e(a, b, c, d)
        else:
            m.e(a, b, c)
            m.e(a, c, d)
    for nid in (1, 2, 3, 4):                         # boundary: exact displacements
        u, v = exact_u(*pts[nid])
        m.d(nid, "UX", u)
        m.d(nid, "UY", v)
    return m, pts


@pytest.mark.parametrize("name", ["CST", "Q4"])
def test_patch_test(name):
    m, pts = patch_model(name)
    res = solve(m)
    for nid in (5, 6, 7, 8):
        u, v = exact_u(*pts[nid])
        assert res["displacements"][(nid, "UX")] == pytest.approx(u, rel=1e-10, abs=1e-14)
        assert res["displacements"][(nid, "UY")] == pytest.approx(v, rel=1e-10, abs=1e-14)
    s = exact_stress()
    for r in res["elements"].values():
        assert np.allclose([r["sx"], r["sy"], r["sxy"]], s, rtol=1e-9)
        assert np.allclose(r["nodal"], np.tile(s, (len(r["nodal"]), 1)), rtol=1e-9)
    # Reactions of a self-equilibrated stress state sum to zero.
    Rx = sum(v for (n, l), v in res["reactions"].items() if l == "UX")
    assert abs(Rx) < 1e-9 * np.abs(s).max() * 10


# ---------------------------------------------------- 3. uniaxial tension
@pytest.mark.parametrize("name", ["CST", "Q4"])
def test_uniaxial_tension(name):
    L, h, P = 10.0, 2.0, 1000.0
    m = plane_model(name)
    rect_mesh(m, 0, L, 0, h, 5, 2)
    m.nsel("S", "LOC", "X", 0)
    for nid in m.selected_nodes():
        m.d(nid, "UX", 0)
    m.d(1, "UY", 0)                                  # node 1 is at (0, 0)
    m.nsel("S", "LOC", "X", L)
    right = m.selected_nodes()                       # 3 nodes: consistent loads P/4, P/2, P/4
    ys = sorted(right, key=lambda n: m.nodes[n][1])
    for nid, share in zip(ys, (0.25, 0.5, 0.25)):
        m.f(nid, "FX", P * share)
    m.nsel("ALL")
    res = solve(m)

    sx = P / (T * h)
    for r in res["elements"].values():
        assert r["sx"] == pytest.approx(sx, rel=1e-9)
        assert r["sy"] == pytest.approx(0, abs=1e-9 * sx)
    for nid in right:
        assert res["displacements"][(nid, "UX")] == pytest.approx(sx * L / E, rel=1e-9)
    top = max(m.nodes, key=lambda n: (m.nodes[n][1], -m.nodes[n][0]))   # (0, h)
    assert res["displacements"][(top, "UY")] == pytest.approx(-NU * sx / E * h, rel=1e-9)


# -------------------------------------------------- 4. cantilever convergence
def cantilever_tip(name, nx, ny, L=10.0, h=1.0, P=1.0):
    m = plane_model(name)
    rect_mesh(m, 0, L, 0, h, nx, ny)
    m.nsel("S", "LOC", "X", 0)
    for nid in m.selected_nodes():                   # clamp the root edge
        m.d(nid, "UX", 0)
        m.d(nid, "UY", 0)
    m.nsel("S", "LOC", "X", L)
    tip = m.selected_nodes()
    for nid in tip:                                  # shear load spread over the tip edge
        y = m.nodes[nid][1]
        share = 0.5 if y in (0.0, h) else 1.0
        m.f(nid, "FY", -P * share / ny)
    m.nsel("ALL")
    res = solve(m)
    return np.mean([res["displacements"][(n, "UY")] for n in tip])


def beam_theory(L=10.0, h=1.0, P=1.0):
    I = T * h**3 / 12
    G = E / (2 * (1 + NU))
    return -(P * L**3 / (3 * E * I) + P * L / (5 / 6 * G * T * h))   # bending + shear


@pytest.mark.parametrize("name, meshes, fine_tol", [
    ("Q4", [(10, 1), (20, 2), (40, 4), (80, 8)], 0.02),
    ("CST", [(10, 1), (20, 2), (40, 4), (80, 8)], 0.06),
])
def test_cantilever_converges(name, meshes, fine_tol):
    exact = beam_theory()
    errors = [abs(cantilever_tip(name, nx, ny) / exact - 1) for nx, ny in meshes]
    assert all(e2 < e1 for e1, e2 in zip(errors, errors[1:])), errors   # error keeps falling
    assert errors[-1] < fine_tol, errors


# -------------------------------------------------------------- 5. commands
def test_plane_commands_end_to_end():
    console = Console(file=io.StringIO(), width=140, color_system=None)
    proc = CommandProcessor(console=console)
    script = """
        MP,EX,1,200e3
        MP,PRXY,1,0.3
        ET,1,Q4
        R,1,1
        RECTMESH,0,10,0,2,10,2
        NSEL,S,LOC,X,0
        D,ALL,UX,0
        NSEL,R,LOC,Y,0
        D,ALL,UY,0
        NSEL,S,LOC,X,10
        F,ALL,FX,100
        NSEL,ALL
        SOLVE
        PRNSOL,S
        PRESOL
    """
    for line in script.strip().splitlines():
        assert proc.execute(line), line
    out = console.file.getvalue()
    assert "NODAL STRESSES" in out and "PLANE ELEMENT STRESSES" in out
    # 3 right-edge nodes x 100 N spread on h=2, t=1 -> mean sx = 150 MPa
    res = proc.model.results
    mean_sx = np.mean([r["sx"] for r in res["elements"].values()])
    assert mean_sx == pytest.approx(150.0, rel=1e-9)

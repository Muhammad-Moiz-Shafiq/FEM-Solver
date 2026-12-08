"""
BEAM validation tests against closed-form Euler-Bernoulli results.
Euler-Bernoulli cubic elements are exact for point loads/moments at nodes,
so FEM and formula should agree to round-off.

Units N, m, Pa.  E = 200e9, A = 1e-3, I = 1e-6, h = 0.1
"""

import math

import numpy as np
import pytest

from fem.elements import beam
from fem.model import Model
from fem.solver import solve

E, A, I, H = 200e9, 1e-3, 1e-6, 0.1
EI = E * I
P = 1000.0


def beam_model():
    m = Model()
    m.mp("EX", 1, E)
    m.et(1, "BEAM")
    m.r(1, A, I, H)
    return m


def line_of_beams(m, x0, y0, x1, y1, nel):
    """Nodes 1..nel+1 evenly spaced from (x0,y0) to (x1,y1), beams between."""
    for k in range(nel + 1):
        t = k / nel
        m.n(k + 1, x0 + t * (x1 - x0), y0 + t * (y1 - y0))
    for k in range(1, nel + 1):
        m.e(k, k + 1)


@pytest.mark.parametrize("nel", [1, 4])
def test_cantilever_tip_load(nel):
    L = 2.0
    m = beam_model()
    line_of_beams(m, 0, 0, L, 0, nel)
    tip = nel + 1
    m.d(1, "ALL", 0)
    m.f(tip, "FY", -P)
    res = solve(m)

    assert res["displacements"][(tip, "UY")] == pytest.approx(-P * L**3 / (3 * EI), rel=1e-10)
    assert res["displacements"][(tip, "ROTZ")] == pytest.approx(-P * L**2 / (2 * EI), rel=1e-10)
    assert res["reactions"][(1, "UY")] == pytest.approx(P, rel=1e-10)
    assert res["reactions"][(1, "ROTZ")] == pytest.approx(P * L, rel=1e-10)
    root = res["elements"][1]
    assert root["moment_i"] == pytest.approx(-P * L, rel=1e-10)          # hogging
    assert root["stress"] == pytest.approx(P * L * (H / 2) / I, rel=1e-10)


def test_cantilever_tip_moment():
    L, M = 1.5, 500.0
    m = beam_model()
    line_of_beams(m, 0, 0, L, 0, 3)
    m.d(1, "ALL", 0)
    m.f(4, "MZ", M)
    res = solve(m)
    assert res["displacements"][(4, "UY")] == pytest.approx(M * L**2 / (2 * EI), rel=1e-10)
    assert res["displacements"][(4, "ROTZ")] == pytest.approx(M * L / EI, rel=1e-10)
    for r in res["elements"].values():                 # constant moment
        assert r["moment_i"] == pytest.approx(M, rel=1e-10)
        assert r["moment_j"] == pytest.approx(M, rel=1e-10)


def test_simply_supported_center_load():
    L = 4.0
    m = beam_model()
    line_of_beams(m, 0, 0, L, 0, 2)
    m.d(1, "UX", 0)
    m.d(1, "UY", 0)
    m.d(3, "UY", 0)
    m.f(2, "FY", -P)
    res = solve(m)
    assert res["displacements"][(2, "UY")] == pytest.approx(-P * L**3 / (48 * EI), rel=1e-10)
    assert res["displacements"][(1, "ROTZ")] == pytest.approx(-P * L**2 / (16 * EI), rel=1e-10)
    assert res["elements"][1]["moment_j"] == pytest.approx(P * L / 4, rel=1e-10)   # sagging
    assert res["reactions"][(1, "UY")] == pytest.approx(P / 2, rel=1e-10)


def test_inclined_cantilever_matches_horizontal():
    """Same cantilever rotated 30 deg, load perpendicular to it: the
    deflection along the beam normal must equal P L^3 / 3EI."""
    L, th = 2.0, math.radians(30)
    c, s = math.cos(th), math.sin(th)
    m = beam_model()
    line_of_beams(m, 0, 0, L * c, L * s, 2)
    m.d(1, "ALL", 0)
    m.f(3, "FX", P * s)          # load along -normal: normal = (-s, c)
    m.f(3, "FY", -P * c)
    res = solve(m)
    ux, uy = res["displacements"][(3, "UX")], res["displacements"][(3, "UY")]
    assert -s * ux + c * uy == pytest.approx(-P * L**3 / (3 * EI), rel=1e-10)
    assert c * ux + s * uy == pytest.approx(0.0, abs=1e-14)     # no axial stretch


def test_axial_load():
    L = 3.0
    m = beam_model()
    line_of_beams(m, 0, 0, L, 0, 3)
    m.d(1, "ALL", 0)
    m.f(4, "FX", P)
    res = solve(m)
    assert res["displacements"][(4, "UX")] == pytest.approx(P * L / (E * A), rel=1e-10)
    assert res["elements"][2]["force"] == pytest.approx(P, rel=1e-10)


def test_beam_and_rod_together():
    """Beam 1-2 and rod 2-3 in a line, both ends fixed, axial load at node 2.
    Two axial springs in parallel:  u2 = P / (EA/L1 + EA_rod/L2).
    Checks the DOF numbering when nodes have different DOF sets."""
    L1, L2, A_rod = 1.0, 2.0, 5e-4
    m = beam_model()
    m.et(2, "ROD")
    m.r(2, A_rod)
    m.n(1, 0, 0)
    m.n(2, L1, 0)
    m.n(3, L1 + L2, 0)
    m.e(1, 2)                      # beam (TYPE 1, REAL 1)
    m.type(2)
    m.real(2)
    m.e(2, 3)                      # rod
    m.d(1, "ALL", 0)
    m.d(3, "ALL", 0)               # ROTZ ignored: node 3 is rod-only
    m.f(2, "FX", P)
    res = solve(m)
    k_total = E * A / L1 + E * A_rod / L2
    assert res["displacements"][(2, "UX")] == pytest.approx(P / k_total, rel=1e-10)
    assert (3, "ROTZ") not in res["dof_map"]
    assert len(res["dof_map"]) == 3 + 3 + 2


def test_beam_matrix_properties():
    xy = np.array([[0.0, 0.0], [1.2, 0.7]])
    k = beam.stiffness(xy, {"EX": E}, (A, I))
    assert np.allclose(k, k.T)
    # Rigid-body motions give no forces: two translations and a rotation.
    L = np.hypot(1.2, 0.7)
    for d in ([1, 0, 0, 1, 0, 0], [0, 1, 0, 0, 1, 0],
              [0, 0, 1, -0.7, 1.2, 1]):               # rotate about node i
        assert np.allclose(k @ d, 0, atol=1e-6 * E * I / L**3)
    assert np.linalg.matrix_rank(k) == 3

"""
ROD validation tests. Run from the project folder:   python -m pytest -v

Test 1 - single bar:     delta = P L / (E A)
Test 2 - 3-bar truss:    hand solution below (also in tests/three_bar_truss.apdl)
Test 3 - element matrix: inclined rod k checked against the textbook formula
Test 4 - mechanism:      solver must refuse an unconstrained model

3-bar truss (units N, m, Pa)
----------------------------
    node 2 (0,1)    node 3 (1,1)          E = 70e9, A = 1e-4  ->  EA = 7e6 N
         |         /                      P = 10 000 N downward at node 1
      el 1|      / el 2
         |    /                           el 1: 1->2  vertical,  L = 1
  4 -----1                                el 2: 1->3  45 deg,    L = sqrt(2)
   el 3   |                               el 3: 1->4  horizontal (pointing -x), L = 1
          v P

Only node 1 is free -> 2 equations. Each bar adds (EA/L)[c c, c s; c s, s s]:
    el 1 (c=0, s=1, L=1)          : EA [0 0; 0 1]
    el 2 (c=s=1/sqrt2, L=sqrt2)   : EA b [1 1; 1 1],   b = 1/(2 sqrt2)
    el 3 (c=-1, s=0, L=1)         : EA [1 0; 0 0]

    K = EA [1+b  b ; b  1+b],   det = EA^2 (1+2b)

    ux =  b P      / (EA (1+2b)) =  2.9587e-4 m
    uy = -(1+b) P  / (EA (1+2b)) = -1.1327e-3 m

Bar forces N = (EA/L) * e . (u_j - u_i), e = unit vector i->j:
    N1 = -EA uy             =  7929 N tension
    N2 = -EA (ux + uy) / 2  =  2929 N tension
    N3 =  EA ux             =  2071 N tension
Check node 1:  x: -N3 + N2/sqrt2 = 0,   y: N1 + N2/sqrt2 - P = 0   OK
"""

import math

import numpy as np
import pytest

from fem.elements import rod
from fem.model import Model
from fem.solver import SolveError, solve

E, A = 70e9, 1e-4
EA = E * A
P = 10_000.0


def build_three_bar_truss():
    m = Model()
    m.mp("EX", 1, E)
    m.et(1, "ROD")
    m.r(1, A)
    m.n(1, 0, 0)
    m.n(2, 0, 1)
    m.n(3, 1, 1)
    m.n(4, -1, 0)
    m.e(1, 2)
    m.e(1, 3)
    m.e(1, 4)
    for nid in (2, 3, 4):
        m.d(nid, "ALL", 0)
    m.f(1, "FY", -P)
    return m


def test_single_bar_axial():
    L = 2.0
    m = Model()
    m.mp("EX", 1, E)
    m.et(1, "ROD")
    m.r(1, A)
    m.n(1, 0, 0)
    m.n(2, L, 0)
    m.e(1, 2)
    m.d(1, "ALL", 0)
    m.d(2, "UY", 0)
    m.f(2, "FX", P)
    res = solve(m)

    assert res["displacements"][(2, "UX")] == pytest.approx(P * L / EA, rel=1e-12)
    assert res["elements"][1]["force"] == pytest.approx(P, rel=1e-12)
    assert res["elements"][1]["stress"] == pytest.approx(P / A, rel=1e-12)
    assert res["reactions"][(1, "UX")] == pytest.approx(-P, rel=1e-12)


def test_three_bar_truss_hand_solution():
    res = solve(build_three_bar_truss())

    b = 1 / (2 * math.sqrt(2))
    ux = b * P / (EA * (1 + 2 * b))
    uy = -(1 + b) * P / (EA * (1 + 2 * b))
    assert res["displacements"][(1, "UX")] == pytest.approx(ux, rel=1e-10)
    assert res["displacements"][(1, "UY")] == pytest.approx(uy, rel=1e-10)

    forces = {eid: r["force"] for eid, r in res["elements"].items()}
    assert forces[1] == pytest.approx(-EA * uy, rel=1e-10)
    assert forces[2] == pytest.approx(-EA * (ux + uy) / 2, rel=1e-10)
    assert forces[3] == pytest.approx(EA * ux, rel=1e-10)

    # Global equilibrium: reactions cancel the applied load.
    Rx = sum(v for (n, lab), v in res["reactions"].items() if lab == "UX")
    Ry = sum(v for (n, lab), v in res["reactions"].items() if lab == "UY")
    assert Rx == pytest.approx(0.0, abs=1e-8)
    assert Ry == pytest.approx(P, rel=1e-10)


def test_inclined_rod_matrix():
    # 30 degree rod, L = 2: compare to EA/L [c^2 cs -c^2 -cs; ...]
    th, L = math.radians(30), 2.0
    xy = np.array([[0, 0], [L * math.cos(th), L * math.sin(th)]])
    k = rod.stiffness(xy, {"EX": E}, (A,))
    c, s = math.cos(th), math.sin(th)
    expected = EA / L * np.array([
        [c*c, c*s, -c*c, -c*s],
        [c*s, s*s, -c*s, -s*s],
        [-c*c, -c*s, c*c, c*s],
        [-c*s, -s*s, c*s, s*s]])
    assert np.allclose(k, expected, rtol=1e-12)
    assert np.allclose(k, k.T)                          # symmetric
    assert np.allclose(k @ [1, 0, 1, 0], 0)             # rigid shift x -> no force
    assert np.allclose(k @ [0, 1, 0, 1], 0)             # rigid shift y -> no force


def test_unconstrained_model_is_rejected():
    m = Model()
    m.mp("EX", 1, E)
    m.et(1, "ROD")
    m.r(1, A)
    m.n(1, 0, 0)
    m.n(2, 1, 0)
    m.e(1, 2)
    m.d(1, "ALL", 0)            # node 2 can still move in UY -> mechanism
    m.f(2, "FX", P)
    with pytest.raises(SolveError):
        solve(m)

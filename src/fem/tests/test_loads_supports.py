"""
Load types and support types, each against a closed-form result.

Units N, m, Pa.  Beam: E = 200e9, A = 1e-3, I = 1e-6, h = 0.1
"""

import io
import math
import os

import numpy as np
import pytest
from rich.console import Console

from fem.commands import CommandProcessor
from fem.mesh import rect_mesh
from fem.model import Model
from fem.plot import Plotter
from fem.solver import SolveError, solve
from fem.supports import apply_support

E, A, I, H = 200e9, 1e-3, 1e-6, 0.1
EI, EA = E * I, E * A
W, P, L = 2000.0, 1000.0, 3.0


def beam(nel=1, length=L, angle=0.0):
    """nel BEAM elements from node 1 at the origin, at 'angle' degrees."""
    m = Model()
    m.mp("EX", 1, E)
    m.et(1, "BEAM")
    m.r(1, A, I, H)
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    for k in range(nel + 1):
        m.n(k + 1, k * length / nel * c, k * length / nel * s)
    for k in range(1, nel + 1):
        m.e(k, k + 1)
    return m


def total(res, label):
    return sum(v for (n, l), v in res["reactions"].items() if l == label)


# =========================================================== distributed loads
@pytest.mark.parametrize("nel", [1, 2, 4])
def test_simply_supported_uniform_load(nel):
    m = beam(nel)
    apply_support(m, 1, "PIN")
    apply_support(m, nel + 1, "ROLLER")
    for e in m.elements:
        m.beamload(e, "GY", -W)
    res = solve(m)
    assert res["reactions"][(1, "UY")] == pytest.approx(W * L / 2, rel=1e-10)
    assert res["reactions"][(nel + 1, "UY")] == pytest.approx(W * L / 2, rel=1e-10)
    assert res["displacements"][(1, "ROTZ")] == pytest.approx(-W * L**3 / (24 * EI), rel=1e-10)
    m_max = max((r["moment_max"] for r in res["elements"].values()), key=abs)
    assert m_max == pytest.approx(W * L**2 / 8, rel=1e-10)            # sagging +
    if nel % 2 == 0:
        mid = nel // 2 + 1
        assert res["displacements"][(mid, "UY")] == pytest.approx(
            -5 * W * L**4 / (384 * EI), rel=1e-10)


def test_cantilever_uniform_load():
    m = beam(1)
    apply_support(m, 1, "FIXED")
    m.beamload(1, "LY", -W)
    res = solve(m)
    assert res["displacements"][(2, "UY")] == pytest.approx(-W * L**4 / (8 * EI), rel=1e-10)
    assert res["displacements"][(2, "ROTZ")] == pytest.approx(-W * L**3 / (6 * EI), rel=1e-10)
    assert res["reactions"][(1, "UY")] == pytest.approx(W * L, rel=1e-10)
    assert res["reactions"][(1, "ROTZ")] == pytest.approx(W * L**2 / 2, rel=1e-10)
    r = res["elements"][1]
    assert r["moment_i"] == pytest.approx(-W * L**2 / 2, rel=1e-10)    # hogging at root
    assert r["moment_j"] == pytest.approx(0.0, abs=1e-6)
    assert r["shear_i"] == pytest.approx(W * L, rel=1e-10)


def test_cantilever_triangular_load():
    """w0 at the root falling to 0 at the free tip: tip deflection w0 L^4/(30 EI)."""
    m = beam(1)
    apply_support(m, 1, "FIXED")
    m.beamload(1, "GY", -W, 0.0)
    res = solve(m)
    assert res["displacements"][(2, "UY")] == pytest.approx(-W * L**4 / (30 * EI), rel=1e-10)
    assert res["reactions"][(1, "UY")] == pytest.approx(W * L / 2, rel=1e-10)
    assert res["elements"][1]["moment_i"] == pytest.approx(-W * L**2 / 6, rel=1e-10)


def test_axial_distributed_load():
    m = beam(1)
    apply_support(m, 1, "FIXED")
    m.beamload(1, "LX", W)
    res = solve(m)
    assert res["displacements"][(2, "UX")] == pytest.approx(W * L**2 / (2 * EA), rel=1e-10)
    assert res["elements"][1]["force_i"] == pytest.approx(W * L, rel=1e-10)
    assert res["elements"][1]["force_j"] == pytest.approx(0.0, abs=1e-6)


def test_inclined_beam_vertical_load_equilibrium():
    """30 deg beam, PIN + PIN, GY load per length of the beam: sum FY = w L."""
    m = beam(3, angle=30)
    apply_support(m, 1, "PIN")
    apply_support(m, 4, "PIN")
    for e in m.elements:
        m.beamload(e, "GY", -W)
    res = solve(m)
    assert total(res, "UY") == pytest.approx(W * L, rel=1e-10)
    assert total(res, "UX") == pytest.approx(0.0, abs=1e-6)


# ===================================================================== gravity
def test_hanging_rod_self_weight():
    rho, g, length = 7850.0, 9.81, 10.0
    m = Model()
    m.mp("EX", 1, E)
    m.mp("DENS", 1, rho)
    m.et(1, "ROD")
    m.r(1, A)
    m.n(1, 0, 0)
    m.n(2, 0, -length)
    m.e(1, 2)
    apply_support(m, 1, "PIN")
    m.d(2, "UX", 0)
    m.set_acel(0, g)                          # ANSYS convention: weight acts in -y
    res = solve(m)
    assert res["displacements"][(2, "UY")] == pytest.approx(-rho * g * length**2 / (2 * E),
                                                             rel=1e-10)
    assert res["reactions"][(1, "UY")] == pytest.approx(rho * A * length * g, rel=1e-10)


def test_beam_self_weight_equals_uniform_load():
    rho, g = 7850.0, 9.81
    m = beam(2)
    m.mp("DENS", 1, rho)
    apply_support(m, 1, "PIN")
    apply_support(m, 3, "ROLLER")
    m.set_acel(0, g)
    w = rho * A * g
    res = solve(m)
    assert res["displacements"][(2, "UY")] == pytest.approx(-5 * w * L**4 / (384 * EI), rel=1e-10)


@pytest.mark.parametrize("name", ["CST", "Q4"])
def test_plate_self_weight(name):
    rho, g, t = 2700.0, 9.81, 0.002
    m = Model()
    m.mp("EX", 1, 70e9)
    m.mp("PRXY", 1, 0.33)
    m.mp("DENS", 1, rho)
    m.et(1, name)
    m.r(1, t)
    rect_mesh(m, 0, 1.0, 0, 0.5, 4, 2)
    m.nsel("S", "LOC", "X", 0)
    for n in m.selected_nodes():
        apply_support(m, n, "PIN")
    m.nsel("ALL")
    m.set_acel(0, g)
    res = solve(m)
    assert total(res, "UY") == pytest.approx(rho * g * t * 1.0 * 0.5, rel=1e-10)


# =============================================================== edge pressure
@pytest.mark.parametrize("name", ["CST", "Q4"])
@pytest.mark.parametrize("p", [100e6, -100e6])
def test_edge_pressure_uniform_stress(name, p):
    """Pressure p on the right edge: sx = -p everywhere (p > 0 pushes = compression)."""
    m = Model()
    m.mp("EX", 1, E)
    m.mp("PRXY", 1, 0.3)
    m.et(1, name)
    m.r(1, 0.01)
    rect_mesh(m, 0, 1.0, 0, 0.2, 5, 2)
    m.nsel("S", "LOC", "X", 0)
    for n in m.selected_nodes():
        m.d(n, "UX", 0)
    m.d(1, "UY", 0)
    m.nsel("S", "LOC", "X", 1.0)
    assert m.sf_pressure(p) == 2
    m.nsel("ALL")
    res = solve(m)
    for r in res["elements"].values():
        assert r["sx"] == pytest.approx(-p, rel=1e-9)
        assert r["sy"] == pytest.approx(0.0, abs=1e-6 * abs(p))
    assert total(res, "UX") == pytest.approx(p * 0.01 * 0.2, rel=1e-9)


def test_pressure_only_on_free_edges():
    m = Model()
    m.mp("EX", 1, E)
    m.mp("PRXY", 1, 0.3)
    m.et(1, "Q4")
    m.r(1, 1.0)
    rect_mesh(m, 0, 2, 0, 1, 2, 1)
    m.nsel("S", "LOC", "X", 1)                # the middle line is inside the plate
    with pytest.raises(ValueError):
        m.sf_pressure(5)


# ==================================================================== supports
def test_propped_cantilever():
    m = beam(2)
    apply_support(m, 1, "FIXED")
    apply_support(m, 3, "ROLLER")
    for e in m.elements:
        m.beamload(e, "GY", -W)
    res = solve(m)
    assert res["reactions"][(3, "UY")] == pytest.approx(3 * W * L / 8, rel=1e-10)
    assert res["reactions"][(1, "UY")] == pytest.approx(5 * W * L / 8, rel=1e-10)
    assert res["reactions"][(1, "ROTZ")] == pytest.approx(W * L**2 / 8, rel=1e-10)


def test_fixed_fixed_beam():
    m = beam(2)
    apply_support(m, 1, "FIXED")
    apply_support(m, 3, "FIXED")
    for e in m.elements:
        m.beamload(e, "GY", -W)
    res = solve(m)
    assert res["displacements"][(2, "UY")] == pytest.approx(-W * L**4 / (384 * EI), rel=1e-10)
    assert res["elements"][1]["moment_i"] == pytest.approx(-W * L**2 / 12, rel=1e-10)
    assert res["elements"][1]["moment_j"] == pytest.approx(W * L**2 / 24, rel=1e-10)


def test_guided_cantilever_slider():
    """FIXED root, SLIDERY tip (moves in y, cannot rotate): delta = P L^3 / 12EI."""
    m = beam(1)
    apply_support(m, 1, "FIXED")
    apply_support(m, 2, "SLIDERY")
    m.f(2, "FY", -P)
    res = solve(m)
    assert res["displacements"][(2, "UY")] == pytest.approx(-P * L**3 / (12 * EI), rel=1e-10)
    assert res["displacements"][(2, "ROTZ")] == 0.0
    # tip wants to turn clockwise under the downward load, so the guide pushes CCW (+)
    assert res["reactions"][(2, "ROTZ")] == pytest.approx(P * L / 2, rel=1e-10)


def test_spring_support():
    k = 5e5
    m = beam(1)
    apply_support(m, 1, "FIXED")
    apply_support(m, 2, "SPRING", "UY", k)
    m.f(2, "FY", -P)
    res = solve(m)
    u = -P / (k + 3 * EI / L**3)
    assert res["displacements"][(2, "UY")] == pytest.approx(u, rel=1e-10)
    assert res["reactions"][(2, "UY")] == pytest.approx(-k * u, rel=1e-10)
    assert total(res, "UY") == pytest.approx(P, rel=1e-10)


def test_inclined_roller():
    """Rod along x, PIN at node 1, roller on a 45 deg slope at node 2, load -P in y.
    Hand: R_normal = P sqrt2 -> (FX, FY) = (-P, P); rod in compression N = -P;
    node 2 slides along the slope, so UY = UX = N L / EA."""
    m = Model()
    m.mp("EX", 1, E)
    m.et(1, "ROD")
    m.r(1, A)
    m.n(1, 0, 0)
    m.n(2, L, 0)
    m.e(1, 2)
    apply_support(m, 1, "PIN")
    apply_support(m, 2, "INCLINED", 45)
    m.f(2, "FY", -P)
    res = solve(m)
    assert res["reactions"][(2, "UX")] == pytest.approx(-P, rel=1e-10)
    assert res["reactions"][(2, "UY")] == pytest.approx(P, rel=1e-10)
    assert res["elements"][1]["force"] == pytest.approx(-P, rel=1e-10)
    ux = -P * L / EA
    assert res["displacements"][(2, "UX")] == pytest.approx(ux, rel=1e-10)
    assert res["displacements"][(2, "UY")] == pytest.approx(ux, rel=1e-10)


def test_inclined_roller_at_zero_equals_roller():
    a, b = beam(2), beam(2)
    for m, kind in ((a, ("ROLLER",)), (b, ("INCLINED", 0))):
        apply_support(m, 1, "PIN")
        apply_support(m, 3, *kind)
        m.f(2, "FY", -P)
    ra, rb = solve(a), solve(b)
    assert ra["displacements"][(2, "UY")] == pytest.approx(rb["displacements"][(2, "UY")])
    assert rb["reactions"][(3, "UY")] == pytest.approx(P / 2)


@pytest.mark.parametrize("supports", [
    [(1, "PIN")],                       # beam spins about the pin
    [(1, "ROLLER"), (3, "ROLLER")],     # nothing stops sliding along x
])
def test_too_few_reactions_is_a_mechanism(supports):
    m = beam(2)
    for n, kind in supports:
        apply_support(m, n, kind)
    m.f(2, "FY", -P)
    with pytest.raises(SolveError):
        solve(m)


def test_free_removes_support():
    m = beam(1)
    apply_support(m, 1, "FIXED")
    apply_support(m, 1, "FREE")
    assert not m.constraints


# ===================================================================== commands
def test_commands_and_plots(tmp_path):
    console = Console(file=io.StringIO(), width=160, color_system=None)
    proc = CommandProcessor(console=console)
    proc.plotter = Plotter(proc.model)
    script = """
        MP,EX,1,200e9
        MP,DENS,1,7850
        ET,1,BEAM
        R,1,1e-3,1e-6,0.1
        N,1,0,0
        N,2,1.5,0
        N,3,3,0
        E,1,2
        E,2,3
        SUPPORT
        SUPPORT,1,PIN
        SUPPORT,3,INCLINED,30
        SUPPORT,2,SPRING,UY,1e6
        BEAMLOAD,ALL,GY,-2000
        BEAMLOAD,1,LY,-500,0
        ACEL,0,9.81
        DLIST
        FLIST
        EPLOT
        SOLVE
        PRESOL
        PRRSOL
        PLSTRESS
        BLDELE,ALL
        HELP,SUPPORT
    """
    for line in script.strip().splitlines():
        assert proc.execute(line), line
        if line.strip() in ("EPLOT", "PLSTRESS"):
            proc.plotter.fig.savefig(tmp_path / f"{line.strip()}.png")
    out = console.file.getvalue()
    for text in ("SUPPORT TYPES", "SUPPORTS", "BEAM DISTRIBUTED LOADS", "INCLINED", "M max"):
        assert text in out, text
    assert not proc.model.beam_loads

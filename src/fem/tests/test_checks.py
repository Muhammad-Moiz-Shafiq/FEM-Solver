"""
Physics / geometry verifier: every bad model must be caught with the right
explanation, and every good model must pass with no errors.
"""

import io
import os

import pytest
from rich.console import Console

from fem.checks import ERROR, check_model, check_results, has_errors
from fem.commands import CommandProcessor
from fem.mesh import rect_mesh
from fem.model import Model
from fem.solver import solve
from fem.supports import apply_support

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")


def codes(issues, level=None):
    return {i.code for i in issues if level is None or i.level == level}


def text(issues):
    return " ".join(i.message for i in issues)


def rods(points, members, area=1e-4):
    m = Model()
    m.mp("EX", 1, 200e9)
    m.et(1, "ROD")
    m.r(1, area)
    for nid, (x, y) in points.items():
        m.n(nid, x, y)
    for a, b in members:
        m.e(a, b)
    return m


def beams(n_nodes=3, length=2.0):
    m = Model()
    m.mp("EX", 1, 200e9)
    m.et(1, "BEAM")
    m.r(1, 1e-3, 1e-6, 0.1)
    for k in range(n_nodes):
        m.n(k + 1, k * length / (n_nodes - 1), 0)
    for k in range(1, n_nodes):
        m.e(k, k + 1)
    return m


def plate(name="Q4"):
    m = Model()
    m.mp("EX", 1, 200e9)
    m.mp("PRXY", 1, 0.3)
    m.et(1, name)
    m.r(1, 0.01)
    return m


# =============================================== the "beam made of rods" cases
def test_straight_line_of_rods_under_side_load():
    """A textbook beam modelled with rods in a line: the middle joints have
    no stiffness across the line -> the classic ANSYS pivot error."""
    m = rods({1: (0, 0), 2: (1, 0), 3: (2, 0)}, [(1, 2), (2, 3)])
    apply_support(m, 1, "PIN")
    apply_support(m, 3, "ROLLER")
    m.f(2, "FY", -1000)
    issues = check_model(m)
    assert "UNSTABLE_JOINT" in codes(issues, ERROR)
    assert "Joint 2" in text(issues) and "90 deg" in text(issues)
    assert "no path to the supports" in text(issues)


def test_single_rod_end_free_sideways():
    m = rods({1: (0, 0), 2: (1, 0)}, [(1, 2)])
    apply_support(m, 1, "PIN")
    m.f(2, "FX", 10)
    issues = check_model(m)
    assert "UNSTABLE_JOINT" in codes(issues, ERROR)
    assert "only one rod" in text(issues)


def test_side_support_fixes_collinear_joint():
    m = rods({1: (0, 0), 2: (1, 0), 3: (2, 0)}, [(1, 2), (2, 3)])
    apply_support(m, 1, "PIN")
    apply_support(m, 2, "ROLLER")      # blocks UY at the joint
    apply_support(m, 3, "ROLLER")
    m.f(2, "FX", 10)
    assert not has_errors(check_model(m))


def warren(missing_diagonal=False):
    """Bottom chord 1-2-3, top chord 4-5, diagonals make triangles."""
    pts = {1: (0, 0), 2: (2, 0), 3: (4, 0), 4: (1, 1), 5: (3, 1)}
    members = [(1, 2), (2, 3), (4, 5), (1, 4), (4, 2), (2, 5), (5, 3)]
    if missing_diagonal:
        members.remove((2, 5))
    m = rods(pts, members)
    apply_support(m, 1, "PIN")
    apply_support(m, 3, "ROLLER")
    m.f(2, "FY", -1000)
    return m


def test_triangulated_truss_is_fine_and_determinate():
    issues = check_model(warren())
    assert not has_errors(issues)
    assert "DETERMINATE" in codes(issues)
    res = solve(warren())
    assert not has_errors(check_results(warren(), res))


def test_truss_with_a_missing_diagonal_is_a_mechanism():
    issues = check_model(warren(missing_diagonal=True))
    assert "TOO_FEW" in codes(issues, ERROR)          # counting: 6 + 3 < 10
    assert "MECHANISM" in codes(issues, ERROR)        # and the actual motion
    assert "swing like a linkage" in text(issues)


def test_square_frame_without_diagonal():
    m = rods({1: (0, 0), 2: (1, 0), 3: (1, 1), 4: (0, 1)}, [(1, 2), (2, 3), (3, 4), (4, 1)])
    apply_support(m, 1, "PIN")
    apply_support(m, 2, "ROLLER")
    m.f(3, "FX", 100)
    issues = check_model(m)
    assert "MECHANISM" in codes(issues, ERROR)
    assert "triangle" in " ".join(i.hint for i in issues)


# ======================================================= rigid-body motions
def test_beam_on_a_single_pin_spins_about_it():
    m = beams()
    apply_support(m, 1, "PIN")
    m.f(2, "FY", -100)
    issues = check_model(m)
    assert "RIGID_BODY" in codes(issues, ERROR)
    assert "spin about node 1" in text(issues)


def test_two_rollers_slide_along_x():
    m = beams()
    apply_support(m, 1, "ROLLER")
    apply_support(m, 3, "ROLLER")
    m.f(2, "FY", -100)
    issues = check_model(m)
    assert "slide along x" in text(issues)


def test_reactions_through_one_point():
    """PIN at node 1 and a ROLLERY at node 3: the roller's reaction is along
    the beam axis and passes through the pin, so the beam can still spin."""
    m = beams()
    apply_support(m, 1, "PIN")
    apply_support(m, 3, "ROLLERY")
    m.f(2, "FY", -100)
    issues = check_model(m)
    assert "spin about node 1" in text(issues)
    assert "pass" in text(issues)


def test_no_supports_at_all():
    m = beams()
    m.f(2, "FY", -100)
    assert "NO_SUPPORT" in codes(check_model(m), ERROR)


def test_separate_unsupported_piece():
    m = beams()
    apply_support(m, 1, "FIXED")
    m.n(10, 5, 0)
    m.n(11, 6, 0)
    m.e(10, 11)                                       # a second, loose beam
    issues = check_model(m)
    assert "NO_SUPPORT" in codes(issues, ERROR)
    assert "element(s) 3" in text(issues)


# ========================================================= loads and supports
def test_moment_on_truss_joint():
    m = warren()
    m.f(2, "MZ", 50)
    issues = check_model(m)
    assert "MOMENT_ON_ROD" in codes(issues, ERROR)


def test_no_load_and_load_on_support():
    m = beams()
    apply_support(m, 1, "FIXED")
    assert "NO_LOAD" in codes(check_model(m))
    m.f(1, "FY", 10)
    assert "LOAD_ON_SUPPORT" in codes(check_model(m))


def test_inclined_and_d_conflict():
    m = beams()
    apply_support(m, 1, "FIXED")
    apply_support(m, 3, "INCLINED", 30)
    m.d(3, "UY", 0)
    m.f(2, "FY", -1)
    assert "SUPPORT_CONFLICT" in codes(check_model(m), ERROR)


# ================================================================ definitions
def test_missing_and_bad_properties():
    m = plate()
    del m.materials[1]["PRXY"]
    m.r(1, -0.01)
    rect_mesh(m, 0, 1, 0, 1, 1, 1)
    c = codes(check_model(m), ERROR)
    assert {"NO_PRXY", "BAD_SECTION"} <= c


def test_beam_without_izz_and_rod_with_beam_section():
    m = beams()
    m.r(1, 1e-3)
    apply_support(m, 1, "FIXED")
    m.f(3, "FY", -1)
    assert "NO_IZZ" in codes(check_model(m), ERROR)
    t = warren()
    t.r(1, 1e-4, 1e-6, 0.1)
    assert "EXTRA_REAL" in codes(check_model(t))


def test_undefined_material():
    m = beams()
    m.materials.clear()
    apply_support(m, 1, "FIXED")
    assert "NO_MATERIAL" in codes(check_model(m), ERROR)


# ============================================================ element shapes
def test_clockwise_twisted_and_collapsed_elements():
    m = plate("Q4")
    for nid, xy in {1: (0, 0), 2: (1, 0), 3: (1, 1), 4: (0, 1), 5: (0.2, 0.8)}.items():
        m.n(nid, *xy)
    m.elements[1] = {"type": 1, "mat": 1, "real": 1, "nodes": [1, 4, 3, 2]}   # clockwise
    m.elements[2] = {"type": 1, "mat": 1, "real": 1, "nodes": [1, 2, 5, 3]}   # re-entrant
    c = codes(check_model(m), ERROR)
    assert {"CLOCKWISE", "TWISTED_Q4"} <= c

    t = plate("CST")
    for nid, xy in {1: (0, 0), 2: (1, 0), 3: (2, 0)}.items():
        t.n(nid, *xy)
    t.elements[1] = {"type": 1, "mat": 1, "real": 1, "nodes": [1, 2, 3]}
    assert "COLLAPSED" in codes(check_model(t), ERROR)


def test_zero_length_rod():
    m = rods({1: (0, 0), 2: (0, 0)}, [])
    m.elements[1] = {"type": 1, "mat": 1, "real": 1, "nodes": [1, 2]}
    assert "ZERO_LENGTH" in codes(check_model(m), ERROR)


def test_stretched_elements_warn():
    m = plate()
    rect_mesh(m, 0, 10, 0, 0.1, 2, 1)
    m.nsel("S", "LOC", "X", 0)
    for n in m.selected_nodes():
        apply_support(m, n, "PIN")
    m.f(3, "FY", -1)
    assert "ASPECT_RATIO" in codes(check_model(m))


# ============================================================== connectivity
def test_coincident_unjoined_nodes():
    m = beams(2)
    m.n(3, 2, 0)                                      # on top of node 2
    m.n(4, 4, 0)
    m.e(3, 4)
    apply_support(m, 1, "FIXED")
    apply_support(m, 4, "FIXED")
    m.f(2, "FY", -1)
    assert "COINCIDENT" in codes(check_model(m))


def test_hanging_node_and_duplicate_element():
    m = beams(2)                                      # beam 1-2 from x=0 to 2
    m.n(3, 1, 0)                                      # sits on the beam, not joined
    m.n(4, 1, 1)
    m.e(3, 4)
    m.e(1, 2)                                         # duplicate of element 1
    apply_support(m, 1, "FIXED")
    apply_support(m, 4, "FIXED")
    m.f(2, "FY", -1)
    c = codes(check_model(m))
    assert {"HANGING_NODE", "DUPLICATE_ELEMENT"} <= c


def test_beam_meeting_plate_is_a_hinge():
    m = plate()
    rect_mesh(m, 0, 1, 0, 1, 1, 1)
    m.et(2, "BEAM")
    m.r(2, 1e-3, 1e-6, 0.1)
    m.n(10, 2, 1)
    m.type(2)
    m.real(2)
    m.e(3, 10)                                        # node 3 = (1, 1) corner
    m.nsel("S", "LOC", "X", 0)
    for n in m.selected_nodes():
        apply_support(m, n, "PIN")
    m.nsel("ALL")
    m.f(10, "FY", -1)
    issues = check_model(m)
    assert "BEAM_PLATE_HINGE" in codes(issues)
    assert has_errors(issues)                        # the beam swings about node 3


# ================================================================ conditioning
def test_nearly_collinear_joint_warns():
    sag = 1e-4
    m = rods({1: (0, 0), 2: (1, -sag), 3: (2, 0)}, [(1, 2), (2, 3)])
    apply_support(m, 1, "PIN")
    apply_support(m, 3, "PIN")
    m.f(2, "FY", -1)
    issues = check_model(m)
    assert not has_errors(issues)
    assert "NEAR_COLLINEAR" in codes(issues)


def test_soft_spring_ill_conditioned_and_too_soft_spring_is_no_support():
    """Beam on a pin, held against spinning only by a spring at node 3.
    k = 1 N/m (~1e-7 of the beam's stiffness): solvable but numerically shaky.
    k = 1e-3: so soft it counts as nothing -> the beam spins about the pin."""
    def model(k):
        m = beams()
        apply_support(m, 1, "PIN")
        apply_support(m, 3, "SPRING", "UY", k)
        m.f(2, "FY", -1)
        return m
    issues = check_model(model(1.0))
    assert not has_errors(issues)
    assert "ILL_CONDITIONED" in codes(issues)
    issues = check_model(model(1e-3))
    assert "RIGID_BODY" in codes(issues, ERROR)
    assert "spin about node 1" in text(issues)


# ===================================================================== results
def test_large_deflection_and_strain_after_solve():
    m = beams()
    m.materials[1]["EX"] = 200e3                      # MPa used with metres: units mix-up
    apply_support(m, 1, "FIXED")
    m.f(3, "FY", -1000)
    res = solve(m)
    c = codes(check_results(m, res))
    assert {"LARGE_DEFLECTION", "HIGH_STRAIN"} <= c
    assert "EQUILIBRIUM" not in c


# ======================================================== good models pass
@pytest.mark.parametrize("name", ["three_bar_truss", "portal_frame", "cantilever_plate",
                                  "supports_and_loads"])
def test_examples_have_no_errors(name):
    console = Console(file=io.StringIO(), width=160, color_system=None)
    proc = CommandProcessor(console=console)
    assert proc.execute(f"/INPUT,{os.path.join(EXAMPLES, name + '.inp')}")
    out = console.file.getvalue()
    assert "ERROR" not in out


def test_solve_refuses_and_check_explains():
    console = Console(file=io.StringIO(), width=160, color_system=None)
    proc = CommandProcessor(console=console)
    for line in ["MP,EX,1,200e9", "ET,1,ROD", "R,1,1e-4", "N,1,0,0", "N,2,1,0", "N,3,2,0",
                 "E,1,2", "E,2,3", "SUPPORT,1,PIN", "SUPPORT,3,ROLLER", "F,2,FY,-1000"]:
        assert proc.execute(line)
    assert proc.execute("SOLVE") is False
    assert proc.model.results is None
    assert proc.execute("CHECK")
    out = console.file.getvalue()
    assert "UNSTABLE_JOINT" in out and "Model check failed" in out

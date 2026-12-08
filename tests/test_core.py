"""Core layer: units, document, APDL compiler and the solver bridge."""

import math

import pytest

from femgui.core import bridge, examples, units
from femgui.core.apdl import compile_apdl
from femgui.core.document import Document, DocumentError


# ------------------------------------------------------------------ units
def test_parse_and_format_roundtrip():
    assert units.parse("200 GPa", "modulus", "SI") == pytest.approx(200e9)
    assert units.parse("25 mm", "length", "SI") == pytest.approx(0.025)
    assert units.parse("3 kN/m", "dist", "SI") == pytest.approx(3000)
    assert units.parse("2", "area", "SI") == pytest.approx(2e-4)          # bare number = cm²
    assert units.parse("10 ksi", "stress", "SI") == pytest.approx(68.94757e6, rel=1e-6)
    assert units.fmt(-20e3, "force", "SI-kN") == "-20 kN"
    with pytest.raises(units.UnitError):
        units.parse("12 parsecs", "length", "SI")


def test_fmt_num_clamps_noise():
    assert units.fmt_num(1.42e-16, ref=1e4) == "0"
    assert units.fmt_num(-0.0) == "0"
    assert units.fmt_num(0.30000000000000004) == "0.3"
    assert units.fmt_num(1234567.0) == "1.235e6"


# --------------------------------------------------------------- document
def test_add_node_merges_and_delete_compacts():
    doc = Document.blank()
    a, b, c = doc.add_node(0, 0), doc.add_node(1, 0), doc.add_node(1, 1)
    assert doc.add_node(1e-9, 0) == a
    doc.add_element("ROD", [a, b])
    doc.add_element("ROD", [b, c])
    doc.add_element("BEAM", [a, c])
    doc.beam_loads.append({"elem": 3, "dir": "GY", "qi": -1, "qj": -1})
    doc.delete(elem_ids=[2])
    assert sorted(doc.elements) == [1, 2]
    assert doc.beam_loads[0]["elem"] == 2
    with pytest.raises(ValueError):
        doc.add_element("ROD", [a, a])


def test_json_roundtrip_and_validation():
    doc = examples.cantilever_frame()
    again = Document.from_json(doc.to_json())
    assert again.to_dict() == doc.to_dict()
    bad = doc.to_dict()
    bad["model"]["elements"]["1"]["nodes"] = [1, 99]
    with pytest.raises(DocumentError, match="elements.1.nodes"):
        Document.from_dict(bad)


def test_fix_orientation():
    doc = Document.blank(plate=True)
    n = [doc.add_node(*p) for p in ((0, 0), (0, 1), (1, 1), (1, 0))]   # clockwise
    doc.add_element("Q4", n)
    assert doc.fix_orientation() == 1
    assert bridge.run(doc, solve=False).count("ERROR") >= 1             # no supports yet
    assert not any(i.code == "CLOCKWISE" for i in bridge.run(doc, solve=False).issues)


# ------------------------------------------------------------- APDL + solve
def test_apdl_is_deterministic_and_matches_solver():
    doc = examples.pratt_truss()
    lines = compile_apdl(doc)
    assert lines == compile_apdl(doc)
    assert "SUPPORT,1,PIN" in lines and lines[-1] == "SOLVE"
    out = bridge.run(doc)
    assert out.status == "ok", [i.message for i in out.issues]
    # vertical reactions share the 60 kN load equally (symmetric truss)
    assert bridge.node_reaction(out.results, 1)[1] == pytest.approx(30e3)
    assert bridge.node_reaction(out.results, 5)[1] == pytest.approx(30e3)


def test_cantilever_tip_against_beam_theory():
    """Single cantilever, P at the tip: v = PL^3 / 3EI, M_root = -PL."""
    doc = Document.blank()
    a, b = doc.add_node(0, 0), doc.add_node(2, 0)
    doc.active["member"] = "BEAM"
    doc.add_element("BEAM", [a, b])
    doc.set_support(a, "FIXED")
    doc.set_node_load(b, FY=-1000)
    out = bridge.run(doc)
    assert out.status == "ok"
    E, I = doc.materials[1]["E"], doc.sections[1]["I"]
    assert bridge.node_displacement(out.results, b)[1] == pytest.approx(-1000 * 8 / (3 * E * I))
    x, N, V, M = bridge.beam_diagram(out.model, out.results, 1)
    assert M[0] == pytest.approx(-2000) and M[-1] == pytest.approx(0, abs=1e-6)
    assert V == pytest.approx([1000.0] * len(x))     # constant shear, dM/dx = +P


def test_udl_moment_is_parabolic():
    doc = examples.cantilever_frame()
    out = bridge.run(doc)
    assert out.status == "ok"
    x, N, V, M = bridge.beam_diagram(out.model, out.results, 3)
    # tip span 2 m: M(x) from the free end = -(q s^2 / 2 + P s), s = 2 - x
    s = 2 - x
    assert M == pytest.approx(-(10e3 * s**2 / 2 + 5e3 * s), abs=1e-6)


def test_plate_example_solves():
    out = bridge.run(examples.stepped_plate(), force=True)
    assert out.status == "ok", [i.message for i in out.issues if i.level == "ERROR"]
    seqv = [v[5] for v in out.results["nodal_stress"].values()]
    assert max(seqv) > 1.2 * 50e6               # concentration above the 50 MPa nominal stress


def test_two_rollers_is_a_slide_mechanism():
    out = bridge.run(examples.two_roller_truss())
    assert out.status == "check_failed"
    rigid = [i for i in out.issues if i.code == "RIGID_BODY"]
    assert rigid and "along x" in rigid[0].message
    assert out.modes and out.modes[0]["kind"] == "slide"


def test_unassigned_material_blocks():
    doc = Document.blank()
    doc.active["mat"] = None
    a, b = doc.add_node(0, 0), doc.add_node(1, 0)
    doc.add_element("ROD", [a, b])
    out = bridge.run(doc)
    assert out.status == "check_failed"
    assert out.issues[0].code == "UNASSIGNED_MATERIAL" and out.issues[0].elements == [1]


def test_extract_ids():
    assert bridge.extract_ids("X", "Node(s) 3, 4 are loose; element(s) 7 too") == ([3, 4], [7])
    assert bridge.extract_ids("COINCIDENT", "Nodes at the same point but not joined: 2+5; 3+9. x") == \
        ([2, 3, 5, 9], [])
    assert bridge.extract_ids("X", "Joint 4: only one rod meets here")[0] == [4]


def test_inclined_roller_reaction_is_normal():
    doc = Document.blank()
    a, b = doc.add_node(0, 0), doc.add_node(2, 0)
    doc.add_element("BEAM", [a, b])
    doc.set_support(a, "PIN")
    doc.set_support(b, "INCLINED", angle=30)
    doc.set_node_load(b, FY=-1000)
    out = bridge.run(doc, force=True)
    rx, ry, _ = bridge.node_reaction(out.results, b)
    assert math.degrees(math.atan2(ry, rx)) == pytest.approx(120)     # normal to a 30° surface

"""Worked examples for the starter gallery (all values SI)."""

from femgui.core.document import MATERIAL_PRESETS, Document


def _steel(doc):
    doc.materials[1] = {"name": "Structural Steel", **MATERIAL_PRESETS["Structural Steel"]}
    doc.active["mat"] = 1


def pratt_truss():
    """4-panel Pratt truss, 12 m span, 3 m deep, 20 kN at each inner bottom joint."""
    doc = Document("SI-kN")
    _steel(doc)
    doc.sections[1] = {"name": "Rod 20 cm²", "A": 20e-4, "I": 1e-6, "h": 0.0, "t": 0.01}
    doc.active.update(sec=1, member="ROD")
    bottom = [doc.add_node(3.0 * i, 0.0) for i in range(5)]
    top = [doc.add_node(3.0 * i, 3.0) for i in (1, 2, 3)]
    members = [(bottom[i], bottom[i + 1]) for i in range(4)]
    members += [(top[0], top[1]), (top[1], top[2])]
    members += [(bottom[0], top[0]), (bottom[4], top[2])]            # end posts
    members += [(bottom[i + 1], top[i]) for i in range(3)]            # verticals
    members += [(top[0], bottom[2]), (top[2], bottom[2])]             # diagonals
    for a, b in members:
        doc.add_element("ROD", [a, b])
    doc.set_support(bottom[0], "PIN")
    doc.set_support(bottom[4], "ROLLER")
    for n in bottom[1:4]:
        doc.set_node_load(n, FY=-20e3)
    return doc


def cantilever_frame():
    """L-shaped frame: 3 m column clamped at the base, 4 m cantilever arm
    with a 10 kN/m UDL and 5 kN at the tip."""
    doc = Document("SI-kN")
    _steel(doc)
    doc.sections[1] = {"name": "IPE 300", "A": 53.8e-4, "I": 8356e-8, "h": 0.3, "t": 0.0071}
    doc.active.update(sec=1, member="BEAM")
    n = [doc.add_node(*p) for p in ((0, 0), (0, 3), (2, 3), (4, 3))]
    for a, b in zip(n, n[1:]):
        doc.add_element("BEAM", [a, b])
    doc.set_support(n[0], "FIXED")
    for eid in (2, 3):
        doc.beam_loads.append({"elem": eid, "dir": "GY", "qi": -10e3, "qj": -10e3})
    doc.set_node_load(n[3], FY=-5e3)
    return doc


def stepped_plate():
    """Stepped Q4 plate (200 x 60 mm, narrowing to 30 mm) pulled by 50 MPa:
    shows the stress concentration at the re-entrant corners."""
    doc = Document("SI-mm")
    _steel(doc)
    doc.sections[1] = {"name": "Plate 10 mm", "A": 1e-3, "I": 1e-8, "h": 0.0, "t": 0.010}
    doc.active.update(sec=1, plane="Q4")
    doc.rect_mesh(0.0, 0.100, 0.0, 0.060, 20, 12, "Q4")
    right = doc.rect_mesh(0.100, 0.200, 0.015, 0.045, 20, 6, "Q4")
    for nid, (x, y) in doc.nodes.items():
        if abs(x) < 1e-9:
            doc.set_support(nid, "PIN" if abs(y - 0.030) < 1e-9 else "ROLLERY")
    for eid in right:
        xs = [doc.nodes[n][0] for n in doc.elements[eid]["nodes"]]
        if max(xs) > 0.2 - 1e-9:
            doc.pressures.append({"elem": eid, "edge": 1, "p": -50e6})   # negative = pulls (tension)
    return doc


def two_roller_truss():
    """A triangle truss on two rollers: nothing stops it sliding sideways.
    Open the Doctor to see the mechanism explained and animated."""
    doc = Document("SI-kN")
    _steel(doc)
    doc.sections[1] = {"name": "Rod 10 cm²", "A": 10e-4, "I": 1e-6, "h": 0.0, "t": 0.01}
    doc.active.update(sec=1, member="ROD")
    a, b, c = doc.add_node(0, 0), doc.add_node(4, 0), doc.add_node(2, 2)
    for p, q in ((a, b), (b, c), (c, a)):
        doc.add_element("ROD", [p, q])
    doc.set_support(a, "ROLLER")
    doc.set_support(b, "ROLLER")
    doc.set_node_load(c, FY=-10e3)
    return doc


EXAMPLES = [
    ("Pratt Truss", "13 rods · pin + roller · 3 × 20 kN", pratt_truss),
    ("Cantilever Frame with UDL", "3 beams · fixed base · 10 kN/m", cantilever_frame),
    ("Q4 Plate Under Tension", "360 Q4 · stepped plate · 50 MPa", stepped_plate),
    ("Truss on Two Rollers", "Doctor demo · rigid-body slide", two_roller_truss),
]

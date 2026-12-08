"""Deterministic Document -> APDL compiler (the command language of `fem`).

The same lines are shown in the APDL log, exported as .apdl and executed by
the solver bridge, so the log is always exactly what was solved.
"""

from femgui.core.document import ELEMENT_TYPES, PLANE_TYPES


def g(v):
    """Shortest exact-enough number text for APDL."""
    text = f"{float(v):.10g}"
    return "0" if text in ("-0", "0") else text


def _real_values(etype, sec):
    if etype == "ROD":
        return (sec["A"],)
    if etype == "BEAM":
        return (sec["A"], sec["I"], sec["h"]) if sec.get("h", 0) > 0 else (sec["A"], sec["I"])
    return (sec["t"],)


def compile_apdl(doc, solve=True):
    """Return the APDL script as a list of lines."""
    out = ["/PREP7", f"! Units: SI (m, N, Pa). Display preset: {doc.units}"]

    used_types = [t for t in ELEMENT_TYPES if any(el["type"] == t for el in doc.elements.values())]
    type_id = {t: i for i, t in enumerate(used_types, 1)}
    used_mats = sorted({el["mat"] for el in doc.elements.values() if el["mat"] in doc.materials})

    if used_mats:
        out.append("! --- materials")
    for mid in used_mats:
        m = doc.materials[mid]
        out.append(f"MP,EX,{mid},{g(m['E'])}            ! {m['name']}")
        out.append(f"MP,PRXY,{mid},{g(m['nu'])}")
        if m.get("rho", 0) > 0:
            out.append(f"MP,DENS,{mid},{g(m['rho'])}")

    if used_types:
        out.append("! --- element types")
    for t, i in type_id.items():
        out.append(f"ET,{i},{t}")

    # A section used by different element types needs a real set per type
    # (ROD reads A; BEAM reads A, I, h; CST/Q4 read t).
    real_id = {}
    real_lines = []
    for eid in sorted(doc.elements):
        el = doc.elements[eid]
        if el["sec"] not in doc.sections:
            continue
        group = "PLANE" if el["type"] in PLANE_TYPES else el["type"]
        key = (el["sec"], group)
        if key not in real_id:
            real_id[key] = len(real_id) + 1
            sec = doc.sections[el["sec"]]
            vals = ",".join(g(v) for v in _real_values(el["type"], sec))
            what = {"ROD": "A", "BEAM": "A, I" + (", h" if sec.get("h", 0) > 0 else ""),
                    "PLANE": "thickness"}[group]
            real_lines.append(f"R,{real_id[key]},{vals}            ! {sec['name']} ({what})")
    if real_lines:
        out.append("! --- sections (real constants)")
        out += real_lines

    if doc.nodes:
        out.append("! --- nodes")
    for nid in sorted(doc.nodes):
        x, y = doc.nodes[nid]
        out.append(f"N,{nid},{g(x)},{g(y)}")

    if doc.elements:
        out.append("! --- elements")
    state = {"TYPE": None, "MAT": None, "REAL": None}
    for eid in sorted(doc.elements):
        el = doc.elements[eid]
        group = "PLANE" if el["type"] in PLANE_TYPES else el["type"]
        want = {"TYPE": type_id[el["type"]],
                "MAT": el["mat"] if el["mat"] in doc.materials else 0,
                "REAL": real_id.get((el["sec"], group), 0)}
        for key in ("TYPE", "MAT", "REAL"):
            if state[key] != want[key]:
                out.append(f"{key},{want[key]}")
                state[key] = want[key]
        out.append("E," + ",".join(str(n) for n in el["nodes"]) + f"            ! element {eid}")

    if doc.supports:
        out.append("! --- supports")
    for nid in sorted(doc.supports):
        s = doc.supports[nid]
        if s["type"] == "INCLINED":
            out.append(f"SUPPORT,{nid},INCLINED,{g(s['angle'])}")
        elif s["type"] == "SPRING":
            out.append(f"SUPPORT,{nid},SPRING,{s['dof']},{g(s['k'])}")
        else:
            out.append(f"SUPPORT,{nid},{s['type']}")

    load_lines = []
    for nid in sorted(doc.loads):
        for label in ("FX", "FY", "MZ"):
            v = doc.loads[nid].get(label, 0.0)
            if v:
                load_lines.append(f"F,{nid},{label},{g(v)}")
    for bl in doc.beam_loads:
        load_lines.append(f"BEAMLOAD,{bl['elem']},{bl['dir']},{g(bl['qi'])},{g(bl['qj'])}")
    for pr in doc.pressures:
        if not pr["p"]:
            continue
        nodes = doc.elements[pr["elem"]]["nodes"]
        a, b = nodes[pr["edge"]], nodes[(pr["edge"] + 1) % len(nodes)]
        load_lines += [f"NSEL,S,NODE,,{a}", f"NSEL,A,NODE,,{b}",
                       f"SF,ALL,PRES,{g(pr['p'])}            ! edge {pr['edge'] + 1} of element {pr['elem']}",
                       "NSEL,ALL"]
    if doc.gravity:
        load_lines.append("ACEL,0,9.81            ! gravity acts in -y")
    if load_lines:
        out.append("! --- loads")
        out += load_lines

    if solve:
        out += ["FINISH", "/SOLU", "SOLVE"]
    return out

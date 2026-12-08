"""The GUI's canonical model: plain, JSON-serialisable data in SI units.

The solver never sees this object directly. apdl.compile_apdl() turns it into
an APDL script, and that exact script is what the `fem` solver runs, so the
command log the student sees is always what was solved.

Element ids are kept compact (1..n, in creation order) because APDL `E`
numbers elements sequentially; node ids may have gaps (`N` takes an explicit id).
"""

import copy
import json
import math

SCHEMA_VERSION = 1
LINE_TYPES = ("ROD", "BEAM")
PLANE_TYPES = ("CST", "Q4")
ELEMENT_TYPES = LINE_TYPES + PLANE_TYPES
NNODES = {"ROD": 2, "BEAM": 2, "CST": 3, "Q4": 4}
SUPPORT_TYPES = ("FIXED", "PIN", "ROLLER", "ROLLERY", "SLIDERX", "SLIDERY", "INCLINED", "SPRING")
SUPPORT_LABELS = {
    "FIXED": "Fixed (clamped)", "PIN": "Pin", "ROLLER": "Roller (on floor)",
    "ROLLERY": "Roller (on wall)", "SLIDERX": "Slider along x", "SLIDERY": "Slider along y",
    "INCLINED": "Inclined roller", "SPRING": "Spring",
}
BEAM_LOAD_DIRS = ("GY", "GX", "LY", "LX")
DOFS = ("UX", "UY", "ROTZ")

MATERIAL_PRESETS = {
    "Structural Steel": {"E": 200e9, "nu": 0.3, "rho": 7850.0},
    "Aluminium 6061": {"E": 69e9, "nu": 0.33, "rho": 2700.0},
    "Titanium Ti-6Al-4V": {"E": 114e9, "nu": 0.34, "rho": 4430.0},
    "Concrete C30": {"E": 33e9, "nu": 0.2, "rho": 2400.0},
    "Timber (softwood)": {"E": 11e9, "nu": 0.3, "rho": 500.0},
}


class DocumentError(ValueError):
    """A .fem.json file that cannot be loaded; message names the bad field."""


def field_error(kind, name, value):
    """Physics guard for one input. Returns a short message or None if fine."""
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "Enter a number."
    rules = {
        ("material", "E"): (value > 0, "E must be greater than 0."),
        ("material", "nu"): (0 <= value < 0.5, "Poisson's ratio must be 0 ≤ ν < 0.5."),
        ("material", "rho"): (value >= 0, "Density cannot be negative."),
        ("section", "A"): (value > 0, "Area must be greater than 0."),
        ("section", "I"): (value > 0, "I must be greater than 0."),
        ("section", "h"): (value >= 0, "Height cannot be negative (0 = not given)."),
        ("section", "t"): (value > 0, "Thickness must be greater than 0."),
        ("support", "k"): (value > 0, "Spring stiffness must be greater than 0."),
    }
    ok, msg = rules.get((kind, name), (True, ""))
    return None if ok else msg


class Document:
    def __init__(self, units="SI"):
        self.units = units
        self.nodes = {}          # id -> [x, y]  (m)
        self.materials = {}      # id -> {name, E, nu, rho}
        self.sections = {}       # id -> {name, A, I, h, t}
        self.elements = {}       # id -> {type, nodes, mat, sec}
        self.supports = {}       # node -> {type, angle, dof, k}
        self.loads = {}          # node -> {FX, FY, MZ}
        self.beam_loads = []     # [{elem, dir, qi, qj}]
        self.pressures = []      # [{elem, edge, p}]   + pushes into the material
        self.gravity = False
        self.active = {"mat": None, "sec": None, "member": "ROD", "plane": "Q4"}

    # ------------------------------------------------------------ factory
    @classmethod
    def blank(cls, units="SI", plate=False):
        doc = cls(units)
        doc.materials[1] = {"name": "Structural Steel", **MATERIAL_PRESETS["Structural Steel"]}
        if plate:
            doc.sections[1] = {"name": "Plate 10 mm", "A": 1e-3, "I": 1e-8, "h": 0.0, "t": 0.01}
        else:
            doc.sections[1] = {"name": "Default section", "A": 2e-4, "I": 1e-6, "h": 0.1, "t": 0.01}
        doc.active.update(mat=1, sec=1)
        return doc

    # --------------------------------------------------------- snapshots
    def snapshot(self):
        return copy.deepcopy({k: v for k, v in self.__dict__.items()})

    def restore(self, snap):
        self.__dict__.update(copy.deepcopy(snap))

    # ------------------------------------------------------- serialisation
    def to_dict(self):
        return {
            "schemaVersion": SCHEMA_VERSION,
            "app": "femgui",
            "displayUnitSystem": self.units,
            "model": {
                "nodes": {str(k): v for k, v in sorted(self.nodes.items())},
                "materials": {str(k): v for k, v in sorted(self.materials.items())},
                "sections": {str(k): v for k, v in sorted(self.sections.items())},
                "elements": {str(k): v for k, v in sorted(self.elements.items())},
                "supports": {str(k): v for k, v in sorted(self.supports.items())},
                "loads": {str(k): v for k, v in sorted(self.loads.items())},
                "beamLoads": self.beam_loads,
                "pressures": self.pressures,
                "gravity": self.gravity,
                "active": self.active,
            },
        }

    def to_json(self):
        return json.dumps(self.to_dict(), indent=1)

    @classmethod
    def from_json(cls, text):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise DocumentError(f"Not a valid JSON file (line {exc.lineno}: {exc.msg}).") from None
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data):
        from femgui.core.units import PRESETS

        def need(cond, where, msg):
            if not cond:
                raise DocumentError(f"{where}: {msg}")

        need(isinstance(data, dict), "file", "expected a JSON object.")
        ver = data.get("schemaVersion")
        need(ver == SCHEMA_VERSION, "schemaVersion",
             f"this app reads version {SCHEMA_VERSION}, the file has {ver!r}.")
        m = data.get("model")
        need(isinstance(m, dict), "model", "missing or not an object.")
        units = data.get("displayUnitSystem", "SI")
        need(units in PRESETS, "displayUnitSystem", f"unknown unit system {units!r}.")
        doc = cls(units)

        def num(v, where):
            need(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v),
                 where, f"expected a number, got {v!r}.")
            return float(v)

        def table(name):
            t = m.get(name, {})
            need(isinstance(t, dict), f"model.{name}", "expected an object.")
            out = {}
            for k, v in t.items():
                need(str(k).isdigit() and int(k) > 0, f"model.{name}", f"bad id {k!r}.")
                out[int(k)] = v
            return out

        for nid, xy in table("nodes").items():
            need(isinstance(xy, list) and len(xy) == 2, f"model.nodes.{nid}", "expected [x, y].")
            doc.nodes[nid] = [num(xy[0], f"model.nodes.{nid}[0]"), num(xy[1], f"model.nodes.{nid}[1]")]
        for mid, mat in table("materials").items():
            w = f"model.materials.{mid}"
            need(isinstance(mat, dict), w, "expected an object.")
            doc.materials[mid] = {"name": str(mat.get("name", f"Material {mid}")),
                                  "E": num(mat.get("E"), w + ".E"),
                                  "nu": num(mat.get("nu", 0.3), w + ".nu"),
                                  "rho": num(mat.get("rho", 0.0), w + ".rho")}
        for sid, sec in table("sections").items():
            w = f"model.sections.{sid}"
            need(isinstance(sec, dict), w, "expected an object.")
            doc.sections[sid] = {"name": str(sec.get("name", f"Section {sid}"))}
            for key, default in (("A", None), ("I", 0.0), ("h", 0.0), ("t", 0.0)):
                doc.sections[sid][key] = num(sec.get(key, default), f"{w}.{key}")
        elems = table("elements")
        need(sorted(elems) == list(range(1, len(elems) + 1)), "model.elements",
             "element ids must be 1..n without gaps.")
        for eid, el in sorted(elems.items()):
            w = f"model.elements.{eid}"
            need(isinstance(el, dict), w, "expected an object.")
            et = el.get("type")
            need(et in ELEMENT_TYPES, w + ".type", f"unknown element type {et!r}.")
            nodes = el.get("nodes")
            need(isinstance(nodes, list) and len(nodes) == NNODES[et]
                 and all(isinstance(n, int) and n in doc.nodes for n in nodes),
                 w + ".nodes", f"{et} needs {NNODES[et]} existing node ids.")
            mat, sec = el.get("mat"), el.get("sec")
            need(mat is None or mat in doc.materials, w + ".mat", f"material {mat} does not exist.")
            need(sec is None or sec in doc.sections, w + ".sec", f"section {sec} does not exist.")
            doc.elements[eid] = {"type": et, "nodes": list(nodes), "mat": mat, "sec": sec}
        for nid, sup in table("supports").items():
            w = f"model.supports.{nid}"
            need(nid in doc.nodes, w, "node does not exist.")
            need(isinstance(sup, dict) and sup.get("type") in SUPPORT_TYPES, w + ".type",
                 "unknown support type.")
            doc.supports[nid] = {"type": sup["type"], "angle": num(sup.get("angle", 0.0), w + ".angle"),
                                 "dof": sup.get("dof", "UY") if sup.get("dof") in DOFS else "UY",
                                 "k": num(sup.get("k", 1e6), w + ".k")}
        for nid, ld in table("loads").items():
            w = f"model.loads.{nid}"
            need(nid in doc.nodes and isinstance(ld, dict), w, "bad nodal load.")
            doc.loads[nid] = {k: num(ld.get(k, 0.0), f"{w}.{k}") for k in ("FX", "FY", "MZ")}
        for i, bl in enumerate(m.get("beamLoads", [])):
            w = f"model.beamLoads[{i}]"
            need(isinstance(bl, dict) and doc.elements.get(bl.get("elem"), {}).get("type") == "BEAM",
                 w, "must reference a BEAM element.")
            need(bl.get("dir") in BEAM_LOAD_DIRS, w + ".dir", "direction must be GY, GX, LY or LX.")
            doc.beam_loads.append({"elem": bl["elem"], "dir": bl["dir"],
                                   "qi": num(bl.get("qi"), w + ".qi"), "qj": num(bl.get("qj"), w + ".qj")})
        for i, pr in enumerate(m.get("pressures", [])):
            w = f"model.pressures[{i}]"
            el = doc.elements.get(pr.get("elem")) if isinstance(pr, dict) else None
            need(el is not None and el["type"] in PLANE_TYPES, w, "must reference a CST/Q4 element.")
            need(pr.get("edge") in range(NNODES[el["type"]]), w + ".edge", "bad edge index.")
            doc.pressures.append({"elem": pr["elem"], "edge": pr["edge"], "p": num(pr.get("p"), w + ".p")})
        doc.gravity = bool(m.get("gravity", False))
        act = m.get("active", {})
        if isinstance(act, dict):
            doc.active["mat"] = act.get("mat") if act.get("mat") in doc.materials else None
            doc.active["sec"] = act.get("sec") if act.get("sec") in doc.sections else None
            doc.active["member"] = act.get("member") if act.get("member") in LINE_TYPES else "ROD"
            doc.active["plane"] = act.get("plane") if act.get("plane") in PLANE_TYPES else "Q4"
        if doc.active["mat"] is None and doc.materials:
            doc.active["mat"] = min(doc.materials)
        if doc.active["sec"] is None and doc.sections:
            doc.active["sec"] = min(doc.sections)
        return doc

    # --------------------------------------------------------- geometry
    def size(self):
        """Largest extent of the model (m), 1 if empty."""
        if not self.nodes:
            return 1.0
        xs = [p[0] for p in self.nodes.values()]
        ys = [p[1] for p in self.nodes.values()]
        return max(max(xs) - min(xs), max(ys) - min(ys)) or 1.0

    def bounds(self):
        if not self.nodes:
            return None
        xs = [p[0] for p in self.nodes.values()]
        ys = [p[1] for p in self.nodes.values()]
        return min(xs), min(ys), max(xs), max(ys)

    def merge_tol(self):
        return 1e-4 * max(self.size(), 1e-3)

    def find_node(self, x, y, tol=None):
        tol = self.merge_tol() if tol is None else tol
        best, best_d = None, tol
        for nid, (nx, ny) in self.nodes.items():
            d = math.hypot(nx - x, ny - y)
            if d <= best_d:
                best, best_d = nid, d
        return best

    def element_length(self, eid):
        a, b = (self.nodes[n] for n in self.elements[eid]["nodes"][:2])
        return math.hypot(b[0] - a[0], b[1] - a[1])

    def element_centroid(self, eid):
        pts = [self.nodes[n] for n in self.elements[eid]["nodes"]]
        return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)

    def elements_at(self, nid):
        return [eid for eid, el in self.elements.items() if nid in el["nodes"]]

    # -------------------------------------------------------- editing
    def add_node(self, x, y):
        """Return the node at (x, y), creating it if needed (auto-merge)."""
        nid = self.find_node(x, y)
        if nid is not None:
            return nid
        nid = max(self.nodes, default=0) + 1
        self.nodes[nid] = [float(x), float(y)]
        return nid

    def add_element(self, etype, nodes, mat="active", sec="active"):
        if etype not in ELEMENT_TYPES:
            raise ValueError(f"Unknown element type {etype}.")
        nodes = [int(n) for n in nodes]
        if len(nodes) != NNODES[etype] or len(set(nodes)) != len(nodes):
            raise ValueError(f"{etype} needs {NNODES[etype]} different nodes.")
        if etype in LINE_TYPES:
            a, b = (self.nodes[n] for n in nodes)
            if math.hypot(b[0] - a[0], b[1] - a[1]) <= 1e-6:
                raise ValueError("Zero-length member: both ends are at the same point.")
        eid = len(self.elements) + 1
        self.elements[eid] = {
            "type": etype, "nodes": nodes,
            "mat": self.active["mat"] if mat == "active" else mat,
            "sec": self.active["sec"] if sec == "active" else sec,
        }
        return eid

    def delete(self, node_ids=(), elem_ids=()):
        """Delete nodes (with their elements, supports, loads) and elements."""
        node_ids, elem_ids = set(node_ids), set(elem_ids)
        elem_ids |= {eid for eid, el in self.elements.items() if node_ids & set(el["nodes"])}
        for nid in node_ids:
            self.nodes.pop(nid, None)
            self.supports.pop(nid, None)
            self.loads.pop(nid, None)
        keep = [eid for eid in sorted(self.elements) if eid not in elem_ids]
        remap = {old: new for new, old in enumerate(keep, 1)}
        self.elements = {remap[e]: self.elements[e] for e in keep}
        self.beam_loads = [dict(b, elem=remap[b["elem"]]) for b in self.beam_loads if b["elem"] in remap]
        self.pressures = [dict(p, elem=remap[p["elem"]]) for p in self.pressures if p["elem"] in remap]

    def loose_nodes(self):
        used = {n for el in self.elements.values() for n in el["nodes"]}
        return sorted(set(self.nodes) - used)

    def merge_coincident(self):
        """Join nodes at the same point. Returns the number of nodes removed."""
        tol = self.merge_tol()
        remap = {}
        ids = sorted(self.nodes)
        for i, a in enumerate(ids):
            if a in remap:
                continue
            for b in ids[i + 1:]:
                if b not in remap and math.dist(self.nodes[a], self.nodes[b]) <= tol:
                    remap[b] = a
        if not remap:
            return 0
        for el in self.elements.values():
            el["nodes"] = [remap.get(n, n) for n in el["nodes"]]
        for b, a in remap.items():
            if b in self.supports and a not in self.supports:
                self.supports[a] = self.supports[b]
            if b in self.loads:
                tgt = self.loads.setdefault(a, {"FX": 0.0, "FY": 0.0, "MZ": 0.0})
                for k, v in self.loads[b].items():
                    tgt[k] += v
        bad = [eid for eid, el in self.elements.items() if len(set(el["nodes"])) != len(el["nodes"])]
        self.delete(node_ids=list(remap), elem_ids=bad)
        return len(remap)

    def delete_duplicates(self):
        seen, dups = set(), []
        for eid, el in sorted(self.elements.items()):
            key = (el["type"], frozenset(el["nodes"]))
            if key in seen:
                dups.append(eid)
            seen.add(key)
        self.delete(elem_ids=dups)
        return len(dups)

    def fix_orientation(self, elem_ids=None):
        """Reverse clockwise CST/Q4 node order. Returns how many were fixed."""
        fixed = 0
        for eid in (elem_ids or list(self.elements)):
            el = self.elements[eid]
            if el["type"] not in PLANE_TYPES:
                continue
            pts = [self.nodes[n] for n in el["nodes"]]
            area = sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts)))
            if area > 0:            # sum above is -2A: positive means clockwise
                el["nodes"] = [el["nodes"][0]] + el["nodes"][:0:-1]
                self.pressures = [p for p in self.pressures if p["elem"] != eid]
                fixed += 1
        return fixed

    def rect_mesh(self, x1, x2, y1, y2, nx, ny, etype="Q4"):
        """Structured mesh of a rectangle (Q4: 1 per cell, CST: 2 per cell),
        reusing existing nodes on the grid. Returns new element ids."""
        nx, ny = int(nx), int(ny)
        if etype not in PLANE_TYPES:
            raise ValueError("RectMesh makes CST or Q4 elements.")
        if nx < 1 or ny < 1:
            raise ValueError("Use at least 1 division in each direction.")
        if nx * ny > 20000:
            raise ValueError("That is more than 20,000 cells; use fewer divisions.")
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        if x2 - x1 <= 1e-9 or y2 - y1 <= 1e-9:
            raise ValueError("The rectangle has zero width or height.")
        grid = [[self.add_node(x1 + (x2 - x1) * i / nx, y1 + (y2 - y1) * j / ny)
                 for j in range(ny + 1)] for i in range(nx + 1)]
        new = []
        for i in range(nx):
            for j in range(ny):
                a, b, c, d = grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]
                if etype == "Q4":
                    new.append(self.add_element("Q4", [a, b, c, d]))
                else:
                    new.append(self.add_element("CST", [a, b, c]))
                    new.append(self.add_element("CST", [a, c, d]))
        return new

    def set_support(self, nid, stype, angle=0.0, dof="UY", k=1e6):
        if stype is None:
            self.supports.pop(nid, None)
        else:
            self.supports[nid] = {"type": stype, "angle": float(angle), "dof": dof, "k": float(k)}

    def node_load(self, nid):
        return self.loads.get(nid, {"FX": 0.0, "FY": 0.0, "MZ": 0.0})

    def set_node_load(self, nid, **comps):
        ld = dict(self.node_load(nid))
        ld.update({k: float(v) for k, v in comps.items()})
        if any(ld.values()):
            self.loads[nid] = ld
        else:
            self.loads.pop(nid, None)

    def counts(self):
        return len(self.nodes), len(self.elements)

    def node_has_rotation(self, nid):
        return any(self.elements[e]["type"] == "BEAM" for e in self.elements_at(nid))

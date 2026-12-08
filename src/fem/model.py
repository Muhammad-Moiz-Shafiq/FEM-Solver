"""
model.py - the centre of the program.

Every other file talks only to the Model:
    commands.py  writes into it   (N, E, D, F ... commands)
    solver.py    reads it, then writes the results back into it
    plot.py      reads it

The method names copy APDL on purpose, so a Python script looks like an
APDL input file (the way PyMAPDL works):

    m = Model()
    m.mp("EX", 1, 70e9)       # MP,EX,1,70e9
    m.n(1, 0.0, 0.0)          # N,1,0,0
    m.et(1, "ROD")            # ET,1,ROD
    m.r(1, 1e-4)              # R,1,1e-4      (rod: area)
    m.e(1, 2)                 # E,1,2
    m.d(1, "ALL", 0.0)        # D,1,ALL,0
    m.f(2, "FY", -1000.0)     # F,2,FY,-1000

Units: the solver has no units. Use one consistent set
(e.g. N, m, Pa  or  N, mm, MPa) and the answers come out in that set.
"""

from fem.elements import LIBRARY

# Every DOF the program knows about, in the order they are numbered at a node.
DOF_LABELS = ("UX", "UY", "ROTZ")

# A force label acts on the matching displacement DOF.
FORCE_TO_DOF = {"FX": "UX", "FY": "UY", "MZ": "ROTZ"}


class Model:
    def __init__(self):
        self.clear()

    # ------------------------------------------------------------------ reset
    def clear(self):
        """/CLEAR - forget everything."""
        self.nodes = {}            # node id -> (x, y)
        self.element_types = {}    # type id -> element name, e.g. "ROD"
        self.materials = {}        # material id -> {"EX": ..., "PRXY": ...}
        self.real_constants = {}   # real id -> tuple of numbers (rod: (A,))
        self.elements = {}         # element id -> {"type", "mat", "real", "nodes"}
        self.constraints = {}      # (node id, "UX"/"UY"/"ROTZ") -> prescribed value
        self.loads = {}            # (node id, "UX"/"UY"/"ROTZ") -> force value
        # Distributed loads (turned into equivalent nodal loads at SOLVE)
        self.beam_loads = {}       # elem id -> [(direction, q_i, q_j), ...]  force/length
        self.edge_pressures = {}   # (elem id, edge index) -> pressure (+ pushes inward)
        self.acel = (0.0, 0.0)     # ACEL: acceleration; gravity = ACEL,0,9.81 (as ANSYS)
        # Supports other than plain D constraints
        self.springs = {}          # (node id, "UX"/"UY"/"ROTZ") -> spring stiffness k
        self.inclined = {}         # node id -> angle (deg) of an inclined roller's surface
        # Attributes given to the next element created (APDL: TYPE, MAT, REAL)
        self.active = {"TYPE": 1, "MAT": 1, "REAL": 1}
        self.selected = None       # set of selected node ids; None = all (NSEL)
        self.results = None        # filled in by solver.solve()

    # --------------------------------------------------------------- geometry
    def n(self, node_id, x, y):
        """N,id,x,y - create a node (or move it, if the id exists)."""
        self.nodes[int(node_id)] = (float(x), float(y))
        self.results = None

    # -------------------------------------------------------- node selection
    def selected_nodes(self):
        """Node ids that D,ALL / F,ALL act on (all nodes if nothing selected)."""
        if self.selected is None:
            return sorted(self.nodes)
        return sorted(n for n in self.selected if n in self.nodes)

    def nsel(self, mode, item="", comp="", vmin=None, vmax=None):
        """NSEL,mode,item,comp,vmin,vmax - choose nodes by location or number.

        mode  S = new set, R = reselect from current set, A = add to set,
              ALL = select every node, NONE = select nothing
        item  LOC (comp X or Y)  or  NODE (node numbers vmin..vmax)
        vmax defaults to vmin. LOC uses a small tolerance (1e-6 x model size)."""
        mode = mode.upper()
        if mode == "ALL":
            self.selected = None
            return self.selected_nodes()
        if mode == "NONE":
            self.selected = set()
            return []
        if mode not in ("S", "R", "A"):
            raise ValueError("NSEL mode must be S, R, A, ALL or NONE.")
        if vmin is None:
            raise ValueError("NSEL needs a value (vmin).")
        vmax = vmin if vmax is None else vmax
        lo, hi = min(vmin, vmax), max(vmin, vmax)

        item, comp = item.upper(), comp.upper()
        if item == "LOC":
            if comp not in ("X", "Y"):
                raise ValueError("NSEL,..,LOC needs X or Y.")
            axis = 0 if comp == "X" else 1
            pts = list(self.nodes.values())
            size = max((max(p[a] for p in pts) - min(p[a] for p in pts)
                        for a in (0, 1)), default=1.0) or 1.0
            tol = 1e-6 * size
            hits = {nid for nid, xy in self.nodes.items() if lo - tol <= xy[axis] <= hi + tol}
        elif item == "NODE":
            hits = {nid for nid in self.nodes if lo <= nid <= hi}
        else:
            raise ValueError("NSEL item must be LOC or NODE.")

        current = set(self.selected_nodes())
        if mode == "S":
            self.selected = hits
        elif mode == "R":
            self.selected = current & hits
        else:
            self.selected = current | hits
        return self.selected_nodes()

    # ------------------------------------------------------ element attributes
    def et(self, type_id, name):
        """ET,id,name - element type id -> ROD / BEAM / CST / Q4."""
        name = name.upper()
        if name not in LIBRARY:
            raise ValueError(f"Unknown element '{name}'. Known: {', '.join(LIBRARY)}")
        self.element_types[int(type_id)] = name

    def mp(self, prop, mat_id, value):
        """MP,prop,mat,value - material property (EX, PRXY, DENS)."""
        self.materials.setdefault(int(mat_id), {})[prop.upper()] = float(value)

    def r(self, real_id, *values):
        """R,id,v1,v2,... - real constants (section data). ROD: R,id,AREA."""
        self.real_constants[int(real_id)] = tuple(float(v) for v in values)

    def type(self, type_id):
        """TYPE,id - element type used by the next E commands."""
        self.active["TYPE"] = int(type_id)

    def mat(self, mat_id):
        """MAT,id - material used by the next E commands."""
        self.active["MAT"] = int(mat_id)

    def real(self, real_id):
        """REAL,id - real constant set used by the next E commands."""
        self.active["REAL"] = int(real_id)

    # --------------------------------------------------------------- elements
    def e(self, *node_ids):
        """E,n1,n2,... - create an element on these nodes with the active
        TYPE, MAT, REAL. Returns the new element id (next free number)."""
        node_ids = [int(nid) for nid in node_ids]
        type_id = self.active["TYPE"]
        if type_id not in self.element_types:
            raise ValueError(f"Element type {type_id} is not defined (use ET first).")
        element = LIBRARY[self.element_types[type_id]]
        if len(node_ids) != element.NNODES:
            raise ValueError(f"{element.NAME} needs {element.NNODES} nodes, got {len(node_ids)}.")
        for nid in node_ids:
            if nid not in self.nodes:
                raise ValueError(f"Node {nid} does not exist.")
        if len(set(node_ids)) != len(node_ids):
            raise ValueError("An element cannot use the same node twice.")

        elem_id = max(self.elements, default=0) + 1
        self.elements[elem_id] = {
            "type": type_id,
            "mat": self.active["MAT"],
            "real": self.active["REAL"],
            "nodes": node_ids,
        }
        self.results = None
        return elem_id

    # -------------------------------------------------------- loads and BCs
    def d(self, node_id, label, value=0.0):
        """D,node,label,value - prescribe a displacement.
        label = UX, UY, ROTZ or ALL. ALL sets every DOF; any DOF the node
        does not have (e.g. ROTZ on a rod-only node) is ignored at SOLVE."""
        node_id, label = int(node_id), label.upper()
        if node_id not in self.nodes:
            raise ValueError(f"Node {node_id} does not exist.")
        labels = DOF_LABELS if label == "ALL" else (label,)
        for lab in labels:
            if lab not in DOF_LABELS:
                raise ValueError(f"Unknown DOF '{lab}'. Use UX, UY, ROTZ or ALL.")
            self.constraints[(node_id, lab)] = float(value)
        self.results = None

    def f(self, node_id, label, value):
        """F,node,label,value - nodal force FX, FY or moment MZ.
        Like APDL, a second F on the same node and label replaces the first."""
        node_id, label = int(node_id), label.upper()
        if node_id not in self.nodes:
            raise ValueError(f"Node {node_id} does not exist.")
        if label not in FORCE_TO_DOF:
            raise ValueError(f"Unknown force '{label}'. Use FX, FY or MZ.")
        self.loads[(node_id, FORCE_TO_DOF[label])] = float(value)
        self.results = None

    # ------------------------------------------------------ distributed loads
    def beamload(self, elem_id, direction, q_i, q_j=None):
        """Distributed load on a BEAM element, force per unit length,
        varying linearly from q_i at node i to q_j at node j (q_j = q_i if
        not given, i.e. uniform). Several calls on one element add up.

        direction  LY  perpendicular to the beam (local y', i.e. the beam
                       axis turned 90 deg counter-clockwise)
                   LX  along the beam axis, from node i to node j
                   GX  global x, per unit length of the beam
                   GY  global y, per unit length of the beam
                       (GY with a negative value = weight hanging on the beam)"""
        elem_id, direction = int(elem_id), direction.upper()
        el = self.elements.get(elem_id)
        if el is None:
            raise ValueError(f"Element {elem_id} does not exist.")
        if self.element_types[el["type"]] != "BEAM":
            raise ValueError(f"Element {elem_id} is a {self.element_types[el['type']]}: "
                             "distributed loads need a BEAM (a ROD has no bending stiffness; "
                             "put the load on its nodes with F).")
        if direction not in ("LY", "LX", "GX", "GY"):
            raise ValueError("Direction must be LY, LX, GX or GY.")
        q_i = float(q_i)
        q_j = q_i if q_j is None else float(q_j)
        self.beam_loads.setdefault(elem_id, []).append((direction, q_i, q_j))
        self.results = None

    def sf_pressure(self, value):
        """SF,ALL,PRES,value - pressure on the free edges of plane elements
        whose two edge nodes are both selected (NSEL). + pushes into the
        material (compression), as in ANSYS. A second SF on an edge replaces
        the first; value 0 removes it. Returns the number of edges loaded."""
        selected = set(self.selected_nodes())
        edge_count = {}
        plane_edges = []
        for eid, el in self.elements.items():
            module = LIBRARY[self.element_types[el["type"]]]
            for k, (a, b) in enumerate(getattr(module, "EDGES", ())):
                na, nb = el["nodes"][a], el["nodes"][b]
                key = frozenset((na, nb))
                edge_count[key] = edge_count.get(key, 0) + 1
                plane_edges.append((eid, k, na, nb, key))
        loaded = 0
        for eid, k, na, nb, key in plane_edges:
            # an edge shared by two elements is inside the plate: skip it
            if na in selected and nb in selected and edge_count[key] == 1:
                if value == 0:
                    self.edge_pressures.pop((eid, k), None)
                else:
                    self.edge_pressures[(eid, k)] = float(value)
                loaded += 1
        if loaded == 0:
            raise ValueError("No free plane-element edge has both nodes selected. "
                             "Select the edge nodes with NSEL first.")
        self.results = None
        return loaded

    def set_acel(self, ax, ay):
        """ACEL,ax,ay - acceleration of the whole model. Like ANSYS, gravity
        is the OPPOSITE acceleration: ACEL,0,9.81 makes weight act in -y.
        Needs MP,DENS. Body force per volume = -density * (ax, ay)."""
        self.acel = (float(ax), float(ay))
        self.results = None

    # ----------------------------------------------------- special supports
    def spring(self, node_id, label, k):
        """Elastic support: a spring of stiffness k on one DOF to ground.
        k = 0 removes it."""
        node_id, label = int(node_id), label.upper()
        if node_id not in self.nodes:
            raise ValueError(f"Node {node_id} does not exist.")
        if label not in DOF_LABELS:
            raise ValueError("Spring DOF must be UX, UY or ROTZ.")
        if k < 0:
            raise ValueError("Spring stiffness must be >= 0.")
        if k == 0:
            self.springs.pop((node_id, label), None)
        else:
            self.springs[(node_id, label)] = float(k)
        self.results = None

    def inclined_roller(self, node_id, angle_deg):
        """Roller on a surface at angle_deg from the x axis: the node can
        slide along the surface, but not move into or away from it."""
        node_id = int(node_id)
        if node_id not in self.nodes:
            raise ValueError(f"Node {node_id} does not exist.")
        self.inclined[node_id] = float(angle_deg)
        self.results = None

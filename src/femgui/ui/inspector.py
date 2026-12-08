"""Properties tab: edits whatever is selected; in step 2 it also manages
materials and sections."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QPushButton, QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget)

from femgui.core import bridge, units
from femgui.core.document import (BEAM_LOAD_DIRS, DOFS, LINE_TYPES, MATERIAL_PRESETS, PLANE_TYPES,
                                  SUPPORT_LABELS, SUPPORT_TYPES, field_error)
from femgui.ui.session import STEP_LOADS, STEP_MATERIALS, STEP_RESULTS
from femgui.ui.widgets import QuantityEdit, hairline, header, muted, title

MIXED = "— Mixed —"
NONE_TEXT = "— none —"


class Inspector(QScrollArea):
    def __init__(self, session):
        super().__init__()
        self.s = session
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.edit_mat = None
        self.edit_sec = None
        self._pending = QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.setInterval(0)
        self._pending.timeout.connect(self.rebuild)
        for sig in (session.doc_changed, session.selection_changed, session.step_changed,
                    session.outcome_changed):
            sig.connect(self._pending.start)
        self.rebuild()

    # ------------------------------------------------------------- helpers
    def _q(self, kind, value, on_commit, check=None, key=None, mixed=False):
        w = QuantityEdit(kind, self.s.doc.units, value, check, key, mixed)
        w.committed.connect(on_commit)
        return w

    def _form(self):
        f = QFormLayout()
        f.setLabelAlignment(Qt.AlignLeft)
        f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        f.setHorizontalSpacing(10)
        f.setVerticalSpacing(6)
        self.lay.addLayout(f)
        return f

    def _combo(self, items, current, on_change, mixed=False, key=None):
        cb = QComboBox()
        cb.setAccessibleName(key or "choice")
        if mixed:
            cb.addItem(MIXED, "__mixed__")
        for text, data in items:
            cb.addItem(text, data)
        idx = cb.findData(current) if not mixed else 0
        cb.setCurrentIndex(max(idx, 0))
        cb.currentIndexChanged.connect(lambda i: cb.itemData(i) != "__mixed__" and on_change(cb.itemData(i)))
        if key:
            cb.setObjectName(key)
        return cb

    def _button(self, text, slot, primary=False):
        b = QPushButton(text)
        if primary:
            b.setObjectName("Primary")
        b.clicked.connect(slot)
        return b

    # -------------------------------------------------------------- rebuild
    def rebuild(self):
        focus = self.focusWidget()
        focus_key = None
        while focus is not None and focus is not self:
            if focus.objectName():
                focus_key = focus.objectName()
                break
            focus = focus.parentWidget()
        old = self.takeWidget()
        body = QWidget()
        body.setObjectName("Inspector")
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(14, 12, 14, 14)
        self.lay.setSpacing(8)
        s = self.s
        nodes, elems = sorted(s.sel_nodes), sorted(s.sel_elems)

        if s.step == STEP_RESULTS and s.results is not None and len(elems) == 1 and not nodes:
            self.element_results(elems[0])
        elif len(nodes) == 1 and not elems:
            self.node_panel(nodes[0])
        elif len(elems) == 1 and not nodes:
            self.element_panel(elems[0])
        elif nodes or elems:
            self.multi_panel(nodes, elems)
        else:
            self.empty_panel()

        if s.step == STEP_MATERIALS:
            self.lay.addWidget(hairline())
            self.materials_manager()
        self.lay.addStretch(1)
        self.setWidget(body)
        if old is not None:
            old.deleteLater()
        if focus_key:
            target = body.findChild(QWidget, focus_key)
            if target is not None:
                edit = target.findChild(QLineEdit) if isinstance(target, QuantityEdit) else target
                (edit or target).setFocus()

    # ------------------------------------------------------- empty selection
    def empty_panel(self):
        s, doc = self.s, self.s.doc
        self.lay.addWidget(title("Nothing selected"))
        mat = doc.materials.get(doc.active["mat"])
        sec = doc.sections.get(doc.active["sec"])
        member = doc.active.get("member", "ROD")
        parts = [f"Next member: {member}", mat["name"] if mat else "no material",
                 f"A = {units.fmt(sec['A'], 'area', doc.units)}" if sec else "no section"]
        self.lay.addWidget(muted(" · ".join(parts)))
        n, e = doc.counts()
        self.lay.addWidget(muted(f"{n} nodes · {e} elements · {len(doc.supports)} supports · "
                                 f"{len(doc.loads) + len(doc.beam_loads) + len(doc.pressures)} loads"))
        self.lay.addWidget(header("New elements use"))
        f = self._form()
        f.addRow("Material", self._combo([(m["name"], i) for i, m in doc.materials.items()], doc.active["mat"],
                                         lambda v: self._set_active("mat", v), key="active_mat"))
        f.addRow("Section", self._combo([(x["name"], i) for i, x in doc.sections.items()], doc.active["sec"],
                                        lambda v: self._set_active("sec", v), key="active_sec"))
        if s.step == STEP_LOADS:
            self.lay.addWidget(header("Body load"))
            cb = QCheckBox("Gravity (self-weight, g = 9.81 m/s² ↓)")
            cb.setChecked(doc.gravity)
            cb.toggled.connect(self._set_gravity)
            self.lay.addWidget(cb)
            self.lay.addWidget(muted("Uses each material's density. Supports: S, nodal loads: F, "
                                     "beam loads: U, plate edge pressure: P."))
        elif not doc.nodes:
            self.lay.addWidget(muted("Tip: open File ▸ Examples to start from a worked model."))

    def _set_active(self, key, value):
        self.s.doc.active[key] = value
        self._pending.start()

    def _set_gravity(self, on):
        with self.s.edit("Gravity " + ("on" if on else "off")):
            self.s.doc.gravity = on

    # ----------------------------------------------------------------- node
    def node_panel(self, nid):
        s, doc = self.s, self.s.doc
        x, y = doc.nodes[nid]
        self.lay.addWidget(title(f"Node {nid}"))
        conn = doc.elements_at(nid)
        self.lay.addWidget(muted(f"Connected to {len(conn)} element(s)" if conn else "Not connected to any element"))
        self.lay.addWidget(header("Position"))
        f = self._form()
        f.addRow("X", self._q("length", x, lambda v: self._move(nid, v, None), key="node_x"))
        f.addRow("Y", self._q("length", y, lambda v: self._move(nid, None, v), key="node_y"))

        self.lay.addWidget(header("Support"))
        sup = doc.supports.get(nid)
        f = self._form()
        items = [(NONE_TEXT, None)] + [(SUPPORT_LABELS[t], t) for t in SUPPORT_TYPES]
        f.addRow("Type", self._combo(items, sup["type"] if sup else None,
                                     lambda t: self._support(nid, t), key="support_type"))
        if sup and sup["type"] == "INCLINED":
            f.addRow("Surface angle", self._q("angle", sup["angle"], lambda v: self._support_field(nid, angle=v),
                                              key="support_angle"))
        if sup and sup["type"] == "SPRING":
            f.addRow("Direction", self._combo([(d, d) for d in DOFS], sup["dof"],
                                              lambda d: self._support_field(nid, dof=d), key="spring_dof"))
            kind = "rot_stiffness" if sup["dof"] == "ROTZ" else "stiffness"
            f.addRow("Stiffness k", self._q(kind, sup["k"], lambda v: self._support_field(nid, k=v),
                                            check=lambda v: field_error("support", "k", v), key="spring_k"))

        self.lay.addWidget(header("Nodal load"))
        ld = doc.node_load(nid)
        f = self._form()
        f.addRow("Fx", self._q("force", ld["FX"], lambda v: self._load(nid, FX=v), key="load_fx"))
        f.addRow("Fy", self._q("force", ld["FY"], lambda v: self._load(nid, FY=v), key="load_fy"))
        if doc.node_has_rotation(nid) or ld["MZ"]:
            f.addRow("Mz (CCW +)", self._q("moment", ld["MZ"], lambda v: self._load(nid, MZ=v), key="load_mz"))
        else:
            self.lay.addWidget(muted("Only rods meet here: a truss joint is a pin and cannot take a moment."))
        if s.results is not None:
            self.lay.addWidget(header("Results"))
            ux, uy, rz = bridge.node_displacement(s.results, nid)
            rows = [("ux", units.fmt(ux, "length", doc.units)), ("uy", units.fmt(uy, "length", doc.units))]
            if doc.node_has_rotation(nid):
                rows.append(("θz", f"{units.fmt_num(rz)} rad"))
            r = bridge.node_reaction(s.results, nid)
            if r:
                rows += [("Rx", units.fmt(r[0], "force", doc.units)), ("Ry", units.fmt(r[1], "force", doc.units))]
                if doc.node_has_rotation(nid):
                    rows.append(("Mz", units.fmt(r[2], "moment", doc.units)))
            self._readout(rows)
        self.lay.addWidget(self._button("Delete node", lambda: self._delete([nid], [])))

    def _readout(self, rows):
        f = self._form()
        for k, v in rows:
            lab = QLabel(v)
            lab.setObjectName("Mono")
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            f.addRow(k, lab)

    def _move(self, nid, x, y):
        doc = self.s.doc
        ox, oy = doc.nodes[nid]
        nx, ny = (ox if x is None else x), (oy if y is None else y)
        other = doc.find_node(nx, ny)
        if other not in (None, nid):
            self.s.status.emit(f"Node {other} is already at that point; use the Doctor's Merge to join them.")
        with self.s.edit(f"Moved node {nid}"):
            doc.nodes[nid] = [nx, ny]

    def _support(self, nid, stype):
        doc = self.s.doc
        old = doc.supports.get(nid, {})
        with self.s.edit("Support changed"):
            doc.set_support(nid, stype, angle=old.get("angle", 30.0 if stype == "INCLINED" else 0.0),
                            dof=old.get("dof", "UY"), k=old.get("k", 1e6))

    def _support_field(self, nid, **kw):
        with self.s.edit("Support changed"):
            self.s.doc.supports[nid].update(kw)

    def _load(self, nid, **kw):
        with self.s.edit(f"Load at node {nid}"):
            self.s.doc.set_node_load(nid, **kw)

    def _delete(self, nodes, elems):
        with self.s.edit("Deleted"):
            self.s.doc.delete(nodes, elems)
        self.s.clear_selection()

    # -------------------------------------------------------------- element
    def element_panel(self, eid):
        doc = self.s.doc
        el = doc.elements[eid]
        self.lay.addWidget(title(f"Element {eid} · {el['type']}"))
        info = "Nodes " + ", ".join(map(str, el["nodes"]))
        if el["type"] in LINE_TYPES:
            info += f" · L = {units.fmt(doc.element_length(eid), 'length', doc.units)}"
        self.lay.addWidget(muted(info))
        self.lay.addWidget(header("Properties"))
        f = self._form()
        f.addRow("Material", self._combo([(NONE_TEXT, None)] + [(m["name"], i) for i, m in doc.materials.items()],
                                         el["mat"], lambda v: self._assign([eid], mat=v), key="el_mat"))
        f.addRow("Section", self._combo([(NONE_TEXT, None)] + [(x["name"], i) for i, x in doc.sections.items()],
                                        el["sec"], lambda v: self._assign([eid], sec=v), key="el_sec"))
        if el["type"] in LINE_TYPES:
            other = "BEAM" if el["type"] == "ROD" else "ROD"
            self.lay.addWidget(self._button(f"Change to {other}", lambda: self._retype(eid, other)))

        if el["type"] == "BEAM":
            self.lay.addWidget(header("Distributed loads"))
            for i, bl in enumerate(doc.beam_loads):
                if bl["elem"] != eid:
                    continue
                row = QHBoxLayout()
                row.addWidget(self._combo([(d, d) for d in BEAM_LOAD_DIRS], bl["dir"],
                                          lambda d, i=i: self._beamload(i, dir=d), key=f"bl_dir_{i}"))
                row.addWidget(self._button("Remove", lambda _=False, i=i: self._beamload_remove(i)))
                self.lay.addLayout(row)
                f = self._form()
                f.addRow("q at start", self._q("dist", bl["qi"], lambda v, i=i: self._beamload(i, qi=v), key=f"bl_qi_{i}"))
                f.addRow("q at end", self._q("dist", bl["qj"], lambda v, i=i: self._beamload(i, qj=v), key=f"bl_qj_{i}"))
            self.lay.addWidget(muted("GY/GX: global axes · LY: perpendicular to the member (its axis turned 90° CCW) "
                                     "· LX: along it. Negative GY hangs down."))
            self.lay.addWidget(self._button("Add distributed load", lambda: self._beamload_add(eid)))
        elif el["type"] in PLANE_TYPES:
            self.lay.addWidget(header("Edge pressure"))
            for i, pr in enumerate(doc.pressures):
                if pr["elem"] != eid:
                    continue
                f = self._form()
                nodes = el["nodes"]
                edge = f"Edge {pr['edge'] + 1} ({nodes[pr['edge']]}–{nodes[(pr['edge'] + 1) % len(nodes)]})"
                f.addRow(edge, self._q("stress", pr["p"], lambda v, i=i: self._pressure(i, v), key=f"pr_{i}"))
                self.lay.addWidget(self._button("Remove pressure", lambda _=False, i=i: self._pressure_remove(i)))
            self.lay.addWidget(muted("Positive pressure pushes into the material; negative pulls (tension). "
                                     "Use the Pressure tool (P) on a free edge to add one."))
        self.lay.addWidget(self._button("Delete element", lambda: self._delete([], [eid])))

    def _assign(self, eids, **kw):
        with self.s.edit("Assigned " + ", ".join(kw)):
            for e in eids:
                self.s.doc.elements[e].update(kw)

    def _retype(self, eid, etype):
        doc = self.s.doc
        with self.s.edit(f"Element {eid} is now a {etype}"):
            doc.elements[eid]["type"] = etype
            if etype == "ROD":
                doc.beam_loads = [b for b in doc.beam_loads if b["elem"] != eid]

    def _beamload(self, i, **kw):
        with self.s.edit("Beam load changed"):
            self.s.doc.beam_loads[i].update(kw)

    def _beamload_remove(self, i):
        with self.s.edit("Beam load removed"):
            del self.s.doc.beam_loads[i]

    def _beamload_add(self, eid):
        with self.s.edit("Beam load added"):
            self.s.doc.beam_loads.append({"elem": eid, "dir": "GY", "qi": -10e3, "qj": -10e3})

    def _pressure(self, i, v):
        with self.s.edit("Pressure changed"):
            self.s.doc.pressures[i]["p"] = v

    def _pressure_remove(self, i):
        with self.s.edit("Pressure removed"):
            del self.s.doc.pressures[i]

    # ---------------------------------------------------------- multi-select
    def multi_panel(self, nodes, elems):
        doc = self.s.doc
        self.lay.addWidget(title(f"{len(nodes)} nodes · {len(elems)} elements selected"))
        if elems:
            self.lay.addWidget(header("Elements"))
            mats = {doc.elements[e]["mat"] for e in elems}
            secs = {doc.elements[e]["sec"] for e in elems}
            f = self._form()
            f.addRow("Material", self._combo([(NONE_TEXT, None)] + [(m["name"], i) for i, m in doc.materials.items()],
                                             next(iter(mats)), lambda v: self._assign(elems, mat=v),
                                             mixed=len(mats) > 1, key="multi_mat"))
            f.addRow("Section", self._combo([(NONE_TEXT, None)] + [(x["name"], i) for i, x in doc.sections.items()],
                                            next(iter(secs)), lambda v: self._assign(elems, sec=v),
                                            mixed=len(secs) > 1, key="multi_sec"))
            lines = [e for e in elems if doc.elements[e]["type"] in LINE_TYPES]
            if lines:
                row = QHBoxLayout()
                row.addWidget(self._button("Make ROD", lambda: self._retype_many(lines, "ROD")))
                row.addWidget(self._button("Make BEAM", lambda: self._retype_many(lines, "BEAM")))
                self.lay.addLayout(row)
        if nodes:
            self.lay.addWidget(header("Nodes"))
            types = {doc.supports.get(n, {}).get("type") for n in nodes}
            f = self._form()
            items = [(NONE_TEXT, None)] + [(SUPPORT_LABELS[t], t) for t in SUPPORT_TYPES if t != "SPRING"]
            f.addRow("Support", self._combo(items, next(iter(types)), lambda t: self._support_many(nodes, t),
                                            mixed=len(types) > 1, key="multi_support"))
            fys = {doc.node_load(n)["FY"] for n in nodes}
            f.addRow("Fy (each)", self._q("force", next(iter(fys)), lambda v: self._load_many(nodes, FY=v),
                                          mixed=len(fys) > 1, key="multi_fy"))
            fxs = {doc.node_load(n)["FX"] for n in nodes}
            f.addRow("Fx (each)", self._q("force", next(iter(fxs)), lambda v: self._load_many(nodes, FX=v),
                                          mixed=len(fxs) > 1, key="multi_fx"))
        self.lay.addWidget(self._button("Delete selection", lambda: self._delete(nodes, elems)))

    def _retype_many(self, eids, etype):
        doc = self.s.doc
        with self.s.edit(f"{len(eids)} member(s) are now {etype}"):
            for e in eids:
                doc.elements[e]["type"] = etype
            if etype == "ROD":
                doc.beam_loads = [b for b in doc.beam_loads if b["elem"] not in eids]

    def _support_many(self, nodes, stype):
        with self.s.edit(f"Support on {len(nodes)} nodes"):
            for n in nodes:
                self.s.doc.set_support(n, stype)

    def _load_many(self, nodes, **kw):
        with self.s.edit(f"Load on {len(nodes)} nodes"):
            for n in nodes:
                self.s.doc.set_node_load(n, **kw)

    # ------------------------------------------------- materials & sections
    def materials_manager(self):
        doc = self.s.doc
        if self.edit_mat not in doc.materials:
            self.edit_mat = doc.active["mat"] if doc.active["mat"] in doc.materials else min(doc.materials, default=None)
        if self.edit_sec not in doc.sections:
            self.edit_sec = doc.active["sec"] if doc.active["sec"] in doc.sections else min(doc.sections, default=None)
        target = sorted(self.s.sel_elems) or [e for e, el in doc.elements.items()
                                              if el["mat"] not in doc.materials or el["sec"] not in doc.sections]
        target_text = (f"{len(self.s.sel_elems)} selected" if self.s.sel_elems
                       else f"{len(target)} unassigned")

        self.lay.addWidget(header("Materials"))
        row = QHBoxLayout()
        row.addWidget(self._combo([(m["name"], i) for i, m in doc.materials.items()], self.edit_mat,
                                  self._pick_mat, key="mm_mat"), 1)
        add = QToolButton()
        add.setText("Add ▾")
        add.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(add)
        for name in MATERIAL_PRESETS:
            menu.addAction(name, lambda n=name: self._add_material(n))
        add.setMenu(menu)
        row.addWidget(add)
        self.lay.addLayout(row)
        if self.edit_mat is not None:
            m = doc.materials[self.edit_mat]
            mid = self.edit_mat
            f = self._form()
            name = QLineEdit(m["name"])
            name.setObjectName("mat_name")
            name.editingFinished.connect(lambda: name.text().strip() != m["name"] and self._mat_field(mid, "name", name.text().strip()))
            f.addRow("Name", name)
            f.addRow("E", self._q("modulus", m["E"], lambda v: self._mat_field(mid, "E", v),
                                  check=lambda v: field_error("material", "E", v), key="mat_E"))
            f.addRow("ν", self._q("none", m["nu"], lambda v: self._mat_field(mid, "nu", v),
                                  check=lambda v: field_error("material", "nu", v), key="mat_nu"))
            f.addRow("ρ", self._q("density", m["rho"], lambda v: self._mat_field(mid, "rho", v),
                                  check=lambda v: field_error("material", "rho", v), key="mat_rho"))
            row = QHBoxLayout()
            b = self._button(f"Assign to {target_text}", lambda: self._assign(target, mat=mid), primary=True)
            b.setEnabled(bool(target))
            row.addWidget(b)
            row.addWidget(self._button("Delete", lambda: self._delete_material(mid)))
            self.lay.addLayout(row)

        self.lay.addWidget(header("Sections"))
        row = QHBoxLayout()
        row.addWidget(self._combo([(x["name"], i) for i, x in doc.sections.items()], self.edit_sec,
                                  self._pick_sec, key="mm_sec"), 1)
        row.addWidget(self._button("New", self._add_section))
        self.lay.addLayout(row)
        if self.edit_sec is not None:
            sec, sid = doc.sections[self.edit_sec], self.edit_sec
            f = self._form()
            name = QLineEdit(sec["name"])
            name.setObjectName("sec_name")
            name.editingFinished.connect(lambda: name.text().strip() != sec["name"] and self._sec_field(sid, "name", name.text().strip()))
            f.addRow("Name", name)
            f.addRow("Area A", self._q("area", sec["A"], lambda v: self._sec_field(sid, "A", v),
                                       check=lambda v: field_error("section", "A", v), key="sec_A"))
            f.addRow("I (bending)", self._q("inertia", sec["I"], lambda v: self._sec_field(sid, "I", v),
                                            check=lambda v: field_error("section", "I", v), key="sec_I"))
            f.addRow("Depth h", self._q("length", sec["h"], lambda v: self._sec_field(sid, "h", v),
                                        check=lambda v: field_error("section", "h", v), key="sec_h"))
            f.addRow("Thickness t", self._q("length", sec["t"], lambda v: self._sec_field(sid, "t", v),
                                            check=lambda v: field_error("section", "t", v), key="sec_t"))
            self.lay.addWidget(muted("ROD uses A · BEAM uses A, I and h (h gives bending stress) · "
                                     "CST/Q4 plates use t."))
            row = QHBoxLayout()
            b = self._button(f"Assign to {target_text}", lambda: self._assign(target, sec=sid), primary=True)
            b.setEnabled(bool(target))
            row.addWidget(b)
            row.addWidget(self._button("Delete", lambda: self._delete_section(sid)))
            self.lay.addLayout(row)

    def _pick_mat(self, mid):
        self.edit_mat = mid
        self.s.doc.active["mat"] = mid
        self._pending.start()

    def _pick_sec(self, sid):
        self.edit_sec = sid
        self.s.doc.active["sec"] = sid
        self._pending.start()

    def _add_material(self, preset):
        doc = self.s.doc
        mid = max(doc.materials, default=0) + 1
        with self.s.edit(f"Added {preset}"):
            doc.materials[mid] = {"name": preset, **MATERIAL_PRESETS[preset]}
            doc.active["mat"] = mid
        self.edit_mat = mid

    def _add_section(self):
        doc = self.s.doc
        sid = max(doc.sections, default=0) + 1
        with self.s.edit("Added section"):
            doc.sections[sid] = {"name": f"Section {sid}", "A": 2e-4, "I": 1e-6, "h": 0.1, "t": 0.01}
            doc.active["sec"] = sid
        self.edit_sec = sid

    def _mat_field(self, mid, key, v):
        with self.s.edit(f"Material {key} changed"):
            self.s.doc.materials[mid][key] = v

    def _sec_field(self, sid, key, v):
        with self.s.edit(f"Section {key} changed"):
            self.s.doc.sections[sid][key] = v

    def _delete_material(self, mid):
        doc = self.s.doc
        users = [e for e, el in doc.elements.items() if el["mat"] == mid]
        with self.s.edit("Material deleted"):
            for e in users:
                doc.elements[e]["mat"] = None
            del doc.materials[mid]
            if doc.active["mat"] == mid:
                doc.active["mat"] = min(doc.materials, default=None)
        if users:
            self.s.status.emit(f"{len(users)} element(s) now have no material (dashed amber)")

    def _delete_section(self, sid):
        doc = self.s.doc
        users = [e for e, el in doc.elements.items() if el["sec"] == sid]
        with self.s.edit("Section deleted"):
            for e in users:
                doc.elements[e]["sec"] = None
            del doc.sections[sid]
            if doc.active["sec"] == sid:
                doc.active["sec"] = min(doc.sections, default=None)
        if users:
            self.s.status.emit(f"{len(users)} element(s) now have no section (dashed amber)")

    # ------------------------------------------------------- element results
    def element_results(self, eid):
        s, doc = self.s, self.s.doc
        res, pre = s.results, doc.units
        el, er = doc.elements[eid], s.results["elements"][eid]
        self.lay.addWidget(title(f"Element {eid} · {el['type']}"))
        rows = []
        if el["type"] in LINE_TYPES:
            N = er["force"]
            rows.append(("Axial N", f"{units.fmt(N, 'force', pre)} {'(T)' if N > 0 else '(C)' if N < 0 else ''}"))
            rows.append(("Stress", units.fmt(er["stress"], "stress", pre)))
            if el["type"] == "ROD":
                rows.append(("Strain", units.fmt_num(er["strain"])))
        else:
            for k, lab in (("sx", "σx"), ("sy", "σy"), ("sxy", "τxy"), ("s1", "σ1"), ("s2", "σ2"), ("seqv", "σvm")):
                rows.append((lab, units.fmt(er[k], "stress", pre)))
        self._readout(rows)
        if el["type"] == "BEAM":
            self.lay.addWidget(header("Probe along the beam (x/L)"))
            t = s.display["probe_t"] if s.display.get("probe_elem") == eid else 0.5
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(int(round(t * 100)))
            slider.setAccessibleName("x over L")
            self.lay.addWidget(slider)
            x, N, V, M = bridge.beam_diagram(s.outcome.model, res, eid, npts=101)
            L = x[-1]
            f = self._form()
            labs = {}
            for key in ("x", "N(x)", "V(x)", "M(x)"):
                labs[key] = QLabel()
                labs[key].setObjectName("Mono")
                f.addRow(key, labs[key])

            def show(v):
                i = int(v)
                labs["x"].setText(f"{units.fmt(x[i], 'length', pre)}  (x/L = {i / 100:.2f})")
                labs["N(x)"].setText(units.fmt(N[i], "force", pre, ref=abs(N).max()))
                labs["V(x)"].setText(units.fmt(V[i], "force", pre, ref=abs(V).max()))
                labs["M(x)"].setText(units.fmt(M[i], "moment", pre, ref=abs(M).max()))
                s.set_display(probe_elem=eid, probe_t=i / 100)
            slider.valueChanged.connect(show)
            show(slider.value())
            self._readout([("M max", f"{units.fmt(er['moment_max'], 'moment', pre)} at "
                                     f"{units.fmt(er['x_moment_max'], 'length', pre)}")])
            self.lay.addWidget(muted(f"L = {units.fmt(L, 'length', pre)}. M is sagging-positive "
                                     "(compression on the member's +y′ side)."))

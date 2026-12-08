"""The 2D drafting canvas: tools, snapping, selection, overlays, animation."""

import math
import re
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QToolButton, QWidget)

from femgui.core import bridge, units
from femgui.core.document import LINE_TYPES, PLANE_TYPES, SUPPORT_LABELS, SUPPORT_TYPES
from femgui.ui import render
from femgui.ui.render import Scene, View, grid_step, label
from femgui.ui.session import (STEP_LOADS, STEP_MATERIALS, STEP_MODEL, STEP_RESULTS,
                               STEP_SOLVE)

NODE_PICK = 10.0
LINE_PICK = 7.0
SNAP_NODE = 12.0
ANIM_PERIOD = 2.4      # s, half-wave load ramp

TOOLS = {
    # key: (label, shortcut, tooltip)
    "select": ("Select", "V", "Select (V) — click, Shift+click, drag a box"),
    "node": ("Node", "N", "Node (N) — click to place, or type coordinates"),
    "member": ("Member", "B", "Member (B) — click node to node; Esc or right-click ends the chain"),
    "rectmesh": ("Mesh", "M", "Rectangle mesh (M) — drag a rectangle, then choose divisions"),
    "support": ("Support", "S", "Support (S) — click a node to apply the support type"),
    "load": ("Load", "F", "Nodal load (F) — click a node, then edit it in Properties"),
    "beamload": ("Beam load", "U", "Distributed load (U) — click a BEAM member"),
    "pressure": ("Pressure", "P", "Edge pressure (P) — click a free edge of a plate"),
}
STEP_TOOLS = {
    STEP_MODEL: ["select", "node", "member", "rectmesh"],
    STEP_MATERIALS: ["select"],
    STEP_LOADS: ["select", "support", "load", "beamload", "pressure"],
    STEP_SOLVE: ["select"],
    STEP_RESULTS: ["select"],
}


def dist_point_segment(p, a, b):
    dx, dy = b.x() - a.x(), b.y() - a.y()
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.hypot(p.x() - a.x(), p.y() - a.y()), 0.0
    t = max(0.0, min(1.0, ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / L2))
    return math.hypot(p.x() - a.x() - t * dx, p.y() - a.y() - t * dy), t


class Banner(QFrame):
    def __init__(self, parent, button_text=None):
        super().__init__(parent)
        self.setObjectName("Banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 8, 6)
        self.text = QLabel()
        lay.addWidget(self.text)
        self.button = None
        if button_text:
            self.button = QPushButton(button_text)
            lay.addWidget(self.button)
        self.hide()

    def style_for(self, theme, key):
        self.setStyleSheet(f"QFrame#Banner {{ background: {theme[key]}; border-radius: 4px; }}"
                           f"QFrame#Banner QLabel {{ color: white; font-weight: 600; }}")


class Canvas(QWidget):
    cursor_moved = Signal(float, float)
    request_rectmesh = Signal(float, float, float, float)
    request_solve = Signal()

    def __init__(self, session, theme):
        super().__init__()
        self.s, self.th = session, theme
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(400, 300)
        self.view = View()
        self._fitted = False
        self.tool = "select"
        self.support_type = "PIN"
        self.snap_on = True
        self.chain = None                 # member tool: last node id
        self.cursor_world = None          # snapped world point
        self.snap_kind = None
        self.mouse = QPointF()
        self.press = None                 # (screen pos, button, modifiers)
        self.drag_rect = None
        self.pan_last = None
        self.space_down = False
        self.hover = None                 # ("node", id) / ("elem", id)
        self.playing = False
        self.speed = 1.0
        self.phase = 0.0
        self.anim_t = 0.0
        self._last_tick = time.perf_counter()

        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)

        self._build_overlays()
        for sig in (session.doc_changed, session.selection_changed, session.outcome_changed,
                    session.display_changed):
            sig.connect(self.update)
        session.highlight_changed.connect(self._on_highlight)
        session.outcome_changed.connect(self._on_outcome)
        session.step_changed.connect(self._on_step)

    # ------------------------------------------------------------- overlays
    def _build_overlays(self):
        self.strip = QWidget(self)
        self.strip.setObjectName("ToolStrip")
        lay = QHBoxLayout(self.strip)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        self.tool_buttons = {}
        for key, (text, sc, tip) in TOOLS.items():
            b = QToolButton()
            b.setText(f"{text}  {sc}")
            b.setToolTip(tip)
            b.setAccessibleName(text + " tool")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            lay.addWidget(b)
            self.tool_buttons[key] = b
        self.member_combo = QComboBox()
        self.member_combo.addItems(["ROD", "BEAM"])
        self.member_combo.setToolTip("Element type for new members")
        self.member_combo.setAccessibleName("Member type")
        self.member_combo.currentTextChanged.connect(lambda t: self.s.doc.active.__setitem__("member", t))
        lay.addWidget(self.member_combo)
        self.support_combo = QComboBox()
        for t in SUPPORT_TYPES:
            self.support_combo.addItem(SUPPORT_LABELS[t], t)
        self.support_combo.setCurrentIndex(SUPPORT_TYPES.index("PIN"))
        self.support_combo.setAccessibleName("Support type")
        self.support_combo.currentIndexChanged.connect(
            lambda i: setattr(self, "support_type", self.support_combo.itemData(i)))
        lay.addWidget(self.support_combo)

        self.view_strip = QWidget(self)
        self.view_strip.setObjectName("ToolStrip")
        vl = QHBoxLayout(self.view_strip)
        vl.setContentsMargins(4, 4, 4, 4)
        vl.setSpacing(2)
        fit = QToolButton()
        fit.setText("Fit  Z")
        fit.setToolTip("Zoom to fit (Z)")
        fit.clicked.connect(self.zoom_fit)
        self.snap_button = QToolButton()
        self.snap_button.setText("Snap  G")
        self.snap_button.setCheckable(True)
        self.snap_button.setChecked(True)
        self.snap_button.setToolTip("Grid / node snapping (G)")
        self.snap_button.toggled.connect(self.set_snap)
        vl.addWidget(fit)
        vl.addWidget(self.snap_button)

        self.dyn = QLineEdit(self)
        self.dyn.setPlaceholderText("x, y   @dx, dy   L<angle")
        self.dyn.setFixedWidth(180)
        self.dyn.setAccessibleName("Coordinate input")
        self.dyn.hide()
        self.dyn.returnPressed.connect(self._dyn_commit)
        self.dyn.installEventFilter(self)

        self.stale_banner = Banner(self, "Re-solve")
        self.stale_banner.text.setText("Model changed since last solve — results are out of date")
        self.stale_banner.button.clicked.connect(self.request_solve.emit)
        self.mech_banner = Banner(self, "Stop preview")
        self.mech_banner.text.setText("MECHANISM PREVIEW — rigid-body / mechanism motion, not a load deflection")
        self.mech_banner.button.clicked.connect(lambda: self.s.set_mechanism(None))

        self.pill = QWidget(self)
        self.pill.setObjectName("ToolStrip")
        pl = QHBoxLayout(self.pill)
        pl.setContentsMargins(4, 4, 6, 4)
        self.play_button = QToolButton()
        self.play_button.setText("▶ Play")
        self.play_button.setToolTip("Animate the deformation (loads ramp up and down)")
        self.play_button.clicked.connect(self.toggle_play)
        self.speed_combo = QComboBox()
        self.speed_combo.addItems(["0.5×", "1×", "2×"])
        self.speed_combo.setCurrentIndex(1)
        self.speed_combo.setAccessibleName("Animation speed")
        self.speed_combo.currentIndexChanged.connect(lambda i: setattr(self, "speed", (0.5, 1.0, 2.0)[i]))
        pl.addWidget(self.play_button)
        pl.addWidget(self.speed_combo)
        self.pill.hide()
        self._sync_strip()

    def apply_theme(self, theme):
        self.th = theme
        self.stale_banner.style_for(theme, "warning")
        self.mech_banner.style_for(theme, "warning")
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_overlays()
        if not self._fitted and self.width() > 50:
            self.zoom_fit()
            self._fitted = True

    def _place_overlays(self):
        self.strip.adjustSize()
        self.strip.move(max(8, (self.width() - self.strip.width()) // 2), 8)
        self.view_strip.adjustSize()
        self.view_strip.move(self.width() - self.view_strip.width() - 8, 8)
        for b in (self.stale_banner, self.mech_banner):
            b.adjustSize()
            b.move((self.width() - b.width()) // 2, 52)
        self.pill.adjustSize()
        self.pill.move(10, self.height() - self.pill.height() - 10)

    def _sync_strip(self):
        tools = STEP_TOOLS[self.s.step]
        for k, b in self.tool_buttons.items():
            b.setVisible(k in tools)
            b.setChecked(k == self.tool)
        self.member_combo.setVisible(self.s.step == STEP_MODEL)
        self.member_combo.setCurrentText(self.s.doc.active.get("member", "ROD"))
        self.support_combo.setVisible(self.s.step == STEP_LOADS)
        self.strip.setVisible(len(tools) > 1)
        self._place_overlays()

    def _on_step(self, step):
        if self.tool not in STEP_TOOLS[step]:
            self.set_tool("select")
        self._sync_strip()
        self._on_outcome()

    def _on_outcome(self):
        res_mode = self.s.results is not None and self.s.step == STEP_RESULTS
        self.stale_banner.setVisible(self.s.stale and self.s.step in (STEP_SOLVE, STEP_RESULTS))
        self.mech_banner.setVisible(self.s.mechanism is not None)
        self.pill.setVisible(res_mode)
        if not res_mode and self.playing:
            self.toggle_play()
        self._place_overlays()
        self._update_timer()
        self.update()

    def _on_highlight(self):
        self.mech_banner.setVisible(self.s.mechanism is not None)
        self._place_overlays()
        self._update_timer()
        self.update()

    # ------------------------------------------------------------ animation
    def toggle_play(self):
        self.playing = not self.playing
        self.play_button.setText("❚❚ Pause" if self.playing else "▶ Play")
        self.anim_t = 0.0
        self._update_timer()
        self.update()

    def _update_timer(self):
        need = self.playing or self.s.highlight is not None or self.s.mechanism is not None
        if need and not self.timer.isActive():
            self._last_tick = time.perf_counter()
            self.timer.start()
        elif not need:
            self.timer.stop()

    def _tick(self):
        now = time.perf_counter()
        dt, self._last_tick = now - self._last_tick, now
        self.phase = (self.phase + dt * self.speed / ANIM_PERIOD) % 1.0
        if self.playing:
            self.anim_t = (self.anim_t + dt * self.speed / ANIM_PERIOD) % 1.0
        self.update()

    def anim_factor(self):
        if not self.playing:
            return 1.0
        return 0.5 * (1 - math.cos(2 * math.pi * self.anim_t))      # half-wave cosine ramp

    # ---------------------------------------------------------------- tools
    def set_tool(self, tool):
        if tool not in STEP_TOOLS[self.s.step]:
            return
        self.tool = tool
        self.chain = None
        self.drag_rect = None
        self.dyn.hide()
        for k, b in self.tool_buttons.items():
            b.setChecked(k == tool)
        self.setCursor(Qt.ArrowCursor if tool == "select" else Qt.CrossCursor)
        self.update()

    def set_snap(self, on):
        self.snap_on = on
        self.snap_button.setChecked(on)
        self.s.status.emit("Snap on" if on else "Snap off")

    def zoom_fit(self):
        b = self.s.doc.bounds()
        legend = 110 if self.s.step == STEP_RESULTS and self.s.results is not None else 0
        self.view.fit(b, self.width(), self.height(), right=legend)
        self.update()

    def focus_on(self, nodes=(), elems=()):
        pts = [self.s.doc.nodes[n] for n in nodes if n in self.s.doc.nodes]
        for e in elems:
            if e in self.s.doc.elements:
                pts += [self.s.doc.nodes[n] for n in self.s.doc.elements[e]["nodes"]]
        if not pts:
            return
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        pad = 0.25 * self.s.doc.size()
        self.view.fit((min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad), self.width(), self.height())
        self.update()

    # ------------------------------------------------------------- picking
    def screen_nodes(self):
        return {n: self.view.ws(*xy) for n, xy in self.s.doc.nodes.items()}

    def pick(self, pos):
        """Node -> line element -> plane element under the screen point."""
        doc = self.s.doc
        best, best_d = None, NODE_PICK
        for n, pt in self.screen_nodes().items():
            d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
            if d <= best_d:
                best, best_d = ("node", n), d
        if best:
            return best
        best_d = LINE_PICK
        for eid, el in doc.elements.items():
            if el["type"] in LINE_TYPES:
                a, b = (self.view.ws(*doc.nodes[n]) for n in el["nodes"])
                d, _ = dist_point_segment(pos, a, b)
                if d <= best_d:
                    best, best_d = ("elem", eid), d
        if best:
            return best
        for eid, el in doc.elements.items():
            if el["type"] in PLANE_TYPES:
                poly = QPolygonF([self.view.ws(*doc.nodes[n]) for n in el["nodes"]])
                if poly.containsPoint(pos, Qt.OddEvenFill):
                    return ("elem", eid)
        return None

    def pick_free_edge(self, pos):
        doc = self.s.doc
        count = {}
        for el in doc.elements.values():
            if el["type"] in PLANE_TYPES:
                k = len(el["nodes"])
                for i in range(k):
                    key = frozenset((el["nodes"][i], el["nodes"][(i + 1) % k]))
                    count[key] = count.get(key, 0) + 1
        best, best_d = None, 9.0
        for eid, el in doc.elements.items():
            if el["type"] not in PLANE_TYPES:
                continue
            k = len(el["nodes"])
            for i in range(k):
                a, b = el["nodes"][i], el["nodes"][(i + 1) % k]
                if count[frozenset((a, b))] != 1:
                    continue
                d, _ = dist_point_segment(pos, self.view.ws(*doc.nodes[a]), self.view.ws(*doc.nodes[b]))
                if d < best_d:
                    best, best_d = (eid, i), d
        return best

    def snap(self, pos):
        """Snapped world point for drawing tools: node > midpoint > polar > grid."""
        doc = self.s.doc
        for n, pt in self.screen_nodes().items():
            if math.hypot(pt.x() - pos.x(), pt.y() - pos.y()) <= SNAP_NODE:
                return tuple(doc.nodes[n]), "node"
        x, y = self.view.sw(pos.x(), pos.y())
        if not self.snap_on:
            return (x, y), None
        for el in doc.elements.values():
            if el["type"] in LINE_TYPES:
                (x1, y1), (x2, y2) = (doc.nodes[n] for n in el["nodes"])
                m = self.view.ws((x1 + x2) / 2, (y1 + y2) / 2)
                if math.hypot(m.x() - pos.x(), m.y() - pos.y()) <= SNAP_NODE * 0.8:
                    return ((x1 + x2) / 2, (y1 + y2) / 2), "mid"
        step = grid_step(self.view, doc.units)
        if self.tool == "member" and self.chain in doc.nodes:
            x0, y0 = doc.nodes[self.chain]
            ang = math.degrees(math.atan2(y - y0, x - x0))
            snap_ang = round(ang / 45.0) * 45.0
            if abs(ang - snap_ang) < 4:
                L = round(math.hypot(x - x0, y - y0) / step) * step
                a = math.radians(snap_ang)
                return (x0 + L * math.cos(a), y0 + L * math.sin(a)), "polar"
        return (round(x / step) * step, round(y / step) * step), "grid"

    # --------------------------------------------------------------- events
    def enterEvent(self, e):
        self.setFocus(Qt.MouseFocusReason)

    def wheelEvent(self, e):
        factor = 1.0015 ** e.angleDelta().y()
        self.view.zoom_at(e.position().x(), e.position().y(), factor)
        self.update()

    def mousePressEvent(self, e):
        pos = e.position()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self.space_down):
            self.pan_last = pos
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() == Qt.RightButton:
            self.chain = None
            self.update()
            return
        if e.button() != Qt.LeftButton:
            return
        self.press = (pos, e.modifiers())
        if self.tool == "rectmesh":
            w, _ = self.snap(pos)
            self.drag_rect = [w, w]

    def mouseMoveEvent(self, e):
        pos = e.position()
        self.mouse = pos
        if self.pan_last is not None:
            d = pos - self.pan_last
            self.view.ox += d.x()
            self.view.oy += d.y()
            self.pan_last = pos
            self.update()
            return
        if self.tool in ("node", "member", "rectmesh"):
            self.cursor_world, self.snap_kind = self.snap(pos)
            if self.drag_rect is not None:
                self.drag_rect[1] = self.cursor_world
        else:
            self.cursor_world = self.view.sw(pos.x(), pos.y())
            self.snap_kind = None
        self.hover = self.pick(pos)
        if self.press and self.tool == "select":
            p0 = self.press[0]
            if math.hypot(pos.x() - p0.x(), pos.y() - p0.y()) > 4:
                self.drag_rect = (p0, pos)
        self.cursor_moved.emit(*(self.cursor_world or self.view.sw(pos.x(), pos.y())))
        self.update()

    def mouseReleaseEvent(self, e):
        pos = e.position()
        if self.pan_last is not None:
            self.pan_last = None
            self.setCursor(Qt.ArrowCursor if self.tool == "select" else Qt.CrossCursor)
            return
        if e.button() != Qt.LeftButton or self.press is None:
            return
        mods = self.press[1]
        self.press = None
        if self.tool == "select":
            if self.drag_rect is not None:
                self._box_select(*self.drag_rect, mods)
                self.drag_rect = None
            else:
                self._click_select(pos, mods)
        elif self.tool == "rectmesh":
            r, self.drag_rect = self.drag_rect, None
            if r and abs(r[0][0] - r[1][0]) > 1e-9 and abs(r[0][1] - r[1][1]) > 1e-9:
                self.request_rectmesh.emit(r[0][0], r[1][0], r[0][1], r[1][1])
            else:
                self.request_rectmesh.emit(0, 0, 0, 0)
        else:
            self._tool_click(pos)
        self.update()

    def keyPressEvent(self, e):
        key, text = e.key(), e.text()
        if key == Qt.Key_Space and not e.isAutoRepeat():
            self.space_down = True
            return
        if key == Qt.Key_Escape:
            if self.s.mechanism is not None:
                self.s.set_mechanism(None)
            elif self.chain is not None:
                self.chain = None
            elif self.tool != "select":
                self.set_tool("select")
            else:
                self.s.clear_selection()
                self.s.set_highlight()
            self.update()
            return
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selection()
            return
        if self.tool in ("node", "member") and text and (text.isdigit() or text in "-.@"):
            self._open_dyn(text)
            return
        if e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier | Qt.AltModifier):
            return super().keyPressEvent(e)
        up = text.upper()
        for k, (_, sc, _) in TOOLS.items():
            if up == sc and k in STEP_TOOLS[self.s.step]:
                self.set_tool(k)
                return
        if up == "Z":
            self.zoom_fit()
        elif up == "G":
            self.set_snap(not self.snap_on)
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self.space_down = False

    def eventFilter(self, obj, ev):
        if obj is self.dyn and ev.type() == ev.Type.KeyPress and ev.key() == Qt.Key_Escape:
            self.dyn.hide()
            self.setFocus()
            return True
        return super().eventFilter(obj, ev)

    # ---------------------------------------------------------- selection
    def _click_select(self, pos, mods):
        hit = self.pick(pos)
        mode = "toggle" if mods & Qt.ShiftModifier else "replace"
        if hit is None:
            if mode == "replace":
                self.s.clear_selection()
                self.s.set_display(probe_elem=None)
            return
        kind, ident = hit
        if kind == "node":
            self.s.select(nodes=[ident], mode=mode)
        else:
            self.s.select(elems=[ident], mode=mode)
            if self.s.step == STEP_RESULTS and self.s.doc.elements[ident]["type"] == "BEAM":
                self.s.set_display(probe_elem=ident)

    def _box_select(self, p0, p1, mods):
        rect = QRectF(p0, p1).normalized()
        window = p1.x() >= p0.x()
        doc = self.s.doc
        P = self.screen_nodes()
        nodes = {n for n, pt in P.items() if rect.contains(pt)}
        elems = set()
        for eid, el in doc.elements.items():
            inside = [n in nodes for n in el["nodes"]]
            if window and all(inside):
                elems.add(eid)
            elif not window:
                if any(inside):
                    elems.add(eid)
                else:
                    poly = QPolygonF([P[n] for n in el["nodes"]])
                    if poly.boundingRect().intersects(rect) and _poly_hits_rect(poly, rect, el["type"] in PLANE_TYPES):
                        elems.add(eid)
        self.s.select(nodes, elems, "add" if mods & Qt.ShiftModifier else "replace")

    def delete_selection(self):
        if not (self.s.sel_nodes or self.s.sel_elems):
            return
        n, e = len(self.s.sel_nodes), len(self.s.sel_elems)
        with self.s.edit(f"Deleted {n} node(s), {e} element(s)"):
            self.s.doc.delete(self.s.sel_nodes, self.s.sel_elems)
        self.s.clear_selection()

    # -------------------------------------------------------- drawing tools
    def _tool_click(self, pos):
        doc = self.s.doc
        if self.tool == "node":
            (x, y), _ = self.snap(pos)
            self._place_node(x, y)
        elif self.tool == "member":
            (x, y), _ = self.snap(pos)
            self._member_to(x, y)
        elif self.tool in ("support", "load"):
            hit = self.pick(pos)
            if not hit or hit[0] != "node":
                self.s.status.emit("Click on a node")
                return
            nid = hit[1]
            if self.tool == "support":
                with self.s.edit(f"{SUPPORT_LABELS[self.support_type]} at node {nid}"):
                    old = doc.supports.get(nid, {})
                    doc.set_support(nid, self.support_type, angle=old.get("angle", 30.0 if self.support_type == "INCLINED" else 0.0),
                                    dof=old.get("dof", "UY"), k=old.get("k", 1e6))
            else:
                if nid not in doc.loads:
                    default = -1000 * 4.4482216152605 if doc.units == "Imperial" else -10e3   # 1 kip / 10 kN
                    with self.s.edit(f"Load at node {nid}"):
                        doc.set_node_load(nid, FY=default)
            self.s.select(nodes=[nid])
        elif self.tool == "beamload":
            hit = self.pick(pos)
            if not hit or hit[0] != "elem":
                self.s.status.emit("Click on a BEAM member")
                return
            eid = hit[1]
            if doc.elements[eid]["type"] != "BEAM":
                self.s.status.emit(f"Element {eid} is a {doc.elements[eid]['type']}: distributed loads need a BEAM "
                                   "(a rod has no bending stiffness — load its nodes instead)")
                return
            q = -10e3                                   # 10 kN/m down; edit in Properties
            with self.s.edit(f"Distributed load on element {eid}"):
                doc.beam_loads.append({"elem": eid, "dir": "GY", "qi": q, "qj": q})
            self.s.select(elems=[eid])
        elif self.tool == "pressure":
            hit = self.pick_free_edge(pos)
            if not hit:
                self.s.status.emit("Click near a free (outer) edge of a CST/Q4 plate")
                return
            eid, edge = hit
            with self.s.edit(f"Pressure on element {eid}, edge {edge + 1}"):
                doc.pressures = [p for p in doc.pressures if not (p["elem"] == eid and p["edge"] == edge)]
                doc.pressures.append({"elem": eid, "edge": edge, "p": 1e6})
            self.s.select(elems=[eid])

    def _place_node(self, x, y):
        doc = self.s.doc
        existing = doc.find_node(x, y)
        if existing is not None:
            self.s.select(nodes=[existing])
            return existing
        with self.s.edit("Node added"):
            nid = doc.add_node(x, y)
        self.s.select(nodes=[nid])
        return nid

    def _member_to(self, x, y):
        doc = self.s.doc
        if self.chain is None or self.chain not in doc.nodes:
            nid = doc.find_node(x, y)
            if nid is None:
                with self.s.edit("Node added"):
                    nid = doc.add_node(x, y)
            self.chain = nid
            return
        try:
            with self.s.edit("Member added"):
                nid = doc.add_node(x, y)
                if nid == self.chain:
                    raise ValueError("Zero-length member: click a different point.")
                doc.add_element(self.member_combo.currentText(), [self.chain, nid])
        except ValueError as exc:
            self.s.status.emit(str(exc))
            return
        self.chain = nid

    def _open_dyn(self, first):
        p = self.mouse
        self.dyn.move(int(min(p.x() + 16, self.width() - 190)), int(min(p.y() + 16, self.height() - 30)))
        self.dyn.setText(first)
        self.dyn.show()
        self.dyn.setFocus()

    def _dyn_commit(self):
        text = self.dyn.text().strip()
        self.dyn.hide()
        self.setFocus()
        try:
            x, y = self.parse_coords(text)
        except ValueError as exc:
            self.s.status.emit(str(exc))
            return
        if self.tool == "node":
            self._place_node(x, y)
        else:
            self._member_to(x, y)
        self.update()

    def parse_coords(self, text):
        """'3, 4' absolute, '@2, 0' relative, '5<30' polar (relative), display units."""
        doc = self.s.doc
        f = units.factor("length", doc.units)
        base = doc.nodes.get(self.chain) if self.tool == "member" else None
        if base is None and self.s.sel_nodes:
            base = doc.nodes[max(self.s.sel_nodes)]
        base = base or (0.0, 0.0)
        m = re.fullmatch(r"@?\s*([-+.\deE]+)\s*<\s*([-+.\deE]+)", text)
        try:
            if m:
                L, a = float(m.group(1)) * f, math.radians(float(m.group(2)))
                return base[0] + L * math.cos(a), base[1] + L * math.sin(a)
            rel = text.startswith("@")
            parts = [t for t in re.split(r"[,\s;]+", text.lstrip("@").strip()) if t]
            if len(parts) != 2:
                raise ValueError
            x, y = float(parts[0]) * f, float(parts[1]) * f
        except ValueError:
            raise ValueError("Type x, y  or  @dx, dy  or  length<angle  (e.g. 3, 4  @2, 0  5<30)") from None
        return (base[0] + x, base[1] + y) if rel else (x, y)

    # ---------------------------------------------------------------- paint
    def paintEvent(self, e):
        p = QPainter(self)
        scene = Scene(self.s, self.th, self.view, self.width(), self.height(),
                      anim=self.anim_factor(), phase=self.phase)
        scene.paint(p)
        self._paint_overlay(p, scene)
        p.end()

    def _paint_overlay(self, p, scene):
        th, doc = self.th, self.s.doc
        if not doc.nodes and self.s.step == STEP_MODEL:
            label(p, QPointF(self.width() / 2, self.height() / 2),
                  "Click anywhere to place Node 1, or press B to draw members directly. Press ? for shortcuts.",
                  th.c("muted"), 13, mono=False)
        # hover ring
        if self.hover and self.tool != "rectmesh" and self.pan_last is None:
            kind, ident = self.hover
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(th.c("accent", 0.6), 2))
            if kind == "node" and ident in doc.nodes:
                p.drawEllipse(self.view.ws(*doc.nodes[ident]), 8, 8)
            elif kind == "elem" and ident in doc.elements and self.s.step != STEP_RESULTS:
                pts = [self.view.ws(*doc.nodes[n]) for n in doc.elements[ident]["nodes"]]
                p.setPen(QPen(th.c("accent", 0.35), 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                if len(pts) == 2:
                    p.drawLine(pts[0], pts[1])
                else:
                    p.drawPolygon(QPolygonF(pts))
        # drawing previews
        if self.cursor_world and self.tool in ("node", "member", "rectmesh") and self.pan_last is None:
            c = self.view.ws(*self.cursor_world)
            p.setPen(QPen(th.c("accent"), 1.4))
            p.setBrush(Qt.NoBrush)
            if self.snap_kind == "node":
                p.drawEllipse(c, 7, 7)
            elif self.snap_kind == "mid":
                p.drawPolygon(QPolygonF([c + QPointF(0, -7), c + QPointF(6, 5), c + QPointF(-6, 5)]))
            else:
                p.drawLine(c - QPointF(6, 0), c + QPointF(6, 0))
                p.drawLine(c - QPointF(0, 6), c + QPointF(0, 6))
            if self.tool == "member" and self.chain in doc.nodes:
                a = self.view.ws(*doc.nodes[self.chain])
                p.setPen(QPen(th.c("accent"), 1.6, Qt.DashLine if self.snap_kind == "polar" else Qt.SolidLine))
                p.drawLine(a, c)
                (x0, y0), (x1, y1) = doc.nodes[self.chain], self.cursor_world
                L = math.hypot(x1 - x0, y1 - y0)
                ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
                label(p, c + QPointF(14, 14), f"L = {units.fmt(L, 'length', doc.units)} · {ang:.1f}°",
                      th.c("ink"), 11, align="l", bg=th.c("panel", 0.92))
            elif self.tool != "member" or self.chain is None:
                x, y = self.cursor_world
                f = units.factor("length", doc.units)
                label(p, c + QPointF(14, 14), f"({units.fmt_num(x / f)}, {units.fmt_num(y / f)})",
                      th.c("ink2"), 11, align="l", bg=th.c("panel", 0.85))
        if self.drag_rect is not None:
            if self.tool == "rectmesh":
                a, b = (self.view.ws(*w) for w in self.drag_rect)
                p.setPen(QPen(th.c("accent"), 1.4, Qt.DashLine))
                p.setBrush(th.c("accent", 0.08))
                p.drawRect(QRectF(a, b).normalized())
            else:
                p0, p1 = self.drag_rect
                window = p1.x() >= p0.x()
                col = th.c("accent") if window else th.c("crossing")
                p.setPen(QPen(col, 1.2, Qt.SolidLine if window else Qt.DashLine))
                p.setBrush(QColor(col.red(), col.green(), col.blue(), 22))
                p.drawRect(QRectF(p0, p1).normalized())
        if self.s.step == STEP_RESULTS and self.s.results is not None and self.hover:
            self._paint_probe(p, scene)

    def _paint_probe(self, p, scene):
        doc, res, pre = self.s.doc, self.s.results, self.s.doc.units
        kind, ident = self.hover
        lines = []
        if kind == "node" and ident in doc.nodes:
            ux, uy, rz = bridge.node_displacement(res, ident)
            lines = [f"Node {ident}", f"ux  {units.fmt(ux, 'length', pre)}", f"uy  {units.fmt(uy, 'length', pre)}"]
            if doc.node_has_rotation(ident):
                lines.append(f"θz  {units.fmt_num(rz)} rad")
            ns = res["nodal_stress"].get(ident)
            if ns is not None:
                lines += [f"σx  {units.fmt(ns[0], 'stress', pre)}", f"σy  {units.fmt(ns[1], 'stress', pre)}",
                          f"τxy {units.fmt(ns[2], 'stress', pre)}", f"σvm {units.fmt(ns[5], 'stress', pre)}"]
            r = bridge.node_reaction(res, ident)
            if r:
                lines += [f"Rx  {units.fmt(r[0], 'force', pre)}", f"Ry  {units.fmt(r[1], 'force', pre)}"]
                if doc.node_has_rotation(ident):
                    lines.append(f"Mz  {units.fmt(r[2], 'moment', pre)}")
        elif kind == "elem" and ident in doc.elements:
            el, er = doc.elements[ident], res["elements"][ident]
            lines = [f"Element {ident} · {el['type']}"]
            if el["type"] in LINE_TYPES:
                N = er["force"]
                lines.append(f"N   {units.fmt(N, 'force', pre)} {'(T)' if N > 0 else '(C)' if N < 0 else ''}")
                lines.append(f"σ   {units.fmt(er['stress'], 'stress', pre)}")
                if el["type"] == "BEAM":
                    lines.append(f"M max {units.fmt(er['moment_max'], 'moment', pre)}")
            else:
                lines += [f"σx  {units.fmt(er['sx'], 'stress', pre)}", f"σy  {units.fmt(er['sy'], 'stress', pre)}",
                          f"τxy {units.fmt(er['sxy'], 'stress', pre)}", f"σvm {units.fmt(er['seqv'], 'stress', pre)}"]
        if not lines:
            return
        fnt = render.font(11, mono=True)
        p.setFont(fnt)
        fm = p.fontMetrics()
        w = max(fm.horizontalAdvance(t) for t in lines) + 16
        h = len(lines) * (fm.height() + 1) + 10
        x = min(self.mouse.x() + 18, self.width() - w - 6)
        y = min(self.mouse.y() + 18, self.height() - h - 6)
        p.setPen(QPen(self.th.c("border"), 1))
        p.setBrush(self.th.c("panel"))
        p.drawRoundedRect(QRectF(x, y, w, h), 6, 6)
        p.setPen(self.th.c("ink"))
        for i, t in enumerate(lines):
            p.drawText(QPointF(x + 8, y + 6 + fm.ascent() + i * (fm.height() + 1)), t)


def _poly_hits_rect(poly, rect, closed):
    pts = [poly[i] for i in range(poly.size())]
    corners = [rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()]
    if closed and any(poly.containsPoint(c, Qt.OddEvenFill) for c in corners):
        return True
    segs = list(zip(pts, pts[1:] + ([pts[0]] if closed else [])))
    edges = list(zip(corners, corners[1:] + corners[:1]))
    return any(_segments_cross(a, b, c, d) for a, b in segs for c, d in edges)


def _segments_cross(a, b, c, d):
    def orient(p, q, r):
        return (q.x() - p.x()) * (r.y() - p.y()) - (q.y() - p.y()) * (r.x() - p.x())
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return (o1 * o2 < 0) and (o3 * o4 < 0)

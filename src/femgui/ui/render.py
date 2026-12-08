"""Scene drawing with QPainter. Used by the live canvas and by PNG/SVG export,
so exported figures look exactly like the screen.

World coordinates are metres with y up; symbols are drawn at a fixed screen
size so supports never vanish when zoomed out.
"""

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPen, QPolygonF, QTransform

from femgui.core import bridge, colormaps, units
from femgui.core.document import LINE_TYPES, PLANE_TYPES
from femgui.ui.session import QUANTITIES, SIGNED, STEP_RESULTS
from femgui.ui.theme import MONO, SANS

SYMBOL = 18.0          # support glyph size, px
ARROW = 44.0           # load arrow length, px
DIAGRAM = 48.0         # largest SFD/BMD ordinate, px


class View:
    """World (m, y up) <-> screen (px, y down)."""

    def __init__(self, k=60.0, ox=200.0, oy=400.0):
        self.k, self.ox, self.oy = k, ox, oy

    def ws(self, x, y):
        return QPointF(self.ox + x * self.k, self.oy - y * self.k)

    def sw(self, px, py):
        return (px - self.ox) / self.k, (self.oy - py) / self.k

    def transform(self):
        return QTransform(self.k, 0, 0, -self.k, self.ox, self.oy)

    def fit(self, bounds, w, h, margin=90, right=0):
        """Fit bounds into the view; `right` keeps room for the colour legend."""
        w = w - right
        if bounds is None:
            self.k = 60.0
            self.ox, self.oy = w * 0.3, h * 0.7
            return
        x0, y0, x1, y1 = bounds
        dx, dy = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
        if x1 - x0 < 1e-9 and y1 - y0 < 1e-9:
            dx = dy = 2.0
        self.k = max(1e-3, min((w - 2 * margin) / dx, (h - 2 * margin) / dy))
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        self.ox, self.oy = w / 2 - cx * self.k, h / 2 + cy * self.k

    def zoom_at(self, px, py, factor):
        x, y = self.sw(px, py)
        self.k = min(max(self.k * factor, 1e-3), 1e7)
        self.ox, self.oy = px - x * self.k, py + y * self.k


def nice_step(raw):
    e = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if m * e >= raw:
            return m * e
    return 10 * e


def grid_step(view, preset):
    """Minor grid spacing in metres: a round number in the display length unit."""
    f = units.factor("length", preset)
    return nice_step(22.0 / view.k / f) * f


def font(size, mono=False, weight=QFont.Normal):
    fnt = QFont(MONO if mono else SANS)
    fnt.setPixelSize(int(size))
    fnt.setWeight(weight)
    if mono:
        fnt.setStyleHint(QFont.Monospace)
    return fnt


def label(p, pt, text, color, size=11, mono=True, align="c", bg=None, pad=2):
    """Text anchored at pt: c=centre, l=left of text at pt, r=right ends at pt,
    t=below pt, b=above pt."""
    fnt = font(size, mono)
    fm = QFontMetricsF(fnt)
    w, h = fm.horizontalAdvance(text), fm.height()
    x, y = pt.x(), pt.y()
    x0 = {"c": x - w / 2, "l": x, "r": x - w, "t": x - w / 2, "b": x - w / 2}[align]
    y0 = {"c": y - h / 2, "l": y - h / 2, "r": y - h / 2, "t": y + 2, "b": y - h - 2}[align]
    rect = QRectF(x0 - pad, y0, w + 2 * pad, h)
    if bg is not None:
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, 2, 2)
    p.setFont(fnt)
    p.setPen(color)
    p.drawText(rect, Qt.AlignCenter, text)
    return rect


def arrow(p, tail, head, color, width=1.6, head_len=8.0):
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(tail, head)
    d = head - tail
    L = math.hypot(d.x(), d.y()) or 1.0
    ux, uy = d.x() / L, d.y() / L
    left = QPointF(head.x() - head_len * ux + head_len * 0.45 * uy, head.y() - head_len * uy - head_len * 0.45 * ux)
    right = QPointF(head.x() - head_len * ux - head_len * 0.45 * uy, head.y() - head_len * uy + head_len * 0.45 * ux)
    p.setBrush(color)
    p.setPen(Qt.NoPen)
    p.drawPolygon(QPolygonF([head, left, right]))


def moment_arc(p, c, value, color, r=16.0):
    """Curved moment arrow, counter-clockwise for positive MZ."""
    p.setPen(QPen(color, 1.6))
    p.setBrush(Qt.NoBrush)
    rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
    start, span = 200, 250 if value > 0 else -250
    p.drawArc(rect, start * 16, span * 16)
    end = math.radians(start + span)
    tip = QPointF(c.x() + r * math.cos(end), c.y() - r * math.sin(end))
    sgn = 1 if value > 0 else -1
    tang = QPointF(-math.sin(end) * sgn, -math.cos(end) * sgn)
    arrow(p, tip - tang * 6, tip + tang * 2, color, 1.6, 7)


# ------------------------------------------------------------- symbols
def _hatch(p, x0, x1, y, pen):
    p.setPen(pen)
    p.drawLine(QPointF(x0, y), QPointF(x1, y))
    n = max(3, int((x1 - x0) / 5))
    for i in range(n + 1):
        x = x0 + (x1 - x0) * i / n
        p.drawLine(QPointF(x, y), QPointF(x - 4, y + 5))


def draw_support(p, P, sup, rot, color, bg):
    """Support glyph at screen point P. rot (deg, clockwise) turns the local
    'ground is below' frame towards the side away from the structure."""
    s = SYMBOL
    pen = QPen(color, 1.4)
    p.save()
    p.translate(P)
    t = sup["type"]
    if t == "INCLINED":
        rot = -sup["angle"]
    p.rotate(rot)
    p.setBrush(bg)
    tri = QPolygonF([QPointF(0, 0), QPointF(-0.6 * s, s * 0.85), QPointF(0.6 * s, s * 0.85)])
    if t == "PIN":
        p.setPen(pen)
        p.drawPolygon(tri)
        _hatch(p, -0.85 * s, 0.85 * s, s * 0.85, pen)
    elif t in ("ROLLER", "ROLLERY", "INCLINED"):
        p.setPen(pen)
        p.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(-0.55 * s, s * 0.65), QPointF(0.55 * s, s * 0.65)]))
        for cx in (-0.3 * s, 0.3 * s):
            p.drawEllipse(QPointF(cx, s * 0.65 + 3.5), 3.2, 3.2)
        _hatch(p, -0.85 * s, 0.85 * s, s * 0.65 + 7, pen)
        if t == "INCLINED":
            p.setPen(QPen(color, 1, Qt.DashLine))
            p.drawLine(QPointF(0, 0), QPointF(0, -1.6 * s))
    elif t == "FIXED":
        p.setPen(QPen(color, 3))
        p.drawLine(QPointF(-0.8 * s, 2), QPointF(0.8 * s, 2))
        _hatch(p, -0.8 * s, 0.8 * s, 3, pen)
    elif t in ("SLIDERX", "SLIDERY"):
        p.setPen(pen)
        p.drawRect(QRectF(-0.35 * s, 0, 0.7 * s, 0.45 * s))
        for y in (0.45 * s + 2, 0.45 * s + 6):
            p.drawLine(QPointF(-0.9 * s, y), QPointF(0.9 * s, y))
    elif t == "SPRING":
        p.setPen(pen)
        pts = [QPointF(0, 0)]
        for i in range(1, 8):
            pts.append(QPointF((-5 if i % 2 else 5) if i < 7 else 0, i * s * 0.16))
        pts.append(QPointF(0, s * 1.2))
        p.drawPolyline(QPolygonF(pts))
        _hatch(p, -0.6 * s, 0.6 * s, s * 1.2, pen)
    p.restore()


def support_rotation(doc, nid, sup):
    """Clockwise screen rotation so the glyph sits on the side away from the members."""
    x, y = doc.nodes[nid]
    vx = vy = 0.0
    for eid in doc.elements_at(nid):
        for n in doc.elements[eid]["nodes"]:
            if n != nid:
                dx, dy = doc.nodes[n][0] - x, doc.nodes[n][1] - y
                L = math.hypot(dx, dy) or 1.0
                vx, vy = vx + dx / L, vy + dy / L
    # ground direction on screen = away from members; screen y is flipped
    dxs, dys = -vx, vy
    if abs(dxs) < 1e-9 and abs(dys) < 1e-9:
        dxs, dys = 0.0, 1.0
    t = sup["type"]
    if t in ("ROLLER", "SLIDERX") or (t == "SPRING" and sup.get("dof") == "UY"):
        return 180.0 if dys < -1e-6 else 0.0
    if t in ("ROLLERY", "SLIDERY") or (t == "SPRING" and sup.get("dof") == "UX"):
        return 90.0 if dxs < 0 else -90.0
    if abs(dxs) > 2.5 * abs(dys):                      # wall
        return 90.0 if dxs < 0 else -90.0
    return 180.0 if dys < 0 else 0.0                  # floor (default) or ceiling


# ------------------------------------------------------------ the scene
class Scene:
    """Everything needed to draw one frame."""

    def __init__(self, session, theme, view, w, h, anim=1.0, phase=0.0, export=False):
        self.s, self.doc, self.th, self.v = session, session.doc, theme, view
        self.w, self.h, self.anim, self.phase, self.export = w, h, anim, phase, export
        self.res = session.results
        self.model = session.outcome.model if session.outcome else None
        self.preset = self.doc.units
        self.d = session.display
        self.dim = session.highlight is not None or session.mechanism is not None

    # --------------------------------------------------------------- entry
    def paint(self, p, grid=True):
        p.setRenderHint(p.RenderHint.Antialiasing, True)
        p.setRenderHint(p.RenderHint.TextAntialiasing, True)
        p.fillRect(QRectF(0, 0, self.w, self.h), self.th.c("canvas"))
        if grid:
            self.draw_grid(p)
        if self.s.mechanism is not None and self.model is not None:
            self.draw_mechanism(p)
        elif self.res is not None and self.s.step == STEP_RESULTS:
            self.draw_results(p)
        else:
            self.draw_model(p)
        if self.doc.gravity:
            label(p, QPointF(14, 14), "g = 9.81 m/s² ↓", self.th.c("load"), 12, align="l",
                  bg=self.th.c("panel"))

    # ---------------------------------------------------------------- grid
    def draw_grid(self, p):
        step = grid_step(self.v, self.preset)
        x0, y1 = self.v.sw(0, 0)
        x1, y0 = self.v.sw(self.w, self.h)
        i0, i1 = math.floor(x0 / step), math.ceil(x1 / step)
        j0, j1 = math.floor(y0 / step), math.ceil(y1 / step)
        if (i1 - i0) > 600 or (j1 - j0) > 600:
            return
        minor, major = QPen(self.th.c("grid_minor"), 1), QPen(self.th.c("grid_major"), 1)
        p.setRenderHint(p.RenderHint.Antialiasing, False)
        for i in range(i0, i1 + 1):
            p.setPen(major if i % 5 == 0 else minor)
            X = self.v.ws(i * step, 0).x()
            p.drawLine(QPointF(X, 0), QPointF(X, self.h))
        for j in range(j0, j1 + 1):
            p.setPen(major if j % 5 == 0 else minor)
            Y = self.v.ws(0, j * step).y()
            p.drawLine(QPointF(0, Y), QPointF(self.w, Y))
        # world axes
        p.setPen(QPen(self.th.c("grid_major").darker(115), 1))
        o = self.v.ws(0, 0)
        p.drawLine(QPointF(o.x(), 0), QPointF(o.x(), self.h))
        p.drawLine(QPointF(0, o.y()), QPointF(self.w, o.y()))
        p.setRenderHint(p.RenderHint.Antialiasing, True)

    # --------------------------------------------------------------- model
    def _fade(self, color, entity_hit):
        if self.dim and not entity_hit:
            color = QColor(color)
            color.setAlphaF(color.alphaF() * 0.35)
        return color

    def _hl(self):
        h = self.s.highlight or {}
        return set(h.get("nodes", [])), set(h.get("elements", []))

    def draw_model(self, p):
        doc, th = self.doc, self.th
        hl_nodes, hl_elems = self._hl()
        P = {n: self.v.ws(*xy) for n, xy in doc.nodes.items()}

        # plane elements first (underneath)
        for eid, el in doc.elements.items():
            if el["type"] not in PLANE_TYPES:
                continue
            poly = QPolygonF([P[n] for n in el["nodes"]])
            sel = eid in self.s.sel_elems
            hit = eid in hl_elems or bool(hl_nodes & set(el["nodes"]))
            unassigned = el["mat"] not in doc.materials or el["sec"] not in doc.sections
            fill = th.c("accent", 0.25) if sel else (th.c("warning", 0.12) if unassigned else th.c("plate"))
            edge = th.c("accent") if sel else (th.c("warning") if unassigned else th.c("ink2", 0.8))
            p.setBrush(self._fade(fill, hit))
            p.setPen(QPen(self._fade(edge, hit), 1.4 if sel else 0.8, Qt.DashLine if unassigned else Qt.SolidLine))
            p.drawPolygon(poly)

        for eid, el in doc.elements.items():
            if el["type"] not in LINE_TYPES:
                continue
            a, b = (P[n] for n in el["nodes"])
            sel = eid in self.s.sel_elems
            hit = eid in hl_elems or bool(hl_nodes & set(el["nodes"]))
            unassigned = el["mat"] not in doc.materials or el["sec"] not in doc.sections
            wdt = 3.2 if el["type"] == "BEAM" else 1.7
            col = th.c("accent") if sel else (th.c("warning") if unassigned else th.c("ink"))
            pen = QPen(self._fade(col, hit), wdt + (1.2 if sel else 0), Qt.DashLine if unassigned else Qt.SolidLine,
                       Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(a, b)

        self.draw_loads(p, P)
        for nid, sup in doc.supports.items():
            if nid in P:
                hit = nid in hl_nodes
                draw_support(p, P[nid], sup, support_rotation(doc, nid, sup),
                             self._fade(th.c("ink"), hit), th.c("canvas"))
        show_nodes = len(doc.nodes) < 3000
        for nid, pt in P.items():
            sel = nid in self.s.sel_nodes
            if not (show_nodes or sel):
                continue
            hit = nid in hl_nodes
            p.setPen(QPen(self._fade(th.c("accent" if sel else "ink"), hit), 1.3))
            p.setBrush(self._fade(th.c("accent" if sel else "panel"), hit))
            r = 4.2 if sel else (3.2 if len(doc.nodes) < 400 else 2.0)
            p.drawEllipse(pt, r, r)
        self.draw_labels(p, P)
        self.draw_highlight(p, P)

    def draw_labels(self, p, P):
        doc, th = self.doc, self.th
        if self.d["node_ids"]:
            for nid, pt in P.items():
                label(p, pt + QPointF(7, -7), str(nid), th.c("ink2"), 10, align="l")
        if self.d["elem_ids"]:
            for eid in doc.elements:
                c = self.v.ws(*doc.element_centroid(eid))
                label(p, c, str(eid), th.c("muted"), 10, bg=th.c("canvas", 0.85))

    def draw_loads(self, p, P):
        doc, th = self.doc, self.th
        col = th.c("load")
        hl_nodes, _ = self._hl()
        show_val = self.d["load_values"]
        for nid, ld in doc.loads.items():
            if nid not in P:
                continue
            c = self._fade(col, nid in hl_nodes)
            pt = P[nid]
            for comp, (dx, dy) in (("FX", (1, 0)), ("FY", (0, -1))):
                v = ld.get(comp, 0.0)
                if not v:
                    continue
                sgn = 1 if v > 0 else -1
                d = QPointF(dx * sgn, dy * sgn)
                tail = pt - d * ARROW
                arrow(p, tail, pt - d * 5, c, 1.8, 9)
                if show_val:
                    label(p, tail - d * 4, units.fmt(abs(v), "force", self.preset), c, 11,
                          align="b" if dy and sgn < 0 else ("t" if dy else ("r" if sgn > 0 else "l")))
            if ld.get("MZ"):
                moment_arc(p, pt, ld["MZ"], c)
                if show_val:
                    label(p, pt + QPointF(20, -20), units.fmt(abs(ld["MZ"]), "moment", self.preset), c, 11, align="l")

        # distributed beam loads: arrow combs
        groups = {}
        for bl in doc.beam_loads:
            groups.setdefault(bl["elem"], []).append(bl)
        qmax = max((max(abs(b["qi"]), abs(b["qj"])) for b in doc.beam_loads), default=0) or 1.0
        for eid, items in groups.items():
            if eid not in doc.elements:
                continue
            n1, n2 = doc.elements[eid]["nodes"]
            A, B = P[n1], P[n2]
            ex, ey = B.x() - A.x(), B.y() - A.y()
            L = math.hypot(ex, ey) or 1.0
            ux, uy = ex / L, ey / L
            for k, bl in enumerate(items):
                # screen direction of a positive q (screen y points down)
                dvec = QPointF(*{"GY": (0.0, -1.0), "GX": (1.0, 0.0),
                                 "LY": (uy, -ux),          # local y' = member axis turned CCW
                                 "LX": (ux, uy)}[bl["dir"]])
                lane = 34.0 + 10 * k
                c = th.c("load")
                tails = []
                for i in range(9):
                    t = i / 8
                    q = bl["qi"] + (bl["qj"] - bl["qi"]) * t
                    base = A + QPointF(ex, ey) * t
                    hlen = lane * abs(q) / qmax if qmax else 0
                    sgn = 1 if q > 0 else -1
                    tail = base - dvec * (sgn * hlen)
                    tails.append(tail)
                    if hlen > 6:
                        arrow(p, tail, base - dvec * (sgn * 3), c, 1.2, 6)
                p.setPen(QPen(c, 1.2))
                p.drawPolyline(QPolygonF(tails))
                if show_val:
                    q = bl["qi"] if bl["qi"] == bl["qj"] else None
                    text = (units.fmt(abs(q), "dist", self.preset) if q is not None else
                            f"{units.fmt(abs(bl['qi']), 'dist', self.preset, with_unit=False)}→"
                            f"{units.fmt(abs(bl['qj']), 'dist', self.preset)}")
                    mid = tails[4]
                    label(p, mid, f"{text} ({bl['dir']})", c, 11, align="b", bg=th.c("canvas", 0.8))

        # edge pressures: normal arrows
        for k, pr in enumerate(doc.pressures):
            if pr["elem"] not in doc.elements or not pr["p"]:
                continue
            nodes = doc.elements[pr["elem"]]["nodes"]
            A, B = P[nodes[pr["edge"]]], P[nodes[(pr["edge"] + 1) % len(nodes)]]
            ex, ey = B.x() - A.x(), B.y() - A.y()
            L = math.hypot(ex, ey) or 1.0
            # CCW element in world = CW on screen: outward normal on screen is (-ey, ex)/L
            out = QPointF(-ey / L, ex / L)
            for t in (0.25, 0.75):
                base = A + QPointF(ex, ey) * t
                if pr["p"] > 0:
                    arrow(p, base + out * 22, base + out * 3, th.c("load"), 1.2, 6)
                else:
                    arrow(p, base + out * 3, base + out * 22, th.c("load"), 1.2, 6)
            if show_val and (k == 0 or len(doc.pressures) < 8):     # one tag is enough on long edges
                mid = A + QPointF(ex, ey) * 0.5 + out * 30
                label(p, mid, units.fmt(abs(pr["p"]), "stress", self.preset), th.c("load"), 10,
                      bg=th.c("canvas", 0.8))

    def draw_highlight(self, p, P):
        if self.s.highlight is None:
            return
        th = self.th
        pulse = 0.5 + 0.5 * math.sin(self.phase * 2 * math.pi)
        ring = th.c("coral")
        p.setBrush(Qt.NoBrush)
        hl_nodes, hl_elems = self._hl()
        for nid in hl_nodes:
            if nid in P:
                p.setPen(QPen(ring, 2.4))
                r = 9 + 5 * pulse
                p.drawEllipse(P[nid], r, r)
        for eid in hl_elems:
            if eid not in self.doc.elements:
                continue
            el = self.doc.elements[eid]
            pts = [P[n] for n in el["nodes"]]
            p.setPen(QPen(th.c("coral", 0.55 + 0.45 * pulse), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if el["type"] in LINE_TYPES:
                p.drawLine(pts[0], pts[1])
            else:
                p.drawPolygon(QPolygonF(pts))

    # -------------------------------------------------------------- results
    def auto_scale(self):
        """Deformation scale so the largest displacement is ~10% of the model."""
        res = self.res
        umax = max((abs(v) for (n, lab), v in res["displacements"].items() if lab != "ROTZ"), default=0.0)
        if umax <= 0:
            return 1.0
        return 0.1 * self.doc.size() / umax

    def scale(self):
        return self.auto_scale() * self.d["scale_mult"] * self.anim

    def deformed_positions(self, sc):
        out = {}
        for nid, (x, y) in self.doc.nodes.items():
            ux, uy, _ = bridge.node_displacement(self.res, nid)
            out[nid] = (x + sc * ux, y + sc * uy)
        return out

    def draw_ghost(self, p, P):
        th = self.th
        p.setPen(QPen(th.c("muted", 0.8), 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        for el in self.doc.elements.values():
            pts = [P[n] for n in el["nodes"]]
            if el["type"] in LINE_TYPES:
                p.drawLine(pts[0], pts[1])
            else:
                p.drawPolygon(QPolygonF(pts))

    def draw_results(self, p):
        q = self.d["quantity"]
        doc, th = self.doc, self.th
        P0 = {n: self.v.ws(*xy) for n, xy in doc.nodes.items()}
        has_plane = any(el["type"] in PLANE_TYPES for el in doc.elements.values())
        plane_q = QUANTITIES[q][2] == "plane"
        sc = self.scale() if (q == "deformed" or plane_q) else 0.0
        if self.d["ghost"] and sc:
            self.draw_ghost(p, P0)
        D = {n: self.v.ws(*xy) for n, xy in self.deformed_positions(sc).items()}

        if plane_q and has_plane:
            self.draw_contour(p, q, sc)
        elif has_plane:
            p.setBrush(th.c("plate"))
            p.setPen(QPen(th.c("ink2", 0.6), 0.8))
            for el in doc.elements.values():
                if el["type"] in PLANE_TYPES:
                    p.drawPolygon(QPolygonF([D[n] for n in el["nodes"]]))

        if q in ("axial",):
            self.draw_axial(p, P0)
        elif q in ("shear", "moment"):
            self.draw_lines_plain(p, P0)
            self.draw_beam_diagrams(p, q)
        else:
            self.draw_deformed_lines(p, sc)

        for nid, sup in doc.supports.items():
            draw_support(p, P0[nid], sup, support_rotation(doc, nid, sup), th.c("ink2"), th.c("canvas"))
        if len(doc.nodes) < 400:
            for nid, pt in D.items():
                if doc.elements_at(nid) or nid in self.s.sel_nodes:
                    sel = nid in self.s.sel_nodes
                    p.setPen(QPen(th.c("accent" if sel else "ink"), 1.1))
                    p.setBrush(th.c("accent" if sel else "panel"))
                    p.drawEllipse(pt, 3.8 if sel else 2.6, 3.8 if sel else 2.6)
        if self.d["reactions"]:
            self.draw_reactions(p, P0)
        self.draw_probe_marker(p)
        self.draw_labels(p, P0)

    def draw_lines_plain(self, p, P):
        p.setPen(QPen(self.th.c("ink2"), 1.4))
        for eid, el in self.doc.elements.items():
            if el["type"] in LINE_TYPES:
                sel = eid in self.s.sel_elems
                p.setPen(QPen(self.th.c("accent" if sel else "ink2"), 2.4 if sel else 1.4))
                p.drawLine(P[el["nodes"][0]], P[el["nodes"][1]])

    def draw_deformed_lines(self, p, sc):
        th = self.th
        for eid, el in self.doc.elements.items():
            if el["type"] not in LINE_TYPES:
                continue
            pts = bridge.element_deformed_points(self.model, self.res, eid, sc)
            sel = eid in self.s.sel_elems
            p.setPen(QPen(th.c("accent" if sel else "ink"), (3.0 if el["type"] == "BEAM" else 1.8) + (1 if sel else 0),
                          Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF([self.v.ws(x, y) for x, y in pts]))

    def axial_forces(self):
        return {eid: self.res["elements"][eid]["force"] for eid, el in self.doc.elements.items()
                if el["type"] in LINE_TYPES}

    def draw_axial(self, p, P):
        th = self.th
        forces = self.axial_forces()
        fmax = max((abs(v) for v in forces.values()), default=0.0)
        many = len(forces) > 60
        for eid, N in forces.items():
            a, b = (P[n] for n in self.doc.elements[eid]["nodes"])
            zero = fmax == 0 or abs(N) <= 1e-6 * fmax
            if zero:
                pen = QPen(th.c("muted"), 1.6, Qt.DashLine)
            else:
                col = th.c("tension" if N > 0 else "compression")
                if self.d["cvd"]:
                    col = QColor("#E69F00") if N > 0 else QColor("#0072B2")
                pen = QPen(col, 2 + 6 * abs(N) / fmax, Qt.SolidLine, Qt.FlatCap)
            if eid in self.s.sel_elems:
                p.setPen(QPen(th.c("accent", 0.35), pen.widthF() + 6, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(a, b)
            p.setPen(pen)
            p.drawLine(a, b)
            if not many or eid in self.s.sel_elems:
                tag = "0" if zero else (f"+{units.fmt(N, 'force', self.preset, ref=fmax)} (T)" if N > 0
                                        else f"{units.fmt(N, 'force', self.preset, ref=fmax)} (C)")
                label(p, (a + b) / 2, tag, th.c("ink"), 10, bg=th.c("canvas", 0.85))
        key_y = self.h - 52
        for i, (name, col) in enumerate((("Tension (+)", "tension"), ("Compression (−)", "compression"))):
            c = th.c(col)
            if self.d["cvd"]:
                c = QColor("#E69F00") if col == "tension" else QColor("#0072B2")
            p.setPen(QPen(c, 4))
            y = key_y + 16 * i
            p.drawLine(QPointF(self.w - 160, y), QPointF(self.w - 136, y))
            label(p, QPointF(self.w - 130, y), name, th.c("ink2"), 11, mono=False, align="l")

    def draw_beam_diagrams(self, p, q):
        th = self.th
        data = {}
        for eid, el in self.doc.elements.items():
            if el["type"] == "BEAM":
                x, N, V, M = bridge.beam_diagram(self.model, self.res, eid)
                data[eid] = (x, V if q == "shear" else M)
        vmax = max((np.abs(v).max() for _, v in data.values()), default=0.0)
        if vmax <= 0:
            return
        fac = DIAGRAM / vmax
        sign = 1.0
        if q == "moment":
            sign = -1.0 if self.d["bmd_tension"] else 1.0
        kind = "force" if q == "shear" else "moment"
        fill = th.c("accent", 0.18)
        for eid, (x, val) in data.items():
            n1, n2 = self.doc.elements[eid]["nodes"]
            (x1, y1), (x2, y2) = self.doc.nodes[n1], self.doc.nodes[n2]
            L = math.hypot(x2 - x1, y2 - y1)
            c, s = (x2 - x1) / L, (y2 - y1) / L
            A = self.v.ws(x1, y1)
            # local y' = (-s, c) in world -> on screen (-s, -c)
            nrm = QPointF(-s, -c)
            axis = QPointF(c, -s)
            pts = [A + axis * (xi * self.v.k) + nrm * (sign * vi * fac) for xi, vi in zip(x, val)]
            base_a, base_b = A, A + axis * (L * self.v.k)
            poly = QPolygonF([base_a] + pts + [base_b])
            p.setPen(Qt.NoPen)
            p.setBrush(fill)
            p.drawPolygon(poly)
            p.setPen(QPen(th.c("accent"), 1.4))
            p.drawPolyline(QPolygonF(pts))
            # values at ends and at the extreme inside the span
            k = int(np.argmax(np.abs(val)))
            marks = {0, len(x) - 1, k}
            for i in marks:
                if abs(val[i]) > 1e-6 * vmax:
                    label(p, pts[i], units.fmt(val[i], kind, self.preset, ref=vmax), th.c("ink"), 10,
                          bg=th.c("canvas", 0.85))

    # -- contours
    def nodal_values(self, q):
        if q == "umag":
            return {n: math.hypot(*bridge.node_displacement(self.res, n)[:2]) for n in self.doc.nodes}
        idx = bridge.NODAL_STRESS_INDEX[q]
        return {n: v[idx] for n, v in self.res["nodal_stress"].items()}

    def contour_range(self, q):
        vals = np.array(list(self.nodal_values(q).values()) or [0.0])
        lo, hi = float(vals.min()), float(vals.max())
        if q in SIGNED:
            m = max(abs(lo), abs(hi)) or 1.0
            return -m, m
        if hi - lo <= 1e-12 * max(abs(hi), 1.0):
            hi = lo + (abs(lo) or 1.0) * 1e-6
        return lo, hi

    def cmap_name(self, q):
        if self.d["cvd"]:
            return "Cividis"
        return self.d["cmap"] or ("Cool-Warm" if q in SIGNED else "Viridis")

    def draw_contour(self, p, q, sc):
        vals = self.nodal_values(q)
        lo, hi = self.contour_range(q)
        table = colormaps.lut(self.cmap_name(q))
        pos = self.deformed_positions(sc)
        plane = [el for el in self.doc.elements.values() if el["type"] in PLANE_TYPES]
        level = 4 if len(plane) < 300 else (2 if len(plane) < 2000 else 1)
        tris_p, tris_v = [], []
        for el in plane:
            pts = np.array([pos[n] for n in el["nodes"]])
            v = np.array([vals.get(n, 0.0) for n in el["nodes"]])
            if len(pts) == 3:
                tris_p.append(pts)
                tris_v.append(v)
            else:
                cp, cv = pts.mean(axis=0), v.mean()
                for i in range(4):
                    j = (i + 1) % 4
                    tris_p.append(np.array([pts[i], pts[j], cp]))
                    tris_v.append(np.array([v[i], v[j], cv]))
        if not tris_p:
            return
        TP, TV = np.array(tris_p), np.array(tris_v)          # (T,3,2), (T,3)
        bary = _subdivision(level)                            # (S,3,3)
        sub_p = np.einsum("sjk,tkd->tsjd", bary, TP).reshape(-1, 3, 2)
        sub_v = np.einsum("sjk,tk->tsj", bary, TV).mean(axis=2).reshape(-1)
        s = (sub_v - lo) / (hi - lo)
        cols = colormaps.sample(table, s, 9 if self.d["bands"] else None)
        p.save()
        p.setRenderHint(p.RenderHint.Antialiasing, False)
        p.setTransform(self.v.transform(), True)
        for tri, (r, g, b) in zip(sub_p, cols):
            c = QColor(int(r), int(g), int(b))
            p.setPen(QPen(c, 0))
            p.setBrush(c)
            p.drawPolygon(QPolygonF([QPointF(*tri[0]), QPointF(*tri[1]), QPointF(*tri[2])]))
        p.restore()
        # thin mesh lines when the mesh is not too dense on screen
        P = {n: self.v.ws(*xy) for n, xy in pos.items()}
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 60 if not self.th.dark else 90), 0.6))
        if len(plane) < 4000:
            for el in plane:
                p.drawPolygon(QPolygonF([P[n] for n in el["nodes"]]))
        self.draw_minmax(p, vals, P, q)
        self.draw_legend(p, q, lo, hi, table)

    def draw_minmax(self, p, vals, P, q):
        if not vals:
            return
        kind = QUANTITIES[q][1]
        nmax = max(vals, key=vals.get)
        nmin = min(vals, key=vals.get)
        for nid, tag in ((nmax, "Max"), (nmin, "Min")):
            pt = P[nid]
            p.setPen(QPen(self.th.c("ink"), 1.4))
            p.setBrush(self.th.c("panel"))
            p.drawEllipse(pt, 4, 4)
            label(p, pt + QPointF(8, -8), f"{tag} {units.fmt(vals[nid], kind, self.preset)}", self.th.c("ink"), 11,
                  align="l", bg=self.th.c("panel", 0.9))

    def draw_legend(self, p, q, lo, hi, table):
        th = self.th
        kind = QUANTITIES[q][1]
        x, y, bw, bh = self.w - 92, 96, 16, min(260, self.h - 190)
        if bh < 60:
            return
        p.setPen(Qt.NoPen)
        p.setBrush(th.c("panel", 0.92))
        p.drawRoundedRect(QRectF(x - 12, y - 34, 102, bh + 54), 6, 6)
        title = f"{QUANTITIES[q][0].split(' (')[0]} ({units.unit(kind, self.preset)})"
        label(p, QPointF(x + 39, y - 20), title, th.c("ink"), 11, mono=False)
        p.setPen(Qt.NoPen)
        steps = 9 if self.d["bands"] else bh
        for i in range(int(steps)):
            t0, t1 = i / steps, (i + 1) / steps
            r, g, b = colormaps.sample(table, (t0 + t1) / 2)
            p.setBrush(QColor(int(r), int(g), int(b)))
            p.drawRect(QRectF(x, y + bh * (1 - t1), bw, bh / steps + 0.6))
        p.setPen(QPen(th.c("border"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(x, y, bw, bh))
        ref = max(abs(lo), abs(hi))
        for i in range(7):
            t = i / 6
            v = lo + (hi - lo) * t
            yy = y + bh * (1 - t)
            p.setPen(QPen(th.c("ink2"), 1))
            p.drawLine(QPointF(x + bw, yy), QPointF(x + bw + 4, yy))
            label(p, QPointF(x + bw + 7, yy), units.fmt(v, kind, self.preset, ref=ref, with_unit=False),
                  th.c("ink2"), 10, align="l")

    def draw_reactions(self, p, P):
        th = self.th
        col = th.c("reaction")
        tags = len(self.doc.supports) <= 10          # many supports (plate edges): arrows only
        for nid in self.doc.supports:
            r = bridge.node_reaction(self.res, nid)
            if r is None:
                continue
            fx, fy, mz = r
            ref = max(abs(fx), abs(fy), 1e-30)
            pt = P[nid]
            sup = self.doc.supports[nid]
            rot = math.radians(-sup["angle"] if sup["type"] == "INCLINED" else support_rotation(self.doc, nid, sup))
            ground = QPointF(-math.sin(rot), math.cos(rot))        # screen direction of the support glyph
            for v, d in ((fx, QPointF(1, 0)), (fy, QPointF(0, -1))):
                if abs(v) <= 1e-9 * ref:
                    continue
                dd = d * (1 if v > 0 else -1)
                # keep the arrow on the support side: push towards the node, or pull away from it
                if dd.x() * ground.x() + dd.y() * ground.y() > 0.1:
                    tail, head = pt + dd * 24, pt + dd * (ARROW + 24)
                    tag_at = head + dd * 4
                else:
                    tail, head = pt - dd * (ARROW + 24), pt - dd * 24
                    tag_at = tail - dd * 4
                arrow(p, tail, head, col, 2.0, 9)
                if tags:
                    away = tag_at - pt
                    align = ("t" if away.y() > 0 else "b") if abs(away.y()) > abs(away.x()) else \
                            ("l" if away.x() > 0 else "r")
                    label(p, tag_at, units.fmt(v, "force", self.preset, ref=ref), col, 11, align=align,
                          bg=th.c("canvas", 0.85))
            if abs(mz) > 1e-9 * ref * self.doc.size():
                moment_arc(p, pt, mz, col, 24)
                label(p, pt + QPointF(28, 22), units.fmt(mz, "moment", self.preset), col, 11, align="l",
                      bg=th.c("canvas", 0.85))

    def draw_probe_marker(self, p):
        eid = self.d.get("probe_elem")
        if eid not in self.doc.elements or self.doc.elements[eid]["type"] != "BEAM":
            return
        n1, n2 = self.doc.elements[eid]["nodes"]
        (x1, y1), (x2, y2) = self.doc.nodes[n1], self.doc.nodes[n2]
        t = self.d["probe_t"]
        pt = self.v.ws(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
        L = math.hypot(x2 - x1, y2 - y1)
        c, s = (x2 - x1) / L, (y2 - y1) / L
        nrm = QPointF(-s, -c) * 26
        p.setPen(QPen(self.th.c("coral"), 2))
        p.drawLine(pt - nrm, pt + nrm)

    # ------------------------------------------------------------ mechanism
    def draw_mechanism(self, p):
        th, doc, mode = self.th, self.doc, self.s.mechanism
        P0 = {n: self.v.ws(*xy) for n, xy in doc.nodes.items()}
        self.draw_ghost(p, P0)
        amp = 0.08 * doc.size() * math.sin(self.phase * 2 * math.pi)
        disp = mode["disp"]
        moving = set(mode.get("moving", []))
        pos = {}
        for nid, (x, y) in doc.nodes.items():
            ux, uy, _ = disp.get(nid, (0.0, 0.0, 0.0))
            pos[nid] = self.v.ws(x + amp * ux, y + amp * uy)
        for el in doc.elements.values():
            pts = [pos[n] for n in el["nodes"]]
            hot = bool(moving & set(el["nodes"]))
            col = th.c("coral") if hot else th.c("muted")
            p.setPen(QPen(col, 3 if hot else 1.6, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(th.c("coral", 0.15) if el["type"] in PLANE_TYPES else Qt.NoBrush)
            if el["type"] in LINE_TYPES:
                p.drawLine(pts[0], pts[1])
            else:
                p.drawPolygon(QPolygonF(pts))
        for nid, sup in doc.supports.items():
            draw_support(p, P0[nid], sup, support_rotation(doc, nid, sup), th.c("ink2"), th.c("canvas"))
        for nid, pt in pos.items():
            p.setPen(QPen(th.c("coral") if nid in moving else th.c("ink2"), 1.3))
            p.setBrush(th.c("panel"))
            p.drawEllipse(pt, 3, 3)
        if mode["kind"] == "rotation" and mode.get("centre"):
            c = self.v.ws(*mode["centre"])
            p.setPen(QPen(th.c("coral"), 1.6))
            p.setBrush(Qt.NoBrush)
            for r in (6, 12):
                p.drawEllipse(c, r, r)
            p.drawLine(c - QPointF(18, 0), c + QPointF(18, 0))
            p.drawLine(c - QPointF(0, 18), c + QPointF(0, 18))
            moment_arc(p, c, 1, th.c("coral"), 26)
            label(p, c + QPointF(22, 22), "instant centre", th.c("coral"), 11, mono=False, align="l")
        elif mode["kind"] == "slide":
            tx, ty = mode.get("direction", (1, 0))
            L = math.hypot(tx, ty) or 1.0
            d = QPointF(tx / L, -ty / L) * 40
            b = self.v.ws(*doc.bounds()[2:]) if doc.bounds() else QPointF(self.w / 2, self.h / 2)
            c = QPointF(min(b.x() + 60, self.w - 60), max(b.y() - 10, 90))
            arrow(p, c, c + d, th.c("coral"), 2.4, 10)
            arrow(p, c, c - d, th.c("coral"), 2.4, 10)


_SUB_CACHE = {}


def _subdivision(level):
    """Barycentric corners of level^2 sub-triangles: (S, 3, 3)."""
    if level in _SUB_CACHE:
        return _SUB_CACHE[level]
    n = level
    tris = []

    def b(i, j):
        return ((n - i - j) / n, i / n, j / n)
    for i in range(n):
        for j in range(n - i):
            tris.append((b(i, j), b(i + 1, j), b(i, j + 1)))
            if i + j < n - 1:
                tris.append((b(i + 1, j), b(i + 1, j + 1), b(i, j + 1)))
    _SUB_CACHE[level] = np.array(tris)
    return _SUB_CACHE[level]

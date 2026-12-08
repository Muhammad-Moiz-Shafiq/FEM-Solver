"""
plot.py - draws the model and results with Matplotlib. Reads the model only.

Three views:
    draw_model()         nodes, elements, supports, loads   (EPLOT, live view)
    draw_displacement()  undeformed + deformed shape        (PLDISP)
    draw_stress()        elements coloured by stress        (PLSTRESS)

Live view: while 'live' is True, every command that changes the model
redraws the window. main.py keeps the window responsive while the prompt
waits for typing through inputhook().
"""

import time

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.tri import Triangulation

from fem.elements import LIBRARY, PLANE_ELEMENTS
from fem.supports import support_name

# Labels get unreadable on big meshes; only draw them below these counts.
MAX_NODE_LABELS = 150
MAX_ELEM_LABELS = 150

# PLSTRESS component -> index in results["nodal_stress"][node] and key in element results
STRESS_COMPONENTS = {"SX": (0, "sx"), "SY": (1, "sy"), "SXY": (2, "sxy"),
                     "S1": (3, "s1"), "S2": (4, "s2"), "SEQV": (5, "seqv")}

ELEMENT_STYLE = {          # colour, line width
    "ROD": ("#4a7fb5", 1.8),
    "BEAM": ("#2f4b6e", 3.2),
    "CST": ("#4a7fb5", 0.7),
    "Q4": ("#4a7fb5", 0.7),
}
PLANE_FILL = "#dbe8f5"


class Plotter:
    def __init__(self, model):
        self.model = model
        self.live = True
        self.fig = None

    # ----------------------------------------------------------- window
    def _window_open(self):
        return self.fig is not None and plt.fignum_exists(self.fig.number)

    def _new_axes(self):
        """Clear (or open) the window and return a fresh axes."""
        if not self._window_open():
            self.fig = plt.figure("FEM", figsize=(7, 6))
            if matplotlib.get_backend().lower() != "agg":
                plt.show(block=False)
        self.fig.clf()
        ax = self.fig.add_subplot()
        ax.set_aspect("equal", adjustable="datalim")
        ax.grid(True, color="#e6e6e6", linewidth=0.6)
        ax.set_axisbelow(True)
        return ax

    def _finish(self, ax, title):
        ax.set_title(title, fontsize=10)
        ax.autoscale_view()
        ax.margins(0.12)
        self.fig.tight_layout()
        self.fig.canvas.draw_idle()
        self.process_events()

    def process_events(self):
        """Let the window repaint / respond to the mouse."""
        if self._window_open():
            self.fig.canvas.flush_events()

    def inputhook(self, context):
        """prompt_toolkit calls this while waiting for a key press."""
        while not context.input_is_ready():
            self.process_events()
            time.sleep(0.03)

    # ---------------------------------------------------------- helpers
    def _size(self):
        """Characteristic model size, for arrow lengths and scale factors."""
        if not self.model.nodes:
            return 1.0
        pts = np.array(list(self.model.nodes.values()))
        size = np.ptp(pts, axis=0).max()
        return size if size > 0 else 1.0

    def _element_parts(self, eid, el):
        name = self.model.element_types.get(el["type"], "ROD")
        xy = np.array([self.model.nodes[n] for n in el["nodes"]])
        return name, LIBRARY[name], xy

    def _draw_elements(self, ax, color=None, style="-", alpha=1.0, labels=True, fill=True):
        polys = []
        labels = labels and len(self.model.elements) <= MAX_ELEM_LABELS
        for eid, el in self.model.elements.items():
            name, _, xy = self._element_parts(eid, el)
            c, lw = ELEMENT_STYLE.get(name, ("gray", 2))
            if name in PLANE_ELEMENTS:
                polys.append(xy)
            else:
                ax.plot(xy[:, 0], xy[:, 1], style, color=color or c, lw=lw, alpha=alpha,
                        solid_capstyle="round", zorder=2)
            if labels:
                mx, my = xy.mean(axis=0)
                ax.annotate(str(eid), (mx, my), fontsize=8, color="#7a3e00",
                            ha="center", va="center", zorder=5,
                            bbox=dict(boxstyle="round,pad=0.15", fc="#fff2d9", ec="none"))
        if polys:
            pc = PolyCollection(polys, facecolors=PLANE_FILL if fill else "none",
                                edgecolors=color or ELEMENT_STYLE["Q4"][0], linewidths=0.7,
                                linestyles="--" if style == "--" else "-", alpha=alpha, zorder=1)
            ax.add_collection(pc)
            ax.update_datalim(np.vstack(polys))

    def _draw_nodes(self, ax, labels=True):
        if not self.model.nodes:
            return
        pts = np.array(list(self.model.nodes.values()))
        many = len(pts) > MAX_NODE_LABELS
        ax.plot(pts[:, 0], pts[:, 1], "o", color="black", ms=1.5 if many else 4, zorder=4)
        if labels and not many:
            off = 0.015 * self._size()
            for nid, (x, y) in self.model.nodes.items():
                ax.annotate(str(nid), (x + off, y + off), fontsize=8, color="#1a1a1a", zorder=5)

    def _draw_supports(self, ax):
        """Symbols:  FIXED filled square, PIN filled triangle, ROLLER hollow
        triangle (rotated for ROLLERY / INCLINED), SLIDER hollow square,
        SPRING 'x' marker."""
        green = "#2e7d32"
        nodes = ({n for n, _ in self.model.constraints} | set(self.model.inclined)
                 | {n for n, _ in self.model.springs})
        small = len(nodes) > 40
        for nid in nodes:
            if nid not in self.model.nodes:
                continue
            x, y = self.model.nodes[nid]
            name = support_name(self.model, nid)
            face, rot = "white", 0
            if name == "FIXED":
                marker, face = "s", green
            elif name == "PIN":
                marker, face = "^", green
            elif name == "ROLLER":
                marker = "^"
            elif name == "ROLLERY":
                marker, rot = "^", -90
            elif name == "INCLINED":
                marker, rot = "^", self.model.inclined[nid]
            elif name in ("SLIDERX", "SLIDERY"):
                marker = "s"
            elif name == "SPRING":
                marker, face = "X", "#8d6e63"
            else:
                marker = "o"                          # other D combinations
            if marker == "^" and rot:
                marker = (3, 0, rot)                  # rotated triangle
            ax.plot(x, y, marker=marker, ms=7 if small else 13, mfc=face, mec=green,
                    mew=1.5, zorder=3, linestyle="none")

    def _draw_loads(self, ax):
        forces, moments = {}, {}
        for (nid, dof), v in self.model.loads.items():
            if dof == "ROTZ":
                moments[nid] = v
            else:
                forces.setdefault(nid, [0.0, 0.0])[0 if dof == "UX" else 1] += v
        length = 0.15 * self._size()
        for nid, (fx, fy) in forces.items():
            mag = np.hypot(fx, fy)
            if mag == 0 or nid not in self.model.nodes:
                continue
            x, y = self.model.nodes[nid]
            dx, dy = fx / mag * length, fy / mag * length
            ax.update_datalim([(x - dx, y - dy)])        # keep the arrow in view
            ax.annotate("", xy=(x, y), xytext=(x - dx, y - dy), zorder=6,
                        arrowprops=dict(arrowstyle="-|>", color="#c62828", lw=1.8))
            ax.annotate(f"{mag:.3g}", (x - dx, y - dy), color="#c62828", fontsize=8,
                        ha="center", va="bottom" if dy <= 0 else "top")
        for nid, m in moments.items():
            if nid in self.model.nodes:
                x, y = self.model.nodes[nid]
                ax.annotate(("↺ " if m > 0 else "↻ ") + f"{abs(m):.3g}", (x, y),
                            xytext=(10, -14), textcoords="offset points",
                            color="#c62828", fontsize=9, zorder=6)
        self._draw_distributed(ax)

    def _draw_distributed(self, ax):
        """Small arrows along loaded beams and pressurised edges; gravity note."""
        m = self.model
        size = self._size()
        arrow = dict(arrowstyle="-|>", color="#ef6c00", lw=1.0)
        # beam loads: arrows at 5 points, length proportional to |q|
        qmax = max((max(abs(qi), abs(qj)) for items in m.beam_loads.values()
                    for _, qi, qj in items), default=0.0)
        for eid, items in m.beam_loads.items():
            if eid not in m.elements:
                continue
            xy = np.array([m.nodes[n] for n in m.elements[eid]["nodes"]])
            d = xy[1] - xy[0]
            L = np.hypot(*d)
            c, s_ = d / L
            for direction, qi, qj in items:
                vec = {"LX": (c, s_), "LY": (-s_, c), "GX": (1, 0), "GY": (0, 1)}[direction]
                for t in np.linspace(0.05, 0.95, 5):
                    q = qi + (qj - qi) * t
                    if q == 0:
                        continue
                    ln = 0.08 * size * abs(q) / qmax
                    tip = xy[0] + t * d
                    tail = tip - np.sign(q) * ln * np.array(vec)
                    ax.annotate("", xy=tip, xytext=tail, arrowprops=arrow, zorder=6)
                    ax.update_datalim([tail])
                mid = xy[0] + 0.5 * d
                label = f"{qi:.3g}" if qi == qj else f"{qi:.3g}→{qj:.3g}"
                ax.annotate(f"q={label}", mid, xytext=(0, 8), textcoords="offset points",
                            color="#ef6c00", fontsize=8, ha="center")
        # edge pressures: one arrow at each loaded edge midpoint, pointing inward if p > 0
        for (eid, k), p in m.edge_pressures.items():
            if eid not in m.elements:
                continue
            el = m.elements[eid]
            a, b = LIBRARY[m.element_types[el["type"]]].EDGES[k]
            pa, pb = np.array(m.nodes[el["nodes"][a]]), np.array(m.nodes[el["nodes"][b]])
            d = pb - pa
            n_out = np.array([d[1], -d[0]]) / np.hypot(*d)
            mid = (pa + pb) / 2
            outside = mid + 0.05 * size * n_out
            if p > 0:      # pushes in: arrow from outside onto the edge
                ax.annotate("", xy=mid, xytext=outside, arrowprops=arrow, zorder=6)
            else:          # suction: arrow pointing away from the edge
                ax.annotate("", xy=outside, xytext=mid, arrowprops=arrow, zorder=6)
            ax.update_datalim([outside])
        if any(m.acel):
            ax.annotate(f"ACEL ({m.acel[0]:g}, {m.acel[1]:g})  → gravity opposite",
                        (0.02, 0.97), xycoords="axes fraction", fontsize=8, va="top",
                        color="#ef6c00")

    # ------------------------------------------------------------ views
    def draw_model(self, force=False):
        """EPLOT, and the live view after each model change."""
        if not (self.live or force) or (not self.model.nodes and not self._window_open()):
            return
        ax = self._new_axes()
        self._draw_elements(ax)
        self._draw_supports(ax)
        self._draw_loads(ax)
        self._draw_nodes(ax)
        self._finish(ax, f"MODEL   {len(self.model.nodes)} nodes, "
                         f"{len(self.model.elements)} elements")

    def draw_displacement(self, scale=None, force=False):
        """PLDISP: grey dashed = undeformed, red = deformed (scaled)."""
        res = self.model.results
        if res is None or not (self.live or force):
            return
        disp = res["displacements"]
        umax = max((abs(v) for (n, l), v in disp.items() if l != "ROTZ"), default=0.0)
        if scale is None:
            scale = 0.1 * self._size() / umax if umax > 0 else 1.0

        ax = self._new_axes()
        self._draw_elements(ax, color="#b0b0b0", style="--", labels=False, fill=False)
        polys = []
        for eid, el in self.model.elements.items():
            name, module, xy = self._element_parts(eid, el)
            u_e = np.array([disp[(n, lab)] for n in el["nodes"] for lab in module.DOFS])
            pts = module.deformed_points(xy, u_e, scale)
            if name in PLANE_ELEMENTS:
                polys.append(pts[:-1])
            else:
                ax.plot(pts[:, 0], pts[:, 1], "-", color="#d32f2f",
                        lw=ELEMENT_STYLE.get(name, ("", 2))[1], zorder=3)
        if polys:
            ax.add_collection(PolyCollection(polys, facecolors="#f6c9c9", edgecolors="#d32f2f",
                                             linewidths=0.7, alpha=0.9, zorder=2))
            ax.update_datalim(np.vstack(polys))
        self._draw_supports(ax)
        self._finish(ax, f"DEFORMED SHAPE   max |u| = {umax:.4e}   scale x{scale:.4g}")

    def draw_stress(self, comp="SEQV", force=False):
        """PLSTRESS: plane elements as a smooth contour of the averaged nodal
        stress 'comp'; line elements coloured by their axial/combined stress."""
        res = self.model.results
        if res is None or not (self.live or force):
            return
        index, key = STRESS_COMPONENTS[comp]
        ax = self._new_axes()

        # Plane elements: split each into triangles over its nodes (a Q4 gives
        # two) and let Matplotlib shade between the nodal values.
        nodal = res["nodal_stress"]
        node_ids = sorted(nodal)
        pos = {nid: i for i, nid in enumerate(node_ids)}
        tris, segs, line_vals = [], [], []
        for eid, el in self.model.elements.items():
            name, _, xy = self._element_parts(eid, el)
            if name in PLANE_ELEMENTS:
                p = [pos[n] for n in el["nodes"]]
                tris.append(p[:3])
                if len(p) == 4:
                    tris.append([p[0], p[2], p[3]])
            else:
                segs.append(xy)
                line_vals.append(res["elements"][eid]["stress"])

        plane_vals = np.array([nodal[n][index] for n in node_ids])
        all_vals = np.concatenate([plane_vals, line_vals]) if len(line_vals) else plane_vals
        vmin, vmax = float(all_vals.min()), float(all_vals.max())
        if vmin == vmax:
            vmin, vmax = vmin - 1, vmax + 1
        signed = vmin < 0 < vmax
        if signed:                                   # keep zero white in coolwarm
            m = max(-vmin, vmax)
            vmin, vmax = -m, m
        cmap = "coolwarm" if signed else "turbo"
        norm = plt.Normalize(vmin, vmax)

        mappable = None
        if tris:
            pts = np.array([self.model.nodes[n] for n in node_ids])
            tri = Triangulation(pts[:, 0], pts[:, 1], np.array(tris))
            mappable = ax.tripcolor(tri, plane_vals, shading="gouraud", cmap=cmap, norm=norm,
                                    zorder=1)
            self._draw_elements(ax, color="#00000040", labels=False, fill=False)
        if segs:
            lc = LineCollection(segs, cmap=cmap, norm=norm, linewidths=5, zorder=2,
                                capstyle="round")
            lc.set_array(np.array(line_vals))
            ax.add_collection(lc)
            mappable = mappable or lc
            if len(segs) <= MAX_ELEM_LABELS:
                for seg, v in zip(segs, line_vals):
                    mx, my = seg.mean(axis=0)
                    ax.annotate(f"{v:.3g}", (mx, my), fontsize=8, ha="center", va="bottom",
                                xytext=(0, 4), textcoords="offset points", zorder=5)
            ax.update_datalim(np.vstack(segs))
        self.fig.colorbar(mappable, ax=ax, shrink=0.8,
                          label=f"{comp} (nodal avg)" if tris else "stress (+ tension)")
        self._draw_supports(ax)
        shown = all_vals
        what = comp if tris else "LINE ELEMENT STRESS"
        self._finish(ax, f"{what}   min {shown.min():.4e}   max {shown.max():.4e}")

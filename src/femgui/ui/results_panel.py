"""Results tab: what to show on the canvas and how."""

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

from femgui.core import bridge, colormaps, units
from femgui.core.document import PLANE_TYPES
from femgui.ui.session import QUANTITIES
from femgui.ui.widgets import header, muted, title

SLIDER_MAX = 1000


def slider_to_mult(v):
    """Logarithmic: 0 -> 0x, 500 -> 1x (auto), 1000 -> 5x auto."""
    if v <= 0:
        return 0.0
    return 0.01 * (500.0 ** (v / SLIDER_MAX))


def mult_to_slider(m):
    if m <= 0.01:
        return 0
    return int(round(SLIDER_MAX * math.log(m / 0.01) / math.log(500.0)))


class ResultsPanel(QScrollArea):
    solve_requested = Signal()
    export = Signal(str)            # "png" | "svg" | "csv"

    def __init__(self, session):
        super().__init__()
        self.s = session
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        session.outcome_changed.connect(self.rebuild)
        session.doc_changed.connect(self.rebuild)
        self.rebuild()

    def available(self):
        types = {el["type"] for el in self.s.doc.elements.values()}
        keys = ["deformed"]
        if types & {"ROD", "BEAM"}:
            keys.append("axial")
        if "BEAM" in types:
            keys += ["shear", "moment"]
        if types & set(PLANE_TYPES):
            keys += ["seqv", "sx", "sy", "sxy", "s1", "s2", "umag"]
        return keys

    def rebuild(self):
        old = self.takeWidget()
        body = QWidget()
        body.setObjectName("Inspector")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        s, d, res = self.s, self.s.display, self.s.results
        if res is None:
            lay.addWidget(title("No results yet"))
            lay.addWidget(muted("Model changed since the last solve — re-solve to update the results."
                                if s.stale else "Build the model, then run Check & Solve."))
            b = QPushButton("Run Check && Solve")
            b.setObjectName("Primary")
            b.clicked.connect(self.solve_requested.emit)
            lay.addWidget(b)
            lay.addStretch(1)
            self._swap(old, body)
            return

        avail = self.available()
        if d["quantity"] not in avail:
            d["quantity"] = "deformed"
        lay.addWidget(title("Results"))
        lay.addWidget(muted(self.summary()))

        lay.addWidget(header("Show"))
        q = QComboBox()
        q.setAccessibleName("Result quantity")
        for k in avail:
            q.addItem(QUANTITIES[k][0], k)
        q.setCurrentIndex(avail.index(d["quantity"]))
        q.currentIndexChanged.connect(lambda i: self._set(quantity=q.itemData(i)))
        lay.addWidget(q)

        lay.addWidget(header("Deformation"))
        scale_label = QLabel()
        scale_label.setObjectName("Mono")
        auto = self.auto_scale()
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, SLIDER_MAX)
        slider.setValue(mult_to_slider(d["scale_mult"]))
        slider.setAccessibleName("Deformation scale")

        def show_scale(mult):
            tag = " (Auto)" if abs(mult - 1) < 1e-6 else (" (True scale)" if abs(mult * auto - 1) < 1e-6 else "")
            scale_label.setText(f"Scale: {units.fmt_num(mult * auto, digits=3)}×{tag}")
        show_scale(d["scale_mult"])

        def on_slide(v):
            m = slider_to_mult(v)
            if abs(m - 1) < 0.03:
                m = 1.0
            show_scale(m)
            self.s.set_display(scale_mult=m)
        slider.valueChanged.connect(on_slide)
        row = QHBoxLayout()
        row.addWidget(scale_label, 1)
        auto_b = QPushButton("Auto")
        auto_b.clicked.connect(lambda: (slider.setValue(mult_to_slider(1.0)), self._set(scale_mult=1.0),
                                        show_scale(1.0)))
        true_b = QPushButton("1× True")
        true_b.setToolTip("Show displacements at their real size")
        true_b.clicked.connect(lambda: (self._set(scale_mult=1.0 / auto), show_scale(1.0 / auto)))
        row.addWidget(auto_b)
        row.addWidget(true_b)
        lay.addLayout(row)
        lay.addWidget(slider)
        for key, text in (("ghost", "Undeformed shape (dashed)"), ("reactions", "Reaction forces")):
            cb = QCheckBox(text)
            cb.setChecked(d[key])
            cb.toggled.connect(lambda on, k=key: self._set(**{k: on}))
            lay.addWidget(cb)

        qty = d["quantity"]
        if QUANTITIES[qty][2] == "plane":
            lay.addWidget(header("Contour"))
            f = QFormLayout()
            cm = QComboBox()
            cm.setAccessibleName("Colormap")
            cm.addItem("Automatic", None)
            for name in colormaps.NAMES:
                cm.addItem(name, name)
                cm.setItemData(cm.count() - 1, colormaps.DESCRIPTIONS[name], Qt.ToolTipRole)
            cm.setCurrentIndex(max(0, cm.findData(d["cmap"])))
            cm.currentIndexChanged.connect(lambda i: self._set(cmap=cm.itemData(i)))
            f.addRow("Colormap", cm)
            bands = QComboBox()
            bands.addItems(["Smooth", "9 bands"])
            bands.setCurrentIndex(1 if d["bands"] else 0)
            bands.currentIndexChanged.connect(lambda i: self._set(bands=bool(i)))
            f.addRow("Style", bands)
            lay.addLayout(f)
            lay.addWidget(muted("Signed stresses use a symmetric scale so zero is always neutral grey."
                                if qty in ("sx", "sy", "sxy", "s1", "s2") else
                                "Nodal values are averaged over the elements meeting at each node."))
        if qty == "moment":
            lay.addWidget(header("Bending moment diagram"))
            side = QComboBox()
            side.addItems(["Drawn on the tension side", "Drawn on the compression side"])
            side.setCurrentIndex(0 if d["bmd_tension"] else 1)
            side.currentIndexChanged.connect(lambda i: self._set(bmd_tension=i == 0))
            lay.addWidget(side)
            lay.addWidget(muted("Pick the convention your textbook uses. Values: sagging positive."))
        if qty in ("shear", "moment"):
            lay.addWidget(muted("Click a beam to probe N, V and M anywhere along it."))

        cvd = QCheckBox("Colour-blind safe mode")
        cvd.setToolTip("Cividis contours, orange/blue tension-compression, labels always on")
        cvd.setChecked(d["cvd"])
        cvd.toggled.connect(lambda on: self._set(cvd=on))
        lay.addWidget(header("Accessibility"))
        lay.addWidget(cvd)

        lay.addWidget(header("Export"))
        row = QHBoxLayout()
        for fmt, text in (("png", "PNG"), ("svg", "SVG"), ("csv", "CSV tables")):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=fmt: self.export.emit(f))
            row.addWidget(b)
        lay.addLayout(row)
        lay.addStretch(1)
        self._swap(old, body)

    def _swap(self, old, body):
        self.setWidget(body)
        if old is not None:
            old.deleteLater()

    def _set(self, **kw):
        self.s.set_display(**kw)
        if "quantity" in kw:
            self.rebuild()

    def auto_scale(self):
        res = self.s.results
        umax = max((abs(v) for (n, lab), v in res["displacements"].items() if lab != "ROTZ"), default=0.0)
        return 0.1 * self.s.doc.size() / umax if umax > 0 else 1.0

    def summary(self):
        res, doc, pre = self.s.results, self.s.doc, self.s.doc.units
        umax, where = 0.0, None
        for n in doc.nodes:
            ux, uy, _ = bridge.node_displacement(res, n)
            u = math.hypot(ux, uy)
            if u > umax:
                umax, where = u, n
        parts = [f"max |u| = {units.fmt(umax, 'length', pre)}" + (f" at node {where}" if where else "")]
        forces = [r["force"] for e, r in res["elements"].items() if "force" in r and
                  doc.elements[e]["type"] in ("ROD", "BEAM")]
        if forces:
            parts.append(f"max T = {units.fmt(max(max(forces), 0), 'force', pre)}, "
                         f"max C = {units.fmt(min(min(forces), 0), 'force', pre)}")
        if res["nodal_stress"]:
            vm = max(v[5] for v in res["nodal_stress"].values())
            parts.append(f"max σvm = {units.fmt(vm, 'stress', pre)}")
        o = self.s.outcome
        parts.append(f"{len(res['dof_map'])} DOF solved in {o.elapsed * 1000:.0f} ms")
        return " · ".join(parts)

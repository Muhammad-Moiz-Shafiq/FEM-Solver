"""Show the Math: element stiffness [ke] and where it lands in the global [K]."""

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QLabel, QScrollArea, QSizePolicy, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from femgui.core import bridge, units
from femgui.ui.widgets import header, muted, title

DENSE_LIMIT = 100

FORMULAS = {
    "ROD": "k = (EA/L)·[c² cs −c² −cs; …] with c = cos θ, s = sin θ — an axial spring turned into x-y.",
    "BEAM": "k = Tᵀ k′ T: the local 6×6 Euler-Bernoulli matrix (EA/L axial, 12EI/L³ … bending) "
            "rotated by T into global x-y.",
    "CST": "k = t·A·Bᵀ D B. B (strain-displacement) is constant, so strain and stress are constant "
           "in the triangle.",
    "Q4": "k = Σ Bᵀ D B · t · det J over 2×2 Gauss points (bilinear isoparametric quad).",
}


def _table(matrix, rows, cols, highlight=None, theme=None, digits=4):
    t = QTableWidget(len(rows), len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.setVerticalHeaderLabels(rows)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    ref = float(np.abs(matrix).max()) if matrix.size else 1.0
    for i in range(len(rows)):
        for j in range(len(cols)):
            v = matrix[i, j]
            item = QTableWidgetItem(units.fmt_num(v, digits=digits, ref=ref) if v else "·")
            item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if highlight is not None and highlight[i, j] and theme is not None:
                item.setBackground(theme.c("accent", 0.22))
            t.setItem(i, j, item)
    t.setMinimumHeight(min(28 * (len(rows) + 1) + 8, 420))
    t.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)     # scroll inside, never widen the panel
    return t


class MathPanel(QScrollArea):
    def __init__(self, session, theme):
        super().__init__()
        self.s, self.th = session, theme
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._pending = QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.setInterval(0)
        self._pending.timeout.connect(self.rebuild)
        self.active = False
        for sig in (session.selection_changed, session.doc_changed, session.outcome_changed):
            sig.connect(self.schedule)

    def schedule(self):
        if self.active:
            self._pending.start()

    def set_active(self, on):
        self.active = on
        if on:
            self._pending.start()

    def rebuild(self):
        old = self.takeWidget()
        body = QWidget()
        body.setObjectName("Inspector")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        self._fill(lay)
        lay.addStretch(1)
        self.setWidget(body)
        if old is not None:
            old.deleteLater()

    def _fill(self, lay):
        s, doc = self.s, self.s.doc
        elems = sorted(s.sel_elems)
        lay.addWidget(title("Show the Math"))
        if len(elems) != 1:
            lay.addWidget(muted("Click any element on the canvas to inspect its stiffness matrix [kₑ] "
                                "and where it assembles into the global [K]."))
            return
        eid = elems[0]
        if s.results is not None:
            model, res = s.outcome.model, s.results
        else:
            model, _, _, err = bridge.build_model(doc)
            res = None
            if err:
                lay.addWidget(muted("The model cannot be compiled yet: " + err))
                return
        if eid not in model.elements:
            return
        etype = bridge.element_type(model, eid)
        try:
            k, labels = bridge.element_stiffness(model, eid)
        except Exception as exc:          # missing material/section, zero length...
            lay.addWidget(muted(f"Element {eid}: {exc}"))
            return
        lay.addWidget(header(f"Element {eid} · {etype} · [kₑ] in global x-y (SI: N/m, N, N·m)"))
        lay.addWidget(muted(FORMULAS[etype]))
        lay.addWidget(_table(k, labels, labels))
        if etype == "BEAM":
            kl, T = bridge.beam_local_stiffness(model, eid)
            loc = ["u′i", "v′i", "θi", "u′j", "v′j", "θj"]
            lay.addWidget(header("Local stiffness k′ (member axes)"))
            lay.addWidget(_table(kl, loc, loc))

        lay.addWidget(header("Assembly into global [K]"))
        dof_map = res["dof_map"] if res else None
        if dof_map is None:
            from fem import solver
            dof_map = solver.build_dof_map(model)
        n = len(dof_map)
        names = [None] * n
        for (nid, lab), i in dof_map.items():
            names[i] = f"N{nid} {lab}"
        idx = [dof_map[(int(lab.split()[0][1:]), lab.split()[1])] for lab in labels]
        if res is not None:
            K = res["K"]
        else:
            from fem import solver
            try:
                K = solver.assemble_stiffness(model, dof_map)
            except Exception as exc:
                lay.addWidget(muted(f"Global [K] not available yet: {exc}"))
                return
        lay.addWidget(muted(f"Each row/column of [kₑ] adds into rows/columns {', '.join(str(i + 1) for i in idx)} "
                            f"of the {n}×{n} global matrix (highlighted). Supports are applied afterwards by "
                            "removing the fixed rows and columns."))
        mask = np.zeros((n, n), dtype=bool)
        mask[np.ix_(idx, idx)] = True
        if n <= DENSE_LIMIT:
            lay.addWidget(_table(K.toarray(), names, names, mask, self.th, digits=3))
        else:
            lay.addWidget(muted(f"The model has {n} DOFs; showing a dense {n}×{n} grid is not readable, so this "
                                f"is the sparsity pattern (dots = non-zero, blue = element {eid})."))
            lay.addWidget(self._sparsity(K, idx, n))

    def _sparsity(self, K, idx, n):
        size = 300
        img = QImage(size, size, QImage.Format_RGB32)
        img.fill(self.th.c("panel"))
        coo = K.tocoo()
        f = size / n
        ink = self.th.c("ink2").rgb()
        for r, c in zip(coo.row, coo.col):
            img.setPixel(min(int(c * f), size - 1), min(int(r * f), size - 1), ink)
        acc = self.th.c("accent").rgb()
        for r in idx:
            for c in idx:
                x, y = min(int(c * f), size - 1), min(int(r * f), size - 1)
                for dx in (0, 1):
                    for dy in (0, 1):
                        img.setPixel(min(x + dx, size - 1), min(y + dy, size - 1), acc)
        lab = QLabel()
        lab.setPixmap(QPixmap.fromImage(img))
        lab.setAccessibleName("Sparsity pattern of the global stiffness matrix")
        return lab

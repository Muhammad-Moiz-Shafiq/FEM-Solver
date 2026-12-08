"""Left step rail with ANSYS-Workbench-style status badges:
✓ complete · • needs input · ⚡ results out of date · ! blocking error."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QButtonGroup, QPushButton, QVBoxLayout, QWidget

from femgui.ui.widgets import muted

STEPS = [
    (1, "Model & Mesh", "Nodes, rods / beams, rectangle mesh"),
    (2, "Materials & Sections", "E, ν, ρ · area, I, thickness"),
    (3, "Supports & Loads", "Pins, rollers, forces, pressure"),
    (4, "Check & Solve", "The Doctor checks, then solves"),
    (5, "Results & Math", "Deformed shape, forces, stress, [K]"),
]


def status_icon(kind, theme):
    """Small painted badge (fonts on lab PCs may lack the ✓ / ⚡ glyphs)."""
    pm = QPixmap(32, 32)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    col = theme.c({"done": "valid", "todo": "muted", "stale": "warning", "error": "error"}[kind])
    if kind == "done":
        p.setPen(QPen(col, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath(QPointF(3.5, 8.5))
        path.lineTo(6.5, 11.5)
        path.lineTo(12.5, 4.5)
        p.drawPath(path)
    elif kind == "todo":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(8, 8), 2.6, 2.6)
    elif kind == "stale":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        bolt = QPainterPath(QPointF(9.5, 1.5))
        for x, y in ((3.5, 9), (7.5, 9), (6, 14.5), (12.5, 6.5), (8.5, 6.5), (9.5, 1.5)):
            bolt.lineTo(x, y)
        p.drawPath(bolt)
    else:
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(QRectF(1.5, 1.5, 13, 13))
        p.setPen(QPen(QColor("white"), 2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(8, 4.5), QPointF(8, 8.8))
        p.drawPoint(QPointF(8, 11.6))
    p.end()
    return QIcon(pm)


class StepRail(QWidget):
    step_clicked = Signal(int)

    def __init__(self, session, theme):
        super().__init__()
        self.s, self.th = session, theme
        self.setObjectName("StepRail")
        self.setFixedWidth(196)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 12, 8, 12)
        lay.setSpacing(4)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for n, name, tip in STEPS:
            b = QPushButton()
            b.setObjectName("Step")
            b.setCheckable(True)
            b.setIconSize(QSize(16, 16))
            b.setToolTip(tip)
            b.setAccessibleName(f"Step {n}: {name}")
            b.clicked.connect(lambda _=False, k=n: self.step_clicked.emit(k))
            self.group.addButton(b)
            lay.addWidget(b)
            self.buttons[n] = b
        lay.addSpacing(10)
        self.hint = muted("")
        lay.addWidget(self.hint)
        lay.addStretch(1)
        for sig in (session.doc_changed, session.outcome_changed, session.step_changed):
            sig.connect(self.refresh)
        self.refresh()

    def status(self):
        s, doc = self.s, self.s.doc
        o = s.outcome
        has_el = bool(doc.elements)
        unassigned = any(el["mat"] not in doc.materials or el["sec"] not in doc.sections
                         for el in doc.elements.values())
        loaded = bool(doc.loads or doc.beam_loads or doc.pressures or doc.gravity)
        st = {
            1: "done" if has_el else "todo",
            2: ("todo" if unassigned else "done") if has_el else "todo",
            3: "done" if (doc.supports and loaded) else "todo",
            4: "todo", 5: "todo",
        }
        if o is not None:
            if s.stale:
                st[4], st[5] = "stale", "stale" if o.results else "todo"
            elif o.count("ERROR"):
                st[4] = "error"
            elif o.results is not None:
                st[4] = st[5] = "done"
        return st

    def refresh(self):
        st = self.status()
        labels = {"done": "complete", "todo": "needs input", "stale": "results out of date", "error": "has errors"}
        for n, name, _ in STEPS:
            b = self.buttons[n]
            b.setIcon(status_icon(st[n], self.th))
            b.setText(f" {n}. {name.replace('&', '&&')}")
            b.setAccessibleDescription(labels[st[n]])
            b.setChecked(n == self.s.step)
        hints = {1: "Draw with Node (N) and Member (B), or drag a Mesh (M). Elements drawn dashed amber still "
                    "need a material or section.",
                 2: "Pick or add a material and a section, then assign them. Select elements first to assign "
                    "to only those.",
                 3: "Click nodes with the Support (S) or Load (F) tool. Beam loads: U. Plate edge pressure: P.",
                 4: "The Doctor explains any problem in plain words before anything is solved.",
                 5: "Hover for values. Click an element for its numbers and its [kₑ] in Show the Math."}
        self.hint.setText(hints[self.s.step])

"""Starter gallery, rectangle-mesh dialog, shortcut sheet, about box."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout)

from femgui import APP_NAME, __version__
from femgui.core.examples import EXAMPLES
from femgui.ui.widgets import QuantityEdit, header, muted, title


class StarterDialog(QDialog):
    """First screen: blank models, worked examples, open a file."""
    chosen = Signal(str, object)        # ("blank", plate?) | ("example", builder) | ("open", None) | ("draft", None)

    def __init__(self, parent, has_draft, show_on_start=True):
        super().__init__(parent)
        self.setWindowTitle(f"Welcome to {APP_NAME}")
        self.setFixedWidth(600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)
        lay.addWidget(title("Start a 2D model"))
        lay.addWidget(muted("Linear static FEM for trusses, frames and plates. Every click is written as an "
                            "APDL command and solved by the fem solver."))
        lay.addWidget(header("Blank model"))
        row = QHBoxLayout()
        b1 = self._card("Truss / Frame", "m, kN · rods and beams", lambda: self.pick("blank", False))
        b2 = self._card("2D Plate", "mm, N · CST / Q4 mesh", lambda: self.pick("blank", True))
        row.addWidget(b1)
        row.addWidget(b2)
        lay.addLayout(row)
        lay.addWidget(header("Worked examples"))
        grid = QGridLayout()
        for i, (name, desc, builder) in enumerate(EXAMPLES):
            grid.addWidget(self._card(name, desc, lambda b=builder: self.pick("example", b)), i // 2, i % 2)
        lay.addLayout(grid)
        row = QHBoxLayout()
        op = QPushButton("Open .fem.json…")
        op.clicked.connect(lambda: self.pick("open", None))
        row.addWidget(op)
        if has_draft:
            dr = QPushButton("Restore last session")
            dr.setToolTip("Your unsaved work from last time was auto-saved")
            dr.clicked.connect(lambda: self.pick("draft", None))
            row.addWidget(dr)
        row.addStretch(1)
        self.show_again = QCheckBox("Show at start-up")
        self.show_again.setChecked(show_on_start)
        row.addWidget(self.show_again)
        lay.addLayout(row)

    def _card(self, name, desc, slot):
        b = QPushButton(f"{name}\n{desc}")
        b.setStyleSheet("text-align: left; padding: 10px 12px;")
        b.setMinimumHeight(56)
        b.clicked.connect(slot)
        return b

    def pick(self, kind, data):
        self.chosen.emit(kind, data)
        self.accept()


class RectMeshDialog(QDialog):
    def __init__(self, parent, preset, x1=0.0, x2=1.0, y1=0.0, y2=0.5, etype="Q4"):
        super().__init__(parent)
        self.setWindowTitle("Rectangle mesh")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.addWidget(muted("Creates a structured plate mesh (RECTMESH). Existing nodes on the grid are reused, "
                            "so touching rectangles are joined."))
        f = QFormLayout()
        self.fields = {}
        for key, v in (("x1", min(x1, x2)), ("x2", max(x1, x2)), ("y1", min(y1, y2)), ("y2", max(y1, y2))):
            self.fields[key] = QuantityEdit("length", preset, v, key=key)
            f.addRow(key, self.fields[key])
        self.nx, self.ny = QSpinBox(), QSpinBox()
        for sp, val in ((self.nx, 10), (self.ny, 4)):
            sp.setRange(1, 200)
            sp.setValue(val)
        w, h = abs(x2 - x1), abs(y2 - y1)
        if w > 0 and h > 0:
            self.ny.setValue(max(1, min(40, round(10 * h / w))) if w >= h else 10)
            self.nx.setValue(max(1, min(80, round(10 * w / h))) if h > w else 10)
        f.addRow("Divisions along x", self.nx)
        f.addRow("Divisions along y", self.ny)
        self.etype = QComboBox()
        self.etype.addItem("Q4 (4-node quad)", "Q4")
        self.etype.addItem("CST (3-node triangle, 2 per cell)", "CST")
        self.etype.setCurrentIndex(0 if etype == "Q4" else 1)
        f.addRow("Element", self.etype)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Create mesh")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self):
        for f in self.fields.values():
            f._commit()
        v = {k: f._value for k, f in self.fields.items()}
        return v["x1"], v["x2"], v["y1"], v["y2"], self.nx.value(), self.ny.value(), self.etype.currentData()


SHORTCUTS = [
    ("Tools", [("V", "Select"), ("N", "Node"), ("B", "Member (ROD / BEAM)"), ("M", "Rectangle mesh"),
               ("S", "Support"), ("F", "Nodal load"), ("U", "Beam load"), ("P", "Edge pressure")]),
    ("View", [("Z", "Zoom to fit"), ("G", "Snap on / off"), ("Wheel", "Zoom at cursor"),
              ("Middle-drag / Space+drag", "Pan")]),
    ("Editing", [("Ctrl+Z / Ctrl+Y", "Undo / Redo"), ("Ctrl+A", "Select all"), ("Delete", "Delete selection"),
                 ("Esc", "End chain / cancel / deselect"), ("Shift+click", "Add / remove from selection"),
                 ("Drag →", "Window select (fully inside)"), ("Drag ←", "Crossing select (touching)")]),
    ("Drawing", [("Type 3, 4", "Absolute point"), ("Type @2, 0", "Relative to last point"),
                 ("Type 5<30", "Polar: length 5 at 30°"), ("Right-click", "End member chain")]),
    ("Model", [("F5", "Check & Solve"), ("Ctrl+S", "Save"), ("Ctrl+O", "Open"), ("?", "This sheet")]),
]


class ShortcutDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Keyboard shortcuts")
        lay = QGridLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setHorizontalSpacing(24)
        for col, groups in enumerate((SHORTCUTS[:2], SHORTCUTS[2:])):
            v = QVBoxLayout()
            for name, items in groups:
                v.addWidget(header(name))
                f = QFormLayout()
                for key, what in items:
                    k = QLabel(key)
                    k.setObjectName("Mono")
                    f.addRow(k, QLabel(what))
                v.addLayout(f)
            v.addStretch(1)
            lay.addLayout(v, 0, col)


def about_text():
    return (f"<b>{APP_NAME}</b> {__version__}<br>"
            "A beginner-friendly 2D finite element teaching GUI (ROD, BEAM, CST, Q4; linear statics).<br><br>"
            "Solver: <i>fem_solver</i> (github.com/DaniyalPasha-787/fem_solver) — APDL-style command "
            "language, model checker and linear static solver (NumPy / SciPy).<br>"
            "Fonts: IBM Plex (SIL Open Font License).")

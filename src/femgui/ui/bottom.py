"""Bottom dock: APDL command log, result tables, node datasheet."""

import csv
import io
import math
import re

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QPlainTextEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from femgui.core import bridge, units
from femgui.core.apdl import compile_apdl
from femgui.core.document import LINE_TYPES
from femgui.ui.widgets import muted


class ApdlLog(QWidget):
    download = Signal()

    def __init__(self, session):
        super().__init__()
        self.s = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        row = QHBoxLayout()
        row.addWidget(muted("Every edit is written as the APDL command the solver runs.", wrap=False), 1)
        copy = QPushButton("Copy")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText("\n".join(self.lines)))
        dl = QPushButton("Download .apdl")
        dl.clicked.connect(self.download.emit)
        row.addWidget(copy)
        row.addWidget(dl)
        lay.addLayout(row)
        self.text = QPlainTextEdit()
        self.text.setObjectName("Apdl")
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.text.setAccessibleName("APDL command log")
        lay.addWidget(self.text)
        self.lines = []
        self._t = QTimer(self)
        self._t.setSingleShot(True)
        self._t.setInterval(120)
        self._t.timeout.connect(self.refresh)
        session.doc_changed.connect(self._t.start)
        self.refresh()

    def refresh(self):
        self.lines = compile_apdl(self.s.doc)
        w = len(str(len(self.lines)))
        bar = self.text.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 2
        self.text.setPlainText("\n".join(f"{i:>{w}}  {line}" for i, line in enumerate(self.lines, 1)))
        if at_end:
            bar.setValue(bar.maximum())


def _table_widget():
    t = QTableWidget()
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setAlternatingRowColors(True)
    t.verticalHeader().hide()
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    return t


class ResultTables(QWidget):
    def __init__(self, session):
        super().__init__()
        self.s = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        row = QHBoxLayout()
        self.which = QComboBox()
        self.which.addItems(["Displacements", "Reactions", "Elements"])
        self.which.setAccessibleName("Result table")
        self.which.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.which)
        row.addStretch(1)
        self.export_button = QPushButton("Export CSV")
        row.addWidget(self.export_button)
        lay.addLayout(row)
        self.table = _table_widget()
        self.table.itemSelectionChanged.connect(self._select)
        lay.addWidget(self.table)
        self._ids = []
        session.outcome_changed.connect(self.refresh)
        self.refresh()

    def rows(self, which=None):
        """(headers, rows, kind of id) for a table, in display units."""
        res, doc, pre = self.s.results, self.s.doc, self.s.doc.units
        which = which or self.which.currentText()
        if res is None:
            return [], [], None
        L, F, M, S = (units.unit(k, pre) for k in ("length", "force", "moment", "stress"))
        if which == "Displacements":
            head = ["Node", f"ux ({L})", f"uy ({L})", "θz (rad)", f"|u| ({L})"]
            umax = max((abs(v) for v in res["displacements"].values()), default=0)
            rows = []
            for n in sorted(doc.nodes):
                ux, uy, rz = bridge.node_displacement(res, n)
                rows.append([n] + [units.fmt(v, "length", pre, ref=umax, with_unit=False) for v in (ux, uy)]
                            + [units.fmt_num(rz, ref=umax) if doc.node_has_rotation(n) else "–",
                               units.fmt(math.hypot(ux, uy), "length", pre, with_unit=False)])
            return head, rows, "node"
        if which == "Reactions":
            head = ["Node", f"Rx ({F})", f"Ry ({F})", f"Mz ({M})"]
            rows = []
            tot = [0.0, 0.0]
            ref = max((abs(v) for v in res["reactions"].values()), default=0)
            for n in sorted(doc.supports):
                r = bridge.node_reaction(res, n)
                if r:
                    tot[0] += r[0]
                    tot[1] += r[1]
                    rows.append([n, units.fmt(r[0], "force", pre, ref=ref, with_unit=False),
                                 units.fmt(r[1], "force", pre, ref=ref, with_unit=False),
                                 units.fmt(r[2], "moment", pre, ref=ref, with_unit=False)
                                 if doc.node_has_rotation(n) else "–"])
            rows.append(["Σ", units.fmt(tot[0], "force", pre, ref=ref, with_unit=False),
                         units.fmt(tot[1], "force", pre, ref=ref, with_unit=False), ""])
            return head, rows, "node"
        head = ["Elem", "Type", f"N ({F})", f"V end i ({F})", f"M max ({M})", f"σx ({S})", f"σy ({S})",
                f"τxy ({S})", f"σvm ({S})"]
        rows = []
        for e in sorted(doc.elements):
            el, r = doc.elements[e], res["elements"][e]
            if el["type"] in LINE_TYPES:
                beam = el["type"] == "BEAM"
                rows.append([e, el["type"], units.fmt(r["force"], "force", pre, with_unit=False),
                             units.fmt(r["shear_i"], "force", pre, with_unit=False) if beam else "–",
                             units.fmt(r["moment_max"], "moment", pre, with_unit=False) if beam else "–",
                             units.fmt(r["stress"], "stress", pre, with_unit=False), "–", "–", "–"])
            else:
                rows.append([e, el["type"], "–", "–", "–"] +
                            [units.fmt(r[k], "stress", pre, with_unit=False) for k in ("sx", "sy", "sxy", "seqv")])
        return head, rows, "elem"

    def refresh(self):
        head, rows, kind = self.rows()
        self.table.blockSignals(True)
        self.table.clear()
        self.table.setColumnCount(len(head))
        self.table.setHorizontalHeaderLabels(head)
        self.table.setRowCount(len(rows))
        self._ids = [(kind, r[0]) for r in rows]
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                item = QTableWidgetItem(str(v))
                item.setTextAlignment((Qt.AlignRight if j else Qt.AlignLeft) | Qt.AlignVCenter)
                self.table.setItem(i, j, item)
        self.table.blockSignals(False)

    def _select(self):
        rows = {i.row() for i in self.table.selectedItems()}
        nodes = [self._ids[r][1] for r in rows if self._ids[r][0] == "node" and isinstance(self._ids[r][1], int)]
        elems = [self._ids[r][1] for r in rows if self._ids[r][0] == "elem"]
        self.s.select(nodes, elems)

    def csv_text(self):
        out = io.StringIO()
        w = csv.writer(out)
        for which in ("Displacements", "Reactions", "Elements"):
            head, rows, _ = self.rows(which)
            w.writerow([which])
            w.writerow(head)
            w.writerows(rows)
            w.writerow([])
        return out.getvalue()


class Datasheet(QWidget):
    """Spreadsheet view of node coordinates; paste x, y lists from Excel."""

    def __init__(self, session):
        super().__init__()
        self.s = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        row = QHBoxLayout()
        row.addWidget(muted("Edit coordinates directly, or paste rows of x, y (or id, x, y) from a spreadsheet.",
                            wrap=False), 1)
        paste = QPushButton("Paste nodes")
        paste.clicked.connect(self.paste)
        row.addWidget(paste)
        lay.addLayout(row)
        self.table = _table_widget()
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed |
                                   QAbstractItemView.AnyKeyPressed)
        self.table.itemChanged.connect(self._edited)
        lay.addWidget(self.table)
        self._t = QTimer(self)
        self._t.setSingleShot(True)
        self._t.setInterval(150)
        self._t.timeout.connect(self.refresh)
        session.doc_changed.connect(self._t.start)
        self.refresh()

    def refresh(self):
        doc = self.s.doc
        L = units.unit("length", doc.units)
        self.table.blockSignals(True)
        self.table.clear()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Node", f"x ({L})", f"y ({L})"])
        ids = sorted(doc.nodes)
        self.table.setRowCount(len(ids))
        for i, n in enumerate(ids):
            idi = QTableWidgetItem(str(n))
            idi.setFlags(idi.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(i, 0, idi)
            for j in (0, 1):
                v = units.to_display(doc.nodes[n][j], "length", doc.units)
                item = QTableWidgetItem(units.fmt_num(v, digits=6))
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(i, j + 1, item)
        self.table.blockSignals(False)

    def _edited(self, item):
        doc = self.s.doc
        n = int(self.table.item(item.row(), 0).text())
        try:
            v = units.parse(item.text(), "length", doc.units)
        except units.UnitError as exc:
            self.s.status.emit(str(exc))
            self._t.start()
            return
        with self.s.edit(f"Node {n} moved"):
            doc.nodes[n][item.column() - 1] = v

    def paste(self):
        doc = self.s.doc
        text = QGuiApplication.clipboard().text()
        pts = []
        for line in text.splitlines():
            nums = [t for t in re.split(r"[,\t; ]+", line.strip()) if t]
            try:
                vals = [float(t) for t in nums]
            except ValueError:
                continue                                   # header row
            if len(vals) in (2, 3):
                pts.append(vals[-2:])
        if not pts:
            self.s.status.emit("Clipboard has no rows of x, y numbers")
            return
        f = units.factor("length", doc.units)
        with self.s.edit(f"Pasted {len(pts)} node(s)"):
            for x, y in pts:
                doc.add_node(x * f, y * f)


class BottomPanel(QTabWidget):
    def __init__(self, session):
        super().__init__()
        self.setObjectName("Bottom")
        self.setDocumentMode(True)
        self.apdl = ApdlLog(session)
        self.tables = ResultTables(session)
        self.datasheet = Datasheet(session)
        self.addTab(self.apdl, "APDL Command Log")
        self.addTab(self.tables, "Result Tables")
        self.addTab(self.datasheet, "Datasheet")

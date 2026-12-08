"""The Doctor: model-check results as calm, spatial, three-tier cards."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from femgui.ui.session import STEP_LOADS, STEP_MATERIALS, STEP_MODEL
from femgui.ui.widgets import muted, title

GLYPH = {"ERROR": "✕  Error", "WARNING": "!  Warning", "INFO": "i  Note"}
ORDER = {"ERROR": 0, "WARNING": 1, "INFO": 2}

# How the same problem shows up in ANSYS, to bridge students to industry tools.
ANSYS_EQUIV = {
    "RIGID_BODY": "In ANSYS APDL this appears as a 'Solver pivot warning' / 'negative or zero pivot' "
                  "at the unrestrained DOF.",
    "MECHANISM": "In ANSYS APDL this appears as a 'Solver pivot warning' near the moving nodes.",
    "UNSTABLE_JOINT": "In ANSYS APDL this appears as a 'Solver pivot warning in UX/UY at node n'.",
    "NO_SUPPORT": "In ANSYS this gives 'The model is underconstrained / rigid body motion'.",
    "TOO_FEW": "ANSYS would stop with a singular stiffness matrix (pivot warnings).",
    "NO_STIFFNESS": "ANSYS reports a 'zero or negative main diagonal' at these DOFs.",
    "CLOCKWISE": "ANSYS reports 'shape testing revealed that element … violates shape warning limits'.",
    "ILL_CONDITIONED": "ANSYS reports 'large negative pivot / ill-conditioned matrix' warnings.",
}


class IssueCard(QFrame):
    def __init__(self, panel, issue, can_animate):
        super().__init__()
        self.panel, self.issue = panel, issue
        self.setObjectName("Card")
        self.setProperty("level", issue.level)
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        sev = QLabel(GLYPH[issue.level])
        sev.setObjectName("SectionHeader")
        head = QLabel(issue.headline)
        head.setWordWrap(True)
        head.setStyleSheet("font-weight: 600;")
        lay.addWidget(sev)
        lay.addWidget(head)

        if issue.nodes or issue.elements:
            chips = QHBoxLayout()
            chips.setSpacing(4)
            shown = [("Node", n) for n in issue.nodes[:6]] + [("Elem", e) for e in issue.elements[:6]]
            for kind, ident in shown:
                b = QPushButton(f"{kind} {ident}")
                b.setObjectName("Chip")
                b.setToolTip("Show on the canvas")
                b.clicked.connect(lambda _=False, k=kind, i=ident: panel.locate([i] if k == "Node" else [],
                                                                                 [i] if k == "Elem" else []))
                chips.addWidget(b)
            more = len(issue.nodes) + len(issue.elements) - len(shown)
            if more > 0:
                chips.addWidget(muted(f"+{more}", wrap=False))
            chips.addStretch(1)
            lay.addLayout(chips)

        # tier 2: why & how to fix
        self.more = QWidget()
        ml = QVBoxLayout(self.more)
        ml.setContentsMargins(0, 0, 0, 0)
        why = QLabel("<b>Why it happens</b><br>" + issue.message)
        why.setWordWrap(True)
        why.setTextFormat(Qt.RichText)
        ml.addWidget(why)
        if issue.hint:
            fix = QLabel("<b>How to fix</b><br>" + issue.hint)
            fix.setWordWrap(True)
            fix.setTextFormat(Qt.RichText)
            ml.addWidget(fix)
        actions = QHBoxLayout()
        for text, slot in panel.quick_fixes(issue):
            b = QPushButton(text)
            b.clicked.connect(slot)
            actions.addWidget(b)
        if can_animate:
            b = QPushButton("Animate mechanism")
            b.setObjectName("Primary")
            b.clicked.connect(panel.animate)
            actions.addWidget(b)
        actions.addStretch(1)
        ml.addLayout(actions)
        # tier 3: solver / ANSYS detail
        self.detail = muted(f"Check code: {issue.code}. " + ANSYS_EQUIV.get(issue.code, ""))
        self.detail.hide()
        tier3 = QPushButton("Show solver / APDL detail")
        tier3.setObjectName("Link")
        tier3.clicked.connect(lambda: (self.detail.setVisible(not self.detail.isVisible()),
                                       tier3.setText(("Hide" if self.detail.isVisible() else "Show") +
                                                     " solver / APDL detail")))
        ml.addWidget(tier3)
        ml.addWidget(self.detail)
        self.more.hide()
        lay.addWidget(self.more)

        self.toggle = QPushButton("Why && how to fix ▸")
        self.toggle.setObjectName("Link")
        self.toggle.clicked.connect(self._toggle)
        lay.addWidget(self.toggle)

    def _toggle(self):
        show = not self.more.isVisible()
        self.more.setVisible(show)
        self.toggle.setText("Hide details ▴" if show else "Why && how to fix ▸")
        if show:
            self.panel.locate(self.issue.nodes, self.issue.elements)

    def mousePressEvent(self, e):
        self.panel.locate(self.issue.nodes, self.issue.elements)
        super().mousePressEvent(e)


class DoctorPanel(QScrollArea):
    recheck = Signal()
    solve_anyway = Signal()
    locate_requested = Signal(list, list)
    goto_step = Signal(int, str)        # step, tool

    def __init__(self, session):
        super().__init__()
        self.s = session
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        session.outcome_changed.connect(self.rebuild)
        self.rebuild()

    def badge(self):
        o = self.s.outcome
        if o is None or self.s.stale:
            return ""
        n = o.count("ERROR") + o.count("WARNING")
        return f" ({n})" if n else ""

    def rebuild(self):
        old = self.takeWidget()
        body = QWidget()
        body.setObjectName("Inspector")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        o = self.s.outcome
        if o is None or self.s.stale:
            lay.addWidget(title("Doctor"))
            lay.addWidget(muted("The Doctor checks supports, connectivity, materials, element shapes and "
                                "stability, and explains problems in plain engineering terms."))
            b = QPushButton("Run check")
            b.setObjectName("Primary")
            b.clicked.connect(self.recheck.emit)
            lay.addWidget(b)
            if self.s.stale:
                lay.addWidget(muted("The model changed since the last check."))
        else:
            ne, nw = o.count("ERROR"), o.count("WARNING")
            head = QHBoxLayout()
            head.addWidget(title(f"{ne} Error{'s' * (ne != 1)} · {nw} Warning{'s' * (nw != 1)}"), 1)
            lay.addLayout(head)
            row = QHBoxLayout()
            rc = QPushButton("Re-check")
            rc.clicked.connect(self.recheck.emit)
            row.addWidget(rc)
            sa = QPushButton("Solve anyway")
            sa.setObjectName("Primary")
            sa.setEnabled(ne == 0 and o.status == "needs_confirmation")
            sa.setToolTip("Warnings do not stop the solve; errors must be fixed first.")
            sa.clicked.connect(self.solve_anyway.emit)
            row.addWidget(sa)
            row.addStretch(1)
            lay.addLayout(row)
            if ne == 0 and nw == 0:
                card = QFrame()
                card.setObjectName("Card")
                card.setProperty("level", "OK")
                cl = QVBoxLayout(card)
                cl.addWidget(QLabel("<b>All model checks passed</b>"))
                cl.addWidget(muted("Supports, stability (no mechanisms), connectivity, materials and "
                                   "element quality look good." + (" Solved." if o.results else " Ready to solve.")))
                lay.addWidget(card)
            animate_once = bool(o.modes)
            for issue in sorted(o.issues, key=lambda i: ORDER[i.level]):
                can = animate_once and issue.code in ("RIGID_BODY", "MECHANISM", "UNSTABLE_JOINT", "TOO_FEW")
                if can:
                    animate_once = False
                lay.addWidget(IssueCard(self, issue, can))
        lay.addStretch(1)
        self.setWidget(body)
        if old is not None:
            old.deleteLater()

    # --------------------------------------------------------------- actions
    def locate(self, nodes, elems):
        self.s.set_highlight(nodes, elems)
        self.locate_requested.emit(list(nodes), list(elems))

    def animate(self):
        o = self.s.outcome
        if o and o.modes:
            self.s.set_highlight()
            self.s.set_mechanism(o.modes[0])

    def quick_fixes(self, issue):
        s, doc, code = self.s, self.s.doc, issue.code
        fixes = []
        if code in ("UNASSIGNED_MATERIAL", "UNASSIGNED_SECTION", "NO_MATERIAL", "NO_REAL", "NO_IZZ", "BAD_SECTION",
                    "NO_EX", "BAD_EX", "BAD_PRXY", "NO_PRXY"):
            def go():
                s.select(elems=issue.elements)
                self.goto_step.emit(STEP_MATERIALS, "select")
            fixes.append(("Open Materials & Sections", go))
        if code in ("NO_SUPPORT", "RIGID_BODY", "TOO_FEW", "UNSTABLE_JOINT"):
            fixes.append(("Edit supports", lambda: self.goto_step.emit(STEP_LOADS, "support")))
        if code in ("NO_LOAD",):
            fixes.append(("Add loads", lambda: self.goto_step.emit(STEP_LOADS, "load")))
        if code in ("MECHANISM", "UNSTABLE_JOINT", "TOO_FEW", "HANGING_NODE"):
            fixes.append(("Edit members", lambda: self.goto_step.emit(STEP_MODEL, "member")))
        if code in ("LOOSE_NODES", "LOAD_ON_LOOSE_NODE", "SUPPORT_ON_LOOSE_NODE"):
            loose = doc.loose_nodes()

            def delete_loose():
                with s.edit(f"Deleted {len(loose)} loose node(s)"):
                    doc.delete(node_ids=loose)
                self.recheck.emit()
            if loose:
                fixes.append((f"Delete {len(loose)} unconnected node(s)", delete_loose))
        if code == "COINCIDENT":
            def merge():
                with s.edit("Merged coincident nodes"):
                    doc.merge_coincident()
                self.recheck.emit()
            fixes.append(("Merge coincident nodes", merge))
        if code == "DUPLICATE_ELEMENT":
            def dedupe():
                with s.edit("Deleted duplicate elements"):
                    doc.delete_duplicates()
                self.recheck.emit()
            fixes.append(("Delete duplicates", dedupe))
        if code == "CLOCKWISE":
            def reorder():
                with s.edit("Reversed node order"):
                    doc.fix_orientation(issue.elements or None)
                self.recheck.emit()
            fixes.append(("Reverse node order", reorder))
        if code == "MOMENT_ON_ROD":
            def drop_moments():
                with s.edit("Removed moments on truss joints"):
                    for n in issue.nodes:
                        if n in doc.loads:
                            doc.set_node_load(n, MZ=0.0)
                self.recheck.emit()
            fixes.append(("Remove the moment(s)", drop_moments))
        if code in ("ZERO_LENGTH",):
            def drop_zero():
                with s.edit("Deleted zero-length elements"):
                    doc.delete(elem_ids=issue.elements)
                self.recheck.emit()
            fixes.append(("Delete zero-length element(s)", drop_zero))
        return fixes

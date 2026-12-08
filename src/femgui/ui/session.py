"""Session: the one place that owns the document, undo history, selection,
solver outcome and display options. Panels listen to its signals."""

from contextlib import contextmanager

from PySide6.QtCore import QObject, Signal

from femgui.core.document import Document

UNDO_LIMIT = 60

STEP_MODEL, STEP_MATERIALS, STEP_LOADS, STEP_SOLVE, STEP_RESULTS = range(1, 6)

QUANTITIES = {
    # key: (label, kind of unit, applies to)
    "deformed": ("Deformed shape", "displacement", "all"),
    "axial": ("Axial force N", "force", "line"),
    "shear": ("Shear force V", "force", "beam"),
    "moment": ("Bending moment M", "moment", "beam"),
    "seqv": ("von Mises σvm", "stress", "plane"),
    "sx": ("σx", "stress", "plane"),
    "sy": ("σy", "stress", "plane"),
    "sxy": ("τxy", "stress", "plane"),
    "s1": ("σ1 (max principal)", "stress", "plane"),
    "s2": ("σ2 (min principal)", "stress", "plane"),
    "umag": ("Displacement |u|", "displacement", "plane"),
}
SIGNED = {"sx", "sy", "sxy", "s1", "s2", "axial", "shear", "moment"}


class Session(QObject):
    doc_changed = Signal()          # geometry, properties, loads...
    selection_changed = Signal()
    outcome_changed = Signal()      # check/solve finished, or results went stale
    step_changed = Signal(int)
    display_changed = Signal()      # result display options, labels, theme
    highlight_changed = Signal()
    status = Signal(str)            # short message for the status bar

    def __init__(self):
        super().__init__()
        self.doc = Document.blank()
        self.path = None
        self.dirty = False
        self.rev = 0                        # bumps on every edit; detects edits during a solve
        self._undo, self._redo = [], []
        self.sel_nodes, self.sel_elems = set(), set()
        self.outcome = None
        self.stale = False
        self.step = STEP_MODEL
        self.highlight = None               # {"nodes", "elements"} from the Doctor
        self.mechanism = None               # mode dict being previewed
        self.display = {
            "quantity": "deformed", "cmap": None, "bands": False, "scale_mult": 1.0,
            "ghost": True, "reactions": True, "bmd_tension": True, "cvd": False,
            "node_ids": False, "elem_ids": False, "load_values": True, "dark": False,
            "probe_elem": None, "probe_t": 0.5,
        }

    # ----------------------------------------------------------- editing
    @contextmanager
    def edit(self, label=""):
        """Wrap one logical user action so a single Undo reverts all of it."""
        snap = self.doc.snapshot()
        try:
            yield self.doc
        except Exception:
            self.doc.restore(snap)
            raise
        self._undo.append(snap)
        del self._undo[:-UNDO_LIMIT]
        self._redo.clear()
        self._after_change(label)

    def _after_change(self, label=""):
        self.rev += 1
        self.dirty = True
        self._prune_selection()
        if self.outcome is not None and not self.stale:
            self.stale = True
            self.mechanism = None
            self.outcome_changed.emit()
        self.highlight = None
        self.doc_changed.emit()
        if label:
            self.status.emit(label)

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if self._undo:
            self._redo.append(self.doc.snapshot())
            self.doc.restore(self._undo.pop())
            self._after_change("Undo")

    def redo(self):
        if self._redo:
            self._undo.append(self.doc.snapshot())
            self.doc.restore(self._redo.pop())
            self._after_change("Redo")

    def load(self, doc, path=None):
        self.doc, self.path, self.dirty = doc, path, False
        self._undo.clear()
        self._redo.clear()
        self.sel_nodes.clear()
        self.sel_elems.clear()
        self.outcome, self.stale, self.mechanism, self.highlight = None, False, None, None
        self.display["probe_elem"] = None
        self.doc_changed.emit()
        self.selection_changed.emit()
        self.outcome_changed.emit()
        self.set_step(STEP_MODEL)

    # --------------------------------------------------------- selection
    def _prune_selection(self):
        n0, e0 = len(self.sel_nodes), len(self.sel_elems)
        self.sel_nodes &= set(self.doc.nodes)
        self.sel_elems &= set(self.doc.elements)
        if (n0, e0) != (len(self.sel_nodes), len(self.sel_elems)):
            self.selection_changed.emit()

    def select(self, nodes=(), elems=(), mode="replace"):
        nodes, elems = set(nodes), set(elems)
        if mode == "replace":
            self.sel_nodes, self.sel_elems = nodes, elems
        elif mode == "add":
            self.sel_nodes |= nodes
            self.sel_elems |= elems
        else:                                   # toggle
            self.sel_nodes ^= nodes
            self.sel_elems ^= elems
        self.selection_changed.emit()

    def clear_selection(self):
        if self.sel_nodes or self.sel_elems:
            self.select()

    # ------------------------------------------------------------ results
    def set_outcome(self, outcome):
        self.outcome, self.stale, self.mechanism = outcome, False, None
        self.outcome_changed.emit()

    @property
    def results(self):
        """Fresh solver results, or None."""
        if self.outcome is None or self.stale or self.outcome.results is None:
            return None
        return self.outcome.results

    def set_step(self, step):
        self.step = step
        self.step_changed.emit(step)

    def set_display(self, **kw):
        self.display.update(kw)
        self.display_changed.emit()

    def set_highlight(self, nodes=(), elements=()):
        self.highlight = {"nodes": list(nodes), "elements": list(elements)} if (nodes or elements) else None
        self.highlight_changed.emit()

    def set_mechanism(self, mode):
        self.mechanism = mode
        self.highlight_changed.emit()

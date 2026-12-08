"""Main window: one 4-region workspace (step rail, canvas, inspector, bottom log)."""

import os

from PySide6.QtCore import QObject, QRunnable, QSettings, QSize, QStandardPaths, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QImage, QKeySequence, QPainter
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
                               QMenu, QMessageBox, QPushButton, QSplitter, QStatusBar, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from femgui import APP_NAME, __version__
from femgui.core import bridge, units
from femgui.core.apdl import compile_apdl
from femgui.core.document import Document, DocumentError
from femgui.core.examples import EXAMPLES
from femgui.ui.bottom import BottomPanel
from femgui.ui.canvas import Canvas
from femgui.ui.dialogs import RectMeshDialog, ShortcutDialog, StarterDialog, about_text
from femgui.ui.doctor import DoctorPanel
from femgui.ui.inspector import Inspector
from femgui.ui.math_panel import MathPanel
from femgui.ui.render import Scene, grid_step
from femgui.ui.results_panel import ResultsPanel
from femgui.ui.session import STEP_RESULTS, STEP_SOLVE, Session
from femgui.ui.step_rail import StepRail

FILE_FILTER = "FEM model (*.fem.json *.json)"
TAB_PROPS, TAB_DOCTOR, TAB_RESULTS, TAB_MATH = range(4)


class _Signals(QObject):
    done = Signal(object, int)


class SolveJob(QRunnable):
    """Runs check + solve off the UI thread on a private copy of the document."""

    def __init__(self, doc, rev, force):
        super().__init__()
        self.doc, self.rev, self.force = doc, rev, force
        self.signals = _Signals()

    def run(self):
        try:
            out = bridge.run(self.doc, force=self.force)
        except Exception as exc:      # last line of defence: never freeze or crash the UI
            import traceback
            out = bridge.Outcome(compile_apdl(self.doc), "solver_error", [bridge.Issue(
                "ERROR", "CRASH", f"The solver stopped unexpectedly: {exc}",
                "Use Copy bug report in the Help menu and send it with the .fem.json file.")],
                log=traceback.format_exc())
        self.signals.done.emit(out, self.rev)


class MainWindow(QMainWindow):
    def __init__(self, theme, app):
        super().__init__()
        self.th, self.app = theme, app
        self.settings = QSettings("FEMSolver", "FEMSolver")
        self.s = Session()
        self.busy = False
        self.setWindowTitle(APP_NAME)
        self.resize(1440, 900)
        self.setMinimumSize(1100, 640)

        self.canvas = Canvas(self.s, theme)
        self.rail = StepRail(self.s, theme)
        self.inspector = Inspector(self.s)
        self.doctor = DoctorPanel(self.s)
        self.results = ResultsPanel(self.s)
        self.math = MathPanel(self.s, theme)
        self.bottom = BottomPanel(self.s)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("InspectorTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.inspector, "Properties")
        self.tabs.addTab(self.doctor, "Doctor")
        self.tabs.addTab(self.results, "Results")
        self.tabs.addTab(self.math, "Math")
        self.tabs.setTabToolTip(TAB_MATH, "Show the Math: element [kₑ] and global [K]")
        self.tabs.currentChanged.connect(lambda i: self.math.set_active(i == TAB_MATH))
        right = QWidget()
        right.setObjectName("Inspector")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.tabs)
        right.setMinimumWidth(300)

        self.vsplit = QSplitter(Qt.Vertical)
        self.vsplit.addWidget(self.canvas)
        self.vsplit.addWidget(self.bottom)
        self.vsplit.setStretchFactor(0, 1)
        self.vsplit.setSizes([700, 170])
        self.hsplit = QSplitter(Qt.Horizontal)
        self.hsplit.addWidget(self.vsplit)
        self.hsplit.addWidget(right)
        self.hsplit.setStretchFactor(0, 1)
        self.hsplit.setSizes([1000, 330])
        self.hsplit.setHandleWidth(1)
        self.vsplit.setHandleWidth(1)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self._build_topbar())
        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(self.rail)
        body.addWidget(self.hsplit, 1)
        cl.addLayout(body, 1)
        self.setCentralWidget(central)
        self._build_statusbar()
        self._build_actions()

        self.rail.step_clicked.connect(self.goto_step)
        self.canvas.cursor_moved.connect(self._cursor)
        self.canvas.request_rectmesh.connect(self.rect_mesh)
        self.canvas.request_solve.connect(lambda: self.check_and_solve())
        self.doctor.recheck.connect(lambda: self.check_and_solve())
        self.doctor.solve_anyway.connect(lambda: self.check_and_solve(force=True))
        self.doctor.locate_requested.connect(self.canvas.focus_on)
        self.doctor.goto_step.connect(self._doctor_goto)
        self.results.solve_requested.connect(lambda: self.check_and_solve())
        self.results.export.connect(self.export)
        self.bottom.apdl.download.connect(lambda: self.export("apdl"))
        self.bottom.tables.export_button.clicked.connect(lambda: self.export("csv"))
        self.s.status.connect(lambda m: self.statusBar().showMessage(m, 4000))
        self.s.doc_changed.connect(self._doc_changed)
        self.s.outcome_changed.connect(self._outcome_changed)
        self.s.selection_changed.connect(self._selection_changed)

        self.autosave = QTimer(self)
        self.autosave.setSingleShot(True)
        self.autosave.setInterval(2000)
        self.autosave.timeout.connect(self._write_draft)

        self.set_dark(self.settings.value("dark", False, type=bool))
        self._doc_changed()

    # ------------------------------------------------------------------ chrome
    def _build_topbar(self):
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(44)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(4)
        mark = QLabel(APP_NAME)
        mark.setObjectName("Wordmark")
        lay.addWidget(mark)
        lay.addSpacing(12)
        self.menus = {}
        for name in ("File", "Edit", "View", "Help"):
            b = QToolButton()
            b.setObjectName("MenuButton")
            b.setText(name)
            b.setPopupMode(QToolButton.InstantPopup)
            m = QMenu(b)
            b.setMenu(m)
            self.menus[name] = m
            lay.addWidget(b)
        lay.addStretch(1)
        lay.addWidget(QLabel("Units"))
        self.units_combo = QComboBox()
        self.units_combo.setAccessibleName("Display units")
        for key, text in units.PRESET_LABELS.items():
            self.units_combo.addItem(text, key)
        self.units_combo.currentIndexChanged.connect(self._units_changed)
        lay.addWidget(self.units_combo)
        self.theme_button = QPushButton("Dark")
        self.theme_button.setToolTip("Switch light / dark theme")
        self.theme_button.clicked.connect(lambda: self.set_dark(not self.th.dark))
        lay.addWidget(self.theme_button)
        lay.addSpacing(8)
        self.pill = QLabel("Solver ready")
        self.pill.setObjectName("Pill")
        self.pill.setProperty("state", "ok")
        self.pill.setAccessibleName("Solver status")
        lay.addWidget(self.pill, 0, Qt.AlignVCenter)
        return bar

    def _build_statusbar(self):
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lbl_xy = QLabel("X –  Y –")
        self.lbl_units = QLabel()
        self.lbl_snap = QLabel()
        self.lbl_counts = QLabel()
        for w in (self.lbl_xy, self.lbl_units, self.lbl_snap, self.lbl_counts):
            sb.addPermanentWidget(w)
        self.log_toggle = QPushButton("APDL log ▾")
        self.log_toggle.setObjectName("Link")
        self.log_toggle.clicked.connect(lambda: self.toggle_bottom())
        sb.addPermanentWidget(self.log_toggle)

    def _act(self, menu, text, slot, shortcut=None, checkable=False, checked=False):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut) if isinstance(shortcut, str) else shortcut)
        a.setCheckable(checkable)
        if checkable:
            a.setChecked(checked)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(slot)
        self.menus[menu].addAction(a)
        self.addAction(a)
        return a

    def _build_actions(self):
        f = "File"
        self._act(f, "New…", self.show_starter, QKeySequence.New)
        ex = self.menus[f].addMenu("Examples")
        for name, _, builder in EXAMPLES:
            ex.addAction(name, lambda b=builder: self.open_doc(b(), None))
        self._act(f, "Open…", self.open_file, QKeySequence.Open)
        self._act(f, "Save", self.save, QKeySequence.Save)
        self._act(f, "Save As…", self.save_as, QKeySequence("Ctrl+Shift+S"))
        self.menus[f].addSeparator()
        exp = self.menus[f].addMenu("Export")
        exp.addAction("Image (PNG, 2×)…", lambda: self.export("png"))
        exp.addAction("Vector figure (SVG)…", lambda: self.export("svg"))
        exp.addAction("APDL script (.apdl)…", lambda: self.export("apdl"))
        exp.addAction("Result tables (CSV)…", lambda: self.export("csv"))
        self.menus[f].addSeparator()
        self._act(f, "Quit", self.close, QKeySequence.Quit)

        e = "Edit"
        self.undo_action = self._act(e, "Undo", self.s.undo, QKeySequence.Undo)
        self.redo_action = self._act(e, "Redo", self.s.redo, QKeySequence("Ctrl+Shift+Z"))
        redo2 = QAction(self)
        redo2.setShortcut(QKeySequence("Ctrl+Y"))
        redo2.triggered.connect(self.s.redo)
        self.addAction(redo2)
        self.menus[e].addSeparator()
        self._act(e, "Select all", self.select_all, QKeySequence.SelectAll)
        self._act(e, "Delete selection", self.canvas.delete_selection)
        self._act(e, "Merge coincident nodes", self.merge_nodes)
        self.menus[e].addSeparator()
        self._act(e, "Check && Solve", lambda: self.check_and_solve(), QKeySequence("F5"))

        v = "View"
        self._act(v, "Zoom to fit", self.canvas.zoom_fit)
        self._act(v, "Node IDs", lambda on: self.s.set_display(node_ids=on), checkable=True)
        self._act(v, "Element IDs", lambda on: self.s.set_display(elem_ids=on), checkable=True)
        self._act(v, "Load values", lambda on: self.s.set_display(load_values=on), checkable=True, checked=True)
        self.menus[v].addSeparator()
        self.dark_action = self._act(v, "Dark theme", self.set_dark, checkable=True)
        self._act(v, "Colour-blind safe mode", lambda on: self.s.set_display(cvd=on), checkable=True)
        self._act(v, "Bottom panel", lambda on: self.toggle_bottom(on), checkable=True, checked=True)

        h = "Help"
        self._act(h, "Keyboard shortcuts", lambda: ShortcutDialog(self).exec(), QKeySequence("?"))
        self._act(h, "Copy bug report", self.copy_bug_report)
        self._act(h, f"About {APP_NAME}", lambda: QMessageBox.about(self, APP_NAME, about_text()))

    # -------------------------------------------------------------- theme/units
    def set_dark(self, dark):
        from femgui.ui.theme import DARK, LIGHT
        self.th.dark, self.th.t = dark, (DARK if dark else LIGHT)
        self.app.setStyleSheet(self.th.qss())
        self.canvas.apply_theme(self.th)
        self.theme_button.setText("Light" if dark else "Dark")
        self.dark_action.blockSignals(True)
        self.dark_action.setChecked(dark)
        self.dark_action.blockSignals(False)
        self.settings.setValue("dark", dark)
        self.s.set_display(dark=dark)
        self.rail.refresh()
        self.math.schedule()

    def _units_changed(self, i):
        key = self.units_combo.itemData(i)
        if key and key != self.s.doc.units:
            self.s.doc.units = key            # display only: results stay valid (stored in SI)
            self.s.dirty = True
            self.s.doc_changed.emit()
            self.s.display_changed.emit()

    # ------------------------------------------------------------ status bar
    def _cursor(self, x, y):
        pre = self.s.doc.units
        f = units.factor("length", pre)
        self.lbl_xy.setText(f"X {units.fmt_num(x / f)}  Y {units.fmt_num(y / f)} {units.unit('length', pre)}")
        self.lbl_snap.setText(("Snap " + units.fmt(grid_step(self.canvas.view, pre), "length", pre))
                              if self.canvas.snap_on else "Snap off")

    def _doc_changed(self):
        doc = self.s.doc
        n, e = doc.counts()
        self.lbl_counts.setText(f"N {n} · E {e}")
        self.lbl_units.setText(doc.units)
        idx = self.units_combo.findData(doc.units)
        if idx != self.units_combo.currentIndex():
            self.units_combo.blockSignals(True)
            self.units_combo.setCurrentIndex(idx)
            self.units_combo.blockSignals(False)
        self.undo_action.setEnabled(self.s.can_undo())
        self.redo_action.setEnabled(self.s.can_redo())
        name = os.path.basename(self.s.path) if self.s.path else "Untitled"
        self.setWindowTitle(f"{name}{' •' if self.s.dirty else ''} — {APP_NAME}")
        self._cursor(*(self.canvas.cursor_world or (0.0, 0.0)))
        if self.s.dirty:
            self.autosave.start()

    def _outcome_changed(self):
        self.tabs.setTabText(TAB_DOCTOR, "Doctor" + self.doctor.badge())
        if self.s.stale:
            self._pill("Results out of date", "busy")

    def _selection_changed(self):
        if self.s.step == STEP_RESULTS and self.tabs.currentIndex() == TAB_PROPS and not (self.s.sel_elems or
                                                                                        self.s.sel_nodes):
            self.tabs.setCurrentIndex(TAB_RESULTS)
        elif (self.s.sel_elems or self.s.sel_nodes) and self.tabs.currentIndex() in (TAB_RESULTS, TAB_DOCTOR) \
                and self.s.highlight is None:
            self.tabs.setCurrentIndex(TAB_PROPS)

    def _pill(self, text, state):
        self.pill.setText(text)
        self.pill.setProperty("state", state)
        self.pill.style().polish(self.pill)

    def toggle_bottom(self, on=None):
        sizes = self.vsplit.sizes()
        show = sizes[1] < 40 if on is None else on
        total = sum(sizes)
        self.vsplit.setSizes([total - 170, 170] if show else [total, 0])
        self.log_toggle.setText("APDL log ▾" if show else "APDL log ▴")

    # ----------------------------------------------------------------- steps
    def goto_step(self, step):
        if self.s.mechanism is not None:
            self.s.set_mechanism(None)
        self.s.set_highlight()
        self.s.set_step(step)
        if step == STEP_SOLVE:
            self.tabs.setCurrentIndex(TAB_DOCTOR)
            self.check_and_solve()
        elif step == STEP_RESULTS:
            self.tabs.setCurrentIndex(TAB_RESULTS)
            if self.s.results is not None and self.s.display["quantity"] == "deformed":
                self.canvas.update()
        else:
            self.tabs.setCurrentIndex(TAB_PROPS)

    def _doctor_goto(self, step, tool):
        self.s.set_mechanism(None)
        self.s.set_step(step)
        self.canvas.set_tool(tool)
        self.tabs.setCurrentIndex(TAB_PROPS)
        self.canvas.setFocus()

    def select_all(self):
        self.s.select(self.s.doc.nodes, self.s.doc.elements)

    def merge_nodes(self):
        with self.s.edit("Merged coincident nodes"):
            n = self.s.doc.merge_coincident()
        self.statusBar().showMessage(f"Merged {n} node(s)", 4000)

    def rect_mesh(self, x1, x2, y1, y2):
        doc = self.s.doc
        if x1 == x2 or y1 == y2:
            b = doc.bounds()
            x1, y1 = (b[0], b[1]) if b else (0.0, 0.0)
            x2, y2 = x1 + 10 * grid_step(self.canvas.view, doc.units), y1 + 4 * grid_step(self.canvas.view, doc.units)
        dlg = RectMeshDialog(self, doc.units, x1, x2, y1, y2, doc.active.get("plane", "Q4"))
        if not dlg.exec():
            return
        x1, x2, y1, y2, nx, ny, etype = dlg.values()
        try:
            with self.s.edit(f"Meshed {nx}×{ny} {etype}"):
                doc.active["plane"] = etype
                new = doc.rect_mesh(x1, x2, y1, y2, nx, ny, etype)
        except ValueError as exc:
            QMessageBox.warning(self, "Rectangle mesh", str(exc))
            return
        self.s.select(elems=new)
        self.canvas.zoom_fit()

    # ----------------------------------------------------------------- solve
    def check_and_solve(self, force=False):
        if self.busy:
            return
        self.busy = True
        self.s.set_mechanism(None)
        self._pill("Checking & solving…", "busy")
        doc = Document()
        doc.restore(self.s.doc.snapshot())
        job = SolveJob(doc, self.s.rev, force)
        job.signals.done.connect(self._solved)
        self._job = job
        QThreadPool.globalInstance().start(job)

    def _solved(self, out, rev):
        self.busy = False
        self.s.set_outcome(out)
        if rev != self.s.rev:                  # edited while solving
            self.s.stale = True
            self.s.outcome_changed.emit()
        ne, nw = out.count("ERROR"), out.count("WARNING")
        if out.status == "ok":
            self._pill(f"Solved · {len(out.results['dof_map'])} DOF · {out.elapsed * 1000:.0f} ms", "ok")
            self.s.set_step(STEP_RESULTS)
            self.tabs.setCurrentIndex(TAB_RESULTS)
            if any(el["type"] in ("CST", "Q4") for el in self.s.doc.elements.values()):
                self.canvas.zoom_fit()               # leave room for the colour legend
            if nw:
                self.statusBar().showMessage(f"Solved with {nw} warning(s) — see the Doctor tab", 6000)
        else:
            if out.status == "needs_confirmation":
                self._pill(f"{nw} warning(s) — review", "busy")
            else:
                self._pill(f"Check found {ne} error(s)", "error")
            self.s.set_step(STEP_SOLVE)
            self.tabs.setCurrentIndex(TAB_DOCTOR)
        self.tabs.setTabText(TAB_DOCTOR, "Doctor" + self.doctor.badge())

    # ------------------------------------------------------------- documents
    def draft_path(self):
        base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
        os.makedirs(base, exist_ok=True)
        return os.path.join(base, "draft.fem.json")

    def _write_draft(self):
        try:
            with open(self.draft_path(), "w", encoding="utf-8") as fh:
                fh.write(self.s.doc.to_json())
        except OSError:
            pass                                 # autosave is best effort; never interrupt the student

    def _clear_draft(self):
        try:
            os.remove(self.draft_path())
        except OSError:
            pass

    def show_starter(self):
        if not self.confirm_discard():
            return
        dlg = StarterDialog(self, os.path.exists(self.draft_path()),
                            self.settings.value("show_starter", True, type=bool))
        dlg.chosen.connect(self._starter_choice)
        dlg.exec()
        self.settings.setValue("show_starter", dlg.show_again.isChecked())

    def _starter_choice(self, kind, data):
        if kind == "blank":
            self.open_doc(Document.blank("SI-mm" if data else "SI-kN", plate=data), None)
            self.canvas.set_tool("rectmesh" if data else "member")
        elif kind == "example":
            self.open_doc(data(), None)
        elif kind == "open":
            QTimer.singleShot(0, lambda: self.open_file(skip_confirm=True))
        elif kind == "draft":
            try:
                with open(self.draft_path(), encoding="utf-8") as fh:
                    self.open_doc(Document.from_json(fh.read()), None)
                self.s.dirty = True
                self._doc_changed()
            except (OSError, DocumentError) as exc:
                QMessageBox.warning(self, "Restore", f"The auto-saved draft could not be read: {exc}")

    def open_doc(self, doc, path):
        self.s.load(doc, path)
        self._pill("Solver ready", "ok")
        self.tabs.setCurrentIndex(TAB_PROPS)
        self.canvas.set_tool("select")
        QTimer.singleShot(0, self.canvas.zoom_fit)
        self._doc_changed()

    def confirm_discard(self):
        if not self.s.dirty or not self.s.doc.nodes:
            return True
        r = QMessageBox.question(self, APP_NAME, "Save changes to the current model first?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def open_file(self, skip_confirm=False):
        if not skip_confirm and not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open model", self._dir(), FILE_FILTER)
        if path:
            self.load_path(path)

    def load_path(self, path):
        try:
            with open(path, encoding="utf-8") as fh:
                doc = Document.from_json(fh.read())
        except (OSError, UnicodeDecodeError) as exc:
            QMessageBox.warning(self, "Open", f"Could not read the file:\n{exc}")
            return
        except DocumentError as exc:
            QMessageBox.warning(self, "Open", f"This file could not be loaded (your current model is unchanged).\n\n{exc}")
            return
        self.settings.setValue("dir", os.path.dirname(path))
        self.open_doc(doc, path)

    def _dir(self):
        return self.settings.value("dir", os.path.expanduser("~"))

    def save(self):
        if not self.s.path:
            return self.save_as()
        try:
            tmp = self.s.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(self.s.doc.to_json())
            os.replace(tmp, self.s.path)             # atomic: never leave a half-written model
        except OSError as exc:
            QMessageBox.warning(self, "Save", f"Could not save:\n{exc}")
            return False
        self.s.dirty = False
        self._clear_draft()
        self._doc_changed()
        self.statusBar().showMessage(f"Saved {self.s.path}", 4000)
        return True

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save model", os.path.join(self._dir(), "model.fem.json"),
                                              FILE_FILTER)
        if not path:
            return False
        if not path.endswith(".json"):
            path += ".fem.json"
        self.s.path = path
        self.settings.setValue("dir", os.path.dirname(path))
        return self.save()

    def export(self, kind):
        base = os.path.splitext(os.path.splitext(os.path.basename(self.s.path or "model"))[0])[0]
        ext = {"png": "PNG image (*.png)", "svg": "SVG vector (*.svg)", "apdl": "APDL script (*.apdl)",
               "csv": "CSV table (*.csv)"}[kind]
        if kind == "csv" and self.s.results is None:
            QMessageBox.information(self, "Export", "Solve the model first to export result tables.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export", os.path.join(self._dir(), f"{base}.{kind}"), ext)
        if not path:
            return
        try:
            if kind == "png":
                w, h = self.canvas.width(), self.canvas.height()
                img = QImage(w * 2, h * 2, QImage.Format_ARGB32)
                p = QPainter(img)
                p.scale(2, 2)
                Scene(self.s, self.th, self.canvas.view, w, h, export=True).paint(p, grid=False)
                p.end()
                if not img.save(path):
                    raise OSError("the image could not be written")
            elif kind == "svg":
                w, h = self.canvas.width(), self.canvas.height()
                gen = QSvgGenerator()
                gen.setFileName(path)
                gen.setSize(QSize(w, h))
                gen.setViewBox(self.canvas.rect())
                gen.setTitle(APP_NAME)
                p = QPainter(gen)
                Scene(self.s, self.th, self.canvas.view, w, h, export=True).paint(p, grid=False)
                p.end()
            else:
                text = ("\n".join(compile_apdl(self.s.doc)) + "\n" if kind == "apdl"
                        else self.bottom.tables.csv_text())
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    fh.write(text)
        except OSError as exc:
            QMessageBox.warning(self, "Export", f"Export failed:\n{exc}")
            return
        self.statusBar().showMessage(f"Exported {path}", 4000)

    def copy_bug_report(self):
        o = self.s.outcome
        parts = [f"{APP_NAME} {__version__}", "--- APDL ---", "\n".join(compile_apdl(self.s.doc))]
        if o is not None:
            parts += ["--- outcome ---", o.status] + [f"{i.level} {i.code}: {i.message}" for i in o.issues]
            if o.log:
                parts += ["--- log ---", o.log]
        QApplication.clipboard().setText("\n".join(parts))
        self.statusBar().showMessage("Bug report copied to the clipboard", 4000)

    def closeEvent(self, e):
        if self.confirm_discard():
            if not self.s.dirty:
                self._clear_draft()
            e.accept()
        else:
            e.ignore()

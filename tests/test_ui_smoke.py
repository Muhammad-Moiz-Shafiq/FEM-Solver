"""Headless smoke test of the real window: draw, undo, solve, show every
result view, the Doctor and exports. Catches crashes in paint code."""

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from femgui.core import bridge, examples  # noqa: E402
from femgui.ui.main_window import MainWindow  # noqa: E402
from femgui.ui.session import QUANTITIES, STEP_LOADS, STEP_RESULTS  # noqa: E402
from femgui.ui.theme import Theme  # noqa: E402


@pytest.fixture(scope="module")
def win():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    w = MainWindow(Theme(), app)
    w.settings.clear()
    w.resize(1280, 720)
    w.show()
    yield w
    w.s.dirty = False
    w.close()


def solve(w, force=True):
    out = bridge.run(w.s.doc, force=force)
    w._solved(out, w.s.rev)
    return out


def paint(w):
    assert not w.canvas.grab().isNull()


def test_draw_undo_redo(win):
    win.open_doc(examples.Document.blank("SI-kN"), None)
    c = win.canvas
    c.set_tool("member")
    c._member_to(0, 0)
    c._member_to(3, 0)
    c._member_to(3, 4)
    assert win.s.doc.counts() == (3, 2)
    assert c.parse_coords("@0, 2") == pytest.approx((3, 6))
    assert c.parse_coords("5<90")[1] == pytest.approx(9)
    win.s.undo()                                   # member + its new end node = one action
    assert win.s.doc.counts() == (2, 1)
    win.s.redo()
    assert win.s.doc.counts() == (3, 2)
    paint(win)


def test_results_views_and_exports(win, tmp_path):
    for builder in (examples.pratt_truss, examples.cantilever_frame, examples.stepped_plate):
        win.open_doc(builder(), None)
        assert solve(win).status == "ok"
        assert win.s.step == STEP_RESULTS
        for q in win.results.available():
            win.s.set_display(quantity=q, bands=q == "sx")
            paint(win)
        win.s.select(elems=[1])
        win.tabs.setCurrentIndex(3)
        win.math.rebuild()
        paint(win)
    assert set(QUANTITIES) >= set(win.results.available())
    win.bottom.tables.which.setCurrentIndex(2)
    assert "Displacements" in win.bottom.tables.csv_text()


def test_doctor_and_mechanism(win):
    win.open_doc(examples.two_roller_truss(), None)
    out = solve(win, force=False)
    assert out.status == "check_failed"
    assert win.tabs.currentIndex() == 1
    win.doctor.animate()
    assert win.s.mechanism is not None
    win.canvas.phase = 0.25
    paint(win)
    win.s.set_mechanism(None)


def test_edit_marks_results_stale(win):
    win.open_doc(examples.pratt_truss(), None)
    solve(win)
    with win.s.edit("move"):
        win.s.doc.nodes[2][1] += 0.1
    assert win.s.stale and win.s.results is None
    win.s.set_step(STEP_LOADS)
    paint(win)


def test_dark_theme_paints(win):
    win.set_dark(True)
    paint(win)
    win.set_dark(False)

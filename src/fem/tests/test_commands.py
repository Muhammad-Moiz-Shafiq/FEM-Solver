"""Command language, plotting and command files."""

import io
import os

import pytest
from rich.console import Console

from fem.commands import CommandProcessor, split_line
from fem.main import main
from fem.plot import Plotter

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")


def processor(plot=False):
    console = Console(file=io.StringIO(), width=120, color_system=None)
    proc = CommandProcessor(console=console)
    if plot:
        proc.plotter = Plotter(proc.model)
    return proc


def output(proc):
    return proc.console.file.getvalue()


def test_split_line():
    assert split_line("  f, 2, fy , -1000  ! load") == ("F", ["2", "fy", "-1000"])
    assert split_line("! only a comment") == (None, [])
    assert split_line("") == (None, [])
    assert split_line("quit") == ("EXIT", [])            # alias


def test_three_bar_truss_through_commands():
    proc = processor()
    proc.execute(f"/INPUT,{os.path.join(EXAMPLES, 'three_bar_truss.inp')}")
    res = proc.model.results
    assert res is not None
    assert res["displacements"][(1, "UY")] == pytest.approx(-1.132705e-3, rel=1e-6)
    assert res["elements"][1]["force"] == pytest.approx(7928.932, rel=1e-6)
    text = output(proc)
    assert "Solved 8 DOF" in text
    assert "REACTIONS" in text and "ELEMENT RESULTS" in text
    assert proc.processor == "POST"


def test_portal_frame_equilibrium():
    proc = processor()
    proc.execute(f"/INPUT,{os.path.join(EXAMPLES, 'portal_frame.inp')}")
    R = proc.model.results["reactions"]
    assert sum(v for (n, l), v in R.items() if l == "UX") == pytest.approx(-10000, rel=1e-9)
    assert sum(v for (n, l), v in R.items() if l == "UY") == pytest.approx(20000, rel=1e-9)
    # Moment about node 1 of loads + reactions must be zero.
    nodes = proc.model.nodes
    m = 0.0
    for (n, l), v in R.items():
        x, y = nodes[n]
        m += {"UX": -y * v, "UY": x * v, "ROTZ": v}[l]
    m += -3000 * 10000 + 4000 * -20000                     # applied loads at nodes 2, 3
    assert m == pytest.approx(0.0, abs=1e-3)


def test_errors_are_reported_not_raised():
    proc = processor()
    assert proc.execute("BLAH,1") is False
    assert proc.execute("N,1,abc") is False
    assert proc.execute("E,1,2") is False                   # no ET yet
    assert proc.execute("ET,1,SHELL") is False
    assert proc.execute("PRDISP") is False                  # not solved
    text = output(proc)
    assert "Unknown command" in text and "syntax:" in text


def test_d_all_nodes_and_delete():
    proc = processor()
    for line in ["N,1,0,0", "N,2,1,0", "D,ALL,UY,0", "DDELE,1,UY", "F,2,FX,5", "FDELE,2,ALL"]:
        assert proc.execute(line)
    assert proc.model.constraints == {(2, "UY"): 0.0}
    assert proc.model.loads == {}


def test_mechanism_message():
    proc = processor()
    for line in ["MP,EX,1,1", "ET,1,ROD", "R,1,1", "N,1", "N,2,1", "E,1,2", "D,1,ALL", "F,2,FX,1"]:
        assert proc.execute(line)
    assert proc.execute("SOLVE") is False
    assert "UNSTABLE_JOINT" in output(proc)


def test_help():
    proc = processor()
    assert proc.execute("HELP")
    assert proc.execute("HELP,N")
    assert "N, id, x, y" in output(proc)


def test_plots_draw_without_error(tmp_path):
    proc = processor(plot=True)
    proc.execute(f"/INPUT,{os.path.join(EXAMPLES, 'portal_frame.inp')}")
    for cmd in ["EPLOT", "PLDISP", "PLDISP,100", "PLSTRESS"]:
        assert proc.execute(cmd), cmd
        proc.plotter.fig.savefig(tmp_path / f"{cmd.replace(',', '_')}.png")
    assert len(list(tmp_path.iterdir())) == 4


def test_batch_mode():
    assert main([os.path.join(EXAMPLES, "three_bar_truss.inp"), "--batch"]) == 0

"""Solve the 3-bar truss and print results to compare with the hand
solution (fem/tests/test_rod.py) and ANSYS (fem/tests/three_bar_truss.apdl).

Run from the project folder:   python -m fem.examples.three_bar_truss
"""

from fem.solver import solve
from fem.tests.test_rod import build_three_bar_truss


def main():
    res = solve(build_three_bar_truss())

    print("\nNODAL DISPLACEMENTS (m)")
    print(f"{'node':>5} {'UX':>14} {'UY':>14}")
    for nid in sorted({n for n, _ in res["displacements"]}):
        ux = res["displacements"].get((nid, "UX"), 0.0)
        uy = res["displacements"].get((nid, "UY"), 0.0)
        print(f"{nid:>5} {ux:>14.6e} {uy:>14.6e}")

    print("\nREACTIONS (N)")
    print(f"{'node':>5} {'FX':>14} {'FY':>14}")
    for nid in sorted({n for n, _ in res["reactions"]}):
        fx = res["reactions"].get((nid, "UX"), 0.0)
        fy = res["reactions"].get((nid, "UY"), 0.0)
        print(f"{nid:>5} {fx:>14.6e} {fy:>14.6e}")

    print("\nELEMENT RESULTS")
    print(f"{'elem':>5} {'force (N)':>14} {'stress (Pa)':>14} {'strain':>14}")
    for eid, r in sorted(res["elements"].items()):
        print(f"{eid:>5} {r['force']:>14.6e} {r['stress']:>14.6e} {r['strain']:>14.6e}")

    for w in res["warnings"]:
        print("WARNING:", w)


if __name__ == "__main__":
    main()

"""
cst.py - 3-node Constant Strain Triangle, plane stress.
Nodes i, j, k COUNTER-CLOCKWISE. 2 DOF per node: UX, UY.
Real constants: R,id,THK     Material: EX, PRXY

Derivation
----------
Displacements are linear inside the triangle:

    u(x,y) = N1 u1 + N2 u2 + N3 u3,    same for v
    N_a = (alpha_a + beta_a x + gamma_a y) / (2A)

with, cycling (a,b,c) over (1,2,3),(2,3,1),(3,1,2):

    alpha_a = x_b y_c - x_c y_b
    beta_a  = y_b - y_c
    gamma_a = x_c - x_b
    2A      = (x2-x1)(y3-y1) - (x3-x1)(y2-y1)        (> 0 if CCW)

Strains are the derivatives of u, v, so they are CONSTANT in the element:

    {ex, ey, gxy} = B d,     d = [u1 v1 u2 v2 u3 v3]

             1   [ b1  0   b2  0   b3  0  ]
    B  =   ----- [ 0   g1  0   g2  0   g3 ]
            2A   [ g1  b1  g2  b2  g3  b3 ]

Stiffness (B and D constant, so the integral is just the volume t*A):

    k = t A  B^T D B          (6x6)

Stress = D B d, constant over the element. The CST is stiff in bending:
use a fine mesh (or Q4) where stress changes quickly.
"""

import numpy as np

from fem.elements import plane

NAME = "CST"
NNODES = 3
DOFS = ("UX", "UY")


def b_matrix(xy):
    """Strain-displacement matrix B (3x6) and element area A."""
    (x1, y1), (x2, y2), (x3, y3) = xy
    two_A = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)
    if two_A <= 0:
        raise ValueError("CST nodes must be counter-clockwise and not in a line "
                         "(area <= 0). Reverse the node order in E.")
    b = np.array([y2 - y3, y3 - y1, y1 - y2])        # beta_1..3
    g = np.array([x3 - x2, x1 - x3, x2 - x1])        # gamma_1..3
    B = np.zeros((3, 6))
    B[0, 0::2] = b
    B[1, 1::2] = g
    B[2, 0::2] = g
    B[2, 1::2] = b
    return B / two_A, two_A / 2


def stiffness(xy, mat, real):
    E, nu, t = plane.properties(mat, real, NAME)
    B, A = b_matrix(np.asarray(xy, dtype=float))
    return t * A * B.T @ plane.d_matrix(E, nu) @ B


EDGES = ((0, 1), (1, 2), (2, 0))      # edge k runs from node a to node b


def load_vector(xy, mat, real, eload):
    """Equivalent nodal forces for edge pressure and gravity.
    Gravity on a CST: each node gets exactly 1/3 of the weight."""
    _, _, t = plane.properties(mat, real, NAME)
    xy = np.asarray(xy, dtype=float)
    _, A = b_matrix(xy)
    return plane.edge_and_gravity_loads(xy, EDGES, eload, t, mat.get("DENS", 0.0),
                                        [A / 3] * 3)


def recover(xy, mat, real, u_e, eload=None):
    E, nu, t = plane.properties(mat, real, NAME)
    B, A = b_matrix(np.asarray(xy, dtype=float))
    strain = B @ u_e
    stress = plane.d_matrix(E, nu) @ strain
    out = plane.stress_result(stress, np.tile(stress, (3, 1)), strain)
    out["area"] = A
    return out


def deformed_points(xy, u_e, scale, npts=None):
    """Corners of the deformed triangle, closed (first point repeated)."""
    pts = np.asarray(xy, dtype=float) + scale * np.asarray(u_e).reshape(3, 2)
    return np.vstack([pts, pts[:1]])

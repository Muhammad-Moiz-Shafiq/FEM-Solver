"""
q4.py - 4-node bilinear isoparametric quadrilateral, plane stress.
Nodes 1-2-3-4 COUNTER-CLOCKWISE around the element.
2 DOF per node: UX, UY.   Real constants: R,id,THK   Material: EX, PRXY
Full 2x2 Gauss integration (pure displacement element, no extra modes).

Derivation
----------
Natural coordinates (r, s) in [-1, 1]; corner a sits at (r_a, s_a):
    node:   1       2       3       4
    r_a:   -1      +1      +1      -1
    s_a:   -1      -1      +1      +1

Shape functions:   N_a = (1 + r_a r)(1 + s_a s) / 4
Geometry and displacement use the same N (isoparametric):
    x = sum N_a x_a,   y = sum N_a y_a,   u = sum N_a u_a,   v = sum N_a v_a

Jacobian (2x2):    J = [dx/dr  dy/dr]  =  dN/d(r,s) (2x4)  @  xy (4x2)
                       [dx/ds  dy/ds]
Derivatives in x, y:   dN/d(x,y) = J^-1 @ dN/d(r,s)

B (3x8), for each node a with columns (2a, 2a+1):
    [ dNa/dx     0     ]
    [   0      dNa/dy  ]
    [ dNa/dy   dNa/dx  ]

Stiffness:   k = integral  B^T D B  t  dA
               = sum over Gauss points  B^T D B  t  det(J)  w_r w_s
2x2 Gauss: r, s = +-1/sqrt(3), weights 1.

Stress recovery: stresses are computed at the 4 Gauss points (where they
are most accurate) and extrapolated bilinearly to the corners, as ANSYS
does by default. The centroid value is at r = s = 0.

Note: a full-integration Q4 is too stiff in pure bending (shear locking)
when the mesh is coarse through the depth - expect it to under-predict
beam-like deflections until the mesh is refined.
"""

import numpy as np

from fem.elements import plane

NAME = "Q4"
NNODES = 4
DOFS = ("UX", "UY")

R_NODE = np.array([-1.0, 1.0, 1.0, -1.0])
S_NODE = np.array([-1.0, -1.0, 1.0, 1.0])
G = 1.0 / np.sqrt(3.0)
GAUSS = [(-G, -G), (G, -G), (G, G), (-G, G)]           # same corner order as nodes


def shape(r, s):
    """N (4,) and dN/d(r,s) (2,4) at natural point (r, s)."""
    N = (1 + R_NODE * r) * (1 + S_NODE * s) / 4
    dN = np.array([R_NODE * (1 + S_NODE * s) / 4,
                   S_NODE * (1 + R_NODE * r) / 4])
    return N, dN


def b_matrix(xy, r, s):
    """B (3x8) and det(J) at (r, s)."""
    _, dN_rs = shape(r, s)
    J = dN_rs @ xy
    detJ = np.linalg.det(J)
    if detJ <= 0:
        raise ValueError("Q4 has det(J) <= 0: nodes must be counter-clockwise "
                         "and the quad must be convex.")
    dN = np.linalg.solve(J, dN_rs)          # rows: dN/dx, dN/dy
    B = np.zeros((3, 8))
    B[0, 0::2] = dN[0]
    B[1, 1::2] = dN[1]
    B[2, 0::2] = dN[1]
    B[2, 1::2] = dN[0]
    return B, detJ


def stiffness(xy, mat, real):
    E, nu, t = plane.properties(mat, real, NAME)
    D = plane.d_matrix(E, nu)
    xy = np.asarray(xy, dtype=float)
    k = np.zeros((8, 8))
    for r, s in GAUSS:                      # weights are 1
        B, detJ = b_matrix(xy, r, s)
        k += B.T @ D @ B * t * detJ
    return k


EDGES = ((0, 1), (1, 2), (2, 3), (3, 0))   # edge k runs from node a to node b


def load_vector(xy, mat, real, eload):
    """Equivalent nodal forces for edge pressure and gravity.
    Gravity uses the consistent weights integral(N_a dA), by 2x2 Gauss."""
    _, _, t = plane.properties(mat, real, NAME)
    xy = np.asarray(xy, dtype=float)
    weights = np.zeros(4)
    for r, s in GAUSS:
        N, _ = shape(r, s)
        weights += N * b_matrix(xy, r, s)[1]          # N * det(J), weight 1
    return plane.edge_and_gravity_loads(xy, EDGES, eload, t, mat.get("DENS", 0.0), weights)


def recover(xy, mat, real, u_e, eload=None):
    E, nu, t = plane.properties(mat, real, NAME)
    D = plane.d_matrix(E, nu)
    xy = np.asarray(xy, dtype=float)
    u_e = np.asarray(u_e, dtype=float)

    gauss_stress = np.array([D @ (b_matrix(xy, r, s)[0] @ u_e) for r, s in GAUSS])
    # Extrapolate: the Gauss points form a smaller square with corners at
    # +-1/sqrt(3); a node at (r_a, s_a) sits at (sqrt3 r_a, sqrt3 s_a) in it.
    E_extrap = np.array([shape(np.sqrt(3) * ra, np.sqrt(3) * sa)[0]
                         for ra, sa in zip(R_NODE, S_NODE)])
    nodal = E_extrap @ gauss_stress

    B0, _ = b_matrix(xy, 0.0, 0.0)
    strain0 = B0 @ u_e
    out = plane.stress_result(D @ strain0, nodal, strain0)
    out["gauss"] = gauss_stress
    return out


def deformed_points(xy, u_e, scale, npts=None):
    """Corners of the deformed quad, closed (edges stay straight in Q4)."""
    pts = np.asarray(xy, dtype=float) + scale * np.asarray(u_e).reshape(4, 2)
    return np.vstack([pts, pts[:1]])

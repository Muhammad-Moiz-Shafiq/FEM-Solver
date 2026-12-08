"""
beam.py - 2-node Euler-Bernoulli beam (frame) element in 2D.
Same idea as ANSYS BEAM188/BEAM3 in a plane, without shear deformation.

Carries axial force, shear force and bending moment.
3 DOF per node: UX, UY, ROTZ (rotation about z, counter-clockwise +).

Real constants:   R,id,AREA,IZZ[,HEIGHT]
    AREA    cross-section area A
    IZZ     second moment of area I about the bending axis
    HEIGHT  total section depth h (optional). If given, bending stress
            uses the extreme fibre distance c = h/2.

Derivation
----------
Local axis x' runs from node i to node j, y' is x' turned 90 deg CCW.
Local DOFs:  d' = [u'i, v'i, thi, u'j, v'j, thj]

Axial part = rod:          EA/L [1 -1; -1 1]           on (u'i, u'j)
Bending part (cubic Hermite shape functions, EI constant):

                  [ 12    6L   -12    6L  ]
    EI / L^3  *   [ 6L   4L^2  -6L   2L^2 ]    on (v'i, thi, v'j, thj)
                  [-12   -6L    12   -6L  ]
                  [ 6L   2L^2  -6L   4L^2 ]

Rotation to global axes (rotation angle is the same in both systems):

        [ c  s  0 ]
    t = [-s  c  0 ]      T = [t 0; 0 t]  (6x6),   d' = T d
        [ 0  0  1 ]

    k = T^T k' T

Results (end forces on the element in LOCAL axes):  f' = k' T d
    f' = [Ni, Vi, Mi, Nj, Vj, Mj]     (forces the nodes apply to the element)

Reported with the usual beam sign convention:
    axial force   N   = f'[3] = -f'[0]        + tension
    shear         V_i = f'[1],  V_j = -f'[4]
    moment        M_i = -f'[2], M_j = f'[5]   + sagging (compression on top, +y')
    stresses      sigma_axial = N/A
                  sigma_bend  = M c / I       (only if HEIGHT given)
                  sigma_max   = |N/A| + |M| c / I  at the worse end
"""

import numpy as np

NAME = "BEAM"
NNODES = 2
DOFS = ("UX", "UY", "ROTZ")


def _geometry(xy):
    dx = xy[1][0] - xy[0][0]
    dy = xy[1][1] - xy[0][1]
    L = np.hypot(dx, dy)
    if L == 0.0:
        raise ValueError("BEAM has zero length (both nodes at the same point).")
    return L, dx / L, dy / L


def _properties(mat, real):
    if "EX" not in mat:
        raise ValueError("BEAM needs EX (Young's modulus). Use MP,EX,mat,value.")
    if len(real) < 2:
        raise ValueError("BEAM needs AREA and IZZ. Use R,id,AREA,IZZ[,HEIGHT].")
    E, A, I = mat["EX"], real[0], real[1]
    h = real[2] if len(real) > 2 and real[2] > 0 else None
    return E, A, I, h


def local_stiffness(L, E, A, I):
    """6x6 stiffness in local axes, order [u'i, v'i, thi, u'j, v'j, thj]."""
    a = E * A / L
    b = E * I / L**3
    return np.array([
        [ a,       0,          0,  -a,       0,          0        ],
        [ 0,  12*b,      6*L*b,     0, -12*b,      6*L*b      ],
        [ 0,  6*L*b,  4*L*L*b,      0, -6*L*b,  2*L*L*b       ],
        [-a,       0,          0,   a,       0,          0        ],
        [ 0, -12*b,     -6*L*b,     0,  12*b,     -6*L*b      ],
        [ 0,  6*L*b,  2*L*L*b,      0, -6*L*b,  4*L*L*b       ],
    ])


def transformation(c, s):
    """6x6 matrix T with d_local = T d_global."""
    t = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
    T = np.zeros((6, 6))
    T[:3, :3] = t
    T[3:, 3:] = t
    return T


def stiffness(xy, mat, real):
    """6x6 global stiffness, DOF order [UXi, UYi, ROTZi, UXj, UYj, ROTZj]."""
    L, c, s = _geometry(xy)
    E, A, I, _ = _properties(mat, real)
    T = transformation(c, s)
    return T.T @ local_stiffness(L, E, A, I) @ T


# ------------------------------------------------------- distributed loads
#
# A load p(x') varying linearly from p_i to p_j along the beam, split into
# an axial part px (along x') and a transverse part py (along y').
# Work-equivalent ("consistent") nodal loads, local axes, from
# f_a = integral N_a(x') p(x') dx' with the element's own shape functions:
#
#   axial      Fx_i = L (2 px_i + px_j) / 6        Fx_j = L (px_i + 2 px_j) / 6
#   transverse Fy_i = L (7 py_i + 3 py_j) / 20     Fy_j = L (3 py_i + 7 py_j) / 20
#              M_i  = L^2 (3 py_i + 2 py_j) / 60   M_j  = -L^2 (2 py_i + 3 py_j) / 60
#
# Uniform q (py_i = py_j = q):  F = qL/2 each end,  M = +-qL^2/12  (fixed-end values)

def _local_line_load(xy, mat, real, eload):
    """Total distributed load in local axes: (px_i, px_j, py_i, py_j)."""
    L, c, s = _geometry(xy)
    px_i = px_j = py_i = py_j = 0.0
    loads = list(eload.get("beam", []))
    ax, ay = eload.get("accel", (0.0, 0.0))
    rho = mat.get("DENS", 0.0)
    if (ax or ay) and rho:                         # self weight per length = -rho A acel
        A = real[0]
        loads += [("GX", -rho * A * ax, -rho * A * ax), ("GY", -rho * A * ay, -rho * A * ay)]
    for direction, qi, qj in loads:
        if direction == "LX":
            cx, cy = 1.0, 0.0
        elif direction == "LY":
            cx, cy = 0.0, 1.0
        elif direction == "GX":                    # global x onto x', y'
            cx, cy = c, -s
        else:                                      # GY
            cx, cy = s, c
        px_i += cx * qi
        px_j += cx * qj
        py_i += cy * qi
        py_j += cy * qj
    return px_i, px_j, py_i, py_j


def _local_equivalent(L, px_i, px_j, py_i, py_j):
    return np.array([
        L * (2 * px_i + px_j) / 6,
        L * (7 * py_i + 3 * py_j) / 20,
        L**2 * (3 * py_i + 2 * py_j) / 60,
        L * (px_i + 2 * px_j) / 6,
        L * (3 * py_i + 7 * py_j) / 20,
        -L**2 * (2 * py_i + 3 * py_j) / 60,
    ])


def load_vector(xy, mat, real, eload):
    """Equivalent nodal loads in GLOBAL axes: f = T^T f_local."""
    L, c, s = _geometry(xy)
    f_local = _local_equivalent(L, *_local_line_load(xy, mat, real, eload))
    return transformation(c, s).T @ f_local


def recover(xy, mat, real, u_e, eload=None):
    """End forces, moments and stresses from the global displacements.

    End forces on the element:  f' = k' T u  -  f'_equivalent
    (the equivalent loads were added to F, so they are taken back out here,
    leaving the true forces the nodes apply to the element).

    Moment along the beam (sagging +), from the free body [0, x']:
        M(x') = -M_i' + Fy_i' x' + py_i x'^2/2 + (py_j - py_i) x'^3 / (6L)
    sampled at 41 points to find the largest |M| inside the element."""
    eload = eload or {}
    L, c, s = _geometry(xy)
    E, A, I, h = _properties(mat, real)
    px_i, px_j, py_i, py_j = _local_line_load(xy, mat, real, eload)
    f = (local_stiffness(L, E, A, I) @ (transformation(c, s) @ u_e)
         - _local_equivalent(L, px_i, px_j, py_i, py_j))

    N_i, N_j = -f[0], f[3]
    M_i, M_j = -f[2], f[5]
    x = np.linspace(0.0, L, 41)
    M = -f[2] + f[1] * x + py_i * x**2 / 2 + (py_j - py_i) * x**3 / (6 * L)
    k = int(np.argmax(np.abs(M)))
    N = N_i if abs(N_i) >= abs(N_j) else N_j
    out = {
        "length": L,
        "local_end_forces": f,           # [Ni, Vi, Mi, Nj, Vj, Mj] on the element
        "force": N,                      # axial, + tension (larger end if it varies)
        "force_i": N_i,
        "force_j": N_j,
        "shear_i": f[1],
        "shear_j": -f[4],
        "moment_i": M_i,
        "moment_j": M_j,
        "moment_max": M[k],              # largest |M| anywhere in the element
        "x_moment_max": x[k],            # where it is, from node i
        "stress_axial": N / A,
    }
    if h is not None:
        cfib = h / 2
        out["stress_bend_i"] = M_i * cfib / I
        out["stress_bend_j"] = M_j * cfib / I
        out["stress"] = abs(N / A) + abs(M[k]) * cfib / I
    else:
        out["stress"] = N / A            # only axial stress known without HEIGHT
    return out


def deformed_points(xy, u_e, scale, npts=15):
    """Points along the deformed beam for plotting, using the element's own
    shape functions: linear for axial u', cubic Hermite for transverse v'."""
    L, c, s = _geometry(xy)
    ui, vi, ti, uj, vj, tj = transformation(c, s) @ np.asarray(u_e)
    xi = np.linspace(0.0, 1.0, npts)
    u = (1 - xi) * ui + xi * uj
    v = ((1 - 3 * xi**2 + 2 * xi**3) * vi + (xi - 2 * xi**2 + xi**3) * L * ti
         + (3 * xi**2 - 2 * xi**3) * vj + (-xi**2 + xi**3) * L * tj)
    along = xi * L + scale * u            # position along x'
    across = scale * v                    # position along y'
    x0, y0 = xy[0]
    return np.column_stack([x0 + along * c - across * s, y0 + along * s + across * c])

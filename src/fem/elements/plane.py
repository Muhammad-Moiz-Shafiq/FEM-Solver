"""
plane.py - shared by the plane stress elements (CST, Q4). Not an element.

Plane stress (thin plate, loads in its plane, sigma_z = 0):

    {sx, sy, txy} = D {ex, ey, gxy}

              E      [ 1   nu      0      ]
    D  =  -------- * [ nu  1       0      ]
          1 - nu^2   [ 0   0   (1 - nu)/2 ]

gxy is the engineering shear strain (= 2 * tensor shear strain).

Real constants for plane elements:   R,id,THK      (plate thickness t)
Material:                            MP,EX  and  MP,PRXY  (both required)
"""

import numpy as np


def properties(mat, real, name):
    """E, nu, t with clear messages when something is missing."""
    if "EX" not in mat:
        raise ValueError(f"{name} needs EX (Young's modulus). Use MP,EX,mat,value.")
    if "PRXY" not in mat:
        raise ValueError(f"{name} needs PRXY (Poisson's ratio). Use MP,PRXY,mat,value.")
    if len(real) < 1 or real[0] <= 0:
        raise ValueError(f"{name} needs a thickness. Use R,id,THK.")
    nu = mat["PRXY"]
    if not -1.0 < nu < 0.5:
        raise ValueError(f"PRXY = {nu} is outside -1 < nu < 0.5.")
    return mat["EX"], nu, real[0]


def d_matrix(E, nu):
    """Plane stress material matrix D (3x3)."""
    return E / (1 - nu**2) * np.array([
        [1.0, nu, 0.0],
        [nu, 1.0, 0.0],
        [0.0, 0.0, (1 - nu) / 2],
    ])


def derived(sx, sy, sxy):
    """Principal stresses s1 >= s2 and von Mises (plane stress, sz = 0)."""
    centre = (sx + sy) / 2
    radius = np.hypot((sx - sy) / 2, sxy)
    s1, s2 = centre + radius, centre - radius
    seqv = np.sqrt(s1**2 - s1 * s2 + s2**2)
    return s1, s2, seqv


def stress_result(stress_centre, nodal_stress, strain_centre):
    """Results dict shared by CST and Q4.
    stress_centre : (sx, sy, sxy) at the centroid
    nodal_stress  : (nnodes, 3) element's own stresses at its corners
    """
    sx, sy, sxy = stress_centre
    s1, s2, seqv = derived(sx, sy, sxy)
    return {
        "sx": sx, "sy": sy, "sxy": sxy,
        "s1": s1, "s2": s2, "seqv": seqv,
        "strain": tuple(strain_centre),          # (ex, ey, gxy) at the centroid
        "nodal": np.asarray(nodal_stress),       # used for nodal averaging
        "stress": seqv,                          # what PLSTRESS shows by default
    }


def edge_and_gravity_loads(xy, edges, eload, t, rho, node_weights):
    """Equivalent nodal forces (global, [Fx1, Fy1, Fx2, Fy2, ...]) for
    edge pressure and gravity on a plane element.

    Edge pressure p on edge a->b (nodes counter-clockwise, so the outward
    normal is n = (dy, -dx)/Le). Total force on the edge = -p t Le n
    (+p pushes inward); a straight edge with linear shape functions takes
    half at each end node.

    Gravity: body force per volume b = -rho * acel. Node a gets
    b * t * integral(N_a dA) = b * t * node_weights[a]."""
    f = np.zeros(2 * len(xy))
    for k, p in eload.get("pressure", {}).items():
        a, b = edges[k]
        dx, dy = xy[b] - xy[a]
        force = -p * t * np.array([dy, -dx])          # = -p t Le n
        f[2 * a:2 * a + 2] += force / 2
        f[2 * b:2 * b + 2] += force / 2
    ax, ay = eload.get("accel", (0.0, 0.0))
    if (ax or ay) and rho:
        body = -rho * np.array([ax, ay]) * t
        for a, w in enumerate(node_weights):
            f[2 * a:2 * a + 2] += body * w
    return f

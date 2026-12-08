"""
rod.py - 2-node truss (rod) element in 2D. Same as ANSYS LINK180 in a plane.

Carries axial force only. 2 DOF per node: UX, UY.

Derivation
----------
Local axis x' runs from node i to node j. Length and direction cosines:

    L = sqrt((xj-xi)^2 + (yj-yi)^2)
    c = cos(theta) = (xj-xi)/L
    s = sin(theta) = (yj-yi)/L

1) Local stiffness (axial spring of stiffness EA/L):

    [f'i]          [ 1  -1] [u'i]
    [f'j] = EA/L * [-1   1] [u'j]

2) Axial displacement from global displacements (projection on the axis):

    u'i = c*ui + s*vi ,   u'j = c*uj + s*vj

    [u'i]   [c s 0 0]   [ui vi uj vj]^T
    [u'j] = [0 0 c s] *                    ->  u' = T u

3) Global stiffness k = T^T k' T :

                [ c*c   c*s  -c*c  -c*s]
                [ c*s   s*s  -c*s  -s*s]
    k = EA/L *  [-c*c  -c*s   c*c   c*s]
                [-c*s  -s*s   c*s   s*s]

Stress recovery
---------------
    strain = (u'j - u'i)/L = (1/L) [-c -s c s] u      (= B u)
    stress = E * strain
    force  = stress * A          positive = tension, negative = compression
"""

import numpy as np

NAME = "ROD"
NNODES = 2
DOFS = ("UX", "UY")


def _geometry(xy):
    """Length L and direction cosines c, s of the rod from node i to node j."""
    dx = xy[1][0] - xy[0][0]
    dy = xy[1][1] - xy[0][1]
    L = np.hypot(dx, dy)
    if L == 0.0:
        raise ValueError("ROD has zero length (both nodes at the same point).")
    return L, dx / L, dy / L


def _properties(mat, real):
    """Young's modulus E (from MP,EX) and area A (first real constant)."""
    if "EX" not in mat:
        raise ValueError("ROD needs EX (Young's modulus). Use MP,EX,mat,value.")
    if len(real) < 1:
        raise ValueError("ROD needs an area. Use R,id,AREA.")
    return mat["EX"], real[0]


def stiffness(xy, mat, real):
    """4x4 global stiffness matrix, DOF order [UXi, UYi, UXj, UYj]."""
    L, c, s = _geometry(xy)
    E, A = _properties(mat, real)
    return (E * A / L) * np.array([
        [ c * c,  c * s, -c * c, -c * s],
        [ c * s,  s * s, -c * s, -s * s],
        [-c * c, -c * s,  c * c,  c * s],
        [-c * s, -s * s,  c * s,  s * s],
    ])


def load_vector(xy, mat, real, eload):
    """Gravity only: the rod's weight rho*A*L, half to each node (a rod
    cannot carry load between its nodes in bending)."""
    ax, ay = eload.get("accel", (0.0, 0.0))
    rho = mat.get("DENS", 0.0)
    if not (ax or ay) or not rho:
        return np.zeros(4)
    L, _, _ = _geometry(xy)
    _, A = _properties(mat, real)
    half = -rho * A * L / 2 * np.array([ax, ay])
    return np.concatenate([half, half])


def recover(xy, mat, real, u_e, eload=None):
    """Axial strain, stress and force from the element's global displacements."""
    L, c, s = _geometry(xy)
    E, A = _properties(mat, real)
    B = np.array([-c, -s, c, s]) / L
    strain = float(B @ u_e)
    stress = E * strain
    return {
        "length": L,
        "strain": strain,
        "stress": stress,
        "force": stress * A,   # + tension, - compression
    }


def deformed_points(xy, u_e, scale, npts=2):
    """Points of the deformed rod for plotting (a rod stays straight)."""
    d = scale * np.asarray(u_e).reshape(2, 2)
    return np.asarray(xy, dtype=float) + d

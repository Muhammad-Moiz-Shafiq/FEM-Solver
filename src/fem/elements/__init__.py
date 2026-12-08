"""
Element library.

Every element file is pure math: it knows nothing about the Model, the
solver or the prompt. Each one provides:

    NAME      "ROD", "BEAM", ...
    NNODES    number of nodes
    DOFS      DOFs used at each node, e.g. ("UX", "UY")

    stiffness(xy, mat, real) -> k
        xy   : (NNODES, 2) array of node coordinates
        mat  : dict of material properties, e.g. {"EX": 70e9}
        real : tuple of real constants, e.g. (A,)
        k    : element stiffness matrix in GLOBAL x-y axes, size
               (NNODES*len(DOFS)) square, rows ordered
               node1 DOFS, node2 DOFS, ...

    recover(xy, mat, real, u_e) -> dict
        u_e  : element displacement vector in GLOBAL axes, same order as k
        returns element results (strain, stress, force ...)
        must include "stress" (default value shown by PLSTRESS).
        Line elements add "force" (axial, + tension); plane elements add
        "sx", "sy", "sxy", "seqv" and "nodal" (corner stresses, for averaging)

    deformed_points(xy, u_e, scale) -> (npts, 2) array
        points of the deformed element for PLDISP, displacements * scale

To add an element: write the file, then add it to LIBRARY below.
"""

from fem.elements import beam, cst, q4, rod

LIBRARY = {
    rod.NAME: rod,
    beam.NAME: beam,
    cst.NAME: cst,
    q4.NAME: q4,
}

# Line elements report axial force / moments; plane elements report sx, sy, sxy.
LINE_ELEMENTS = {"ROD", "BEAM"}
PLANE_ELEMENTS = {"CST", "Q4"}

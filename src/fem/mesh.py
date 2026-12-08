"""
mesh.py - simple structured meshing. Writes nodes and elements into the
model through the same n() / e() calls the commands use.

RECTMESH,x1,x2,y1,y2,nx,ny  ->  rect_mesh(model, x1, x2, y1, y2, nx, ny)

    nx x ny cells over the rectangle, using the active TYPE / MAT / REAL:
      Q4   one quad per cell
      CST  two triangles per cell (diagonal from lower-left to upper-right)

    Nodes that already exist at a grid point are reused, so two rectangles
    that touch share their edge nodes and are joined (e.g. an L-shape).
"""

import numpy as np


def _find_or_make_node(model, x, y, lookup, tol):
    key = (round(x / tol), round(y / tol))
    for dx in (-1, 0, 1):                          # neighbouring keys catch round-off
        for dy in (-1, 0, 1):
            nid = lookup.get((key[0] + dx, key[1] + dy))
            if nid is not None:
                return nid, False
    nid = max(model.nodes, default=0) + 1
    model.n(nid, x, y)
    lookup[key] = nid
    return nid, True


def rect_mesh(model, x1, x2, y1, y2, nx, ny):
    """Mesh a rectangle; returns (number of new nodes, list of new element ids)."""
    nx, ny = int(nx), int(ny)
    if nx < 1 or ny < 1:
        raise ValueError("nx and ny must be at least 1.")
    if x1 == x2 or y1 == y2:
        raise ValueError("The rectangle has zero width or height.")
    x1, x2 = sorted((x1, x2))
    y1, y2 = sorted((y1, y2))

    type_id = model.active["TYPE"]
    if type_id not in model.element_types:
        raise ValueError(f"Element type {type_id} is not defined (use ET first).")
    name = model.element_types[type_id]
    if name not in ("Q4", "CST"):
        raise ValueError(f"RECTMESH makes Q4 or CST elements; active TYPE is {name}.")

    tol = 1e-9 * max(x2 - x1, y2 - y1, *(abs(c) for xy in model.nodes.values() for c in xy))
    lookup = {(round(x / tol), round(y / tol)): nid for nid, (x, y) in model.nodes.items()}

    xs = np.linspace(x1, x2, nx + 1)
    ys = np.linspace(y1, y2, ny + 1)
    grid = np.zeros((nx + 1, ny + 1), dtype=int)
    new_nodes = 0
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            grid[i, j], created = _find_or_make_node(model, x, y, lookup, tol)
            new_nodes += created

    elems = []
    for i in range(nx):
        for j in range(ny):
            a, b, c, d = grid[i, j], grid[i + 1, j], grid[i + 1, j + 1], grid[i, j + 1]
            if name == "Q4":
                elems.append(model.e(a, b, c, d))          # counter-clockwise
            else:
                elems.append(model.e(a, b, c))
                elems.append(model.e(a, c, d))
    return new_nodes, elems

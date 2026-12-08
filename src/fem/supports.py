"""
supports.py - named supports, as drawn in statics / mechanics of materials.

A support is just a set of blocked DOFs. Every blocked DOF gives one
reaction (a force for UX / UY, a moment for ROTZ):

  type      blocks            reactions    picture / use
  --------  ----------------  -----------  -------------------------------------------
  FIXED     UX, UY, ROTZ      Rx, Ry, M    built-in wall, cantilever root, clamped
  PIN       UX, UY            Rx, Ry       hinge: cannot move, free to rotate
  ROLLER    UY                Ry           on a horizontal floor: slides in x, rotates
  ROLLERX   UY                Ry           same as ROLLER (moves along x)
  ROLLERY   UX                Rx           against a vertical wall: slides in y
  SLIDERX   UY, ROTZ          Ry, M        guided / sliding clamp moving along x
  SLIDERY   UX, ROTZ          Rx, M        guided / sliding clamp moving along y
  INCLINED  normal to surface  R normal     roller on a slope at 'angle' deg from x:
                                           slides along the slope, one reaction
                                           perpendicular to it (SUPPORT,n,INCLINED,30)
  SPRING    nothing (elastic) k * u        elastic support / foundation:
                                           SUPPORT,n,SPRING,UY,k  -> reaction = -k*u
  FREE      removes all of the above at the node

Counting reactions (2D): a body needs at least 3 independent reactions
(not all parallel, not all through one point) to stop rigid-body motion.
  simply supported beam = PIN + ROLLER       -> 3 reactions, statically determinate
  cantilever            = FIXED              -> 3 reactions, determinate
  propped cantilever    = FIXED + ROLLER     -> 4 reactions, 1x indeterminate
  fixed-fixed beam      = FIXED + FIXED      -> 6 reactions, 3x indeterminate
FEM solves indeterminate structures just as easily; too FEW reactions makes
K singular and SOLVE stops with "mechanism".

A ROD node has no rotation DOF, so the ROTZ part of FIXED/SLIDER is ignored
there (FIXED acts like PIN on a truss joint).
"""

from fem.model import DOF_LABELS

SUPPORT_TYPES = {
    #  name       blocked DOFs              reactions        description
    "FIXED":    (("UX", "UY", "ROTZ"), "Rx, Ry, M", "clamped / built-in (cantilever root)"),
    "PIN":      (("UX", "UY"),         "Rx, Ry",    "hinge: no translation, free rotation"),
    "ROLLER":   (("UY",),              "Ry",        "on horizontal surface, slides along x"),
    "ROLLERX":  (("UY",),              "Ry",        "same as ROLLER"),
    "ROLLERY":  (("UX",),              "Rx",        "on vertical surface, slides along y"),
    "SLIDERX":  (("UY", "ROTZ"),       "Ry, M",     "guided clamp, slides along x, no rotation"),
    "SLIDERY":  (("UX", "ROTZ"),       "Rx, M",     "guided clamp, slides along y, no rotation"),
    "INCLINED": ((),                   "R normal",  "roller on a slope: SUPPORT,n,INCLINED,angle"),
    "SPRING":   ((),                   "-k u",      "elastic: SUPPORT,n,SPRING,UX|UY|ROTZ,k"),
    "FREE":     ((),                   "none",      "remove every support at the node"),
}


def apply_support(model, node_id, kind, *extra):
    """Put support 'kind' on one node. Replaces whatever support the node
    had before (except SPRING, which adds a spring on one DOF).
    Returns a short text describing what was done."""
    kind = kind.upper()
    if kind not in SUPPORT_TYPES:
        raise ValueError(f"Unknown support '{kind}'. Types: {', '.join(SUPPORT_TYPES)}")
    node_id = int(node_id)
    if node_id not in model.nodes:
        raise ValueError(f"Node {node_id} does not exist.")

    if kind == "SPRING":
        if len(extra) < 2:
            raise ValueError("SPRING needs a DOF and a stiffness: SUPPORT,n,SPRING,UY,k")
        label = str(extra[0]).upper()
        model.spring(node_id, label, float(extra[1]))
        return f"spring on {label}, k = {float(extra[1]):g}"

    # every other type replaces the node's rigid supports
    for label in DOF_LABELS:
        model.constraints.pop((node_id, label), None)
    model.inclined.pop(node_id, None)
    if kind == "FREE":
        for label in DOF_LABELS:
            model.springs.pop((node_id, label), None)
        model.results = None
        return "all supports removed"

    if kind == "INCLINED":
        angle = float(extra[0]) if extra and extra[0] not in ("", None) else 0.0
        model.inclined_roller(node_id, angle)
        return f"roller on a {angle:g} deg surface (reaction normal to it)"

    blocked, reactions, _ = SUPPORT_TYPES[kind]
    for label in blocked:
        model.d(node_id, label, 0.0)
    return f"blocks {', '.join(blocked)} -> reactions {reactions}"


def support_name(model, node_id):
    """Name the support at a node from its blocked DOFs (for plots/lists)."""
    if node_id in model.inclined:
        return "INCLINED"
    blocked = {lab for (n, lab) in model.constraints if n == node_id}
    for name, (dofs, _, _) in SUPPORT_TYPES.items():
        if dofs and set(dofs) == blocked:
            return name if name != "ROLLERX" else "ROLLER"
    if blocked:
        return "+".join(sorted(blocked))        # some other combination of D's
    if any(n == node_id for (n, _) in model.springs):
        return "SPRING"
    return None

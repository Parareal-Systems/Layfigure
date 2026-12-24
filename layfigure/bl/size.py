"""How big the figure is, and how motion changes with size.

A giant does not move like a person filmed up close: strides grow with body size, but speed
only with its square root (big bodies swing their legs slower, under the same gravity), so a
giant takes long, slow strides and a small figure quick, short ones. The same square root
makes getting up, sitting down and breathing slower for a big figure. Lip sync, emotion and
the eyes do not change with size (they move the face relative to itself).

``factor(arm)`` is the figure's standing height over 1.70 m: its shape (morphs), its bone
scaling and the object's own scale all count, its current pose does not.
"""
import math

import bpy

NORMAL_HEIGHT = 1.70          # m: the size the motion settings are written for


def standing_height(arm):
    """Height of the figure standing in its rest pose, in metres (world scale)."""
    from . import pose as _pose, runtime
    body = runtime.base_mesh(arm)
    if body is None:
        b = arm.data.bones.get("head")
        return (b.tail_local.z if b else 1.6) * arm.matrix_world.to_scale().z
    held = _pose.capture(arm)
    subs = [(m, m.show_viewport) for m in body.modifiers if m.type == "SUBSURF" or m.name.startswith("Layfigure ")]
    try:
        _pose.rest(arm)                                   # rotations off; bone scaling stays
        for m, _on in subs:
            m.show_viewport = False
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        ev = body.evaluated_get(dg)
        me = ev.to_mesh()
        mw = body.matrix_world
        zs = [(mw @ v.co).z for v in me.vertices]
        ev.to_mesh_clear()
        return max(zs) - min(zs) if zs else NORMAL_HEIGHT
    finally:
        for m, on in subs:
            m.show_viewport = on
        _pose.restore(arm, held)
        bpy.context.view_layer.update()


def factor(arm):
    """Size relative to a 1.70 m person (cached on the figure until its shape or scale changes)."""
    key = (round(arm.matrix_world.to_scale().z, 4), arm.layfigure.rig_pending, len([m for m in arm.layfigure.morphs if m.raw]),
           round(sum(m.raw for m in arm.layfigure.morphs if m.raw), 4))
    cached = arm.get("layfigure_size")
    if cached is not None and list(cached.get("key", [])) == [str(x) for x in key]:
        return float(cached["factor"])
    h = standing_height(arm)
    f = max(0.05, h / NORMAL_HEIGHT)
    arm["layfigure_size"] = {"key": [str(x) for x in key], "factor": f, "height": h}
    return f


def slower(arm):
    """Time scale for movements: big figures move slower, by the square root of their size."""
    return math.sqrt(factor(arm))


def voice_effect(arm):
    """A voice effect of the speech server that fits the figure's size, or ''."""
    f = factor(arm)
    if f >= 1.6:
        return "giant"
    if f >= 1.25:
        return "bigger"
    if f <= 0.6:
        return "tiny"
    if f <= 0.8:
        return "smaller"
    return ""


def set_height(arm, metres):
    """Scale the figure (its object, uniformly) to stand ``metres`` tall."""
    now = standing_height(arm)
    if now <= 0:
        return 1.0
    k = metres / now
    arm.scale = [c * k for c in arm.scale]
    bpy.context.view_layer.update()
    arm.pop("layfigure_size", None)
    return k

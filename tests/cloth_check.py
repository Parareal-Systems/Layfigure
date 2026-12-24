"""Cloth: a fitted skirt simulates on a walking figure; pinned parts follow, the rest swings,
and it stays outside the body.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/cloth_check.py
"""
import math
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import cloth, runtime, walk  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
ctx.view_layer.objects.active = arm
bpy.ops.layfigure.load(path=os.environ.get("LAYFIGURE_TEST_GARMENT", "/People/Genesis 9/Clothing/Bardot Outfit/Bardot Skirt.duf"))
ctx.view_layer.objects.active = arm
bpy.ops.layfigure.load(path="/People/Genesis 9/Clothing/Bardot Outfit/Bardot Top.duf")    # dressed (and a second garment)
skirt = next(o for o in arm.children if o.type == "MESH" and o.layfigure_mesh.role == "FOLLOWER" and "Skirt" in o.name)
body = runtime.base_mesh(arm)
print("ITEM SETTINGS", {k: {c: v for c, v in s.items() if c in ("Dynamics Strength", "Stretch Stiffness", "Density")}
                        for k, s in cloth.item_settings(skirt).items()})
ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.marionette_build() == {"FINISHED"}
scene.frame_set(1)
pos0, _yaw = walk.facing(ctx, arm)
info = walk.walk_to(ctx, arm, pos0 + Vector((0, -1.5, 0)))
scene.frame_start, scene.frame_end = 1, info["frame_end"]
scene.frame_set(1)
t0 = time.time()
rep = cloth.setup(ctx, skirt)
print("SETUP", rep, f"{time.time() - t0:.1f} s")
pin = np.zeros(len(skirt.data.vertices))
g = skirt.vertex_groups[cloth.PIN_GROUP]
for v in skirt.data.vertices:
    for e in v.groups:
        if e.group == g.index:
            pin[v.index] = e.weight
print(f"PINS: {np.mean(pin > 0.99):.0%} held, {np.mean(pin < 0.01):.0%} free, {np.mean((pin >= 0.01) & (pin <= 0.99)):.0%} blended")
mod = skirt.modifiers[cloth.CLOTH]


def coords(obj):
    dg = ctx.evaluated_depsgraph_get()
    co, _t = cloth._world_coords(obj, dg)
    return co


def inside_share(co, tree):
    n = 0
    for p in co:
        loc, normal, _i, _d = tree.find_nearest(p)
        if loc is not None and (Vector(p) - loc).dot(normal) < -0.002:
            n += 1
    return n / len(co)


subsurf = [m for m in skirt.modifiers if m.type == "SUBSURF"]
for m in subsurf:
    m.show_viewport = False
# the plain skinned skirt to compare with: a copy without the cloth (toggling the cloth itself
# would throw away its simulation cache)
ref = skirt.copy()
ref.modifiers.remove(ref.modifiers[cloth.CLOTH])
ref.modifiers.remove(ref.modifiers[cloth.OUTSIDE])
ref.pop("layfigure_cloth", None)
skirt.users_collection[0].objects.link(ref)
worst_pin, worst_free, clip_sim, clip_skin = 0.0, 0.0, 0.0, 0.0
t0 = time.time()
for f in range(1, info["frame_end"] + 1):
    scene.frame_set(f)
    if f % 8 and f != info["frame_end"]:
        continue
    sim = coords(skirt)
    skin = coords(ref)
    d = np.linalg.norm(sim - skin, axis=1)
    worst_pin = max(worst_pin, float(d[pin > 0.99].max()))
    worst_free = max(worst_free, float(d[pin < 0.01].max()))
    tree = cloth._body_tree(ctx, body)
    moving = np.ones(len(pin), bool)       # every part now: anything inside is put back on the skin
    clip_sim = max(clip_sim, inside_share(sim[moving], tree))
    clip_skin = max(clip_skin, inside_share(skin[moving], tree))
    if not np.isfinite(sim).all():
        raise AssertionError(f"cloth blew up at frame {f}")
print(f"SIM {info['frame_end']} frames in {time.time() - t0:.1f} s: held parts off the skinned skirt by at most "
      f"{worst_pin * 100:.1f} cm; free parts swing up to {worst_free * 100:.1f} cm; "
      f"inside the body (simulated parts): cloth {clip_sim:.1%} of vertices vs plain skinned skirt {clip_skin:.1%}")
assert worst_pin < 0.02 and 0.01 < worst_free < 0.5 and clip_sim <= max(0.005, clip_skin)
print("CLOTH OK")

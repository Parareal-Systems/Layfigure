"""Cloth layers and painted pins.

* Shorts (skinned) under a Bardot skirt (cloth) under the G9 base shirt (cloth), legs swinging: the order is worked
  out, each garment collides with the ones under it (no dependency cycle), and the shirt stays out of the skirt and
  the skirt out of the shorts far better than with Collide with Clothes off; nothing goes into the body.
* Feeling God Clothes (a dForce item with a painted influence map): held where its maker painted it to follow the
  body, free where painted to simulate, and the simulation stays calm.
* A figure copy collides with its own clothes; the collections are kept in the saved file.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/cloth_layers_check.py
"""
import math
import os
import sys
import tempfile
import time

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import cloth, duplicate, runtime  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

FRAMES = 40
C = "/People/Genesis 9/Clothing/"
layfigure.register()
ctx, scene = bpy.context, bpy.context.scene
bpy.ops.layfigure.scan()
ctx.window_manager.layfigure.auto_skin = False


def figure(*items):
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
    arm = figure_of(ctx.active_object)
    out = []
    for rel in items:
        ctx.view_layer.objects.active = arm
        before = set(bpy.data.objects)
        assert bpy.ops.layfigure.load(path=rel) == {"FINISHED"}, rel
        out.append(next(o for o in bpy.data.objects if o not in before and o.type == "MESH"))
    for o in [runtime.base_mesh(arm)] + out:
        for m in o.modifiers:
            if m.type == "SUBSURF":
                m.show_viewport = False
    return arm, out


def swing(arm):
    """Legs swinging forward and back, a little bend at the waist."""
    pb = arm.pose.bones
    for n in ("l_thigh", "r_thigh", "spine1"):
        pb[n].rotation_mode = "XYZ"
    ctx.view_layer.update()
    y0 = (arm.matrix_world @ pb["l_shin"].head).y
    pb["l_thigh"].rotation_euler.x = 0.5
    ctx.view_layer.update()
    fwd = 1.0 if (arm.matrix_world @ pb["l_shin"].head).y < y0 else -1.0
    pb["l_thigh"].rotation_euler.x = 0.0
    for f, (lt, rt, sp) in {1: (0, 0, 0), 6: (0, 0, 0), 18: (50, -20, 10), 30: (-20, 50, 0), 40: (0, 0, 0)}.items():
        pb["l_thigh"].rotation_euler.x = fwd * math.radians(lt)
        pb["r_thigh"].rotation_euler.x = fwd * math.radians(rt)
        pb["spine1"].rotation_euler.x = fwd * math.radians(sp)
        for n in ("l_thigh", "r_thigh", "spine1"):
            pb[n].keyframe_insert("rotation_euler", frame=f)
    scene.frame_start, scene.frame_end = 1, FRAMES
    scene.frame_set(1)


def tree(co, tris):
    return BVHTree.FromPolygons([tuple(c) for c in co], tris, all_triangles=True)


def inside(outer, inner, body):
    """Vertices of ``outer`` under ``inner`` (along the skin's normal, more than 1 mm), and inside the body."""
    dg = ctx.evaluated_depsgraph_get()
    bco, btris = cloth._world_coords(body, dg)
    ico, itris = cloth._world_coords(inner, dg)
    oco, _t = cloth._world_coords(outer, dg)
    loc, nor, h = cloth._frames(tree(bco, btris), oco)
    hi = cloth._heights(tree(ico, itris), loc, nor, h)
    return int((np.isfinite(hi) & (hi - h > 0.001)).sum()), int((np.isfinite(h) & (h < -0.002)).sum())


def pins(o):
    w = np.zeros(len(o.data.vertices))
    gi = o.vertex_groups[cloth.PIN_GROUP].index
    for v in o.data.vertices:
        for e in v.groups:
            if e.group == gi:
                w[v.index] = e.weight
    return w


def run(arm, pairs, body):
    """Mean over the frames (after the first few) of each pair's vertices inside, the most in the body, ms a frame."""
    got = {k: [] for k in pairs}
    in_body, t = 0, 0.0
    for f in range(1, FRAMES + 1):
        t0 = time.time()
        scene.frame_set(f)
        t += time.time() - t0 if f > 1 else 0.0
        if f % 4 or f < 8:
            continue
        for k, (outer, inner) in pairs.items():
            n, b = inside(outer, inner, body)
            got[k].append(n)
            in_body = max(in_body, b)
    return {k: round(float(np.mean(v)), 1) for k, v in got.items()}, in_body, round(t / (FRAMES - 1) * 1000)


# -- three layers
arm, (shorts, skirt, shirt) = figure(C + "Daz Originals/Base Clothing/G9 Base Shorts.duf", C + "Bardot Outfit/Bardot Skirt.duf",
                                    C + "Daz Originals/Base Clothing/G9 Base Shirt.duf")
body = runtime.base_mesh(arm)
swing(arm)
cloth.setup(ctx, skirt)
t0 = time.time()
rep = cloth.setup(ctx, shirt)
print(f"LAYERS: the shirt over {rep['over']}, unsure {rep['unsure']} ({time.time() - t0:.1f} s set-up)")
assert set(rep["over"]) == {skirt.name, shorts.name}, rep
assert [o.get("layfigure_layer") for o in (shorts, skirt, shirt)] == [0, 1, 2]
assert shorts.modifiers.get(cloth.GARMENT_COLLISION) and skirt.modifiers.get(cloth.GARMENT_COLLISION)
assert not shirt.modifiers.get(cloth.GARMENT_COLLISION), "the outermost garment collides with nothing over it"
names = [m.name for m in skirt.modifiers]
assert names.index(cloth.CLOTH) < names.index(cloth.GARMENT_COLLISION) < names.index("Subdivision"), names
col = {g: set(g.modifiers[cloth.CLOTH].collision_settings.collection.objects) for g in (skirt, shirt)}
assert col[skirt] == {body, shorts} and col[shirt] == {body, shorts, skirt}, col
pairs = {"shirt in skirt": (shirt, skirt), "skirt in shorts": (skirt, shorts)}
on, body_on, ms_on = run(arm, pairs, body)
print(f"ON:  inside {on}, in the body at most {body_on}, {ms_on} ms a frame")
for g in (shirt, skirt):
    g.layfigure_sim.collide_clothes = False                    # (the switch: works the layers out again)
assert not shorts.modifiers.get(cloth.GARMENT_COLLISION) and not skirt.modifiers.get(cloth.GARMENT_COLLISION)
assert shirt.modifiers[cloth.CLOTH].collision_settings.collection is None, "no garment collides: as before"
assert not any(m.name.startswith(cloth.OVER) for m in shirt.modifiers)
off, body_off, ms_off = run(arm, pairs, body)
print(f"OFF: inside {off}, in the body at most {body_off}, {ms_off} ms a frame")
assert on["shirt in skirt"] < 0.3 * off["shirt in skirt"] and on["skirt in shorts"] <= max(2.0, off["skirt in shorts"]), (on, off)
assert body_on <= max(5, body_off), (body_on, body_off)
for g in (shirt, skirt):
    g.layfigure_sim.collide_clothes = True

# -- a copy collides with its own clothes; the collections are saved
duplicate.repair()
for o in ctx.view_layer.objects:
    o.select_set(False)
arm.select_set(True)
ctx.view_layer.objects.active = arm
bpy.ops.object.select_grouped(type="CHILDREN_RECURSIVE", extend=True)
bpy.ops.object.duplicate()
copy = ctx.active_object
duplicate.repair()
cshirt = next(o for o in copy.children if o.get("layfigure_cloth") and "Shirt" in o.name)
mine = set(cshirt.modifiers[cloth.CLOTH].collision_settings.collection.objects)
assert all(figure_of(o) is copy for o in mine), [o.name for o in mine]
assert col[shirt] == set(shirt.modifiers[cloth.CLOTH].collision_settings.collection.objects)
path = os.path.join(tempfile.mkdtemp(prefix="lf-layers-"), "layers.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
kept = [o for o in bpy.data.objects if o.get("layfigure_cloth") and o.modifiers[cloth.CLOTH].collision_settings.collection]
assert len(kept) == 4, [o.name for o in kept]
print("COPY: collides with its own clothes; collections kept in the saved file")

# -- painted pins
FG = "/People/Genesis 9/Clothing/Blue Rabbit/Feeling God/Feeling God Clothes.duf"
ctx, scene = bpy.context, bpy.context.scene                   # (a file was opened)
bpy.ops.layfigure.scan()
ctx.window_manager.layfigure.auto_skin = False
if any(it.path == FG for it in ctx.window_manager.layfigure.content):
    arm, (fg,) = figure(FG)
    body = runtime.base_mesh(arm)
    swing(arm)
    infl, where = cloth.item_influence(fg)
    rep = cloth.setup(ctx, fg)
    w = pins(fg)
    held, free = infl < 1e-3, infl > 0.999
    print(f"PAINTED: map from {where}; painted to follow: {held.mean():.0%} of the item, {np.mean(w[held] > 0.99):.0%} "
          f"of it held; painted to simulate: {np.mean(w[free] < 0.01):.0%} of it free; mass {rep['mass_g']} g a vertex")
    assert rep["painted_pins"] and np.mean(w[held] > 0.99) > 0.97 and np.mean(w[free] < 0.01) > 0.9
    fg.layfigure_sim.item_pins = False                         # (the switch: pinned by distance instead)
    w2 = pins(fg)
    assert np.mean(w2[free] < 0.01) < np.mean(w[free] < 0.01) - 0.1, "the distance rule pins what the map frees"
    fg.layfigure_sim.item_pins = True
    dg = ctx.evaluated_depsgraph_get()
    start, _t = cloth._world_coords(fg, dg)
    steps = []
    prev = start
    for f in range(1, 25):
        scene.frame_set(f)
        co, _t = cloth._world_coords(fg, ctx.evaluated_depsgraph_get())
        steps.append(np.linalg.norm(co - prev, axis=1).max())
        prev = co
    skinned = cloth._skinned(ctx, [fg])[fg][0]             # (where the body alone takes it: the end of the run)
    off = np.linalg.norm(co - skinned, axis=1)
    print(f"PAINTED SIM: held parts {np.percentile(off[held], 95) * 1000:.1f} mm off the body's motion (p95), free "
          f"parts {np.median(off[free]) * 1000:.0f} mm (median); largest step in a frame {max(steps) * 100:.1f} cm")
    assert np.percentile(off[held], 95) < 0.005 and np.median(off[free]) > 0.01 and max(steps) < 0.15
else:
    print("PAINTED: SKIP (Feeling God Clothes not in this library)")
print("CLOTH LAYERS OK")

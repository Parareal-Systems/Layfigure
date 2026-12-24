"""Adjust Colliders and Contact Deform.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/contact_check.py
"""
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import contact, runtime  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
A = figure_of(ctx.active_object)
A.name = "Figure A"
bpy.ops.layfigure.marionette_build()
m = A.layfigure_marionette


def fit_error(seg):
    """Mean and 90th-percentile distance (cm) from the part's skin to its physics body surface."""
    s = next(x for x in m.segments if x.name == seg)
    body = bpy.data.objects[s.body]
    tree = BVHTree.FromObject(body, ctx.evaluated_depsgraph_get())
    pts, owners = contact.skin_points(ctx, A)
    from layfigure.bl import marionette
    bone = A.data.bones[s.bone]
    drive = {x[1] for x in marionette._segments(A)}
    covered = {b.name for b in marionette._descendants(bone, drive - {s.bone})}
    sel = pts[np.isin(owners, list(covered))]
    inv = body.matrix_world.inverted()
    d = np.array([tree.find_nearest(inv @ Vector(p))[3] for p in sel[::3]])
    return d.mean() * 100, np.percentile(d, 90) * 100


for seg in ("l_upperarm", "chest", "l_thigh"):
    print(f"FIT capsule  {seg:10s}: mean {fit_error(seg)[0]:.2f} cm, p90 {fit_error(seg)[1]:.2f} cm")
ctx.view_layer.objects.active = A
assert bpy.ops.layfigure.adjust_colliders(mode="SURFACE") == {"FINISHED"}
for seg in ("l_upperarm", "chest", "l_thigh"):
    print(f"FIT surface  {seg:10s}: mean {fit_error(seg)[0]:.2f} cm, p90 {fit_error(seg)[1]:.2f} cm")

# Morph the arms, then adjust: the capsule must grow with them.
arm_dial = next((x for x in A.layfigure.morphs if x.kind == "SHAPE" and not x.hidden and "arm" in x.label.lower()
                 and "size" in x.label.lower()), None) or next(x for x in A.layfigure.morphs if x.label == "Proportion Larger")
r0 = next(x for x in m.segments if x.name == "l_upperarm").radius
bpy.ops.layfigure.adjust_colliders(mode="CAPSULE")
r1 = next(x for x in m.segments if x.name == "l_upperarm").radius
arm_dial.value = arm_dial.vmax
bpy.ops.layfigure.adjust_colliders(mode="CAPSULE")
r2 = next(x for x in m.segments if x.name == "l_upperarm").radius
print(f"MORPH '{arm_dial.label}' = {arm_dial.raw}: upper arm capsule radius {r1*100:.2f} -> {r2*100:.2f} cm")
assert r2 > r1 * 1.03
arm_dial.value = 0.0
bpy.ops.layfigure.adjust_colliders(mode="SURFACE")

# Second figure pokes A's left upper arm with the fingers of its right hand.
ctx.view_layer.objects.active = A
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf", mode="NEW")
B = figure_of(ctx.active_object)
B.name = "Figure B"
B.rotation_euler = (0, 0, math.pi)
ctx.view_layer.update()
pb = B.pose.bones["r_upperarm"]
d = (pb.tail - pb.head).normalized()
q = d.rotation_difference(Vector((0.0, -1.0, -0.15)).normalized())
from mathutils import Matrix
pb.matrix = Matrix.Translation(pb.head) @ q.to_matrix().to_4x4() @ Matrix.Translation(-pb.head) @ pb.matrix
ctx.view_layer.update()
pts, owners = contact.skin_points(ctx, A)
arm_pts = pts[np.isin(owners, ["l_upperarm", "l_upperarmtwist1", "l_upperarmtwist2"])]
mid_z = np.median(arm_pts[:, 2])
band = arm_pts[np.abs(arm_pts[:, 2] - mid_z) < 0.03]
target = Vector(band[np.argmin(band[:, 1])])            # front surface of the upper arm
tip = B.matrix_world @ B.pose.bones["r_mid3"].tail
B.location += (target + Vector((0.0, 0.012, 0.0))) - tip
ctx.view_layer.update()
print("PRESS point", [round(c, 3) for c in target], "B at", [round(c, 3) for c in B.location])

body = runtime.base_mesh(A)


def evaluated():
    dg = ctx.evaluated_depsgraph_get()
    dg.update()
    ev = body.evaluated_get(dg)
    me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    ev.to_mesh_clear()
    return co.reshape(-1, 3)


ctx.view_layer.objects.active = A
assert bpy.ops.layfigure.contact() == {"FINISHED"} and A.layfigure.contact
mod = body.modifiers[contact.MODIFIER]
mod.show_viewport = False
before = evaluated()
mod.show_viewport = True
print("PRESSERS A", len(contact.presser_collection(A).objects), "B", len(contact.presser_collection(B).objects),
      "| A reads", [c.name for c in contact.contact_collection(A).children])
if os.environ.get("LAYFIGURE_DEBUG"):
    for nm in ("r_mid3", "r_index3", "r_mid2", "r_hand"):
        o = bpy.data.objects.get(f"BP Figure B {nm}")
        if o is None:
            print("DEBUG missing", nm); continue
        cs = [o.matrix_world @ Vector(c) for c in o.bound_box]
        lo = [min(c[i] for c in cs) for i in range(3)]; hi = [max(c[i] for c in cs) for i in range(3)]
        print(f"DEBUG {nm}: x {lo[0]:.3f}..{hi[0]:.3f} y {lo[1]:.3f}..{hi[1]:.3f} z {lo[2]:.3f}..{hi[2]:.3f} | verts {len(o.data.vertices)}")
    tipw = B.matrix_world @ B.pose.bones["r_mid3"].tail
    print("DEBUG mid3 tail", [round(c, 3) for c in tipw], "target", [round(c, 3) for c in target])
    tree = BVHTree.FromObject(body, ctx.evaluated_depsgraph_get())
    loc, nrm, _i, dist = tree.find_nearest(body.matrix_world.inverted() @ tipw)
    print("DEBUG tail to A skin", round(dist * 100, 2), "cm; inside:", (body.matrix_world.inverted() @ tipw - loc).dot(nrm) < 0)
after = evaluated()
disp = np.linalg.norm(after - before, axis=1)
moved = disp > 0.001
mw = np.array(body.matrix_world)
world = before @ mw[:3, :3].T + mw[:3, 3]
far = np.linalg.norm(world[moved] - np.array(target), axis=1).max() if moved.any() else 0
print(f"DENT: deepest {disp.max()*100:.2f} cm, {moved.sum()} vertices moved > 1 mm, "
      f"all within {far*100:.1f} cm of the press point")
assert 0.006 < disp.max() < 0.03 and far < 0.15 and moved.sum() > 15
print("SUBDIVIDED skin vertices", len(before))
A.layfigure.contact_softness = 0
s0 = (np.linalg.norm(evaluated() - before, axis=1) > 0.0002).sum()
A.layfigure.contact_softness = 12
s12 = (np.linalg.norm(evaluated() - before, axis=1) > 0.0002).sum()
print(f"SOFTNESS 0 -> {s0} vertices moved > 0.2 mm, 12 -> {s12}")
assert s12 > s0
A.layfigure.contact_softness = 6

# B pressed by A too: both on, no dependency cycle, still a dent.
ctx.view_layer.objects.active = B
bpy.ops.layfigure.contact()
again = np.linalg.norm(evaluated() - before, axis=1).max()
print(f"BOTH ON: A's dent {again*100:.2f} cm")
assert abs(again - disp.max()) < 0.002

out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.lens = 60
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 3
    sun.rotation_euler = (math.radians(40), 0, math.radians(-30))
    scene.collection.objects.link(sun)
    cam.location = target + Vector((0.12, -0.32, -0.05))
    dv = target - cam.location
    cam.rotation_euler = (math.atan2(math.hypot(dv.x, dv.y), -dv.z), 0, math.atan2(dv.y, dv.x) - math.pi / 2)
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.render.resolution_x, scene.render.resolution_y = 500, 400
    for tag, hide in (("contact_with_hand", False), ("contact_dent_only", True)):
        for o in [B] + list(B.children):
            o.hide_render = hide
        scene.render.filepath = os.path.join(out, tag)
        bpy.ops.render.render(write_still=True)
    print("RENDERED")
print("CONTACT OK")

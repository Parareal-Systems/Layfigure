"""Physics marionette: hold, drag, drop, keep pose.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/marionette_check.py
"""
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import marionette, runtime  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx = bpy.context
scene = ctx.scene
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path=os.environ.get("LAYFIGURE_TEST_CHARACTER", "/People/Genesis 9/Genesis 9.duf"))
arm = figure_of(ctx.active_object)
assert bpy.ops.layfigure.marionette_build() == {"FINISHED"}
m = arm.layfigure_marionette
print("BUILT", len(m.segments), "segments", len(m.joints), "joints", [c.name for c in m.controllers])
mass = {s.name: round(bpy.data.objects[s.body].rigid_body.mass, 1) for s in m.segments}
print("MASS kg", mass, "total", round(sum(mass.values()), 1))


def bone_w(name):
    ctx.view_layer.update()
    return arm.matrix_world @ arm.pose.bones[name].head


def body_verts():
    dg = ctx.evaluated_depsgraph_get()
    ev = runtime.base_mesh(arm).evaluated_get(dg)
    return [v.co.copy() for v in ev.data.vertices]


def step(n, between=None):
    for i in range(n):
        if between:
            between(i)
        scene.frame_set(scene.frame_current + 1)
    ctx.view_layer.update()


rest_hand, rest_head = bone_w("l_hand"), bone_w("head")
marionette.start(ctx, arm)
step(48)
drift_hand, drift_head = (bone_w("l_hand") - rest_hand).length, (bone_w("head") - rest_head).length
print(f"HOLD 2s: hand drift {drift_hand*100:.1f} cm, head drift {drift_head*100:.1f} cm")

# Drag the left hand controller 35 cm up and 20 cm forward over one second.
ctrl = next(c for c in m.controllers if c.name == "Left Hand")
handle = bpy.data.objects[ctrl.handle]
start_loc = handle.location.copy()
goal = start_loc + Vector((0.0, -0.20, 0.35))


def drag(i):
    t = min(1.0, (i + 1) / 24)
    handle.location = start_loc.lerp(goal, t)


step(36, drag)
err = (bone_w("l_hand") - (goal - (start_loc - rest_hand))).length
print(f"DRAG hand: moved {(bone_w('l_hand') - rest_hand).length*100:.1f} cm, {err*100:.1f} cm from where the controller points")

# Let go of the hand: it should drop.
z_before = bone_w("l_hand").z
ctrl.position = ctrl.rotation = False
step(36)
print(f"HAND OFF: hand fell {(z_before - bone_w('l_hand').z)*100:.1f} cm")

# Everything off: the figure drops onto the floor.
bpy.ops.layfigure.marionette_all(on=False)
step(96)
hip = bone_w("pelvis")
heads = [bpy.data.objects[s.body].matrix_world.translation for s in m.segments]
print(f"ALL OFF 4s: pelvis at z={hip.z*100:.1f} cm, lowest body part z={min(h.z for h in heads)*100:.1f} cm, "
      f"spread {max((h - hip).length for h in heads):.2f} m, head z={bone_w('head').z*100:.1f} cm")
assert all(math.isfinite(h.z) for h in heads) and max((h - hip).length for h in heads) < 1.5, "ragdoll exploded"
sim_verts = body_verts()
out = os.environ.get("LAYFIGURE_TEST_OUT")


def render(tag):
    if not out:
        return
    cam = scene.camera
    if cam is None:
        cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        scene.collection.objects.link(cam)
        scene.camera = cam
        sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
        sun.rotation_euler = (math.radians(50), 0, math.radians(20))
        scene.collection.objects.link(sun)
    cam.data.lens = 35
    c = arm.matrix_world @ arm.pose.bones["pelvis"].head
    cam.location = (c.x + 1.6, c.y - 3.0, max(c.z, 0.6) + 0.9)
    d = (c.x - cam.location.x, c.y - cam.location.y, c.z - cam.location.z)
    cam.rotation_euler = (math.atan2(math.hypot(d[0], d[1]), -d[2]), 0, math.atan2(d[1], d[0]) - math.pi / 2)
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x, scene.render.resolution_y = 500, 400
    scene.render.filepath = os.path.join(out, tag)
    bpy.ops.render.render(write_still=True)
    print("RENDER", scene.render.filepath + ".png")


render("marionette_dropped")
posed = marionette.stop(ctx, arm, keep=True)
kept = body_verts()
diff = max((a - b).length for a, b in zip(sim_verts, kept))
print(f"KEEP POSE: {posed} bones posed, largest vertex difference from the simulation {diff*100:.2f} cm, running={m.running}")
render("marionette_kept")

# Pose tools on the kept pose
bpy.ops.layfigure.pose_save(name="Dropped")
bpy.ops.layfigure.pose_rest()
assert (bone_w("l_hand") - rest_hand).length < 1e-3
bpy.ops.layfigure.pose_apply()
print("SAVED POSE round trip:", round((body_verts()[100] - kept[100]).length * 100, 3), "cm")
ctx.view_layer.objects.active = arm
bpy.ops.layfigure.pose_rest()
arm.pose.bones["l_upperarm"].rotation_mode = "QUATERNION"
from mathutils import Quaternion
arm.pose.bones["l_upperarm"].rotation_quaternion = Quaternion((1, 0, 0), 0.8)
lh = bone_w("l_hand")
bpy.ops.layfigure.pose_mirror()
rh = bone_w("r_hand")
print(f"MIRROR: left hand was {[round(x,3) for x in lh]}, right hand now {[round(x,3) for x in rh]}")
assert abs(rh.x + lh.x) < 0.01 and abs(rh.y - lh.y) < 0.01 and abs(rh.z - lh.z) < 0.01
assert bpy.ops.layfigure.pose_key() == {"FINISHED"}
assert bpy.ops.layfigure.marionette_remove() == {"FINISHED"}
assert not any(o.name.startswith("MB ") for o in bpy.data.objects)
print("MARIONETTE OK")

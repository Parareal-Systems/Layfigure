"""Look At: eyes follow a target (within eye limits), the head follows partway, the target can
follow another character, saved poses keep the target, and it works while physics runs.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/look_check.py
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import look, marionette, pose  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
for p in ("/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Eyes.duf",
          "/People/Genesis 9/Clothing/Bardot Outfit/Bardot Top.duf"):
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path=p)
ctx.view_layer.objects.active = arm
arm.layfigure.look_head = 0.0
assert bpy.ops.layfigure.look_toggle() == {"FINISHED"}
tgt = look.target_of(arm)
mw = arm.matrix_world
P = arm.pose.bones


def eye_error(name="l_eye"):
    """Angle (deg) between where the eye points and the direction to the target."""
    ctx.view_layer.update()
    pb = P[name]
    m = mw @ pb.matrix
    fwd = (m.to_3x3() @ Vector((0, 1, 0))).normalized()        # eye bones point forward along Y
    to = (tgt.matrix_world.translation - m.translation).normalized()
    return math.degrees(fwd.angle(to))


def head_turn():
    ctx.view_layer.update()
    return math.degrees((mw @ P["head"].matrix).to_quaternion().rotation_difference(
        (mw @ P["head"].bone.matrix_local).to_quaternion()).angle)


start = tgt.location.copy()
for label, off in (("left", Vector((0.25, 0, 0))), ("right", Vector((-0.25, 0, 0))), ("up", Vector((0, 0, 0.2))),
                   ("down", Vector((0, 0, -0.18)))):
    tgt.location = start + off
    print(f"LOOK {label}: left eye off target {eye_error('l_eye'):.1f} deg, right eye {eye_error('r_eye'):.1f} deg")
    assert eye_error("l_eye") < 3 and eye_error("r_eye") < 3
tgt.location = start + Vector((1.5, 0.5, 0))                     # far behind to the side: past the eyes' range
print(f"LOOK far to the side: eye stops {eye_error():.0f} deg short (the eye's limit), head turned {head_turn():.1f} deg")
assert eye_error() > 20
arm.layfigure.look_head = 0.6
print(f"HEAD FOLLOW 0.6: head turned {head_turn():.1f} deg, eye now {eye_error():.0f} deg short")
assert head_turn() > 10

# look at another character
tgt.location = start
bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
other = figure_of(ctx.active_object)
other.location = (0.6, -1.4, 0)
ctx.view_layer.update()
for o in ctx.view_layer.objects:
    o.select_set(False)
arm.select_set(True)
other.select_set(True)
ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.look_at_selected() == {"FINISHED"}
face = lambda: other.matrix_world @ other.pose.bones["head"].head.lerp(other.pose.bones["head"].tail, 0.9)  # noqa: E731
ctx.view_layer.update()
d0 = (tgt.matrix_world.translation - face()).length
other.location = (-0.8, -1.2, 0)
ctx.view_layer.update()
d1 = (tgt.matrix_world.translation - face()).length
print(f"LOOK AT SELECTED: target on the other character's face {d0 * 100:.1f} cm; after they move {d1 * 100:.1f} cm; eye off {eye_error():.1f} deg")
assert d0 < 0.02 and d1 < 0.02
bpy.ops.layfigure.look_free()

# eyes lead, the head follows: the other character slides across between frames 10 and 20
other.location = (0.9, -1.4, 0)
other.keyframe_insert("location", frame=10)
other.location = (-0.9, -1.4, 0)
other.keyframe_insert("location", frame=20)
scene.frame_start, scene.frame_end = 1, 45
scene.frame_set(1)
for o in ctx.view_layer.objects:
    o.select_set(False)
arm.select_set(True)
other.select_set(True)
ctx.view_layer.objects.active = arm


def head_lag():
    """Angle (deg) between where the face points and the direction to the look target."""
    ctx.view_layer.update()
    m = mw @ P["head"].matrix
    fwd = (m.to_3x3() @ Vector((0, 0, 1))).normalized()         # the head bone faces forward along Z
    to = (tgt.matrix_world.translation - m.translation).normalized()
    return math.degrees(fwd.angle(to))


def run(lead):
    arm.layfigure.look_head = 0.8
    arm.layfigure.look_lead = lead
    assert bpy.ops.layfigure.look_at_selected() == {"FINISHED"}
    eyes, heads = [], []
    for f in range(1, 46):
        scene.frame_set(f)
        eyes.append(eye_error())
        heads.append(head_lag())
    return eyes, heads


eyes_d, heads_d = run(False)
eyes_l, heads_l = run(True)
print(f"LEAD: eyes off target at most {max(eyes_l):.1f} deg; head behind the target at frame 16: {heads_l[15]:.0f} deg "
      f"with Eyes Lead (direct follow: {heads_d[15]:.0f} deg), at frame 40: {heads_l[39]:.0f} deg (direct {heads_d[39]:.0f})")
assert max(eyes_l) < 3 and heads_l[15] > heads_d[15] + 3 and abs(heads_l[39] - heads_d[39]) < 3
bpy.ops.layfigure.look_free()
other.animation_data_clear()
arm.layfigure.look_lead = False

# saved poses keep the target
tgt.location = start + Vector((0.2, 0, 0.1))
pose.save(arm, "Glance")
tgt.location = start - Vector((0.3, 0, 0))
arm.layfigure.pose_index = len(arm.layfigure.poses) - 1
ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.pose_apply() == {"FINISHED"}
print(f"POSE: target back {(tgt.location - (start + Vector((0.2, 0, 0.1)))).length * 100:.1f} cm from where it was saved")
assert (tgt.location - (start + Vector((0.2, 0, 0.1)))).length < 0.005

# while marionette physics runs, moving the target still moves the eyes
ctx.view_layer.objects.active = arm
bpy.ops.layfigure.marionette_build()
marionette.start(ctx, arm)
for i in range(10):
    scene.frame_set(scene.frame_current + 1)
tgt.location = start + Vector((-0.2, 0, 0.05))
scene.frame_set(scene.frame_current + 1)
print(f"PHYSICS: eye off target {eye_error():.1f} deg while physics runs")
assert eye_error() < 8
marionette.stop(ctx, arm, keep=False)

out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    arm.layfigure.look_head = 0.3
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); scene.collection.objects.link(cam); scene.camera = cam
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN")); sun.data.energy = 3
    scene.collection.objects.link(sun); sun.rotation_euler = (math.radians(55), 0, math.radians(20))
    scene.render.engine = "BLENDER_EEVEE"; scene.render.resolution_x = scene.render.resolution_y = 360
    other.hide_render = True
    for c in other.children:
        c.hide_render = True
    h = mw @ P["head"].head + Vector((0, 0, 0.05))
    cam.data.lens = 85; cam.location = h + Vector((0, -0.95, 0.02))
    cam.rotation_euler = (h - cam.location).to_track_quat("-Z", "Y").to_euler()
    for tag, off in (("left", Vector((0.5, 0, 0.05))), ("right", Vector((-0.5, 0, 0.05))), ("up", Vector((0.1, 0, 0.35)))):
        tgt.location = start + off
        scene.render.filepath = os.path.join(out, f"look_{tag}")
        bpy.ops.render.render(write_still=True)
print("LOOK OK")

"""Hands: shapes from Genesis 9's hand controls, and fingers gripping what they touch.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/hands_check.py
"""
import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import hands, transition  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path=os.environ.get("LAYFIGURE_TEST_CHARACTER", "/People/Genesis 9/Characters/Kat for Genesis 9.duf"))
arm = figure_of(ctx.active_object)
mw = arm.matrix_world
P = arm.pose.bones


def tip(f="index", s="l"):
    ctx.view_layer.update()
    return mw @ P[f"{s}_{f}3"].tail


def palm():
    ctx.view_layer.update()
    return mw @ P["l_hand"].head


open_d = (tip() - palm()).length
assert bpy.ops.layfigure.hand_shape(shape="FIST") == {"FINISHED"}
fist_d = (tip() - palm()).length
print(f"FIST: index tip to wrist {open_d * 100:.1f} cm open -> {fist_d * 100:.1f} cm")
assert fist_d < open_d - 0.03
# which way the fingers close (toward the palm): from the open tip to the fist tip
fist_tip = tip()
bpy.ops.layfigure.hand_shape(shape="OPEN")
open_tip = tip()
mid = (mw @ P["l_index1"].head).lerp(mw @ P["l_index1"].tail, 0.4)      # near the finger roots
across = ((mw @ P["l_index1"].head) - (mw @ P["l_pinky1"].head)).normalized()
along = ((mw @ P["l_index3"].tail) - (mw @ P["l_index1"].head)).normalized()
inward = (fist_tip - open_tip)
inward = (inward - along * inward.dot(along)).normalized()

# a bar across the inside of the fingers, near their roots: the hand closes round it
r = 0.018
bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=0.2, vertices=24)
bar = ctx.active_object
z = across
x = along.cross(z).normalized() if along.cross(z).length > 1e-6 else Vector((1, 0, 0))
y = z.cross(x)
bar.matrix_world = Matrix.Translation(mid + inward * (r + 0.009)) @ Matrix((x, y, z)).transposed().to_4x4()
ctx.view_layer.objects.active = arm
arm.select_set(True)
def tips():
    return sum((tip(f) - palm()).length for f in ("index", "mid", "ring", "pinky")) / 4


before = tips()
t0 = tip()
assert bpy.ops.layfigure.grip() == {"FINISHED"}
after = tips()
assert (tip() - t0).dot(inward) > 0, "the fingers bent away from the bar"
bends = {f: round(math.degrees(P[f"l_{f}2"].rotation_quaternion.angle), 1) for f in ("index", "mid", "ring", "pinky")}
print(f"GRIP on a bar: fingertips to wrist (mean) {before * 100:.1f} -> {after * 100:.1f} cm, middle joints turned {bends} deg")
assert after < before - 0.015

# nothing sinks into the bar, and each finger ends up touching it
for f in ("index", "mid", "ring", "pinky"):
    gaps = []
    for i, bone in enumerate((f"l_{f}1", f"l_{f}2", f"l_{f}3")):
        for s in hands.SPOTS:
            p = bar.matrix_world.inverted() @ (mw @ P[bone].head).lerp(mw @ P[bone].tail, s)
            if abs(p.z) < 0.1:
                gaps.append(math.hypot(p.x, p.y) - r - hands.THICK["finger"][i])
    print(f"   {f}: skin to bar, nearest {min(gaps) * 1000:+.1f} mm; joints touching {sum(g < 0.003 for g in gaps)} spots")
    assert -0.006 < min(gaps) < 0.003, (f, gaps)

# tip-only contact presses (opens) instead of curling
bpy.data.objects.remove(bar)
bpy.ops.layfigure.hand_shape(shape="OPEN")
bpy.ops.mesh.primitive_cube_add(size=0.3)
block = ctx.active_object
t = tip()
block.location = t + along * (0.15 - 0.004)                 # block face just at the fingertip
block.rotation_euler = Matrix((inward.cross(along), along, inward)).transposed().to_euler()
ctx.view_layer.objects.active = arm
t0 = tip()
bpy.ops.layfigure.grip()
toward_palm = (tip() - t0).dot(inward)
print(f"TIP CONTACT: index tip moved {toward_palm * 100:+.1f} cm toward the palm (negative: presses back, does not curl)")
assert toward_palm < 0
bpy.data.objects.remove(block)

# in a motion: sitting down puts the hands on the floor
ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.marionette_build() == {"FINISHED"}
bpy.ops.layfigure.hand_shape(shape="OPEN")
scene.frame_set(1)
info = transition.change_posture(ctx, arm, "SIT")
keyed = [fc for fc in __import__("layfigure.bl.speech", fromlist=["x"])._fcurves(arm.animation_data.action)
         if 'l_index2' in fc.data_path]
print(f"SIT: {info['frames']} frames, finger contacts over the move {info['finger_contacts']}, l_index2 keyed: {bool(keyed)}")
assert info["finger_contacts"] > 0 and keyed
out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); scene.collection.objects.link(cam); scene.camera = cam
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN")); sun.data.energy = 3; scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(40), 0, math.radians(30))
    scene.render.engine = "BLENDER_EEVEE"; scene.render.resolution_x, scene.render.resolution_y = 360, 300
    scene.frame_set(info["frame_end"])
    h = mw @ P["l_hand"].head
    cam.data.lens = 50
    cam.location = h + Vector((0.45, -0.35, 0.25))
    cam.rotation_euler = (h - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = os.path.join(out, "hands_sit")
    bpy.ops.render.render(write_still=True)
print("HANDS OK")

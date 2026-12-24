"""Blinking and breathing: natural blink count and length (more while talking), a breathing
rhythm, layered on top without changing speech or an unkeyed pose; removable. Needs a Parley voice server.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/life_check.py
"""
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Quaternion, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import life  # noqa: E402
from layfigure.bl.common import figure_of, meshes_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
scene.frame_start, scene.frame_end = 1, 240                       # 10 s
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
for p in ("/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Eyes.duf",
          "/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Mouth.duf",
          "/People/Genesis 9/Clothing/Bardot Outfit/Bardot Top.duf"):
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path=p)
ctx.view_layer.objects.active = arm
body = next(m for m in meshes_of(arm) if m.layfigure_mesh.role == "BASE")
P = arm.pose.bones

# a hand-posed (unkeyed) spine, and a spoken line from 4 s
P["spine2"].rotation_mode = "QUATERNION"
P["spine2"].rotation_quaternion = Quaternion((1, 0, 0), math.radians(12))
ui = ctx.window_manager.layfigure
ui.speech_text = "So that is the plan. We wait for them here, and then, when the lights go out, we move."
ui.speech_emotion = "NONE"
scene.frame_set(96)
assert bpy.ops.layfigure.speak() == {"FINISHED"}
clip = json.loads(arm["layfigure_speech"])[-1]
talk = range(clip["start"], clip["start"] + clip["frames"])


def sample():
    out = {"blink": [], "lid": [], "breath": [], "jaw": [], "spine2": [], "mouth": []}
    kb = body.data.shape_keys.key_blocks
    mouth = next((k for k in kb if "JawOpen" in k.name or "MouthClose" in k.name), None)
    for f in range(1, 241):
        scene.frame_set(f)
        out["blink"].append(kb["facs_bs_EyeBlinkLeft"].value if "facs_bs_EyeBlinkLeft" in kb else 0.0)
        out["lid"].append(math.degrees(P["l_eyelidupper"].matrix_basis.to_quaternion().angle))
        out["breath"].append(math.degrees(P["spine4"].matrix_basis.to_quaternion().angle))
        q = P["lowerjaw"].rotation_quaternion.normalized()
        out["jaw"].append(math.degrees(2 * math.acos(min(1.0, abs(q.w)))))
        out["spine2"].append(math.degrees(P["spine2"].matrix_basis.to_quaternion().angle))
        out["mouth"].append(mouth.value if mouth else 0.0)
    return {k: np.array(v) for k, v in out.items()}


before = sample()
ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.life_apply() == {"FINISHED"}
after = sample()
closed = after["blink"] > 0.5
starts = [f for f in range(1, 240) if closed[f] and not closed[f - 1]]
lengths = []
for s in starts:
    e = s
    while e < 239 and after["blink"][e] > 0.05:
        e += 1
    b = s
    while b > 0 and after["blink"][b - 1] > 0.05:
        b -= 1
    lengths.append((e - b) / 24)
in_talk = sum(1 for s in starts if s + 1 in talk)
rest_s = (240 - len(talk)) / 24
talk_s = len(talk) / 24
print(f"BLINKS: {len(starts)} in 10 s ({in_talk} during {talk_s:.1f} s of talking = {in_talk / talk_s * 60:.0f}/min, "
      f"{len(starts) - in_talk} in {rest_s:.1f} s at rest = {(len(starts) - in_talk) / rest_s * 60:.0f}/min); each "
      f"{np.median(lengths):.2f} s; eyelid bone turns {after['lid'].max():.1f} deg when closed")
br = after["breath"]
peaks = [f for f in range(2, 239) if br[f] >= br[f - 1] and br[f] > br[f + 1] and br[f] > 0.3 * br.max()]
print(f"BREATHING: chest moves up to {br.max():.2f} deg, {len(peaks)} breaths in 10 s")
print(f"LAYERED: jaw (speech) changed by at most {np.abs(after['jaw'] - before['jaw']).max():.3f} deg, mouth shape by "
      f"{np.abs(after['mouth'] - before['mouth']).max():.4f}; hand-posed spine stays at {after['spine2'].mean():.1f} deg (was {before['spine2'].mean():.1f})")
assert 2 <= len(starts) <= 8 and 0.15 < np.median(lengths) < 0.45 and after["lid"].max() > 2
assert 1 <= len(peaks) <= 4 and br.max() > 0.2
assert np.abs(after["jaw"] - before["jaw"]).max() < 0.05 and abs(after["spine2"].mean() - 12) < 1.0
assert bpy.ops.layfigure.life_remove() == {"FINISHED"}
gone = sample()
print(f"REMOVED: blink max {gone['blink'].max():.2f}, chest {gone['breath'].max():.2f} deg, spine {gone['spine2'].mean():.1f} deg")
assert gone["blink"].max() < 0.01 and abs(gone["spine2"].mean() - 12) < 0.5
out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    bpy.ops.layfigure.life_apply()
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); scene.collection.objects.link(cam); scene.camera = cam
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN")); sun.data.energy = 3
    scene.collection.objects.link(sun); sun.rotation_euler = (math.radians(55), 0, math.radians(20))
    scene.render.engine = "BLENDER_EEVEE"; scene.render.resolution_x, scene.render.resolution_y = 360, 240
    h = arm.matrix_world @ P["head"].head + Vector((0, 0, 0.07))
    cam.data.lens = 110; cam.location = h + Vector((0, -0.9, 0))
    cam.rotation_euler = (h - cam.location).to_track_quat("-Z", "Y").to_euler()
    for tag, f in (("open", starts[0] - 4), ("closed", starts[0] + 1)):
        scene.frame_set(f)
        scene.render.filepath = os.path.join(out, f"blink_{tag}")
        bpy.ops.render.render(write_still=True)
print("LIFE OK")

"""Speech with emotion: a shouted line shows anger on the face, opens wider and sounds louder
than the same line said neutrally; the emotion eases out after the line. Needs a Parley voice server.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/emotion_check.py
"""
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import speech  # noqa: E402
from layfigure.bl.common import figure_of, meshes_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
for p in ("/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Mouth.duf",
          "/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Eyes.duf",
          "/People/Genesis 9/Clothing/Bardot Outfit/Bardot Top.duf"):
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path=p)
ctx.view_layer.objects.active = arm
ui = ctx.window_manager.layfigure
print("EMOTIONS", [i[1] for i in speech.emotion_items(arm)])
body = next(m for m in meshes_of(arm) if m.layfigure_mesh.role == "BASE")
LINE = "I told you to stop! Get out of here!"


def say(emotion, frame):
    ui.speech_text = LINE
    ui.speech_emotion = emotion
    ui.speech_emotion_strength = 1.0
    ui.speech_emotion_voice = True
    scene.frame_set(frame)
    assert bpy.ops.layfigure.speak() == {"FINISHED"}
    return json.loads(arm["layfigure_speech"])[-1]


def sample(clip, names):
    jaw = arm.pose.bones["lowerjaw"]
    out = {"jaw": [], **{n: [] for n in names}}
    for f in range(clip["start"], clip["start"] + clip["frames"] + 12):
        scene.frame_set(f)
        q = jaw.rotation_quaternion
        out["jaw"].append(math.degrees(2 * math.acos(min(1.0, abs(q.w)))))
        kb = body.data.shape_keys.key_blocks
        for n in names:
            out[n].append(kb[n].value if n in kb else 0.0)
    return {k: np.array(v) for k, v in out.items()}


calm = say("NONE", 10)
shout = say("SHOUT", calm["start"] + calm["frames"] + 24)
names = [k.name for k in body.data.shape_keys.key_blocks if any(w in k.name for w in ("BrowDown", "NoseSneer"))][:4]
a, b = sample(calm, names), sample(shout, names)
for n in names:
    peak_calm, peak_shout, after = a[n].max(), b[n].max(), b[n][-1]
    print(f"FACE {n}: neutral peak {peak_calm:.2f}, shouting peak {peak_shout:.2f}, 12 frames after the shout {after:.2f}")
print(f"JAW: neutral max {a['jaw'].max():.1f} deg, shouting max {b['jaw'].max():.1f} deg")


def loudness(clip):
    x, sr = speech.read_wav(clip["audio"])
    return float(np.sqrt(np.mean(x ** 2))), len(x) / sr


(l0, d0), (l1, d1) = loudness(calm), loudness(shout)
print(f"VOICE: neutral {d0:.2f} s, loudness {l0:.3f}; shouting {d1:.2f} s, loudness {l1:.3f}")
assert names and all(b[n].max() > 0.2 and a[n].max() < 0.1 and b[n][-1] < 0.05 for n in names)
assert l1 > l0 and d1 < d0, "the shout should be louder and faster"
assert b["jaw"].max() > a["jaw"].max()
out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); scene.collection.objects.link(cam); scene.camera = cam
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN")); sun.data.energy = 3
    scene.collection.objects.link(sun); sun.rotation_euler = (math.radians(55), 0, math.radians(20))
    scene.render.engine = "BLENDER_EEVEE"; scene.render.resolution_x = scene.render.resolution_y = 400
    h = arm.matrix_world @ arm.pose.bones["head"].head + Vector((0, 0, 0.05))
    cam.data.lens = 85; cam.location = h + Vector((-0.2, -0.9, 0.02))
    cam.rotation_euler = (h - cam.location).to_track_quat("-Z", "Y").to_euler()
    for tag, clip, s in (("neutral", calm, a), ("shouting", shout, b)):
        scene.frame_set(clip["start"] + int(np.argmax(s["jaw"])))
        scene.render.filepath = os.path.join(out, f"emotion_{tag}")
        bpy.ops.render.render(write_still=True)
print("EMOTION OK")

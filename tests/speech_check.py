"""Speech: text-to-speech from a Parley voice server, lip sync with the jaw, voice-over from a file.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TTS_URL=http://localhost:8765] [LAYFIGURE_TEST_VOICE=name] [LAYFIGURE_TEST_OUT=dir] \\
        blender -b --factory-startup --python tests/speech_check.py
"""
import math
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import speech  # noqa: E402
from layfigure.bl.common import figure_of, meshes_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
for extra in ("Genesis 9 Mouth", "Genesis 9 Eyes"):
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path=f"/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/{extra}.duf")
ctx.view_layer.objects.active = arm
print("VISEME DIALS", len(speech.viseme_dials(arm)), sorted(speech.viseme_dials(arm))[:6])

ui = ctx.window_manager.layfigure
assert bpy.ops.layfigure.speech_voices() == {"FINISHED"}
ui.speech_text = "Hello there. My name is Kat — it's 9:30, and I can talk now!"
if os.environ.get("LAYFIGURE_TEST_VOICE"):              # (else the server's default voice)
    ui.speech_voice = os.environ["LAYFIGURE_TEST_VOICE"]
scene.frame_set(10)
assert bpy.ops.layfigure.speak() == {"FINISHED"}
import json
clip = json.loads(arm["layfigure_speech"])[-1]
meta = speech.wav_metadata(clip["audio"])
print("WAV META", meta.get("source_text"), "|", meta.get("spoken_text"), "| clip spoken:", clip.get("spoken"))
print("CLIP", {k: clip[k] for k in ("start", "frames")}, os.path.basename(clip["audio"]))
se = scene.sequence_editor
strips = list((se.strips if hasattr(se, "strips") else se.sequences))
print("SOUND STRIPS", [(s.name, s.frame_start) for s in strips])

jaw = arm.pose.bones["lowerjaw"]
samples, rate = speech.read_wav(clip["audio"])
env, hop = speech.envelope(samples, rate)
fps = scene.render.fps
angles, loud = [], []
for f in range(clip["start"] - 2, clip["start"] + clip["frames"] + 2):
    scene.frame_set(f)
    q = jaw.rotation_quaternion
    angles.append(math.degrees(2 * math.acos(min(1.0, abs(q.w)))))
    t = (f - clip["start"]) / fps
    loud.append(env[min(len(env) - 1, max(0, int(t / hop)))] if 0 <= t else 0.0)
angles, loud = np.array(angles), np.array(loud)
corr = float(np.corrcoef(angles, loud)[0, 1])
print(f"JAW: max {angles.max():.1f} deg, mean while speaking {angles[loud > loud.max() * 0.2].mean():.1f}, "
      f"in silence {angles[loud < loud.max() * 0.02].mean():.1f}; correlation with loudness {corr:.2f}")
body = next(m for m in meshes_of(arm) if m.layfigure_mesh.role == "BASE")
keys = body.data.shape_keys
anim = [fc.data_path for fc in speech._fcurves(keys.animation_data.action)] if keys.animation_data and keys.animation_data.action else []
print("SHAPE KEY CURVES", len(anim), anim[:4])
assert angles.max() > 3 and corr > 0.3, "jaw does not follow the voice"
assert len(anim) > 3

out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.lens = 85
    head = arm.matrix_world @ arm.pose.bones["head"].head
    cam.location = (head.x, head.y - 0.75, head.z + 0.07)
    cam.rotation_euler = (math.radians(90), 0, 0)
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 3
    sun.rotation_euler = (math.radians(60), 0, math.radians(15))
    scene.collection.objects.link(sun)
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x, scene.render.resolution_y = 360, 360
    order = np.argsort(angles)
    picks = [int(order[0]), int(order[len(order) // 2]), int(order[-1])]
    for tag, i in zip(("closed", "mid", "open"), picks):
        scene.frame_set(clip["start"] - 2 + i)
        scene.render.filepath = os.path.join(out, f"speech_{tag}")
        bpy.ops.render.render(write_still=True)
    print("RENDERED", [clip["start"] - 2 + i for i in picks])

# Voice-over from the same file, no words: loudness only, then clear everything.
assert bpy.ops.layfigure.speech_clear() == {"FINISHED"}
scene.frame_set(10)
print("AFTER CLEAR jaw", round(math.degrees(2 * math.acos(min(1, abs(jaw.rotation_quaternion.w)))), 2), "strips",
      len(list((se.strips if hasattr(se, "strips") else se.sequences))))
ui.voiceover_text = ""
ui.voiceover_file = clip["audio"]
vmeta = json.loads(ui.voiceover_meta)
print("PICKED FILE -> words:", ui.voiceover_text, "| meta voice:", vmeta.get("voice"))
assert ui.voiceover_text == meta["source_text"] and vmeta.get("spoken_text") == meta["spoken_text"]
assert bpy.ops.layfigure.voice_over() == {"FINISHED"}
vo = json.loads(arm["layfigure_speech"])[-1]
print("VOICE-OVER words from WAV metadata:", vo.get("spoken"))
assert vo.get("spoken"), "voice-over did not pick up the spoken text from the WAV"
peak = 0.0
for f in range(10, 10 + clip["frames"]):
    scene.frame_set(f)
    peak = max(peak, math.degrees(2 * math.acos(min(1, abs(jaw.rotation_quaternion.w)))))
print(f"VOICE-OVER: jaw max {peak:.1f} deg")
assert peak > 2
print("SPEECH OK")

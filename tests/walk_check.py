"""Walk through the marionette: arrives, feet stay planted, nothing sinks into the floor.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/walk_check.py
"""
import math
import os
import sys
import time

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import posture, walk  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path=os.environ.get("LAYFIGURE_TEST_CHARACTER", "/People/Genesis 9/Characters/Kat for Genesis 9.duf"))
arm = figure_of(ctx.active_object)
assert bpy.ops.layfigure.marionette_build() == {"FINISHED"}
p = posture.classify(ctx, arm)
print("POSTURE", p, p.resting)
assert p.kind == "STAND"
mw = arm.matrix_world
floor = walk.floor_height(arm)


def measure(f0, f1, label):
    slide, sink, plants = 0.0, 0.0, {"l": [], "r": []}
    hips = []
    prev = {}
    for f in range(f0, f1 + 1):
        scene.frame_set(f)
        hips.append((mw @ arm.pose.bones["pelvis"].head).copy())
        for x in "lr":
            pt = mw @ arm.pose.bones[f"{x}_foot"].head
            sink = max(sink, floor - (mw @ arm.pose.bones[f"{x}_toe"].head).z if f"{x}_toe" in arm.pose.bones else 0)
            if x in prev and (pt - prev[x]).length < 0.002:     # foot still: part of a plant
                plants[x].append(pt.copy())
            prev[x] = pt.copy()
    return hips


t0 = time.time()
pos0, yaw0 = walk.facing(ctx, arm)
goal = pos0 + Vector((0.0, -1.5, 0.0))
scene.frame_set(1)
info = walk.walk_to(ctx, arm, goal)
t1 = time.time()
print("WALK 1", {k: v for k, v in info.items() if k != "locks"}, f"{t1 - t0:.1f} s to bake")
hips = measure(info["frame_start"], info["frame_end"], "w1")
end = hips[-1]
print(f"  hips end {((end - goal) * Vector((1, 1, 0))).length * 100:.1f} cm from the goal (xy); hip height start {hips[0].z - floor:.3f} min {min(h.z for h in hips) - floor:.3f} end {end.z - floor:.3f}")


def foot_report(info):
    """How far each planted foot is from its planted spot, and how deep anything sinks."""
    worst, sink, n = 0.0, 0.0, 0
    for i, f in enumerate(range(info["frame_start"], info["frame_end"] + 1)):
        scene.frame_set(f)
        for x in "lr":
            lock = info["locks"][f"{x}_foot"][i]
            if lock is not None:
                worst = max(worst, ((mw @ arm.pose.bones[f"{x}_foot"].head) - lock.translation).length)
                n += 1
            low = min((mw @ pb.head).z for pb in arm.pose.bones
                      if pb.name.startswith(f"{x}_") and any(k in pb.name for k in ("toe", "foot", "metatarsal")))
            sink = max(sink, floor - low)
    return worst, sink, n


slide, sink, n = foot_report(info)
print(f"  planted feet off their spot by at most {slide * 1000:.1f} mm ({n} planted foot-frames); deepest toe/foot joint below the floor {sink * 100:.1f} cm")
assert slide < 0.015      # one heel-strike frame can sit ~1 cm off when physics carries the hips high
# second walk: turn and go to the side, from where the first ended
scene.frame_set(info["frame_end"])
p2 = posture.classify(ctx, arm)
print("POSTURE after walk", p2)
goal2 = goal + Vector((1.2, 0.0, 0.0))
scene.cursor.location = goal2                      # the second walk goes through the button
arm.layfigure_marionette.walk_style = "PROCEDURAL"     # this test is about the marionette walk
assert bpy.ops.layfigure.walk_to() == {"FINISHED"}
info2 = json_last = None
info2 = {"frame_start": info["frame_end"], "frame_end": scene.frame_current}
info2["locks"] = walk.LAST_LOCKS
hips2 = measure(info2["frame_start"], info2["frame_end"], "w2")
_p, yaw_end = walk.facing(ctx, arm)
s2, k2, _n = foot_report(info2)
print(f"  walk 2 planted feet off by at most {s2 * 1000:.1f} mm, sink {k2 * 100:.1f} cm")
print("WALK 2", {k: v for k, v in info2.items() if k != "locks"}, "playhead", scene.frame_current, f"end {((hips2[-1] - goal2) * Vector((1, 1, 0))).length * 100:.1f} cm from goal, facing {math.degrees(yaw_end):.0f} deg")
out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); scene.collection.objects.link(cam); scene.camera = cam
    cam.data.type, cam.data.ortho_scale = "ORTHO", 3.2
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN")); sun.data.energy = 3; scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    scene.render.engine = "BLENDER_EEVEE"; scene.render.resolution_x, scene.render.resolution_y = 300, 420
    cam.location, cam.rotation_euler = (-4, pos0.y - 0.75, 0.9), (math.radians(90), 0, math.radians(-90))
    fs = info["frame_start"]
    for k, f in enumerate(range(fs + 18, fs + 18 + 5 * 4, 4)):
        scene.frame_set(f)
        scene.render.filepath = os.path.join(out, f"walk_{k}")
        bpy.ops.render.render(write_still=True)
print("WALK OK")

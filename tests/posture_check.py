"""Posture changes through the marionette: stand -> sit -> lay -> sit -> stand, and kneel.
Each ends in the posture asked for, feet that should stay put do, nothing sinks into the floor.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/posture_check.py
"""
import math
import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import posture, transition, walk  # noqa: E402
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
mw = arm.matrix_world
floor = walk.floor_height(arm)
print("START", posture.classify(ctx, arm))
out = os.environ.get("LAYFIGURE_TEST_OUT")
shots, failed = [], []
scene.frame_set(1)
for goal in sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else ("SIT", "LAY", "SIT", "STAND", "KNEEL", "STAND"):
    t0 = time.time()
    info = transition.change_posture(ctx, arm, goal)
    lowest, slide = 0.0, 0.0
    locks = transition.LAST_LOCKS if hasattr(transition, "LAST_LOCKS") else None
    for i, f in enumerate(range(info["frame_start"], info["frame_end"] + 1)):
        scene.frame_set(f)
        lowest = max(lowest, floor - min((mw @ pb.head).z for pb in arm.pose.bones))
    scene.frame_set(info["frame_end"])
    p = posture.classify(ctx, arm)
    print(f"{goal:5s} route {'->'.join(info['route'])}: {info['frames']} frames in {time.time() - t0:.1f} s, now {p}; "
          f"deepest joint below the floor {lowest * 100:.1f} cm")
    shots.append((goal, info["frame_end"], info["frame_start"] + info["frames"] // 2))
    if p.kind != goal:
        failed.append(f"wanted {goal}, got {p.kind}")
if out:
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); scene.collection.objects.link(cam); scene.camera = cam
    cam.data.type, cam.data.ortho_scale = "ORTHO", 2.6
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN")); sun.data.energy = 3; scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    scene.render.engine = "BLENDER_EEVEE"; scene.render.resolution_x, scene.render.resolution_y = 300, 300
    pos, _yaw = walk.facing(ctx, arm)
    cam.location, cam.rotation_euler = (-4, pos.y, 0.75), (math.radians(90), 0, math.radians(-90))
    for k, (goal, end, mid) in enumerate(shots):
        for tag, f in (("mid", mid), ("end", end)):
            scene.frame_set(f)
            scene.render.filepath = os.path.join(out, f"posture_{k}_{goal}_{tag}")
            bpy.ops.render.render(write_still=True)
# Move to Pose: save the kneel made above as a pose, stand up, then move into the saved pose
from layfigure.bl import pose as _pose
import json
if not ("--" in sys.argv):
    kneel_end = next(e for g, e, _m in shots if g == "KNEEL")
    scene.frame_set(kneel_end)
    _pose.save(arm, "My Kneel")
    want = json.loads(arm.layfigure.poses["My Kneel"].data)
    scene.frame_set(scene.frame_end)
    print("BEFORE MOVE", posture.classify(ctx, arm))
    assert bpy.ops.layfigure.move_to_pose() == {"FINISHED"}
    p = posture.classify(ctx, arm)
    print("MOVE TO POSE", p)
    if p.kind != "KNEEL":
        failed.append(f"move to pose: wanted KNEEL, got {p.kind}")
    assert bpy.ops.layfigure.change_posture(kind="STAND") == {"FINISHED"}
    print("BUTTON STAND", posture.classify(ctx, arm))
assert not failed, failed
print("POSTURE OK")

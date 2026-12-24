"""Walk styles: a captured walk arrives, keeps its feet planted, stays out of the floor, holds the
head level, and the gaze leads the turns. No marionette needed.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] [LAYFIGURE_TEST_STYLES=neutral,proud] \\
        blender -b --factory-startup --python tests/walk_style_check.py
"""
import math
import os
import sys
import time

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import look, marionette, walk  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402
from layfigure.motion import styles  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path=os.environ.get("LAYFIGURE_TEST_CHARACTER", "/People/Genesis 9/Characters/Kat for Genesis 9.duf"))
arm = figure_of(ctx.active_object)
assert not marionette.is_built(arm)          # styles must not need it
mw = arm.matrix_world
P = arm.pose.bones
ids = [s for s, _n, _d in styles.available()]
print("STYLES", ids)
assert ids[0] == "neutral" and len(ids) >= 10
pick = os.environ.get("LAYFIGURE_TEST_STYLES", "neutral").split(",")


def head_pitch(f):
    """Degrees the face points down from level (+ = down)."""
    scene.frame_set(f)
    hb = P["head"]
    m = mw @ hb.matrix
    # the head bone points up; its front is the rest front carried along
    rest_front = (arm.data.bones["head"].matrix_local.to_3x3().inverted() @ Vector((0, -1, 0)))
    front = (m.to_3x3().normalized() @ rest_front).normalized()
    return math.degrees(math.asin(max(-1.0, min(1.0, -front.z))))


def yaw_of_bone(name):
    """Heading (degrees) the bone's rest front points to now."""
    rest_front = arm.data.bones[name].matrix_local.to_3x3().inverted() @ Vector((0, -1, 0))
    v = mw.to_3x3() @ P[name].matrix.to_3x3().normalized() @ rest_front
    return math.degrees(math.atan2(v.x, -v.y))


def check_walk(style, goal_local, label):
    scene.frame_set(scene.frame_current)
    pos0, yaw0 = walk.facing(ctx, arm)
    goal = pos0 + Vector(goal_local)
    floor = walk.floor_height(arm)
    t0 = time.time()
    info = walk.walk_to(ctx, arm, goal, style=style)
    t1 = time.time()
    f0, f1 = info["frame_start"], info["frame_end"]
    slide, n_pl, sink = 0.0, 0, 0.0
    pitches = []
    scene.frame_set(info["frame_start"])
    stand = (mw @ P["pelvis"].head).z - floor
    lowest = stand
    eye_off = 0.0
    for i, f in enumerate(range(f0, f1 + 1)):
        scene.frame_set(f)
        for x in "lr":
            lk = info["locks"][f"{x}_foot"][i]
            if lk is not None:
                slide = max(slide, ((mw @ P[f"{x}_foot"].head) - lk.translation).length)
                n_pl += 1
            low = min((mw @ pb.head).z for pb in P if pb.name.startswith(f"{x}_")
                      and any(q in pb.name for q in ("toe", "foot", "metatarsal")))
            sink = max(sink, floor - low)
        lowest = min(lowest, (mw @ P["pelvis"].head).z - floor)
        if "l_eye" in P:                 # the eyes never point further from the head than eyes can turn
            off = abs((yaw_of_bone("l_eye") - yaw_of_bone("head") + 180.0) % 360.0 - 180.0)
            eye_off = max(eye_off, off)
        if i % 4 == 0:
            pitches.append(head_pitch(f))
    scene.frame_set(f1)
    hip = mw @ P["pelvis"].head
    err = ((hip - goal) * Vector((1, 1, 0))).length
    pitch = sum(pitches) / len(pitches)
    print(f"WALK {label} [{style}] {f1 - f0 + 1} frames, {info['seconds']} s, baked in {t1 - t0:.1f} s; "
          f"{err * 100:.1f} cm from goal; planted feet off by {slide * 1000:.1f} mm over {n_pl} foot-frames; "
          f"sink {sink * 100:.1f} cm; hips dip {(stand - lowest) * 100:.1f} cm; mean head pitch {pitch:.1f} deg; "
          f"eyes at most {eye_off:.0f} deg off the head; look ahead {info['look_ahead']}")
    assert info["arrived"], "did not arrive"
    assert err < 0.10, f"ended {err * 100:.0f} cm from the goal"
    assert slide < 0.015, "planted feet slide"
    assert sink < 0.02, "feet go through the floor"
    assert stand - lowest < 0.12 * stand, "the hips sag (legs stretched to planted feet)"
    assert eye_off < math.degrees(walk.EYE_MAX) + 2.0, f"eyes turned {eye_off:.0f} deg from the head"
    if style == "neutral":     # styles such as Old or Depressed look down on purpose
        assert abs(pitch) < 8.0, f"head pitched {pitch:.0f} deg"
    scene.frame_set(f1)
    return info


for st in pick:
    scene.frame_set(1)
    for pb in P:                                   # back to the rest pose between styles
        pb.matrix_basis.identity()
    if arm.animation_data:
        arm.animation_data_clear()
    a = check_walk(st, (0.0, -3.0, 0.0), "straight")
    b = check_walk(st, (2.0, 1.5, 0.0), "turn back")
    # the gaze leads a turn: at the start of the second walk the head is turned toward the goal
    assert b["look_ahead"], "the gaze did not lead the turn"

# a Look At target switches the look-ahead off (the target wins)
scene.frame_set(scene.frame_current)
look.enable(ctx, arm)
c = walk.walk_to(ctx, arm, walk.facing(ctx, arm)[0] + Vector((-1.5, 0.0, 0.0)), style=pick[0])
assert not c["look_ahead"], "look-ahead ran despite a Look At target"
look.disable(arm, remove_target=True)

out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    os.makedirs(out, exist_ok=True)
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 3
    scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x, scene.render.resolution_y = 420, 480
    cam.data.lens = 50
    for k, f in enumerate(range(10, 70, 12)):
        scene.frame_set(f)
        hp = mw @ P["pelvis"].head
        cam.location = hp + Vector((-3.2, 0.0, 0.2))
        cam.rotation_euler = (hp + Vector((0, 0, -0.1)) - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = os.path.join(out, f"style_walk_{k}")
        bpy.ops.render.render(write_still=True)
print("WALK STYLE OK")

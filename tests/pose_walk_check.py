"""Pose -> movement: Walk to a point from DAZ poses the figure is in. Each pose is judged right (on its
toes is standing, a crouch is not lying), the figure lands from the air, stands up from a seat (building
the marionette for it), steps out of its stance; the walk starts exactly in the pose, arrives, nothing
jumps or goes under the floor, and the soles stay on the ground once the marionette is built.
Poses missing from the libraries are skipped.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/pose_walk_check.py
"""
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import marionette, posture, walk  # noqa: E402
from layfigure.bl.common import figure_of, get_library  # noqa: E402

POSES = "/People/Genesis 9/Poses/Daz Originals/Base Poses/Base/G9 Base Pose {} G9B.duf"
# (pose, posture it is in, what getting ready does: "" nothing / "steps" / "stands" / "lands")
CASES = [
    (None, "STAND", ""),                       # the rest pose: walks off at once
    ("12 Standing", "STAND", "steps"),         # up on its toes (a pose for high heels)
    ("13 Walking", "STAND", "steps"),          # mid-stride: the rear foot was held 48 cm under the floor
    ("28 Crouching", "SIT", "stands"),         # bent over its feet: not lying
    ("23 Kneeling", "KNEEL", "stands"),        # bowed on its knees: not lying
    ("21 Seated", "SIT", "stands"),            # on a chair: stands up without dropping to the floor first
    ("08 Flying", "STAND", "lands"),           # in the air
    ("19 Standing", "STAND", "steps"),         # after a marionette exists: soles on the ground
]
MAX_POP = 0.01          # m the first frame may differ from the pose
MAX_SPEED = 8.0         # m/s any joint (a brisk hand swing is ~4)
MAX_UNDER = 0.03        # m a joint centre may go below the floor
JOINTS = ("hip", "pelvis", "head", "l_hand", "r_hand", "l_foot", "r_foot", "l_shin", "r_shin", "l_forearm",
          "r_forearm", "spine3", "l_toes", "r_toes")

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path=os.environ.get("LAYFIGURE_TEST_CHARACTER", "/People/Genesis 9/Characters/Kat for Genesis 9.duf"))
arm = figure_of(ctx.active_object)
assert not marionette.is_built(arm)
lib = get_library()
mw = arm.matrix_world
P = arm.pose.bones
fails = []


def check(ok, what):
    print(("  ok   " if ok else "  FAIL ") + what)
    if not ok:
        fails.append(what)


def joints():
    ctx.view_layer.update()
    return {n: mw @ P[n].head for n in JOINTS}


def fresh(pose):
    if arm.animation_data:
        arm.animation_data.action = None
    for pb in P:
        pb.matrix_basis.identity()
    scene.frame_start, scene.frame_end = 1, 250
    scene.frame_set(1)
    if pose:
        for o in ctx.view_layer.objects:
            o.select_set(False)
        arm.select_set(True)
        ctx.view_layer.objects.active = arm
        assert bpy.ops.layfigure.load(path=POSES.format(pose)) == {"FINISHED"}
        scene.frame_set(1)


def run(label, style):
    floor = walk.floor_height(arm)
    before = joints()
    pos0, _yaw = walk.facing(ctx, arm)
    goal = Vector((pos0.x + 0.4, pos0.y - 1.5, floor))
    info = walk.walk_to(ctx, arm, goal, None, style=style)
    fs, fe = info["frame_start"], info["frame_end"]
    scene.frame_set(fs)
    first = joints()
    pop = max((first[n] - before[n]).length for n in JOINTS)
    prev, speed, under = first, 0.0, 0.0
    for f in range(fs + 1, fe + 1):
        scene.frame_set(f)
        j = joints()
        speed = max(speed, max((j[n] - prev[n]).length for n in JOINTS) * scene.render.fps)
        under = max(under, floor - min(v.z for v in j.values()))
        prev = j
    scene.frame_set(fe)
    hip = mw @ P["hip"].head
    miss = math.hypot(hip.x - goal.x, hip.y - goal.y)
    end = posture.classify(ctx, arm)
    sole = min(posture.sole_level(arm, x) for x in "lr") - floor
    print(f"  {label} [{style}]: frames {fs}-{fe}, walk from {info['walk_start']}, lead-in {info.get('lead_in', '-')}, "
          f"route {info.get('route', '-')}, landed {info.get('landed_cm', '-')}; first frame {pop * 100:.2f} cm off "
          f"the pose, fastest joint {speed:.1f} m/s, {under * 100:.1f} cm under the floor, {miss * 100:.1f} cm "
          f"from the goal, ends {end.kind.lower()}, soles {sole * 100:+.1f} cm")
    check(pop < MAX_POP, f"{label}: the motion starts in the pose ({pop * 100:.2f} cm)")
    check(speed < MAX_SPEED, f"{label}: nothing jumps ({speed:.1f} m/s)")
    check(under < MAX_UNDER, f"{label}: nothing goes through the floor ({under * 100:.1f} cm)")
    check(miss < 0.03 and info.get("arrived", True), f"{label}: arrives ({miss * 100:.1f} cm)")
    check(end.kind == "STAND" and abs(sole) < 0.01, f"{label}: ends standing on the ground ({end}, soles {sole * 100:+.1f} cm)")
    return info


for pose, kind, ready in CASES:
    if pose and not lib.resolve(POSES.format(pose)):
        print("SKIP", pose, "(not in the libraries)")
        continue
    label = pose or "rest pose"
    print("==", label)
    fresh(pose)
    p = posture.classify(ctx, arm)
    print("  posture:", p, p.resting)
    check(p.kind == kind, f"{label}: judged {kind.lower()} ({p.kind.lower()})")
    check((ready == "lands") == (p.airborne and p.gap > walk.LAND_MIN), f"{label}: in the air: {p.airborne}")
    had = marionette.is_built(arm)
    info = run(label, "neutral")
    did = ("lands" if info.get("landed_cm") else "stands" if info.get("route") else
           "steps" if info.get("lead_in") else "")
    check(did == ready, f"{label}: getting ready {did or 'nothing'} (wanted {ready or 'nothing'})")
    if ready == "stands" and not had:
        check(bool(info.get("built_marionette")) and marionette.is_built(arm), f"{label}: marionette built to stand up")

print("== procedural, from mid-stride")
if lib.resolve(POSES.format("13 Walking")):
    fresh("13 Walking")
    run("13 Walking", walk.PROCEDURAL)

print("POSE WALK CHECK " + ("OK" if not fails else f"FAILED ({len(fails)}): " + "; ".join(fails)))
sys.exit(1 if fails else 0)

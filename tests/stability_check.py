"""Marionette stability: no bouncing with only some controllers on, and smooth handle moves.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/stability_check.py
"""
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Euler, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import marionette  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
arm = figure_of(ctx.active_object)
bpy.ops.layfigure.marionette_build()
m = arm.layfigure_marionette
bodies = {s.name: bpy.data.objects[s.body] for s in m.segments}


def track(frames, between=None):
    """Positions of every body part per frame: array [frame, part, xyz]."""
    out = []
    for i in range(frames):
        if between:
            between(i)
        scene.frame_set(scene.frame_current + 1)
        out.append([np.array(b.matrix_world.translation) for b in bodies.values()])
    return np.array(out)


def report(label, tr, settle_from):
    speed = np.linalg.norm(np.diff(tr, axis=0), axis=2) * scene.render.fps   # m/s per part
    late = speed[settle_from:]
    # bounce: how often the vertical velocity of each part changes sign late in the run
    vz = np.diff(tr[:, :, 2], axis=0)[settle_from:]
    flips = (np.diff(np.sign(np.where(np.abs(vz) > 1e-4, vz, 0)), axis=0) != 0).sum(axis=0)
    names = list(bodies)
    worst = int(np.argmax(late.max(axis=0)))
    print(f"{label}: late max speed {late.max():.3f} m/s ({names[worst]}), mean {late.mean():.4f} m/s, "
          f"most vertical direction flips {flips.max()} ({names[int(np.argmax(flips))]})")
    return late.max(), flips.max()


# 1. Only Head and Hip on (the user's case).
for c in m.controllers:
    c.position = c.rotation = c.name in ("Head", "Hip")
marionette.start(ctx, arm)
tr = track(120)
s1 = report("HEAD+HIP ONLY 5s", tr, 72)
marionette.stop(ctx, arm, keep=False)

# 2. All on, then move and turn the head handle like a user would.
for c in m.controllers:
    c.position = c.rotation = c.name not in ("Left Elbow", "Right Elbow", "Left Knee", "Right Knee")
marionette.start(ctx, arm)
track(24)
head = bpy.data.objects[next(c.handle for c in m.controllers if c.name == "Head")]
p0, r0 = head.location.copy(), head.rotation_quaternion.copy()
turn = Euler((0.0, 0.0, math.radians(35))).to_quaternion()
target = p0 + Vector((0.06, -0.04, -0.03))


def move(i):
    t = min(1.0, (i + 1) / 12)
    head.location = p0.lerp(target, t)
    head.rotation_quaternion = r0.slerp(turn @ r0, t)


tr = track(72, move)
hb = bodies["head"]
q_err = math.degrees((hb.matrix_world.to_quaternion().rotation_difference(head.matrix_world.to_quaternion())).angle)
q_err = min(q_err, 360 - q_err)
s2 = report("HEAD MOVED+TURNED", tr, 36)
hz = tr[:, list(bodies).index("head"), :]
over = np.linalg.norm(hz - np.array(target), axis=1)
print(f"HEAD follow: final {over[-1]*100:.1f} cm from handle target, overshoot path min {over.min()*100:.1f} cm, "
      f"rotation off by {q_err:.0f} deg")
marionette.stop(ctx, arm, keep=False)
ok = s1[0] < 0.05 and s2[0] < 0.05
print("STABILITY", "OK" if ok else "BOUNCY")
assert ok

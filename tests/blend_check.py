"""Blending a pose edit into dense animation (a walk): full change on the edited frame, fading
out over the frames around it, no single-frame jump; the rest of the walk is untouched.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/blend_check.py
"""
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import drag, walk  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
assert bpy.ops.layfigure.marionette_build() == {"FINISHED"}
scene.frame_set(1)
pos0, _ = walk.facing(ctx, arm)
info = walk.walk_to(ctx, arm, pos0 + Vector((0, -1.5, 0)))
mw = arm.matrix_world
R = arm.layfigure.blend_frames


def hand_track(f0, f1):
    out = {}
    for f in range(f0, f1 + 1):
        scene.frame_set(f)
        out[f] = (mw @ arm.pose.bones["r_hand"].head).copy()
    return out


F = 30
before = hand_track(1, info["frame_end"])
# raise the right hand at frame F with Drag Pose (auto-keying on)
scene.frame_set(F)
d = drag.Drag(ctx, arm, "r_hand")
d.move(ctx, d.start + Vector((0.0, -0.15, 0.25)))
d.finish(ctx, key=True)
after = hand_track(1, info["frame_end"])
moved = {f: (after[f] - before[f]).length for f in after}
steps = [(after[f + 1] - after[f]).length for f in range(F - R - 2, F + R + 2)]
walk_steps = [(before[f + 1] - before[f]).length for f in range(F - R - 2, F + R + 2)]
print(f"EDIT at frame {F}: hand moved {moved[F] * 100:.1f} cm there, {moved[F - R // 2] * 100:.1f} cm {R // 2} frames before, "
      f"{moved[F + R // 2] * 100:.1f} cm {R // 2} after, {moved[F - R] * 100:.2f} / {moved[F + R] * 100:.2f} cm at +-{R}")
print(f"SMOOTH: biggest frame-to-frame hand step near the edit {max(steps) * 100:.1f} cm (the walk itself: up to "
      f"{max(walk_steps) * 100:.1f} cm; a one-frame edit would jump {moved[F] * 100:.1f} cm)")
outside = max(moved[f] for f in moved if abs(f - F) > R)
print(f"UNTOUCHED: the rest of the walk changed by at most {outside * 1000:.2f} mm")
assert moved[F] > 0.15 and moved[F - R] < 0.005 and moved[F + R] < 0.005 and outside < 0.001
assert max(steps) < moved[F] * 0.4

# an edit made with Blender's own tools and keyed by auto-keying, then blended with the button
G = 50
base = hand_track(1, info["frame_end"])
scene.frame_set(G)
fa = arm.pose.bones["r_forearm"]
fa.rotation_mode = "QUATERNION"
from mathutils import Quaternion  # noqa: E402
fa.rotation_quaternion = fa.rotation_quaternion @ Quaternion((1, 0, 0), math.radians(40))
fa.keyframe_insert("rotation_quaternion", frame=G)
spike = hand_track(G - 3, G + 3)
scene.frame_set(G)                                  # the button works on the frame you are on
ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.blend_edit() == {"FINISHED"}
smooth = hand_track(1, info["frame_end"])
print(f"BUTTON: before blending the edit moved only frame {G} ({(spike[G] - base[G]).length * 100:.1f} cm, "
      f"neighbours {(spike[G - 1] - base[G - 1]).length * 100:.1f} cm); after, {(smooth[G - 3] - base[G - 3]).length * 100:.1f} cm "
      f"3 frames before and {(smooth[G] - base[G]).length * 100:.1f} cm on the frame")
assert (smooth[G - 3] - base[G - 3]).length > 0.01 and (smooth[G] - base[G]).length > 0.03
print("BLEND OK")

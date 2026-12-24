"""Size: a giant takes longer, slower strides (stride with size, speed with its square root),
changes posture more slowly, breathes slower; lip sync and the eyes are unaffected.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/size_check.py
"""
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import posture, size, transition, walk  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24


def fresh(height=None):
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)
    bpy.ops.layfigure.scan()
    bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
    arm = figure_of(ctx.active_object)
    if height:
        size.set_height(arm, height)
    assert bpy.ops.layfigure.marionette_build() == {"FINISHED"}
    return arm


def stride_and_time(arm, metres):
    scene.frame_set(1)
    pos0, _ = walk.facing(ctx, arm)
    info = walk.walk_to(ctx, arm, pos0 + Vector((0, -metres, 0)))
    mw = arm.matrix_world
    plants = []
    for i, lk in enumerate(info["locks"]["l_foot"]):
        if lk is not None and (not plants or (lk.translation - plants[-1]).length > 0.05):
            plants.append(lk.translation.copy())
    steps = [(b - a).length for a, b in zip(plants, plants[1:])]
    print("   left-foot strides (m):", [round(x, 2) for x in steps])
    return max(steps) if steps else 0.0, info["seconds"], info       # the full stride, under way


normal = fresh()
k1 = size.factor(normal)
stride1, t1, i1 = stride_and_time(normal, 4.0)
sit1 = transition.change_posture(ctx, normal, "SIT")["frames"]
print(f"NORMAL: {size.standing_height(normal):.2f} m tall ({k1:.2f}x); stride {stride1:.2f} m; 4 m in {t1:.1f} s; sitting down {sit1} frames")

giant = fresh(height=size.standing_height(normal) * 3.0)
k3 = size.factor(giant)
stride3, t3, i3 = stride_and_time(giant, 12.0)
p = posture.classify(ctx, giant)
sit3 = transition.change_posture(ctx, giant, "SIT")
print(f"GIANT: {size.standing_height(giant):.2f} m tall ({k3:.2f}x); stride {stride3:.2f} m ({stride3 / stride1:.2f}x); "
      f"12 m in {t3:.1f} s ({t3 / t1:.2f}x the normal 4 m); sitting down {sit3['frames']} frames ({sit3['frames'] / sit1:.2f}x), "
      f"now {sit3['reached'].lower()}; voice effect '{size.voice_effect(giant)}'")
r = k3 / k1
assert abs(stride3 / stride1 - r) < 0.25 * r              # strides grow with size
assert abs(t3 / t1 - math.sqrt(r)) < 0.3 * math.sqrt(r)   # 3x the distance at sqrt(3)x the speed
assert abs(sit3["frames"] / sit1 - math.sqrt(r)) < 0.25 and sit3["reached"] == "SIT"
assert size.voice_effect(giant) == "giant"
print("SIZE OK")

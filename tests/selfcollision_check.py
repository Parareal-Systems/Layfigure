"""Marionette self collision: a hand dragged through the chest is stopped only when it is on.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/selfcollision_check.py
"""
import math
import os
import sys

import bpy
from mathutils import Vector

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
print("TOUCHING AT REST", [(a, b, round(g * 100, 1)) for a, b, g in marionette.touching_pairs(arm)])


def step(n, between=None):
    for i in range(n):
        if between:
            between(i)
        scene.frame_set(scene.frame_current + 1)
    ctx.view_layer.update()


def worst_gap(a, others):
    caps = {s.name: marionette._capsule_world(s) for s in m.segments}
    a1, b1, r1 = caps[a]
    return min(marionette._segment_distance(a1, b1, caps[o][0], caps[o][1]) - r1 - caps[o][2] for o in others)


def run(self_collision):
    m.self_collision = self_collision
    marionette.start(ctx, arm)
    excluded = [n.split(" ", 2)[-1] for n in m.excluded.split("\n") if n]
    step(12)
    ctrl = next(c for c in m.controllers if c.name == "Left Foot")
    handle = bpy.data.objects[ctrl.handle]
    other = bpy.data.objects[next(c.handle for c in m.controllers if c.name == "Right Foot")].location.copy()
    start_loc = handle.location.copy()
    # Drag the left foot onto the right foot: the legs have to cross.
    goal = Vector((other.x, other.y, start_loc.z))
    worst = [1.0]

    def drag(i):
        handle.location = start_loc.lerp(goal, min(1.0, (i + 1) / 48))
        worst[0] = min(worst[0], worst_gap("l_foot", ["r_foot", "r_shin"]), worst_gap("l_shin", ["r_shin", "r_foot"]))

    step(72, drag)
    final_gap = min(worst_gap("l_foot", ["r_foot", "r_shin"]), worst_gap("l_shin", ["r_shin", "r_foot"]))
    exploded = any(not math.isfinite(bpy.data.objects[s.body].matrix_world.translation.z) or
                   bpy.data.objects[s.body].matrix_world.translation.length > 5 for s in m.segments)
    marionette.stop(ctx, arm, keep=False)
    return worst[0], final_gap, 0.0, excluded, exploded


off = run(False)
on = run(True)
for label, (gap, fin, cx, excl, boom) in (("OFF", off), ("ON ", on)):
    print(f"SELF COLLISION {label}: left leg sank up to {max(0.0, -gap) * 100:.1f} cm into the right leg, "
          f"{max(0.0, -fin) * 100:.1f} cm at the end; excluded pairs {len(excl)}, exploded={boom}")
assert not off[4] and not on[4], "ragdoll exploded"
assert -off[1] > 0.04, "test is not forcing the hand into the body"
assert -on[1] < 0.3 * -off[1], "self collision did not keep the hand out"

# Toggling while running must not restart the simulation.
m.self_collision = False
marionette.start(ctx, arm)
bpy.ops.layfigure.marionette_all(on=False)
step(20)
z0 = (arm.matrix_world @ arm.pose.bones["head"].head).z
m.self_collision = True
step(1)
z1 = (arm.matrix_world @ arm.pose.bones["head"].head).z
print(f"TOGGLE WHILE RUNNING: head z {z0 * 100:.1f} -> {z1 * 100:.1f} cm over one frame (a restart would jump back up)")
assert abs(z1 - z0) < 0.15
step(60)
print("DROP WITH SELF COLLISION: pelvis z",
      round((arm.matrix_world @ arm.pose.bones["pelvis"].head).z * 100, 1), "cm")
marionette.stop(ctx, arm, keep=False)
print("SELF COLLISION OK")

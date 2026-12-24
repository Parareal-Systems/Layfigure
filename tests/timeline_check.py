"""Marionette and the timeline: time is held at the current frame while physics runs, the
playhead comes back, and kept poses keyed at two frames blend into each other.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/timeline_check.py
"""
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
# Some other animated object in the scene: it must hold still while physics runs.
bpy.ops.mesh.primitive_cube_add(location=(2, 0, 0))
cube = ctx.active_object
cube.keyframe_insert("location", frame=1)
cube.location.x = 4
cube.keyframe_insert("location", frame=100)
ctx.view_layer.objects.active = arm


def hand():
    ctx.view_layer.update()
    return arm.matrix_world @ arm.pose.bones["l_hand"].head


def pose_at(frame, lift):
    scene.frame_set(frame)
    cube_x = cube.location.x
    marionette.start(ctx, arm)
    h = bpy.data.objects[next(c.handle for c in m.controllers if c.name == "Left Hand")]
    p0 = h.location.copy()
    for i in range(48):
        h.location = p0 + Vector((0, 0, lift * min(1.0, (i + 1) / 24)))
        scene.frame_set(scene.frame_current + 1)
    held = abs(cube.location.x - cube_x) < 1e-6
    sim_frame = scene.frame_current
    hb = bpy.data.objects[next(x.body for x in m.segments if x.name == "l_hand")]
    print(f"   in physics: handle z {h.location.z:.3f} (start {p0.z:.3f}), hand body z {hb.matrix_world.translation.z:.3f}, "
          f"hand bone z {hand().z:.3f}")
    marionette.stop(ctx, arm, keep=True)
    print(f"POSE at frame {frame}: physics ran on frames up to {sim_frame}, other animation held: {held}, "
          f"back on frame {scene.frame_current}, hand z {hand().z:.3f}")
    assert held and scene.frame_current == frame


z_rest = hand().z
print(f"REST hand z {z_rest:.3f}")
pose_at(10, 0.30)
pose_at(40, -0.25)
for f in (10, 25, 40):
    scene.frame_set(f)
    print(f"FRAME {f}: hand z {hand().z:.3f}")
scene.frame_set(10)
z10 = hand().z
scene.frame_set(40)
z40 = hand().z
scene.frame_set(25)
z25 = hand().z
assert z10 > z_rest + 0.15 and z40 < z10 - 0.1 and min(z10, z40) < z25 < max(z10, z40), "poses did not blend"
print(f"cube still animates: x at 1 = {(scene.frame_set(1), cube.location.x)[1]:.2f}, at 100 = "
      f"{(scene.frame_set(100), cube.location.x)[1]:.2f}; frame range {scene.frame_start}-{scene.frame_end}")
print("TIMELINE OK")

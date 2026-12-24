"""Bone scale from dials: bones keep their own scale as in DAZ (no compounding down the chain), and scale along one
axis is applied.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/bone_scale_check.py
"""
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import common, runtime  # noqa: E402

layfigure.register()
ctx = bpy.context
bpy.ops.layfigure.scan()
ctx.window_manager.layfigure.auto_skin = False


def fresh(path):
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.load(path=path)
    return common.figure_of(ctx.active_object)


def dial(arm, label):
    return next((m for m in arm.layfigure.morphs if m.label == label), None)


def verts(arm):
    ev = runtime.base_mesh(arm).evaluated_get(ctx.evaluated_depsgraph_get())
    me = ev.to_mesh()
    co = np.array([v.co[:] for v in me.vertices])
    ev.to_mesh_clear()
    return co


arm = fresh("/People/Genesis 9/Genesis 9.duf")
assert all(b.inherit_scale == "NONE" for b in arm.data.bones if b.name not in ("hip", "root")), \
    [b.name for b in arm.data.bones if b.inherit_scale != "NONE"][:5]
kat = dial(arm, "Kat")
if kat:
    base = verts(arm)
    runtime.set_values(arm, {kat.name: 1.0})
    ctx.view_layer.update()
    for b in ("neck2", "head", "l_eye", "l_lipcorner"):
        own = arm.pose.bones[b].scale[0]
        world = (arm.matrix_world @ arm.pose.bones[b].matrix).to_scale()[0]
        assert abs(world - own) < 1e-3, (b, own, world)
    top = base[:, 2] > 1.55
    ratio = np.ptp(verts(arm)[top, 0]) / np.ptp(base[top, 0])
    print(f"KAT: head {arm.pose.bones['head'].scale[0]:.3f}, lip corner {arm.pose.bones['l_lipcorner'].scale[0]:.3f} "
          f"(no compounding); top of the head {ratio:.3f}x as wide")
    assert abs(ratio - arm.pose.bones["head"].scale[0]) < 0.02
wendell = next((m for m in arm.layfigure.morphs if m.label.startswith("BG3D_Wendell")), None)
if wendell:
    runtime.set_values(arm, {wendell.name: 1.0}, replace=True)
    s = arm.pose.bones["neck1"].scale
    print(f"WENDELL: neck1 scale {tuple(round(x, 3) for x in s)}")
    assert max(s) - min(s) > 0.05, "one-axis scale not applied"
print("BONE SCALE OK")

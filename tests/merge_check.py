"""Merge a character into the selected figure versus loading a new one.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/merge_check.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import runtime  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
bpy.ops.layfigure.scan()
ctx = bpy.context
A = "/People/Genesis 9/Genesis 9.duf"
B = os.environ.get("LAYFIGURE_TEST_MERGE", "/People/Genesis 9/Characters/Kat for Genesis 9.duf")


def rigs():
    return [o for o in bpy.data.objects if o.type == "ARMATURE"]


def skin(arm):
    body = runtime.base_mesh(arm)
    return sorted({n.image.name for s in body.material_slots for n in s.material.node_tree.nodes if n.type == "TEX_IMAGE" and n.image})[:2]


def used(arm):
    return sorted(m.label for m in arm.layfigure.morphs if m.raw and m.kind == "SHAPE")


assert bpy.ops.layfigure.load(path=A) == {"FINISHED"}
arm = figure_of(ctx.active_object)
before_shape, before_skin, verts = used(arm), skin(arm), len(runtime.base_mesh(arm).data.vertices)
print("BASE", arm.name, "shape dials", before_shape, "skin", before_skin)

assert bpy.ops.layfigure.load(path=B, mode="MERGE") == {"FINISHED"}
assert len(rigs()) == 1, "merge must not add a figure"
assert figure_of(ctx.active_object) == arm
print("MERGED shape dials", used(arm), "skin", skin(arm), "source", arm.layfigure.source)
assert used(arm) != before_shape and skin(arm) != before_skin and arm.layfigure.source == B
assert len(runtime.base_mesh(arm).data.vertices) == verts

ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.load(path=B, mode="NEW") == {"FINISHED"}
assert len(rigs()) == 2, "load new must add a figure"
print("LOAD NEW ->", [r.name for r in rigs()])

# scripted default keeps the old behaviour (a new figure), and a different base figure refuses to merge
ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.load(path=A) == {"FINISHED"} and len(rigs()) == 3
other = "/People/Genesis 8 Female/Genesis 8 Basic Female.duf"
if layfigure.bl.common.get_library().resolve(other):
    ctx.view_layer.objects.active = arm
    try:
        r = bpy.ops.layfigure.load(path=other, mode="MERGE")
    except RuntimeError as e:
        r = str(e).strip().splitlines()[0]
    print("MERGE different figure ->", r)
    assert len(rigs()) == 3
print("MERGE OK")

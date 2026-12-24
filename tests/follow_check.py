"""Rigid follow nodes and a .duf holding several garments: an outfit on Genesis 8 Male. Each garment gets its own
weights; a buckle rides the coat's belt tail (Vertex (Triangle) on the follow node's vertices), also on a figure that
stands elsewhere and is posed when the outfit is loaded. Skipped without the product: LAYFIGURE_TEST_OUTFIT is the
library path of a Genesis 8 Male .duf with several garments and a piece on a Rigid Follow Node.

    LAYFIGURE_TEST_OUTFIT=<path> LAYFIGURE_LIBRARY=<library>:<library>/dependencies blender -b --factory-startup --python tests/follow_check.py
"""
import collections
import math
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import runtime  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

OUTFIT = os.environ.get("LAYFIGURE_TEST_OUTFIT", "")
FIGURE = "/People/Genesis 8 Male/Genesis 8 Basic Male.duf"
fails = []
own_bones = set()          # the figure's, before anything is worn


def check(ok, what):
    print(("  ok   " if ok else "  FAIL ") + what)
    if not ok:
        fails.append(what)


layfigure.register()
ctx = bpy.context
bpy.ops.layfigure.scan()
from layfigure.bl.common import get_library  # noqa: E402
lib = get_library()
if lib is None or not OUTFIT or not lib.resolve(OUTFIT) or not lib.resolve(FIGURE):
    print("SKIP: LAYFIGURE_TEST_OUTFIT not set, or it / Genesis 8 Basic Male not in the libraries")
    sys.exit(0)


def load_dressed(where=None, bend=None):
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.load(path=FIGURE)
    arm = figure_of(ctx.active_object)
    own_bones.update(b.name for b in arm.data.bones)          # (Genesis 8 itself has an lCarpal2-1)
    if where is not None:
        arm.location, arm.rotation_euler = where
    if bend:
        for b, ang in bend.items():
            pb = arm.pose.bones[b]
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = ang
    ctx.view_layer.update()
    for o in ctx.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path=OUTFIT)
    return arm


def frame_gap(o):
    """Distance from the follower's centre to its parent triangle's centre (world), as evaluated now."""
    ctx.view_layer.update()
    dg = ctx.evaluated_depsgraph_get()
    t = o.parent.evaluated_get(dg)
    me = t.to_mesh()
    tri = np.mean([np.array(t.matrix_world @ me.vertices[i].co) for i in o.parent_vertices], 0)
    t.to_mesh_clear()
    c = np.mean([np.array(o.matrix_world @ v.co) for v in o.data.vertices], 0)
    return float(np.linalg.norm(c - tri)) * 100


print("== at the origin, at rest")
arm = load_dressed()
garments = {o.layfigure_mesh.geometry_id: o for o in arm.children if o.type == "MESH" and o.layfigure_mesh.role == "FOLLOWER"}
most = set()
for geo, o in garments.items():
    tot = collections.Counter()
    for v in o.data.vertices:
        for g in v.groups:
            tot[o.vertex_groups[g.group].name] += g.weight
    top = [k for k, _w in tot.most_common(3)]
    most.update(top[:1])
    check(bool(top), f"{geo}: weights (most on {top})")
    check(not any(g.name.rsplit("-", 1)[-1].isdigit() and "-" in g.name
                  and g.name not in own_bones for g in o.vertex_groups),
          f"{geo}: no '-n' suffixed bone ids")
check(len(garments) > 1 and len(most) > 1, f"{len(garments)} garments, each with its own weights (most on {sorted(most)})")
buckle = next((o for o in bpy.data.objects if o.type == "MESH" and o.parent_type == "VERTEX_3"), None)
check(buckle is not None and buckle.parent in garments.values(), "the buckle follows a garment (Vertex (Triangle))")
check(buckle is not None and not buckle.vertex_groups, "the buckle has no weights of its own (not the coat's)")
rest_gap = frame_gap(buckle)
check(rest_gap < 2.0, f"the buckle is on its belt-tail triangle ({rest_gap:.2f} cm)")
pb = arm.pose.bones
for b in [b for b in ("pelvis", "lThigh", "lThighBend") if b in pb]:
    pb[b].rotation_mode = "XYZ"
    pb[b].rotation_euler = (0.5, 0.2, 0.15)
check(abs(frame_gap(buckle) - rest_gap) < 0.05, f"posed, it stays on the tail ({frame_gap(buckle):.2f} cm)")

print("== on a figure moved aside and posed before the outfit is loaded")
arm = load_dressed(where=((2.0, 1.0, 0.0), (0.0, 0.0, math.radians(40))),
                   bend={b: (0.6, 0.0, 0.2) for b in ("pelvis",) if b})
buckle = next((o for o in bpy.data.objects if o.type == "MESH" and o.parent_type == "VERTEX_3"), None)
gap = frame_gap(buckle)
check(abs(gap - rest_gap) < 0.05, f"posed and moved: on the tail ({gap:.2f} cm, at the origin {rest_gap:.2f})")
for pbn in arm.pose.bones:
    pbn.rotation_euler = (0, 0, 0)
check(abs(frame_gap(buckle) - rest_gap) < 0.05, f"back at rest: on the tail ({frame_gap(buckle):.2f} cm)")
body = runtime.base_mesh(arm)
check(body is not None, "figure loaded")
print("FOLLOW CHECK " + ("OK" if not fails else f"FAILED ({len(fails)})"))
sys.exit(1 if fails else 0)

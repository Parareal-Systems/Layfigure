"""Drag Pose: grabbing a hand / foot / head bends the chain behind it; nothing comes out of its socket.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/drag_check.py
"""
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import drag  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx = bpy.context
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
assert bpy.ops.layfigure.drag_pose() == {"FINISHED"} and ctx.mode == "POSE" and drag.is_on(arm)
W = arm.matrix_world


def gaps():
    return {pb.name: ((W @ pb.head) - (W @ pb.parent.tail)).length for pb in arm.pose.bones if pb.parent}


def socket_gaps(before):
    """How far any bone's head moved relative to its parent's tail during the drag (mm)."""
    now = gaps()
    who = max(now, key=lambda k: abs(now[k] - before[k]))
    socket_gaps.who = who
    return abs(now[who] - before[who]) * 1000


def bend(a, b):
    return math.degrees((arm.pose.bones[a].tail - arm.pose.bones[a].head).angle(
        arm.pose.bones[b].tail - arm.pose.bones[b].head))


cases = [("r_hand", Vector((0.0, -0.25, 0.25))),   # hand forward and up: elbow bends
         ("l_foot", Vector((0.0, -0.25, 0.30))),   # foot forward and up: knee bends
         ("head", Vector((0.04, -0.04, 0.0)))]
for bone, delta in cases:
    pb = arm.pose.bones[bone]
    hip0 = (W @ arm.pose.bones["hip"].head).copy()
    g0 = gaps()
    turn0 = (W @ pb.matrix).to_quaternion()
    d = drag.Drag(ctx, arm, bone)
    goal = d.start + delta
    for i in range(1, 11):                              # like mouse moves
        d.move(ctx, d.start + delta * (i / 10))
    d.finish(ctx, key=True)
    owner = arm.pose.bones[d.owner]
    miss = ((W @ owner.tail) - goal).length * 100
    turn = math.degrees((W @ pb.matrix).to_quaternion().rotation_difference(turn0).angle)
    left = [c.name for p in arm.pose.bones for c in p.constraints if c.name == drag.CONSTRAINT]
    print(f"DRAG {bone}: reached within {miss:.1f} cm, sockets {socket_gaps(g0):.2f} mm ({socket_gaps.who}), hip moved "
          f"{((W @ arm.pose.bones['hip'].head) - hip0).length * 1000:.1f} mm, end turned {turn:.1f} deg, "
          f"leftover constraints {len(left)}, target left {drag.TARGET in bpy.data.objects}")
    assert miss < 3 and socket_gaps(g0) < 0.5 and not left and drag.TARGET not in bpy.data.objects
print(f"ELBOW bend {bend('r_upperarm', 'r_forearm'):.0f} deg   KNEE bend {bend('l_thigh', 'l_shin'):.0f} deg")
# the knee must bend backwards (shin tip behind the knee line), the elbow forward
knee = arm.pose.bones["l_shin"]
print("KNEE points", "forward" if (W @ knee.head - W @ arm.pose.bones["l_thigh"].head).dot(Vector((0, -1, 0))) > 0 else "back")

# cancel puts everything back
before = {p.name: p.matrix_basis.copy() for p in arm.pose.bones}
d = drag.Drag(ctx, arm, "l_hand")
d.move(ctx, d.start + Vector((0.2, -0.2, 0.2)))
d.cancel(ctx)
diff = max(max(abs(a - b) for ra, rb in zip(before[p.name], p.matrix_basis) for a, b in zip(ra, rb))
           for p in arm.pose.bones)
print("CANCEL max change", round(diff, 6))
assert diff < 1e-5
print("keyed:", arm.animation_data is not None and arm.animation_data.action is not None)
print("DRAG OK")

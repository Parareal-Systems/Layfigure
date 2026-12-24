"""What the figure is doing: standing, sitting, kneeling or lying.

Measured from the pose, the way you would judge it by eye:
* how high the hips are, against the figure's standing hip height (its rest pose)
* how upright the torso is (hips -> neck against straight up), and how low the neck is
* what rests on the floor or a support: feet (by their lowest point, so a foot up on its
  toes still stands), knees, the seat, the back; nothing at all: the figure is in the air

Walks start from standing (walk.get_ready stands the figure up first), and going from one
posture to another takes a route through the postures in between (lying down from standing
goes through sitting), so nothing is blended straight through the floor.
"""
import math
from dataclasses import dataclass, field

from mathutils import Vector

KINDS = ("STAND", "SIT", "KNEEL", "LAY")
# Postures that lead into each other directly; anything else goes through these.
ROUTES = {"STAND": ("SIT", "KNEEL"), "SIT": ("STAND", "LAY", "KNEEL"), "KNEEL": ("STAND", "SIT"),
          "LAY": ("SIT",)}
DOING = {"STAND": "standing", "SIT": "sitting", "KNEEL": "kneeling", "LAY": "lying down"}
FEET_DOWN = 0.05          # a foot whose lowest point is within this share of the standing hip height rests
LYING_NECK = 0.4          # lying: the torso far from upright and the neck below this share of the hip height
# where a resting part's joint sits above the floor, as a share of the standing hip height (what the
# skin and flesh under it add): what is left over is the gap to the floor
REST_HEIGHT = {"knees": 0.06, "hips": 0.14, "head": 0.1}


@dataclass
class Posture:
    kind: str
    hip_ratio: float          # hip height / standing hip height
    tilt: float               # torso angle from upright, degrees
    floor: float              # floor height (world z)
    seat: float = 0.0         # height of what the hips rest on above the floor (sitting), m
    resting: list = field(default_factory=list)   # body parts on the floor / support
    gap: float = 0.0          # how far the lowest part (a sole, a knee, the seat) is above the floor, m

    @property
    def airborne(self):
        """Nothing rests on the floor: a jump, a flying pose, or a pose made for a taller figure."""
        return not self.resting

    def __str__(self):
        air = f", {self.gap * 100:.0f} cm in the air" if self.airborne else ""
        return (f"{self.kind.lower()} (hips at {self.hip_ratio:.0%} of standing, torso {self.tilt:.0f}° "
                f"from upright{air})")


def _sole_z(arm, side):
    """Lowest point of a foot's bones in the rest pose (armature space)."""
    b = arm.data.bones[f"{side}_foot"]
    pts = [b.head_local.z, b.tail_local.z] + [z for c in b.children_recursive for z in (c.head_local.z, c.tail_local.z)]
    return min(pts)


def ankle_height(arm):
    """Ankle joint above the sole (world scale)."""
    b = arm.data.bones
    s = arm.matrix_world.to_scale().z
    return max(0.02, min(b[f"{x}_foot"].head_local.z - _sole_z(arm, x) for x in "lr") * s)


def standing_hip_height(arm):
    """Hip joint above the soles in the rest pose (the figure stands there), world scale."""
    b = arm.data.bones
    sole = min(_sole_z(arm, x) for x in "lr")
    return (b["hip"].head_local.z - sole) * arm.matrix_world.to_scale().z


def sole_level(arm, side):
    """World height of a foot's sole as posed: its bones' lowest point now, less how far that point sits
    above the sole at rest. A foot up on its toes (a pose made for high heels) touches the floor with
    its toes while the ankle is high."""
    mw = arm.matrix_world
    pb = arm.pose.bones[f"{side}_foot"]
    low = min((mw @ q).z for b in [pb] + list(pb.children_recursive) for q in (b.head, b.tail))
    return low - _sole_z(arm, side) * mw.to_scale().z


def classify(context, arm, floor=None):
    from . import walk
    context.view_layer.update()
    mw = arm.matrix_world
    P = arm.pose.bones
    w = {n: mw @ P[n].head for n in ("hip", "neck1", "l_shin", "r_shin", "head", "pelvis")}
    floor = walk.floor_height(arm) if floor is None else floor
    stand_h = max(standing_hip_height(arm), 0.3)
    hip_h = w["hip"].z - floor
    torso = w["neck1"] - w["hip"]
    tilt = math.degrees(torso.angle(Vector((0, 0, 1)))) if torso.length > 1e-6 else 0.0
    near = 0.1 * stand_h
    heights = {"feet": min(sole_level(arm, x) for x in "lr") - floor,
               "knees": min(w["l_shin"].z, w["r_shin"].z) - floor,
               "hips": w["pelvis"].z - floor, "head": w["head"].z - floor}
    limit = {"feet": FEET_DOWN * stand_h, "knees": near, "hips": 2.2 * near, "head": near}
    resting = [part for part in ("feet", "knees", "hips", "head") if heights[part] < limit[part]]
    gap = max(0.0, min(heights["feet"], *(heights[p] - REST_HEIGHT[p] * stand_h for p in REST_HEIGHT)))
    ratio = hip_h / stand_h
    feet_down = "feet" in resting
    # lying needs the torso low as well as tipped over: bent over the feet (a crouch) or bowed on the
    # knees, the torso is far from upright but the neck stays well up
    lying = tilt > 55 and w["neck1"].z - floor < LYING_NECK * stand_h
    if lying and not (feet_down and ratio > 0.7):
        kind = "LAY"
    elif ratio > 0.78 and (feet_down or not resting):
        kind = "STAND"             # (in the air with the hips high: a jump or a pose for a taller figure)
    elif "knees" in resting and ratio > 0.35:
        kind = "KNEEL"
    else:
        kind = "SIT"
    seat = max(0.0, hip_h - 0.1 * stand_h) if kind == "SIT" else 0.0
    return Posture(kind, ratio, tilt, floor, seat, resting, gap)


def route(a, b):
    """Shortest list of postures from a to b (both included)."""
    if a == b:
        return [a]
    seen, queue = {a: None}, [a]
    while queue:
        cur = queue.pop(0)
        for nxt in ROUTES[cur]:
            if nxt not in seen:
                seen[nxt] = cur
                if nxt == b:
                    out = [b]
                    while seen[out[-1]] is not None:
                        out.append(seen[out[-1]])
                    return out[::-1]
                queue.append(nxt)
    return [a, b]

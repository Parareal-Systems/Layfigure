"""Hands and fingers: hand shapes, and fingers that grip what they touch.

Genesis 9's own hand pose controls give the bending (Index / Mid / Ring / Pinky Finger Bend,
Thumb Fist, Hand Fist / Grasp / Spread / Relax), evaluated through the figure's formula
network, so every finger bone turns the way DAZ meant it to.

Grip closes each finger joint by joint, as a hand closes round a thing:

* a finger looks for something to hold when a surface is close to its skin: the floor, the
  marionette's body parts (so a hand on a thigh grips it, but never the hand itself), and
  scene meshes
* the knuckle turns until any part of the finger meets the surface, then the middle joint
  until what is beyond it does, then the last joint; a joint that meets nothing stops at
  an ordinary loose curl
* a finger whose outer part is already inside a surface (fingertips on a wall, a palm on the
  floor) is pressed back at the knuckle instead
* fingers that meet nothing close part of the way their nearest gripping neighbour does
* every change settles over a few frames, no snapping

Fingers are not simulated: the marionette moves hands, this module shapes them on top.
"""
import math

import bpy
from mathutils import Matrix, Quaternion, Vector

from . import runtime

FINGERS = ("index", "mid", "ring", "pinky")
ALL = FINGERS + ("thumb",)
CLOSE = {"index": "CTRL{s}IndexBend", "mid": "CTRL{s}MidBend", "ring": "CTRL{s}RingBend",
         "pinky": "CTRL{s}PinkyBend", "thumb": "CTRL{s}ThumbFist"}      # the control that closes each finger
# From a finger bone's axis to the skin, knuckle to tip (m), measured on Genesis 9's mesh at 1.70 m tall
THICK = {"finger": (0.010, 0.008, 0.0065), "thumb": (0.010, 0.010, 0.007)}
SPOTS = (0.3, 0.6, 0.85)   # where along each bone contact is tested
NEAR = 0.25                # a surface this share of the finger's length from its skin is worth gripping
GIVE = 0.0015              # m the skin gives before a joint stops
CURL = 65.0                # degrees a joint closes at most, the hand shape's own bend included
PRESS_BACK = 15.0          # degrees a knuckle opens backwards at most
STEP = 13.0                # degrees between tries while closing (then narrowed down)
FOLLOW = 0.6               # of its neighbour's curl, for a finger that meets nothing
SETTLE = 0.05              # s: two thirds of a change are done after this
SHAPES = {
    "KEEP": {},
    "RELAXED": {"body_ctrl_{s}HandRelax": 1.0},
    "OPEN": {},
    "FIST": {"CTRL{s}HandFist": 1.0},
    "GRASP": {"CTRL{s}HandGrasp": 0.6},
    "SPREAD": {"CTRL{s}HandSpread": 0.6},
    "FLAT": {"CTRL{s}HandSpread": 0.25, "CTRL{s}IndexBend": -0.15, "CTRL{s}MidBend": -0.1,
             "CTRL{s}RingBend": -0.1, "CTRL{s}PinkyBend": -0.1},
}


def finger_bones(arm, side):
    out = {}
    for f in ALL:
        chain = [f"{side}_{f}{i}" for i in (1, 2, 3)]
        if all(b in arm.pose.bones for b in chain):
            out[f] = chain
    return out


def hand_bones(arm, side):
    names = [b for chain in finger_bones(arm, side).values() for b in chain]
    names += [f"{side}_{f}metacarpal" for f in FINGERS if f"{side}_{f}metacarpal" in arm.pose.bones]
    return names


def _dials(arm, side, values):
    """{template: value} -> {dial id present on this figure: value}."""
    ids = {m.name for m in arm.layfigure.morphs}
    out = {}
    for tpl, v in values.items():
        name = tpl.format(s=side)
        if name in ids:
            out[name] = out.get(name, 0.0) + v
    return out


def shape_rotations(arm, side, dials):
    """Local (basis) quaternions of the hand bones for these dial values."""
    from . import pose as _pose
    st = runtime.state_for(arm.layfigure.figure_path)
    base = {m.name: m.raw for m in arm.layfigure.morphs if m.raw}
    for k, v in dials.items():
        base[k] = base.get(k, 0.0) + v
    _vals, driven = st.graph.evaluate(base)
    _st, bone_data = _pose._bone_data(arm)
    out = {}
    for name in hand_bones(arm, side):
        rot = [0.0, 0.0, 0.0]
        for i, axis in enumerate("xyz"):
            total, factor = driven.get((name, f"rotation/{axis}"), (0.0, 1.0))
            rot[i] = total * factor
        b, pb = bone_data.get(name), arm.pose.bones[name]
        if b is None:
            continue
        rest = pb.bone.matrix_local.to_3x3()
        out[name] = (rest.transposed() @ _pose.daz_rotation(b, *rot) @ rest).to_quaternion()
    return out


# -- contact --------------------------------------------------------------------------------
class Surfaces:
    """What a finger can touch: the floor, the marionette's body parts (minus this hand and
    forearm), and other meshes in the scene."""

    def __init__(self, context, arm, use_scene=True):
        from . import marionette, walk
        self.arm = arm
        self.floor = walk.floor_height(arm) if marionette.is_built(arm) else None
        self.segments = list(arm.layfigure_marionette.segments) if marionette.is_built(arm) else []
        self.trees = []
        if use_scene:
            from mathutils.bvhtree import BVHTree
            own = {arm.name, *(c.name for c in arm.children_recursive)}
            col = marionette.collection_of(arm)
            skip = {o.name for o in col.all_objects} if col else set()
            dg = context.evaluated_depsgraph_get()
            for o in context.scene.objects:
                if o.type != "MESH" or o.name in own or o.name in skip or o.hide_get() or o.name.startswith("MB "):
                    continue
                if o.get("layfigure_contact_presser") or "Marionette" in o.name:
                    continue
                try:                                # the tree is in the object's own space
                    self.trees.append((BVHTree.FromObject(o, dg), o.matrix_world.copy(), o.matrix_world.inverted()))
                except (RuntimeError, ValueError):
                    pass

    def capsules(self, side):
        from . import marionette
        mine = {f"{side}_hand", f"{side}_forearm"}
        out = []
        for s in self.segments:
            if s.name in mine:
                continue
            cap = marionette._capsule_world(s)
            if cap is not None:
                out.append(cap)
        return out

    def distance(self, p, caps):
        d = 1e9
        if self.floor is not None:
            d = min(d, p.z - self.floor)
        for a, b, r in caps:
            ab = Vector(b) - Vector(a)
            t = max(0.0, min(1.0, (p - Vector(a)).dot(ab) / max(ab.length_squared, 1e-12)))
            d = min(d, (p - (Vector(a) + ab * t)).length - r)
        for tree, m, inv in self.trees:
            q = inv @ p
            hit = tree.find_nearest(q)
            if hit[0] is not None:
                gap = (m @ hit[0] - p).length
                # inside the mesh (behind its nearest face) counts as touching
                d = min(d, -gap if (q - hit[0]).dot(hit[1]) < 0 else gap)
        return d


def finger_bends(arm, side, chains):
    """{finger: [(axis, degrees)] per joint}: how each joint turns, in its own bone's axes, when the
    finger's closing control is at 1."""
    rest = shape_rotations(arm, side, {})
    out = {}
    for f, chain in chains.items():
        full = shape_rotations(arm, side, _dials(arm, side, {CLOSE[f]: 1.0}))
        joints = []
        for b in chain:
            if b not in full or b not in rest:
                break
            q = rest[b].inverted() @ full[b]
            joints.append((q.axis.copy(), math.degrees(q.angle)))
        if len(joints) == len(chain) and any(deg > 1.0 for _axis, deg in joints):
            out[f] = joints
    return out


def _bent(q, axis):
    """Degrees a bone-local rotation already turns about ``axis``."""
    d = 2.0 * math.atan2(Vector((q.x, q.y, q.z)).dot(axis), q.w)
    return math.degrees((d + math.pi) % (2.0 * math.pi) - math.pi)


def close_finger(arm, chain, joints, bent, surfaces, caps, thick, k=1.0):
    """Degrees to turn each joint of one finger, from its current pose, so that it closes on what it
    meets, and how many joints something stopped. (None, 0) when there is nothing to hold.

    joints: finger_bends' list; bent: degrees each joint is bent already; k: the figure's size."""
    mw = arm.matrix_world
    heads, axes, spots = [], [], []
    for i, b in enumerate(chain):
        pb = arm.pose.bones[b]
        h, t = mw @ pb.head, mw @ pb.tail
        heads.append(h)
        axes.append(((mw @ pb.matrix).to_quaternion() @ joints[i][0]).normalized())
        spots.append([(h.lerp(t, s), thick[i] * k) for s in SPOTS])
    length = sum((b - a).length for a, b in zip(heads, heads[1:] + [mw @ arm.pose.bones[chain[-1]].tail]))
    span = length * (1.0 + NEAR)
    caps = [c for c in caps if (c[0] - heads[0]).length < span + (c[1] - c[0]).length + c[2]]

    def depth(points):
        return max(r - surfaces.distance(p, caps) for p, r in points)

    if depth([s for bone in spots for s in bone]) < -NEAR * length:
        return None, 0
    give, stopped, pressed, turns, so_far = GIVE * k, 0, False, [], Matrix.Identity(4)
    for i in range(len(chain)):
        pivot, axis = so_far @ heads[i], so_far.to_3x3() @ axes[i]
        points = [(so_far @ p, r) for bone in spots[i:] for p, r in bone]

        def turned(deg):
            return Matrix.Translation(pivot) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-pivot)

        def depth_at(deg, pts=points):
            m = turned(deg)
            return depth([(m @ p, r) for p, r in pts])

        outer, deg = points[len(SPOTS):], 0.0
        if i == 0 and outer and depth(outer) > give:
            stopped, pressed = stopped + 1, True               # pressed against it: open until clear
            while deg > -PRESS_BACK and depth_at(deg, outer) > give:
                deg -= PRESS_BACK / 3.0
        elif not (pressed and depth(points) > give):           # (still pressed: the finger stays straight)
            limit = max(0.0, min(CURL, joints[i][1]) - bent[i])
            barrier = max(give, depth(points) + give / 3.0)    # (already touching: until it goes deeper)
            while deg < limit:
                free, deg = deg, min(limit, deg + STEP)
                if depth_at(deg) > barrier:
                    stopped += 1
                    for _ in range(4):
                        half = (free + deg) / 2.0
                        free, deg = (free, half) if depth_at(half) > barrier else (half, deg)
                    deg = free
                    break
        turns.append(deg)
        so_far = turned(deg) @ so_far
    return (turns, stopped) if stopped else (None, 0)


def grip_targets(arm, side, surfaces, chains, bends, base, rest):
    """{finger: degrees per joint or None (nothing to hold)} and how many joints met something.

    base: the hand bones' current rotations; rest: those with every control at 0."""
    from . import size
    caps, k = surfaces.capsules(side), size.factor(arm)
    caps = [(Vector(a), Vector(b), r) for a, b, r in caps]
    targets, contacts = {}, 0
    for f, joints in bends.items():
        chain = chains[f]
        bent = [_bent(rest[b].inverted() @ base[b], joints[i][0]) for i, b in enumerate(chain)]
        targets[f], n = close_finger(arm, chain, joints, bent, surfaces, caps,
                                     THICK["thumb" if f == "thumb" else "finger"], k)
        contacts += n
    holding = [f for f in ALL if targets.get(f)]
    for f in bends:
        if targets[f] is None and holding:
            near = min(abs(ALL.index(f) - ALL.index(h)) for h in holding)
            like = [h for h in holding if abs(ALL.index(f) - ALL.index(h)) == near]
            # as a share of each joint's own full bend: a thumb's joints turn less than a finger's
            targets[f] = [FOLLOW * full * sum(targets[h][i] / max(bends[h][i][1], 1.0) for h in like) / len(like)
                          for i, (_axis, full) in enumerate(bends[f])]
    return targets, contacts


class Settle:
    """Values that move towards their targets by the same share of what is left in equal times."""

    def __init__(self):
        self.value = {}

    def step(self, key, target, dt):
        now = self.value.get(key)
        self.value[key] = target if now is None else now + (target - now) * (1.0 - math.exp(-max(dt, 0.0) / SETTLE))
        return self.value[key]


def pose_hands(context, arm, frames, shape="RELAXED", grip=True, start_shape=None, end_rotations=None, key=True):
    """Shape and key both hands on ``frames`` (a list of frame numbers, in order).

    shape: hand shape during the motion (SHAPES; "KEEP" keeps the fingers as they are).
    end_rotations: {bone: Quaternion} the hands should arrive at by the last frame (a saved pose).
    Returns how many finger joints met something, over all frames."""
    scene = context.scene
    fps = scene.render.fps / scene.render.fps_base
    surfaces = Surfaces(context, arm) if grip else None
    contacts = 0
    sides = [s for s in "lr" if finger_bones(arm, s)]
    chains = {s: finger_bones(arm, s) for s in sides}
    scene.frame_set(frames[0])
    held = {s: {b: arm.pose.bones[b].matrix_basis.to_quaternion() for b in hand_bones(arm, s)} for s in sides}
    rest_q = {s: shape_rotations(arm, s, {}) for s in sides}
    shape_q = {s: (shape_rotations(arm, s, _dials(arm, s, SHAPES.get(shape, {}))) if shape != "KEEP" else held[s])
               for s in sides}
    bends = {s: finger_bends(arm, s, chains[s]) if grip else {} for s in sides}
    settle = Settle()
    n = len(frames)
    for i, f in enumerate(frames):
        scene.frame_set(f)
        u = i / max(1, n - 1)
        blend_in = min(1.0, i / max(1.0, 0.3 * fps))          # into the motion's hand shape
        for s in sides:
            base = {}
            for b in held[s]:
                q = held[s][b].slerp(shape_q[s].get(b, held[s][b]), blend_in)
                if end_rotations and b in end_rotations:
                    q = q.slerp(end_rotations[b], max(0.0, (u - 0.6) / 0.4))
                base[b] = q
            if grip:
                for b, q in base.items():                    # contact is tested on the hand's base shape
                    arm.pose.bones[b].rotation_mode = "QUATERNION"
                    arm.pose.bones[b].rotation_quaternion = q
                context.view_layer.update()
                targets, c = grip_targets(arm, s, surfaces, chains[s], bends[s], base, rest_q[s])
                contacts += c
                for finger, turns in targets.items():
                    for j, b in enumerate(chains[s][finger]):
                        deg = settle.step(b, turns[j] if turns else 0.0, (f - frames[i - 1]) / fps if i else 0.0)
                        base[b] = base[b] @ Quaternion(bends[s][finger][j][0], math.radians(deg))
            for b, q in base.items():
                pb = arm.pose.bones[b]
                pb.rotation_mode = "QUATERNION"
                pb.rotation_quaternion = q
                if key:
                    pb.keyframe_insert("rotation_quaternion", frame=f, group=b)
    return contacts

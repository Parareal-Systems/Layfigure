"""Blend a pose edit into the animation around it.

Walks, posture changes and speech key every frame. Changing the pose on one of those frames
would make that single frame jump. Instead the change (how far each bone moved from the
animation) is applied in full at the edited frame and faded out smoothly over the frames
around it, so the motion bends towards the new pose and back.

Where a bone has no keys nearby (a pose keyed here and there), the edit is simply keyed:
Blender already eases from key to key.
"""
import math

import bpy
from mathutils import Quaternion, Vector


def _curves(arm, bone):
    act = arm.animation_data.action if arm.animation_data else None
    if act is None:
        return {}
    from .speech import _fcurves
    out = {}
    prefix = f'pose.bones["{bone}"].'
    for fc in _fcurves(act):
        if fc.data_path.startswith(prefix):
            out[(fc.data_path[len(prefix):], fc.array_index)] = fc
    return out


def _value(curves, prop, n, frame, default):
    vals = []
    for i in range(n):
        fc = curves.get((prop, i))
        vals.append(fc.evaluate(frame) if fc is not None else default[i])
    return vals


def animated(arm, bone, frame):
    """(Quaternion, Vector) of the bone's animation at ``frame`` (ignores the current, unkeyed pose)."""
    c = _curves(arm, bone)
    q = Quaternion(_value(c, "rotation_quaternion", 4, frame, (1, 0, 0, 0)))
    loc = Vector(_value(c, "location", 3, frame, (0, 0, 0)))
    return q, loc


def keyed_frames(arm, bone):
    frames = set()
    for fc in _curves(arm, bone).values():
        frames.update(int(round(k.co[0])) for k in fc.keyframe_points)
    return frames


def capture(arm, bones, frame):
    """The animation's values at ``frame`` before an edit (call before keying the edit)."""
    return {b: animated(arm, b, frame) for b in bones if arm.pose.bones.get(b) is not None}


def before_from_neighbours(arm, bone, frame):
    """When the edit is already keyed on a densely keyed bone, what was there before: the
    midpoint of the keys either side."""
    frames = keyed_frames(arm, bone)
    if frame in frames and frame - 1 in frames and frame + 1 in frames:
        q0, l0 = animated(arm, bone, frame - 1)
        q1, l1 = animated(arm, bone, frame + 1)
        return q0.slerp(q1, 0.5), l0.lerp(l1, 0.5)
    return animated(arm, bone, frame)


def blend(arm, frame, before, radius=10, key_unchanged=False):
    """Fade the difference between the current pose and ``before`` (bone -> (Quaternion, Vector))
    in over ``radius`` frames either side of ``frame``. Returns how many bones were blended."""
    blended = 0
    for name, (q_before, l_before) in before.items():
        pb = arm.pose.bones.get(name)
        if pb is None:
            continue
        pb.rotation_mode = "QUATERNION"
        q_edit, l_edit = pb.rotation_quaternion.copy(), pb.location.copy()
        if q_before.dot(q_edit) < 0:
            q_edit.negate()
        dq = q_before.inverted() @ q_edit                  # the change, in the bone's own frame
        dl = l_edit - l_before
        frames = keyed_frames(arm, name)
        near = sorted(f for f in frames if abs(f - frame) < radius and f != frame)
        if dq.angle < 1e-4 and dl.length < 1e-6:
            if key_unchanged and len(near) < 2:
                pb.keyframe_insert("rotation_quaternion", frame=frame, group=name)
                pb.keyframe_insert("location", frame=frame, group=name)
            continue
        if len(near) < 2:                                  # sparse keys: just key the edit
            pb.keyframe_insert("rotation_quaternion", frame=frame, group=name)
            pb.keyframe_insert("location", frame=frame, group=name)
            blended += 1
            continue
        targets = []
        for f in sorted(set(near) | {frame}):
            w = 0.5 * (1.0 + math.cos(math.pi * abs(f - frame) / radius))
            q_anim, l_anim = (q_before, l_before) if f == frame else animated(arm, name, f)
            targets.append((f, q_anim @ Quaternion().slerp(dq, w), l_anim + dl * w))
        for f, q, loc in targets:
            pb.rotation_quaternion, pb.location = q, loc
            pb.keyframe_insert("rotation_quaternion", frame=f, group=name)
            pb.keyframe_insert("location", frame=f, group=name)
        pb.rotation_quaternion, pb.location = q_edit, l_edit
        blended += 1
    return blended

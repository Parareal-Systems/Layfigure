"""Look At: the eyes (and, if you like, the head) follow a target you can move and key.

The target is a small sphere in front of the face. Move it like any object (G), key it (I),
drag it while marionette physics runs, or let it follow another object or another
character's head (Look at Selected). Both eyes turn to it within the range real eyes have;
with Head Follow the head and neck turn part of the way too, the way people turn their head
when they look far to the side. Saved poses remember where the target was.

It works with constraints on the eye, head and neck bones, so it applies on every frame:
walks, posture changes and physics poses keep looking at the target.
"""
import math

import bpy
from mathutils import Vector

CON = "Layfigure Look"
LIMIT = "Layfigure Look Limit"
EYES = ("l_eye", "r_eye")
FOLLOW = (("neck2", 0.35), ("head", 0.55))          # share of Head Follow each bone takes
EYE_YAW, EYE_PITCH = 35.0, 25.0                      # degrees: how far eyes turn in their sockets
FRONT = Vector((0.0, -1.0, 0.0))


def target_of(arm):
    name = arm.get("layfigure_look_target", "")
    return bpy.data.objects.get(name) if name else None


def _forward_axis(arm, bone):
    """The bone's local axis that points to the figure's front in the rest pose."""
    m = (arm.matrix_world.to_3x3() @ arm.data.bones[bone].matrix_local.to_3x3())
    best = max(((a, s) for a in "XYZ" for s in (1, -1)), key=lambda t: (m.col["XYZ".index(t[0])] * t[1]).dot(FRONT))
    axis, sign = best
    return f"TRACK_{'' if sign > 0 else 'NEGATIVE_'}{axis}", axis


def enable(context, arm):
    """Add a look target in front of the face and make the eyes follow it."""
    tgt = target_of(arm)
    P = arm.pose.bones
    if tgt is None:
        tgt = bpy.data.objects.new(f"{arm.name} Look Target", None)
        tgt.empty_display_type = "SPHERE"
        tgt.empty_display_size = 0.03
        tgt.show_in_front = True
        (arm.users_collection[0] if arm.users_collection else context.scene.collection).objects.link(tgt)
        context.view_layer.update()
        eyes = [arm.matrix_world @ P[e].head for e in EYES if e in P]
        mid = sum(eyes, Vector()) / len(eyes) if eyes else arm.matrix_world @ P["head"].tail
        face = (arm.matrix_world.to_3x3() @ FRONT).normalized()
        from . import size
        tgt.location = mid + face * 0.7 * size.factor(arm)      # arm's length or so, for this figure's size
        tgt.empty_display_size = 0.03 * size.factor(arm)
        arm["layfigure_look_target"] = tgt.name
    for e in EYES:
        pb = P.get(e)
        if pb is None:
            continue
        track, axis = _forward_axis(arm, e)
        con = pb.constraints.get(CON) or pb.constraints.new("DAMPED_TRACK")
        con.name, con.target, con.track_axis = CON, tgt, track
        lim = pb.constraints.get(LIMIT) or pb.constraints.new("LIMIT_ROTATION")
        lim.name, lim.owner_space = LIMIT, "LOCAL"
        # the forward axis spins the eye (no limit needed); the other two turn it
        others = [a for a in "XYZ" if a != axis]
        up = arm.data.bones[e].matrix_local.to_3x3()
        # the axis closest to world up turns the eye left/right (yaw), the other up/down (pitch)
        yaw_axis = max(others, key=lambda a: abs(up.col["XYZ".index(a)].z))
        for a in "xyz":
            A = a.upper()
            use = A in others
            setattr(lim, f"use_limit_{a}", use)
            r = math.radians(EYE_YAW if A == yaw_axis else EYE_PITCH)
            setattr(lim, f"min_{a}", -r)
            setattr(lim, f"max_{a}", r)
    set_head_follow(arm, arm.layfigure.look_head)
    arm.layfigure.look_enabled = True
    return tgt


def head_target_of(arm):
    name = arm.get("layfigure_look_head_target", "")
    return bpy.data.objects.get(name) if name else None


def bake_head_lead(context, arm, lag=None):
    """Eyes lead, the head follows: a second target that trails the look target by ``lag``
    seconds, keyed over the scene's frame range (so scrubbing and renders always agree).
    The head and neck aim at it; the eyes stay on the look target."""
    tgt = target_of(arm)
    if tgt is None:
        return 0
    lag = arm.layfigure.look_lag if lag is None else lag
    scene = context.scene
    head = head_target_of(arm)
    if head is None:
        head = bpy.data.objects.new(f"{arm.name} Head Target", None)
        head.empty_display_type = "SPHERE"
        head.empty_display_size = 0.015
        head.hide_select = True
        (tgt.users_collection[0] if tgt.users_collection else scene.collection).objects.link(head)
        arm["layfigure_look_head_target"] = head.name
    if head.animation_data:
        head.animation_data_clear()
    fps = scene.render.fps / scene.render.fps_base
    keep = scene.frame_current
    k = 1.0 - math.exp(-1.0 / (fps * max(lag, 1e-3)))     # how far the head catches up each frame
    path = []
    for f in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(f)
        path.append(tgt.matrix_world.translation.copy())
    scene.frame_set(keep)
    if max((p - path[0]).length for p in path) < 0.001:
        # nothing moves the target over time: the head follows it live (so moving it by hand works)
        bpy.data.objects.remove(head)
        arm["layfigure_look_head_target"] = ""
        set_head_follow(arm, arm.layfigure.look_head)
        return 0
    pos = None
    for f, p in zip(range(scene.frame_start, scene.frame_end + 1), path):
        pos = p if pos is None else pos + (p - pos) * k
        head.location = pos
        head.keyframe_insert("location", frame=f)
    set_head_follow(arm, arm.layfigure.look_head)
    return len(path)


def set_head_follow(arm, amount):
    tgt = target_of(arm)
    if arm.layfigure.look_lead and head_target_of(arm) is not None:
        tgt = head_target_of(arm)             # the head trails behind the eyes
    for bone, share in FOLLOW:
        pb = arm.pose.bones.get(bone)
        if pb is None:
            continue
        con = pb.constraints.get(CON)
        if amount <= 0.0 or tgt is None:
            if con is not None:
                pb.constraints.remove(con)
            continue
        if con is None:
            con = pb.constraints.new("DAMPED_TRACK")
            con.name = CON
        con.target = tgt
        con.track_axis = _forward_axis(arm, bone)[0]
        con.influence = min(1.0, amount * share)


def disable(arm, remove_target=False):
    for pb in arm.pose.bones:
        for name in (CON, LIMIT):
            c = pb.constraints.get(name)
            if c is not None:
                pb.constraints.remove(c)
    tgt = target_of(arm)
    if remove_target and tgt is not None:
        bpy.data.objects.remove(tgt)
        arm["layfigure_look_target"] = ""
    head = head_target_of(arm)
    if remove_target and head is not None:
        bpy.data.objects.remove(head)
        arm["layfigure_look_head_target"] = ""
    arm.layfigure.look_enabled = False


def follow(arm, obj, bone=""):
    """Keep the target on ``obj`` (an armature: on its ``bone``, by default between the eyes or the head)."""
    tgt = target_of(arm)
    if tgt is None:
        return None
    c = tgt.constraints.get(CON) or tgt.constraints.new("COPY_LOCATION")
    c.name, c.target = CON, obj
    if obj.type == "ARMATURE":
        P = obj.pose.bones
        c.subtarget = bone or next((b for b in ("head",) if b in P), "")
        if c.subtarget == "head":
            c.head_tail = 0.9                  # about eye height
    return c


def stop_following(arm):
    tgt = target_of(arm)
    if tgt is None:
        return
    c = tgt.constraints.get(CON)
    if c is not None:
        world = tgt.matrix_world.translation.copy()
        tgt.constraints.remove(c)
        tgt.location = world                 # stay where it was looking


def capture(arm):
    """Target position in the figure's own space (for saved poses)."""
    tgt = target_of(arm)
    if tgt is None or not arm.layfigure.look_enabled:
        return None
    bpy.context.view_layer.update()            # a target just moved has a stale world matrix
    return list(arm.matrix_world.inverted() @ tgt.matrix_world.translation)


def restore(context, arm, value):
    if value is None:
        return
    tgt = target_of(arm) or enable(context, arm)
    stop_following(arm)
    tgt.location = arm.matrix_world @ Vector(value)

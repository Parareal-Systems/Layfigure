"""Signs of life: natural blinking and breathing, layered over whatever else is animated.

Blinks use Genesis 9's Eye Blink control (eyelid shapes and eyelid bones, through the
formula network). People blink about 15 times a minute at rest and more often while
talking, at irregular intervals, now and then twice in a row; a blink closes fast (about
0.07 s), holds a moment and opens more slowly (about 0.15 s). While a line is being spoken
the blinks come faster and prefer the pauses between phrases.

Breathing gently lifts the chest and shoulders (and keeps the head steady by easing the neck
the other way): about 14 breaths a minute at rest; while talking, a quick breath in before
each phrase and a slow breath out through it.

Both go on their own animation layer ("Layfigure Life", an NLA strip set to Combine), so they
add to walks, poses, speech and keyframes without changing them, and can be removed or
redone at any time. The figure's own animation is set to combine on top of the layer.
"""
import math
import random

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from . import runtime
from .common import get_library, meshes_of

TRACK = "Layfigure Life"
BLINK_DIAL = "facs_ctrl_EyesBlink"
CLOSE, HOLD, OPEN = 0.07, 0.03, 0.15                  # s
BREATH_BONES = (("spine3", "back", 0.7), ("spine4", "back", 0.6),  # degrees at a full breath in
                ("l_shoulder", "up", 1.6), ("r_shoulder", "up", 1.6), ("neck1", "front", 0.9))
DIRS = {"back": Vector((0, 1, 0)), "up": Vector((0, 0, 1)), "front": Vector((0, -1, 0))}


# -- timing ----------------------------------------------------------------------------------------
def speech_stretches(arm, fps):
    """[(start s, end s, [(phrase start s, phrase end s)...])] of the lines the figure speaks."""
    import json
    from . import speech
    out = []
    for clip in json.loads(arm.get("layfigure_speech", "[]")):
        t0 = clip["start"] / fps
        try:
            x, sr = speech.read_wav(clip["audio"])
            env, hop = speech.envelope(x, sr)
            spans = speech.speech_spans(env, hop, min_gap=0.4)    # breaths come at the longer pauses
        except (OSError, EOFError, ValueError):
            spans = [(0.0, clip["frames"] / fps)]
        out.append((t0, t0 + clip["frames"] / fps, [(t0 + a, t0 + b) for a, b in spans]))
    return out


def blink_times(t_start, t_end, talking, rest_rate, talk_rate, seed):
    """Blink start times (s): irregular intervals, faster while talking, preferring pauses."""
    rnd = random.Random(seed)
    times, t = [], t_start + rnd.uniform(0.3, 1.5)
    pauses = [b for _a, _b, spans in talking for (_x, b) in spans]       # ends of phrases
    while t < t_end:
        speaking = any(a <= t <= b for a, b, _s in talking)
        if speaking and pauses:
            near = min(pauses, key=lambda p: abs(p - t))
            if abs(near - t) < 0.6:
                t = near + 0.05                                          # blink in the pause
        times.append(t)
        if rnd.random() < 0.1:
            times.append(t + CLOSE + HOLD + OPEN + 0.08)                  # a double blink
        mean = 60.0 / (talk_rate if speaking else rest_rate)
        t += max(0.8, rnd.gauss(mean, mean * 0.35))
    return [x for x in times if x < t_end]


def blink_curve(t, times):
    """0 (open) .. 1 (closed) at each time in ``t``."""
    out = np.zeros_like(t)
    for b in times:
        d = t - b
        close = np.clip(d / CLOSE, 0, 1)
        opening = np.clip((d - CLOSE - HOLD) / OPEN, 0, 1)
        v = np.where(d < 0, 0.0, np.where(d < CLOSE + HOLD, close * close * (3 - 2 * close),
                                          1.0 - opening * opening * (3 - 2 * opening)))
        out = np.maximum(out, v)
    return out


def breath_curve(t, rate, talking):
    """0 (breathed out) .. 1 (breathed in). Resting: an easy rhythm (in 40 %, out 60 %).
    Talking: a quick breath in before each phrase, a slow breath out through it."""
    period = 60.0 / rate
    phase = (t % period) / period
    rest = np.where(phase < 0.4, 0.5 - 0.5 * np.cos(np.pi * phase / 0.4),
                    0.5 + 0.5 * np.cos(np.pi * (phase - 0.4) / 0.6))
    out = rest.copy()
    for a, b, spans in talking:
        inside = (t >= a - 0.5) & (t <= b + 0.6)
        talk = np.zeros_like(t)
        for i, (p0, p1) in enumerate(spans):
            # breathe in over the 0.4 s before the phrase, out over the phrase
            pre = (t >= p0 - 0.4) & (t < p0)
            talk = np.where(pre, np.maximum(talk, 0.5 - 0.5 * np.cos(np.pi * (t - p0 + 0.4) / 0.4)), talk)
            during = (t >= p0) & (t <= p1)
            talk = np.where(during, np.maximum(talk, 1.0 - 0.85 * (t - p0) / max(p1 - p0, 1e-3)), talk)
        # ease from the resting rhythm into talking and back
        w = np.clip(np.minimum((t - (a - 0.5)) / 0.5, ((b + 0.6) - t) / 0.6), 0, 1)
        out = np.where(inside, rest * (1 - w) + talk * w, out)
    return out


# -- applying ------------------------------------------------------------------------------------
def _axis_for(arm, bone, world_dir):
    """Local rotation axis and sign that move the bone's tip towards ``world_dir`` (rest pose)."""
    m = (arm.matrix_world.to_3x3() @ arm.data.bones[bone].matrix_local.to_3x3())
    best = None
    for axis in "XZ":
        tip0 = m @ Vector((0, 1, 0))
        tip1 = m @ (Matrix.Rotation(0.2, 3, axis) @ Vector((0, 1, 0)))
        s = (tip1 - tip0).dot(world_dir)
        if best is None or abs(s) > abs(best[1]):
            best = (axis, s)
    return best[0], 1.0 if best[1] > 0 else -1.0


def _hold_current(id_, paths):
    """Key the current value of channels the figure's animation does not key yet, so the life
    layer underneath cannot override an unkeyed pose."""
    from .speech import _fcurves
    act = id_.animation_data.action if id_.animation_data else None
    keyed = {(fc.data_path, fc.array_index) for fc in _fcurves(act)} if act else set()
    for owner, prop, path, n in paths:
        if any((path, i) not in keyed for i in range(n)):
            owner.keyframe_insert(prop, frame=bpy.context.scene.frame_current)


def _animated(id_, path):
    from .speech import _fcurves
    act = id_.animation_data.action if id_ is not None and id_.animation_data else None
    return bool(act) and any(fc.data_path == path for fc in _fcurves(act))


def _write(id_, name, channels, frames):
    """A fresh action of ``channels`` {(data_path, index): values per frame} on an NLA track."""
    remove_layer(id_)
    act = bpy.data.actions.new(name)
    slot = None
    if hasattr(act, "slots"):                   # layered actions (Blender 4.4+): slot, layer, channel bag
        slot = act.slots.new(id_type=id_.id_type, name=id_.name)
        bag = act.layers.new("Layer").strips.new(type="KEYFRAME").channelbag(slot, ensure=True)
        new_curve = lambda path, index: bag.fcurves.new(path, index=index)   # noqa: E731
    else:
        new_curve = lambda path, index: act.fcurves.new(path, index=index)   # noqa: E731
    for (path, index), vals in channels.items():
        fc = new_curve(path, index)
        fc.keyframe_points.add(len(frames))
        co = np.empty(len(frames) * 2, np.float32)
        co[0::2], co[1::2] = frames, vals
        fc.keyframe_points.foreach_set("co", co)
        fc.keyframe_points.foreach_set("interpolation", [1] * len(frames))   # linear
        fc.update()
    ad = id_.animation_data or id_.animation_data_create()
    ad.action_blend_type = "COMBINE"            # the figure's own animation combines on top
    track = ad.nla_tracks.new()
    track.name = TRACK
    strip = track.strips.new(TRACK, int(frames[0]), act)
    strip.blend_type = "COMBINE"
    strip.extrapolation = "NOTHING"
    if slot is not None and hasattr(strip, "action_slot"):
        strip.action_slot = slot
    return act


def remove_layer(id_):
    ad = id_.animation_data
    if ad is None:
        return False
    found = False
    for track in [t for t in ad.nla_tracks if t.name == TRACK]:
        for s in track.strips:
            if s.action is not None and s.action.users <= 1:
                bpy.data.actions.remove(s.action)
        ad.nla_tracks.remove(track)
        found = True
    if found and not any(t for t in ad.nla_tracks):
        ad.action_blend_type = "REPLACE"
    return found


def apply(context, arm, blink=True, breathe=True):
    """Bake blinks and breathing over the scene's frame range onto the life layer."""
    from . import pose as _pose
    scene = context.scene
    # start from the animation without any earlier life layer (what gets held must not
    # include the layer's own result)
    remove(arm)
    scene.frame_set(scene.frame_current)
    fps = scene.render.fps / scene.render.fps_base
    f0, f1 = scene.frame_start, scene.frame_end
    frames = np.arange(f0, f1 + 1, dtype=np.float64)
    t = (frames - 1) / fps
    talking = speech_stretches(arm, fps)
    s = arm.layfigure
    blinks = blink_curve(t, blink_times(t[0], t[-1], talking, s.life_blink_rate, s.life_blink_rate * 1.6, s.life_seed)) \
        if blink else np.zeros_like(t)
    from . import size
    breath = breath_curve(t, s.life_breath_rate / size.slower(arm), talking) * s.life_breath_depth \
        if breathe else np.zeros_like(t)                     # big figures breathe slower

    # bones: eyelids (from the blink control's formulas) and the breathing bones
    st = runtime.state_for(s.figure_path)
    _st, bone_data = _pose._bone_data(arm)
    channels, used = {}, []
    raw = {m.name: m.raw for m in s.morphs if m.raw}            # the figure as its sliders are set
    if blink:
        base_v, base_b = st.graph.evaluate(raw)
        full_v, full_b = st.graph.evaluate({**raw, BLINK_DIAL: raw.get(BLINK_DIAL, 0.0) + 1.0})
        for bone in {bn for (bn, p) in full_b if p.startswith("rotation/")}:
            b, pb = bone_data.get(bone), arm.pose.bones.get(bone)
            if b is None or pb is None:
                continue
            rot = []
            for axis in "xyz":
                tot, fac = full_b.get((bone, f"rotation/{axis}"), (0.0, 1.0))
                tot0, fac0 = base_b.get((bone, f"rotation/{axis}"), (0.0, 1.0))
                rot.append(tot * fac - tot0 * fac0)
            if max(abs(r) for r in rot) < 1e-4:
                continue
            rest = pb.bone.matrix_local.to_3x3()
            qs = [(rest.transposed() @ _pose.daz_rotation(b, *(r * x for r in rot)) @ rest).to_quaternion() for x in blinks]
            used.append(bone)
            for i in range(4):
                channels[(f'pose.bones["{bone}"].rotation_quaternion', i)] = [q[i] for q in qs]
    if breathe:
        for bone, way, deg in BREATH_BONES:
            if bone not in arm.pose.bones:
                continue
            axis, sign = _axis_for(arm, bone, DIRS[way])
            qs = [Quaternion(Vector((1.0 if axis == "X" else 0.0, 0.0, 1.0 if axis == "Z" else 0.0)),
                             math.radians(deg) * sign * x) for x in breath]
            used.append(bone)
            for i in range(4):
                channels[(f'pose.bones["{bone}"].rotation_quaternion', i)] = [q[i] for q in qs]
    for bone in used:
        arm.pose.bones[bone].rotation_mode = "QUATERNION"
    _hold_current(arm, [(arm.pose.bones[b], "rotation_quaternion", f'pose.bones["{b}"].rotation_quaternion', 4)
                        for b in used])
    if channels:
        _write(arm, f"{TRACK} {arm.name}", channels, frames)
    else:
        remove_layer(arm)

    # eyelid shapes, on every mesh that has them (the body, the lashes...)
    shapes = 0
    for obj in meshes_of(arm):
        keys = obj.data.shape_keys
        if keys is not None:
            remove_layer(keys)
        if not blink:
            continue
        lib, body = get_library(), runtime.base_mesh(arm)
        ch = {}
        base_v, _b = st.graph.evaluate(raw)
        full_v, _b = st.graph.evaluate({**raw, BLINK_DIAL: raw.get(BLINK_DIAL, 0.0) + 1.0})
        for mid, x in full_v.items():
            dv = x - base_v.get(mid, 0.0)
            if abs(dv) < 1e-4 or mid == BLINK_DIAL:
                continue
            kb = runtime._ensure_key(lib, obj, mid, body, st)
            if kb is None:
                continue
            # the shape's own value from the sliders stays in (not the key's current value: a
            # new key starts at 1), the blink adds to it
            base = 0.0 if _animated(obj.data.shape_keys, f'key_blocks["{kb.name}"].value') else base_v.get(mid, 0.0)
            kb.value = base
            ch[(f'key_blocks["{kb.name}"].value', 0)] = list(base + blinks * dv)
            tagged = set(obj.get("layfigure_lipsync", []))       # Clean Keys leaves animated keys alone
            tagged.add(kb.name)
            obj["layfigure_lipsync"] = sorted(tagged)
        if ch:
            _write(obj.data.shape_keys, f"{TRACK} {obj.name}", ch, frames)
            shapes += len(ch)
    arm["layfigure_life"] = {"blink": bool(blink), "breathe": bool(breathe), "frames": [int(f0), int(f1)]}
    return {"blinks": int(np.sum(np.diff((blinks > 0.5).astype(int)) == 1)), "frames": len(frames),
            "bones": used, "shapes": shapes, "talking": len(talking)}


def remove(arm):
    n = int(remove_layer(arm))
    for obj in meshes_of(arm):
        if obj.data.shape_keys is not None:
            n += int(remove_layer(obj.data.shape_keys))
    arm.pop("layfigure_life", None)
    return n

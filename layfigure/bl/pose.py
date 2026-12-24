"""Posing: DAZ pose presets, saved poses, mirroring, rest pose, keyframes."""
import json
import re
from math import radians

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from . import runtime
from .common import SCALE

# DAZ (Y up, Z towards the viewer) -> Blender (Z up, -Y towards the viewer)
_C = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)))
_C_INV = _C.transposed()


def _bone_data(arm):
    st = runtime.state_for(arm.layfigure.figure_path)
    return st, {b.id: b for b in st.fig.bones}


def daz_rotation(bone, x, y, z):
    """Blender-space rotation (armature space) for DAZ rotation channels in degrees."""
    order = bone.rotation_order if set(bone.rotation_order) == set("XYZ") else "XYZ"
    o = Euler([radians(a) for a in bone.orientation], "XYZ").to_matrix()
    r = Euler((radians(x), radians(y), radians(z)), order).to_matrix()
    return _C @ (o @ r @ o.transposed()) @ _C_INV


def apply_daz_channels(arm, channels, replace=True):
    """Pose the armature from DAZ bone channels ``{(bone, "rotation/x"): degrees, ...}``.

    Each bone's rotation is applied in its own DAZ frame (orientation + rotation order) and
    converted into the Blender bone's rest frame, so bone roll does not matter.
    """
    _st, bones = _bone_data(arm)
    per = {}
    for (bone, prop), v in channels.items():
        kind, _, axis = prop.partition("/")
        if kind in ("rotation", "translation") and axis in "xyz" and axis:
            per.setdefault(bone, {"rotation": [0.0] * 3, "translation": [0.0] * 3})[kind]["xyz".index(axis)] += v
    posed = 0
    for pb in arm.pose.bones:
        ch = per.get(pb.name)
        if ch is None:
            if replace:
                pb.rotation_mode = "QUATERNION"
                pb.rotation_quaternion = (1, 0, 0, 0)
                pb.location = (0, 0, 0)
            continue
        b = bones.get(pb.name)
        if b is None:
            continue
        rest = pb.bone.matrix_local.to_3x3()
        w = daz_rotation(b, *ch["rotation"])
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (rest.transposed() @ w @ rest).to_quaternion()
        t = Vector(ch["translation"]) * SCALE
        pb.location = rest.transposed() @ (_C @ t) if t.length else Vector()
        posed += 1
    return posed


def apply_preset(arm, scene):
    """Apply a DAZ pose preset: direct bone channels plus the bone rotations its pose
    controls drive through their formulas. Expression dials also set their shapes."""
    st = runtime.state_for(arm.layfigure.figure_path)
    values = {st.graph.canon(k): v for k, v in scene.morph_values.get("@selection", {}).items()}
    channels = dict(scene.bone_channels)
    if values:
        _vals, driven = st.graph.evaluate(values)
        for (bone, prop), (total, factor) in driven.items():
            if prop.startswith(("rotation/", "translation/")):
                channels[(bone, prop)] = (channels.get((bone, prop), 0.0) + total) * factor
        runtime.set_values(arm, values)
    return apply_daz_channels(arm, channels), len(values)


# -- Blender-side pose storage ---------------------------------------------------------
def capture(arm):
    out = {}
    for pb in arm.pose.bones:
        q = pb.rotation_quaternion if pb.rotation_mode == "QUATERNION" else pb.matrix_basis.to_quaternion()
        if abs(q.w - 1.0) > 1e-6 or pb.location.length > 1e-6:
            out[pb.name] = [round(c, 6) for c in (*q, *pb.location)]
    return out


def restore(arm, data):
    for pb in arm.pose.bones:
        v = data.get(pb.name)
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = v[:4] if v else (1, 0, 0, 0)
        pb.location = v[4:7] if v else (0, 0, 0)


def rest(arm):
    restore(arm, {})


def mirror_name(name):
    m = re.match(r"^([lr])_(.*)$", name)
    if m:
        return ("r_" if m.group(1) == "l" else "l_") + m.group(2)
    return name


def mirror(arm, context):
    """Swap left and right: each bone takes its counterpart's pose reflected across X."""
    flip = Matrix.Diagonal((-1.0, 1.0, 1.0, 1.0))
    posed = {pb.name: pb.matrix.copy() for pb in arm.pose.bones}
    order = sorted(arm.pose.bones, key=lambda pb: len(pb.parent_recursive))
    for pb in order:
        src = posed.get(mirror_name(pb.name))
        if src is None:
            continue
        pb.matrix = flip @ src @ flip
        context.view_layer.update()


def key_pose(arm, frame):
    n = 0
    for pb in arm.pose.bones:
        pb.keyframe_insert("rotation_quaternion" if pb.rotation_mode == "QUATERNION" else "rotation_euler", frame=frame)
        if pb.parent is None or pb.location.length > 1e-6:
            pb.keyframe_insert("location", frame=frame)
        n += 1
    return n


def save(arm, name):
    item = next((p for p in arm.layfigure.poses if p.name == name), None) or arm.layfigure.poses.add()
    item.name = name
    data = capture(arm)
    from . import look
    where = look.capture(arm)                # where the eyes were looking, with the pose
    if where is not None:
        data["__look__"] = [round(c, 5) for c in where]
    item.data = json.dumps(data)
    arm.layfigure.pose_index = list(arm.layfigure.poses).index(item)
    return item

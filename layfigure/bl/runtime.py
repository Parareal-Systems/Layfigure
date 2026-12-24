"""Live morph handling: slider values -> formula graph -> shape keys and bone scales."""
import hashlib

import bpy
import numpy as np
from mathutils import kdtree

from ..dson.figure import load_figure
from ..dson.morphs import MorphGraph, _entry, _is_slider, build_index, classify, load_deltas
from .build import to_blender_array
from .common import cache_dir, d2b, get_library, meshes_of

SUSPEND = False          # set while many sliders change at once
_states = {}             # figure path -> FigureState
_bindings = {}           # (follower object name, base object name) -> (indices, weights)
_no_effect = set()       # (object name, morph id) known to produce no shape key


class FigureState:
    def __init__(self, path):
        lib = get_library()
        self.path = path
        self.fig = load_figure(lib, path)
        self.index = build_index(lib, self.fig.morph_dir, cache_dir())
        self.entries = self.index["entries"]
        self.graph = MorphGraph(self.entries)


def state_for(path):
    st = _states.get(path)
    if st is None:
        st = _states[path] = FigureState(path)
    return st


def file_morphs(arm, rel=None):
    """Morphs saved in a .duf for this figure rather than in its Morphs folders (a character's whole shape can be one
    morph in its character file): added to the figure's slider index from each such file loaded on it, kept on the
    armature ("layfigure_file_morphs") so they are found again in a later session. ``rel``: a file just loaded.
    Only morphs on this figure: a parent naming its .dsf, or (no file in it) its own instance in that file - a
    suit's file can carry "ExpandAll" on the suit's own instance: a slider of the suit loaded on its own, not
    of a figure wearing it. Each file is read once a session. -> the morph ids from those files."""
    from urllib.parse import unquote
    st = state_for(arm.layfigure.figure_path)
    files = list(arm.get("layfigure_file_morphs", []))
    if rel and rel not in files:
        try:
            doc = get_library().load(rel)
        except (FileNotFoundError, ValueError):
            doc = {}
        if any(m.get("morph") for m in doc.get("modifier_library") or ()):
            files.append(rel)
            arm["layfigure_file_morphs"] = files
    known = st.__dict__.setdefault("file_morphs", {})     # file -> its morph ids for this figure (read once)
    fp = (arm.layfigure.figure_path or "").lower()
    added = False
    for f in files:
        if f in known:
            continue
        try:
            doc = get_library().load(f)
        except (FileNotFoundError, ValueError):
            continue
        have = {e["id"] for e in st.entries}
        known[f] = set()
        try:                                              # this figure's own instance in the file
            from ..dson.scene import parse_scene
            me = next((x for x in parse_scene(get_library(), f).figures if x.path.lower() == fp), None)
        except Exception:                                 # noqa: BLE001 - unreadable scene: by file only
            me = None
        mine_ids = {x for x in (me.id, me.node_id, me.geometry_inst, me.geometry_id) if x} if me is not None \
            else set()                                    # (its geometry too: the file can carry it)
        for m in doc.get("modifier_library") or ():
            ref = m.get("parent") or ""
            path = unquote(ref.split("#", 1)[0]).lower()
            frag = unquote(ref.split("#", 1)[1]) if "#" in ref else ""
            ok = path == fp if path else frag in mine_ids
            if not m.get("morph") or not _is_slider(m) or not ok:
                continue                                  # (a garment's, or another figure's)
            known[f].add(m["id"])
            if m["id"] not in have:
                st.entries.append(_entry(m, f))
                added = True
    if added:
        st.graph = MorphGraph(st.entries)
    return set().union(*(known.get(f, set()) for f in files)) if files else set()


def clear_caches():
    _states.clear()
    _bindings.clear()
    _no_effect.clear()


# -- slider list ---------------------------------------------------------------------
def populate_morphs(arm, initial=None):
    """Fill the armature's slider list from the figure's morph index."""
    global SUSPEND
    file_morphs(arm)
    st = state_for(arm.layfigure.figure_path)
    initial = {st.graph.canon(k): v for k, v in (initial or {}).items()}
    morphs = arm.layfigure.morphs
    SUSPEND = True
    try:
        morphs.clear()
        for e in sorted(st.entries, key=lambda e: (e["group"].lower(), e["label"].lower())):
            it = morphs.add()
            it.name = e["id"]
            it.label = e["label"]
            it.group = e["group"]
            it.kind = classify(e)
            it.vmin = float(e["min"])
            it.vmax = float(e["max"])
            it.hidden = not e["visible"]
            it.sex = e.get("sex", "")
            it.raw = float(initial.get(e["id"], e["default"]))
    finally:
        SUSPEND = False


def set_values(arm, values, replace=False):
    """Set several sliders at once (preset application). Returns how many matched."""
    global SUSPEND
    st = state_for(arm.layfigure.figure_path)
    values = {st.graph.canon(k): v for k, v in values.items()}
    hit = 0
    SUSPEND = True
    try:
        for it in arm.layfigure.morphs:
            if it.name in values:
                it.raw = float(values[it.name])
                hit += 1
            elif replace and it.raw:
                it.raw = 0.0
    finally:
        SUSPEND = False
    apply(arm)
    return hit


# -- shape keys ----------------------------------------------------------------------
def _key_name(mid):
    return mid if len(mid) <= 60 else mid[:50] + "~" + hashlib.sha1(mid.encode()).hexdigest()[:8]


def _dense(lib, entry, count):
    if not entry or not entry["deltas"]:
        return None
    vals = load_deltas(lib, entry)
    if not vals:
        return None
    a = np.asarray(vals, dtype=np.float64)
    idx = a[:, 0].astype(np.int64)
    ok = idx < count
    out = np.zeros((count, 3), dtype=np.float32)
    out[idx[ok]] = to_blender_array(a[ok, 1:4])
    return out


def _binding(follower, base, base_fig):
    """For each follower vertex: the nearest base vertices and blend weights."""
    key = (follower.name, base.name)
    hit = _bindings.get(key)
    if hit is not None and hit[0].shape[0] == len(follower.data.vertices):
        return hit
    rest = to_blender_array(base_fig.verts)
    tree = kdtree.KDTree(len(rest))
    for i, co in enumerate(rest):
        tree.insert(co, i)
    tree.balance()
    k = 4
    n = len(follower.data.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    basis = follower.data.shape_keys.key_blocks[0].data if follower.data.shape_keys else follower.data.vertices
    basis.foreach_get("co", co)
    co = co.reshape(-1, 3)
    idx = np.zeros((n, k), dtype=np.int64)
    w = np.zeros((n, k), dtype=np.float32)
    for i in range(n):
        for j, (_co, bi, dist) in enumerate(tree.find_n(co[i], k)):
            idx[i, j] = bi
            w[i, j] = 1.0 / (dist + 1e-5)
    w /= w.sum(axis=1, keepdims=True)
    _bindings[key] = (idx, w)
    return idx, w


def _deltas_for(lib, obj, mid, base_obj, base_state):
    """Blender-space per-vertex deltas for morph ``mid`` on ``obj``, or None."""
    n = len(obj.data.vertices)
    if obj == base_obj:
        return _dense(lib, base_state.graph.by_id.get(mid), n)
    # Fitted item: its own morph of the same id/name wins, otherwise follow the figure's surface.
    own = state_for(obj.layfigure_mesh.figure_path)
    base_entry = base_state.graph.by_id.get(mid)
    entry = own.graph.by_id.get(mid)
    if entry is None and base_entry:
        oid = own.graph.by_name.get(base_entry["name"])
        entry = own.graph.by_id.get(oid) if oid else None
    d = _dense(lib, entry, n)
    if d is not None:
        return d
    if base_obj is None:
        return None
    src = _dense(lib, base_entry, len(base_state.fig.verts))
    if src is None:
        return None
    idx, w = _binding(obj, base_obj, base_state.fig)
    out = (src[idx] * w[..., None]).sum(axis=1).astype(np.float32)
    return out if float(np.abs(out).max()) > 1e-6 else None


def _ensure_key(lib, obj, mid, base_obj, base_state):
    name = _key_name(mid)
    keys = obj.data.shape_keys
    if keys and name in keys.key_blocks:
        return keys.key_blocks[name]
    if (obj.name, mid) in _no_effect:
        return None
    d = _deltas_for(lib, obj, mid, base_obj, base_state)
    if d is None:
        _no_effect.add((obj.name, mid))
        return None
    if not obj.data.shape_keys:
        obj.shape_key_add(name="Basis", from_mix=False)
    kb = obj.shape_key_add(name=name, from_mix=False)
    kb.slider_min, kb.slider_max = -10.0, 10.0
    co = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
    obj.data.shape_keys.key_blocks[0].data.foreach_get("co", co)
    co += d.ravel()
    kb.data.foreach_set("co", co)
    owned = set(obj.get("layfigure_keys", []))
    owned.add(name)
    obj["layfigure_keys"] = sorted(owned)
    return kb


def base_mesh(arm):
    for m in meshes_of(arm):
        if m.layfigure_mesh.role == "BASE":
            return m
    return None


def evaluate(arm):
    if arm.get("layfigure_file_morphs"):
        file_morphs(arm)
    st = state_for(arm.layfigure.figure_path)
    raw = {it.name: it.raw for it in arm.layfigure.morphs if it.raw}
    return st, st.graph.evaluate(raw)


def apply(arm):
    """Re-evaluate every slider and push the result to shape keys and bone scales."""
    lib = get_library()
    st, (values, bones) = evaluate(arm)
    base = base_mesh(arm)
    for obj in meshes_of(arm):
        active = set()
        for mid, v in values.items():
            if abs(v) < 1e-6:
                continue
            kb = _ensure_key(lib, obj, mid, base, st)
            if kb is not None:
                kb.value = v
                active.add(kb.name)
        keys = obj.data.shape_keys
        if keys:
            for name in obj.get("layfigure_keys", []):
                if name not in active and name in keys.key_blocks:
                    keys.key_blocks[name].value = 0.0
        obj.data.update_tag()

    # Bone scale is applied live (uniform and along the bone's own DAZ axes); joint positions wait for "Fit Skeleton".
    if not arm.get("layfigure_inherit_scale"):               # (rigs built before bones kept their own scale as in DAZ)
        from .build import inherit_scale
        inherit_scale(arm.data, st.fig.bones)
        arm["layfigure_inherit_scale"] = True
    for name in arm.get("layfigure_scaled", []):
        pb = arm.pose.bones.get(name)
        if pb:
            pb.scale = (1.0, 1.0, 1.0)
    per = {}
    for (bone, prop), (total, factor) in bones.items():
        kind, _, axis = prop.partition("/")
        if kind == "scale" and axis in ("general", "x", "y", "z"):
            per.setdefault(bone, {"general": 1.0, "x": 1.0, "y": 1.0, "z": 1.0})[axis] = (1.0 + total) * factor
    daz_bones = {b.id: b for b in st.fig.bones}
    scaled = []
    for bone, sc in per.items():
        pb = arm.pose.bones.get(bone)
        if pb is None:
            continue
        g = sc["general"]
        axes = (sc["x"], sc["y"], sc["z"])
        if axes == (1.0, 1.0, 1.0):
            pb.scale = (g, g, g)
        else:
            pb.scale = tuple(g * v for v in bone_scale(pb, daz_bones.get(bone), axes))
        scaled.append(bone)
    arm["layfigure_scaled"] = scaled
    arm.layfigure.sex = figure_sex(arm)

    sig = hashlib.sha1(repr(sorted(
        (k, round(v[0], 4)) for k, v in bones.items()
        if k[1].startswith(("center_point", "end_point")))).encode()).hexdigest()[:12]
    arm.layfigure.rig_pending = sig
    return values, bones


def bone_scale(pb, daz_bone, axes):
    """The pose scale (along the Blender bone's own axes) for a DAZ scale ``axes`` (x, y, z) given along the DAZ bone's
    axes (its orientation), as rotations are turned (pose.daz_rotation). Off-axis parts (a bone rolled against its
    DAZ axes) are dropped: a pose bone scales along its own axes only."""
    from math import radians

    from mathutils import Euler, Matrix
    o = Euler([radians(a) for a in daz_bone.orientation], "XYZ").to_matrix() if daz_bone else Matrix.Identity(3)
    c = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)))       # DAZ (Y up) -> Blender (Z up)
    m = c @ (o @ Matrix.Diagonal(axes) @ o.transposed()) @ c.transposed()
    rest = pb.bone.matrix_local.to_3x3().normalized()
    local = rest.transposed() @ m @ rest
    return local[0][0], local[1][1], local[2][2]


def figure_sex(arm):
    """"F" or "M" when the dials in use lean that way clearly, else ""."""
    fem = sum(abs(m.raw) for m in arm.layfigure.morphs if m.raw and m.sex == "F" and m.kind == "SHAPE")
    mas = sum(abs(m.raw) for m in arm.layfigure.morphs if m.raw and m.sex == "M" and m.kind == "SHAPE")
    if fem > 0.3 and fem > 2 * mas:
        return "F"
    if mas > 0.3 and mas > 2 * fem:
        return "M"
    return ""


def clean_keys(arm):
    """Delete shape keys whose slider is back at zero."""
    removed = 0
    for obj in meshes_of(arm):
        keys = obj.data.shape_keys
        if not keys:
            continue
        keep = []
        animated = set(obj.get("layfigure_lipsync", []))
        for name in obj.get("layfigure_keys", []):
            kb = keys.key_blocks.get(name)
            if kb is not None and abs(kb.value) < 1e-6 and name not in animated:
                obj.shape_key_remove(kb)
                removed += 1
            elif kb is not None:
                keep.append(name)
        obj["layfigure_keys"] = keep
    return removed


# -- skeleton ------------------------------------------------------------------------
def fit_rig(context, arm):
    """Move joint rest positions to follow the current shape (DAZ 'adjust rigging to shape')."""
    lib = get_library()
    _st, (_values, bones) = evaluate(arm)
    rest = {}
    # (each mesh by its geometry too: a file can hold several garments, each with its own skeleton)
    paths = [(arm.layfigure.figure_path, None)] + [(m.layfigure_mesh.figure_path, m.layfigure_mesh.geometry_id or None)
                                                for m in meshes_of(arm)]
    for p, geo in paths:
        try:
            fig = state_for(p).fig if p == arm.layfigure.figure_path else load_figure(lib, p, None, geo)
        except (FileNotFoundError, ValueError):
            continue
        for b in fig.bones:
            rest.setdefault(b.id, b)

    offsets = {}
    for (bone, prop), (total, _factor) in bones.items():
        part, _, axis = prop.partition("/")
        if part in ("center_point", "end_point") and axis in "xyz" and axis:
            offsets.setdefault(bone, {"center_point": [0.0] * 3, "end_point": [0.0] * 3})[part]["xyz".index(axis)] += total

    for o in context.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    moved = 0
    for eb in arm.data.edit_bones:
        b = rest.get(eb.name)
        if b is None:
            continue
        off = offsets.get(eb.name)
        c = [b.center[i] + (off["center_point"][i] if off else 0.0) for i in range(3)]
        e = [b.end[i] + (off["end_point"][i] if off else 0.0) for i in range(3)]
        head, tail = d2b(c), d2b(e)
        if sum((tail[i] - head[i]) ** 2 for i in range(3)) < 1e-8:
            tail = (head[0], head[1], head[2] + 0.01)
        eb.head, eb.tail = head, tail
        moved += 1 if off else 0
    bpy.ops.object.mode_set(mode="OBJECT")
    arm.layfigure.rig_applied = arm.layfigure.rig_pending
    return moved

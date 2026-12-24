"""Find loadable .duf files in the libraries and load them into the scene."""
import json
import os
import re

import bpy
import numpy as np

from ..dson import applied
from ..dson.figure import bone_alias, bone_names, conform_to, load_figure
from ..dson.scene import asset_type, find_figure, parse_scene
from . import build, runtime
from .common import cache_dir, figure_of, get_library, meshes_of

KINDS = {
    "character": "CHARACTER", "figure": "CHARACTER", "scene": "CHARACTER", "scene_subset": "CHARACTER",
    "preset_shape": "SHAPE",
    "wearable": "WEARABLE", "prop": "WEARABLE",
    "preset_material": "MATERIAL", "preset_hierarchical_material": "MATERIAL",
    "preset_pose": "POSE", "preset_hierarchical_pose": "POSE",
}
MATERIAL_TYPES = ("preset_material", "preset_hierarchical_material")
_GROUPS_RE = re.compile(r'"groups"\s*:\s*\[([^\]]*)\]')
_GEOMETRY_RE = re.compile(r'"geometry"\s*:\s*"([^"]*)"')
_STRING_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')


def apply_own_offsets(lib, objects):
    """Bring pieces built before Layfigure read them up to date: what each piece's .duf does to its own geometry
    - its own dials (boots 4.65 cm down into place, a cloak's "Cape Back") and Mesh Grabber edits - added
    to its mesh and every shape key, as an import now does (make()). A base figure gets the edits only (its dials are
    sliders). Pieces already done carry "layfigure_own_offsets" and are left alone; nothing else on them changes.
    -> ([(object, notes, moved cm)] changed, [(object, error)] not read)"""
    scenes, changed, failed = {}, [], []
    for o in objects:
        bm = getattr(o, "layfigure_mesh", None)
        if o.type != "MESH" or bm is None or not bm.source or not bm.figure_path or "layfigure_own_offsets" in o:
            continue
        n = len(o.data.vertices)
        try:
            if bm.source not in scenes:
                scenes[bm.source] = parse_scene(lib, bm.source)
            inst = find_figure(scenes[bm.source].figures, bm.figure_path, bm.geometry_id)
            off, notes = applied.own_offsets(lib, lib.load(bm.source), bm.source, inst, n,
                                             morphs=bm.role != "BASE") if inst is not None else (None, [])
        except (FileNotFoundError, ValueError, KeyError, IndexError) as e:
            failed.append((o, f"{type(e).__name__}: {e}"))
            continue
        o["layfigure_own_offsets"] = notes
        if off is None:
            continue
        d = build.to_blender_array(off).astype(np.float64)
        for data in [o.data.vertices] + ([kb.data for kb in o.data.shape_keys.key_blocks] if o.data.shape_keys else []):
            co = np.empty(n * 3, np.float64)
            data.foreach_get("co", co)
            data.foreach_set("co", (co.reshape(-1, 3) + d).ravel())
        o.data.update()
        changed.append((o, notes, float(np.linalg.norm(d, axis=1).max()) * 100))
    return changed, failed


def conform_groups(lib, arm):
    """The vertex groups of ``arm``'s worn pieces built before Layfigure conformed them (figure.conform_to) put on
    the figure's bones: a Genesis 8 garment's "lThighBend" group rode a bone of its own beside the figure's lThigh,
    which never moved it. All of a piece's bone groups are read first, then written by the figure's ids (Genesis 8's
    lCarpal4 is the id lCarpal2, its lCarpal2 the id lCarpal2-1: renamed one by one they would mix). A piece already
    on the figure's bones is left as it is. -> [(piece, groups moved)]"""
    try:
        names, ids = bone_names(lib.load(arm.layfigure.figure_path).get("node_library") or [])
    except (FileNotFoundError, ValueError):
        return []
    if not names:
        return []
    bones = arm.data.bones
    out = []
    for o in meshes_of(arm):
        if o.layfigure_mesh.role == "BASE":
            continue
        keys = [g.name for g in o.vertex_groups if g.name in bones]
        to = bone_alias(names, ids, keys)
        moved = [k for k in keys if to(k) != k and to(k) in bones]
        if not moved:
            continue
        old = {g.index: g.name for g in o.vertex_groups if g.name in keys}
        acc = {}
        for v in o.data.vertices:
            for e in v.groups:
                k = old.get(e.group)
                if k is not None:
                    d = acc.setdefault(to(k), {})
                    d[v.index] = d.get(v.index, 0.0) + e.weight
        for k in keys:
            o.vertex_groups.remove(o.vertex_groups[k])
        for k, d in acc.items():
            g = o.vertex_groups.new(name=k)
            for vi, w in d.items():
                g.add([vi], min(w, 1.0), "REPLACE")
        out.append((o, len(moved)))
    return out


def material_targets(real):
    """The surfaces a material preset paints, as "geometry|surface" lines.

    Read with a text scan of the scene section rather than a full parse, so indexing a
    few thousand presets stays well under a second.
    """
    import gzip
    from urllib.parse import unquote
    try:
        with open(real, "rb") as f:
            magic = f.read(2)
        with (gzip.open if magic == b"\x1f\x8b" else open)(real, "rb") as f:
            data = f.read()
    except (OSError, EOFError):
        return ""
    i = data.rfind(b'"scene"')
    if i < 0:
        return ""
    text = data[i:].decode("utf-8", "replace")
    out = []
    for m in _GROUPS_RE.finditer(text):
        head = text[max(0, m.start() - 400):m.start()]
        head = head[head.rfind("{"):] if "{" in head else head
        geo = _GEOMETRY_RE.findall(head)
        geo = unquote(geo[-1]).lstrip("#") if geo else ""
        for name in _STRING_RE.findall(m.group(1)):
            line = f"{geo}|{name}"
            if line not in out:
                out.append(line)
    return "\n".join(out)


PEOPLE_ITEM_FOLDERS = ("clothing", "hair", "props", "accessories", "anatomy")


def classify(asset_kind, rel):
    """Browser tab for a file, from its asset type and where it lives in the library."""
    kind = KINDS.get(asset_kind)
    if kind in ("SHAPE", "MATERIAL", "POSE", None) or asset_kind == "wearable":
        return kind
    parts = rel.strip("/").lower().split("/")
    top = parts[0] if parts else ""
    if top == "people":
        # Clothing sets and hand props saved as scene subsets belong with the wearables.
        if asset_kind != "character" and any(p in PEOPLE_ITEM_FOLDERS for p in parts[2:-1]):
            return "WEARABLE"
        return "CHARACTER"
    if top == "animals":
        return "CHARACTER"
    return "ENVIRONMENT"            # Environments, Props, Scenes, Vehicles, Architecture ...


# Content tabs for things a figure wears or holds (rows of kind WEARABLE)
EQUIPMENT_WORDS = {"sword", "swords", "dagger", "daggers", "daggar", "daggars", "knife", "knives", "axe", "axes",
                   "mace", "spear", "spears", "shield", "shields", "bow", "bows", "arrow", "arrows", "quiver", "gun",
                   "guns", "pistol", "pistols", "rifle", "staff", "katana", "weapon", "weapons", "scabbard", "sheath",
                   "holster", "blade", "hammer", "club", "whip", "wand", "surfboard", "skateboard", "umbrella",
                   "torch", "lance", "trident", "gladius", "sica", "pugio", "prop", "props"}
HAIR_WORDS = {"hair", "hairs", "wig", "ponytail", "braid", "braids", "bun", "buns", "beard", "mustache",
              "moustache", "sideburns", "updo", "bangs"}
CLOTHES_WORDS = {"outfit", "outfits", "clothing", "clothes", "dress", "skirt", "shirt", "top", "pants", "trousers",
                 "shorts", "jeans", "shoes", "shoe", "boots", "boot", "sandals", "heels", "bikini", "swimsuit",
                 "jacket", "coat", "gloves", "hat", "cap", "helmet", "armor", "armour", "suit", "bodysuit", "socks",
                 "stockings", "bra", "panty", "panties", "underwear", "lingerie", "belt", "cape", "cloak", "robe",
                 "vest", "tunic", "corset", "hoodie", "sweater", "leggings", "uniform", "costume", "tie", "scarf",
                 # accessories: worn, so with the clothes
                 "earring", "earrings", "necklace", "bracelet", "bracelets", "bangle", "bangles", "anklet", "ring",
                 "rings", "choker", "pendant", "brooch", "jewelry", "jewellery", "glasses", "sunglasses", "goggles",
                 "watch", "bag", "handbag", "purse", "backpack", "tiara", "crown", "headband", "hairband", "mask",
                 "piercing", "piercings"}
ANATOMY_WORDS = {"eye", "eyes", "eyelashes", "lashes", "brows", "eyebrows", "brow", "tear", "tears", "mouth",
                 "teeth", "tongue", "braces", "navel", "nipples", "iris", "socket", "lip", "lips", "geograft"}
PROP_FOLDERS = {"props", "developer kit"}


def _name_words(name):
    """Words of a file or folder name: camel case and runs of capitals split ("CoenHair" -> coen hair, "UGHammer" ->
    ug hammer), each word and each pair of neighbours joined ("Surf Board" -> surfboard)."""
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", name)
    words = re.findall(r"[a-z]+", name.lower())
    return set(words) | {a + b for a, b in zip(words, words[1:])}


def wearable_tab(rel):
    """Which Content tab a wearable goes in: "HAIR", "CLOTHES" (with the accessories: jewellery, glasses, bags) or
    "PROPS" (things held or carried - weapons, a surfboard - and add-on pieces: eyes, mouth, tear, lashes, brows,
    braces). In order: a weapon or other equipment by its name (unless the name says clothes or hair: a Club Dress, Bow
    Braids Hair), the folder it is in (People/<figure>/Hair, /Clothing, /Anatomy), what its name says, then the
    folder (Accessories: clothes; Props, Developer Kit: props) and the words of the folders above it."""
    parts = rel.strip("/").split("/")
    folders = [p.lower() for p in parts[:-1]]
    words = _name_words(parts[-1].rsplit(".", 1)[0]) if parts else set()
    if words & EQUIPMENT_WORDS and not words & (CLOTHES_WORDS | HAIR_WORDS):
        return "PROPS"
    if "hair" in folders:
        return "HAIR"
    if "clothing" in folders or "clothes" in folders:
        return "CLOTHES"
    if "anatomy" in folders:
        return "HAIR" if words & HAIR_WORDS else "PROPS"
    if words & HAIR_WORDS:
        return "HAIR"
    if words & ANATOMY_WORDS:
        return "PROPS"
    if words & CLOTHES_WORDS:
        return "CLOTHES"
    if "accessories" in folders:
        return "CLOTHES"
    if set(folders) & PROP_FOLDERS:
        return "PROPS"
    above = set().union(*(_name_words(p) for p in parts[:-1])) if len(parts) > 1 else set()
    if above & EQUIPMENT_WORDS:
        return "PROPS"
    if above & HAIR_WORDS:
        return "HAIR"
    return "CLOTHES" if above & CLOTHES_WORDS else "PROPS"


SKIP_DIRS = {"data", "runtime", "documentation", "readme's", "readmes", "scripts"}


def _thumb(real):
    """The picture beside a .duf (name.png, name.duf.png or name.tip.png), or ""."""
    stem = real[:-4]
    return next((t for t in (stem + ".png", real + ".png", stem + ".tip.png") if os.path.isfile(t)), "")


def scan(lib):
    """List loadable .duf files as dicts; file types are cached between sessions. A file several libraries hold
    (the same library path, any case) is listed once, from the preferred library (lib.roots order: the ones in
    the home folder first), which is also the one loading it reads."""
    cache_file = os.path.join(cache_dir(), "content-index-v2.json")
    try:
        with open(cache_file, encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    out, fresh, kept = [], {}, {}
    nested = {os.path.normcase(r) for r in lib.roots}
    for root in lib.roots:
        for d, dirs, files in os.walk(root):
            # another library root inside this one is scanned as its own root, not twice
            dirs[:] = [x for x in dirs if os.path.normcase(os.path.join(d, x)) not in nested]
            if d == root:
                dirs[:] = [x for x in dirs if x.lower() not in SKIP_DIRS and not x.startswith(".")]
            for n in files:
                if not n.lower().endswith(".duf"):
                    continue
                real = os.path.join(d, n)
                rel = lib.relpath(real)
                if rel.lower() in kept:                 # already listed from a preferred library: only its picture,
                    e = kept[rel.lower()]               # when the copy listed has none
                    if e is not None and not e["thumb"]:
                        e["thumb"] = _thumb(real)
                    continue
                kept[rel.lower()] = None
                try:
                    stamp = f"{int(os.path.getmtime(real))}:{os.path.getsize(real)}"
                except OSError:
                    continue
                hit = known.get(real)
                if hit and hit[0] == stamp:
                    kind_raw, targets = hit[1], hit[2]
                else:
                    kind_raw = asset_type(real)
                    targets = material_targets(real) if kind_raw in MATERIAL_TYPES else ""
                fresh[real] = [stamp, kind_raw, targets]
                kind = classify(kind_raw, rel)
                if not kind:
                    continue
                out.append({"name": n[:-4], "path": rel, "kind": kind, "thumb": _thumb(real),
                            "targets": targets,
                            "folder": os.path.relpath(d, root).replace(os.sep, "/")})
                kept[rel.lower()] = out[-1]
    try:
        with open(cache_file + ".tmp", "w", encoding="utf-8") as f:
            json.dump(fresh, f)
        os.replace(cache_file + ".tmp", cache_file)
    except OSError:
        pass
    out.sort(key=lambda x: (x["folder"].lower(), x["name"].lower()))
    return out


LIGHT_WORDS = {"light", "lights", "lamp", "lamps", "lantern", "lanterns", "bulb", "bulbs",
               "chandelier", "sconce", "spotlight", "streetlight", "flashlight", "candle", "candles"}
NOT_LIGHT_WORDS = {"switch", "switches"}


def is_light_name(name):
    """True for names like "Ceiling Light 02", "DeskLamp", "street_lamp"; not "Lightning"."""
    words = [w.lower() for w in re.findall(r"[A-Za-z][a-z]*", re.sub(r"([a-z])([A-Z])", r"\1 \2", name))]
    return any(w in LIGHT_WORDS for w in words) and not any(w in NOT_LIGHT_WORDS for w in words)


def add_light(collection, obj):
    """Put a point light at the centre of a light-like object and let its glow out."""
    from mathutils import Matrix, Vector
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    centre = sum(corners, Vector()) / 8.0
    size = [max(c[i] for c in corners) - min(c[i] for c in corners) for i in range(3)]
    data = bpy.data.lights.new(obj.name + " Light", "POINT")
    data.energy = 150.0
    data.shadow_soft_size = max(0.02, min(size) / 4.0)
    colour = next((s.material["layfigure_emissive"] for s in obj.material_slots
                   if s.material and "layfigure_emissive" in s.material), None)
    data.color = tuple(colour) if colour else (1.0, 0.93, 0.82)
    light = bpy.data.objects.new(data.name, data)
    collection.objects.link(light)
    light.parent = obj
    light.matrix_parent_inverse = obj.matrix_world.inverted()
    light.matrix_world = Matrix.Translation(centre)
    obj.visible_shadow = False            # the fixture must not swallow its own light
    light["layfigure_auto_light"] = True
    return light


def _has_colour_maps(obj):
    return any(s.material and any(n.type == "TEX_IMAGE" for n in s.material.node_tree.nodes)
               for s in obj.material_slots)


def default_skin(lib, rel):
    """A skin material preset for the figure family of ``rel`` (``/People/<family>/...``)."""
    parts = rel.strip("/").split("/")
    if len(parts) < 3 or parts[0].lower() != "people":
        return None
    prefix = f"/people/{parts[1].lower()}/"
    found = [e for e in scan(lib) if e["kind"] == "MATERIAL" and e["path"].lower().startswith(prefix)
             and not any(x in e["path"].lower() for x in ("/clothing/", "/hair/", "/anatomy/", "/props/"))]
    for suffix in ("all mat", "skin mat", "mat"):
        hits = sorted((e for e in found if e["name"].lower().endswith(suffix)),
                      key=lambda e: ("base" not in e["name"].lower(), e["name"].lower()))
        if hits:
            return hits[0]
    return None


def show_textures(context):
    """Solid viewports show plain colours by default; switch them to show textures."""
    screen = getattr(context, "screen", None)
    for area in (screen.areas if screen else ()):
        if area.type == "VIEW_3D":
            shading = area.spaces.active.shading
            if shading.type == "SOLID" and shading.color_type != "TEXTURE":
                shading.color_type = "TEXTURE"


_AXIS = None


def _world_matrices(lib, scene):
    """Blender-space world matrix for every placed scene node (set pieces, props, figures)."""
    global _AXIS
    from math import radians

    from mathutils import Matrix

    from ..dson.library import vec3
    from .common import SCALE
    if _AXIS is None:
        _AXIS = Matrix(((SCALE, 0, 0, 0), (0, 0, -SCALE, 0), (0, SCALE, 0, 0), (0, 0, 0, 1)))
    conv, conv_inv = _AXIS, _AXIS.inverted()
    defaults, local, world = {}, {}, {}

    def node_defaults(x):
        key = (x.path, x.node_id)
        if key not in defaults:
            d = {"center": [0.0, 0.0, 0.0], "order": "XYZ", "t": [0.0] * 3, "r": [0.0] * 3, "s": [1.0] * 3, "g": 1.0}
            try:
                node = next((n for n in lib.load(x.path).get("node_library", ()) if n.get("id") == x.node_id), None)
            except (FileNotFoundError, ValueError, TypeError):
                node = None
            if node:
                d["center"] = vec3(node.get("center_point"))
                d["order"] = node.get("rotation_order", "XYZ")
                d["t"], d["r"] = vec3(node.get("translation")), vec3(node.get("rotation"))
                d["s"] = vec3(node.get("scale"), (1.0, 1.0, 1.0))
                gs = node.get("general_scale")
                if isinstance(gs, dict) and isinstance(gs.get("value"), (int, float)):
                    d["g"] = float(gs["value"])
            defaults[key] = d
        return defaults[key]

    def local_of(x):
        d = node_defaults(x) if x.path else {"center": [0.0] * 3, "order": "XYZ", "t": [0.0] * 3,
                                               "r": [0.0] * 3, "s": [1.0] * 3, "g": 1.0}
        t = [x.translation.get(a, d["t"][i]) for i, a in enumerate("xyz")]
        r = [x.rotation.get(a, d["r"][i]) for i, a in enumerate("xyz")]
        g = x.general_scale if x.general_scale is not None else d["g"]
        sc = [x.scale.get(a, d["s"][i]) * g for i, a in enumerate("xyz")]
        rot = Matrix.Identity(4)
        for axis in d["order"]:                      # first listed axis is applied first
            if axis in "XYZ":
                rot = Matrix.Rotation(radians(r["XYZ".index(axis)]), 4, axis) @ rot
        c = [getattr(x, "center", {}).get(a, d["center"][i]) for i, a in enumerate("xyz")]
        return (Matrix.Translation((c[0] + t[0], c[1] + t[1], c[2] + t[2])) @ rot
                @ Matrix.Diagonal((sc[0], sc[1], sc[2], 1.0)) @ Matrix.Translation((-c[0], -c[1], -c[2])))

    def world_of(nid, depth=0):
        if nid in world:
            return world[nid]
        x = scene.nodes.get(nid)
        if x is None or depth > 64:
            return Matrix.Identity(4)
        if nid not in local:
            local[nid] = local_of(x)
        m = world_of(x.parent, depth + 1) @ local[nid] if x.parent in scene.nodes else local[nid]
        world[nid] = m
        return m

    return {inst.id: conv @ world_of(inst.id) @ conv_inv for inst in scene.figures}


def _tab_of(lib, rel):
    """The browser kind of a library file (classify): "CHARACTER", "WEARABLE", "ENVIRONMENT"..."""
    real = lib.resolve(rel)
    return classify(asset_type(real), rel) if real else None


def _bone_ids(lib, inst, names=False):
    """The bone ids of the figure node ``inst`` in its .dsf (its skeleton), with ``names`` their names too (Genesis 8:
    id lCarpal2 is named lCarpal4), or an empty set."""
    try:
        nodes = lib.load(inst.path).get("node_library") or []
    except (FileNotFoundError, ValueError):
        return set()
    root = inst.node_id or next((n.get("id") for n in nodes if n.get("type") == "figure"), None)
    members, out = {root}, set()
    for n in nodes:                              # (a bone's parent comes before it in DAZ's node lists)
        parent = (n.get("parent") or "").lstrip("#")
        if n.get("type") == "bone" and parent in members:
            members.add(n.get("id"))
            out.add(n.get("id"))
            if names and n.get("name"):
                out.add(n["name"])
    return out


def _is_figure_node(lib, inst):
    """Is the scene node ``inst`` a figure (a skeleton of its own) in its .dsf, rather than a prop or a bone?"""
    try:
        nodes = lib.load(inst.path).get("node_library") or []
    except (FileNotFoundError, ValueError):
        return False
    node = next((n for n in nodes if n.get("id") == inst.node_id), None) if inst.node_id else \
        next((n for n in nodes if n.get("type") == "figure"), None)
    return bool(node) and node.get("type") == "figure"


class CannotMerge(Exception):
    pass


def is_character(lib, rel):
    """Would loading ``rel`` bring in a figure of its own (rather than apply to one)?"""
    real = lib.resolve(rel)
    return bool(real) and classify(asset_type(real), rel) == "CHARACTER"


def follow_vertices(context, obj, target, vertices, vertex_count=None):
    """Parent ``obj`` to the mesh ``target`` on three of ``vertices`` (Vertex (Triangle): the widest triangle of them
    at rest), where it stands relative to the target's REST: its own mesh with no shape and its rig at rest. Then it
    moves as those vertices move from there, as DAZ's follow node does - also when the figure it is loaded onto is
    already posed or shaped. -> None, or why it was not (no target mesh, vertex indices of another mesh)."""
    import itertools
    import numpy as np
    from mathutils import Matrix
    if target is None or target.type != "MESH":
        return "the followed garment was not loaded"
    n = len(target.data.vertices)
    if vertex_count is not None and vertex_count != n:
        return f"its vertices index a {vertex_count}-vertex mesh, '{target.name}' has {n}"
    vs = sorted({int(v) for v in vertices if 0 <= int(v) < n})
    if len(vs) < 3:
        return f"{len(vs)} reference vertices"
    co = np.array([target.data.vertices[v].co[:] for v in vs], np.float64)
    if len(vs) > 40:                                   # (C(40, 3) = 9880 triangles: a spread subset beyond that)
        keep = np.linspace(0, len(vs) - 1, 40).astype(int)
        vs, co = [vs[i] for i in keep], co[keep]
    best, tri = -1.0, None
    for a, b, c in itertools.combinations(range(len(vs)), 3):
        area = np.linalg.norm(np.cross(co[b] - co[a], co[c] - co[a]))
        if area > best:
            best, tri = area, (vs[a], vs[b], vs[c])
    if best <= 1e-12:
        return "its reference vertices are all in a line"
    mw = obj.matrix_world.copy()
    obj.parent, obj.parent_type = target, "VERTEX_3"
    obj.parent_vertices = tri
    obj.matrix_parent_inverse = Matrix.Identity(4)
    # the triangle's frame from the target at rest: its rig's rest position, its basis shape only, no other modifier
    rigs = [m.object for m in target.modifiers if m.type == "ARMATURE" and m.object is not None]
    held = [(a.data, a.data.pose_position) for a in rigs]
    mods = [(m, m.show_viewport) for m in target.modifiers if m.type != "ARMATURE"]
    only, key = target.show_only_shape_key, target.active_shape_key_index
    try:
        for d, _p in held:
            d.pose_position = "REST"
        for m, _on in mods:
            m.show_viewport = False
        if target.data.shape_keys is not None:
            target.show_only_shape_key, target.active_shape_key_index = True, 0
        context.view_layer.update()
        frame = obj.matrix_world @ obj.matrix_basis.inverted()
    finally:
        for d, pos in held:
            d.pose_position = pos
        for m, on in mods:
            m.show_viewport = on
        target.show_only_shape_key, target.active_shape_key_index = only, key
    obj.matrix_parent_inverse = frame.inverted() @ mw @ obj.matrix_basis.inverted()
    context.view_layer.update()
    return None


def load(context, rel, report=None, merge=False):
    """Load a character/scene/wearable .duf, or apply a shaping preset to the active figure.

    With ``merge`` a character file is applied to the selected figure instead of adding a
    second one: its shape and skin replace the figure's, and whatever the file fits to
    its character (hair, clothing) is added to the selected figure.

    Returns ``(new figure armatures, messages)``.
    """
    lib = get_library()
    scene = parse_scene(lib, rel)
    selected = figure_of(context.active_object) if context.active_object else None
    collection = context.collection
    msgs, created, armatures, new_objects = [], {}, [], {}

    bases = [f for f in scene.figures if not f.conform_target]
    followers = [f for f in scene.figures if f.conform_target]
    # Only in a wearable's file (Content: Clothes, Hair, Props) - scenes keep their figures as they are:
    wearable = _tab_of(lib, rel) == "WEARABLE"
    if wearable:
        # A figure with a few bones of its own parented straight to another figure's root (DAZ's dForce Mohawk
        # sample: the hair saved parented, not fitted; its bones a handful of the figure's) is fitted to that figure:
        # on a rig of its own it stayed behind when she moved. (A whole second figure carried by the first is not.)
        figure_ids = {f.id for f in bases if _is_figure_node(lib, f)}
        by_id = {f.id: f for f in bases}
        for f in list(bases):
            parent = by_id.get(f.parent) if f.parent in figure_ids else None
            if parent is None or f.parent_bone or getattr(f, "follow", None) or not _is_figure_node(lib, f):
                continue
            own, theirs = _bone_ids(lib, f), _bone_ids(lib, parent)
            if own and own <= _bone_ids(lib, parent, names=True) and len(own) * 2 < len(theirs):
                f.conform_target = f.parent
                bases.remove(f)
                followers.append(f)
    # A wearable saved with the figure it is worn by (that Mohawk file holds a Genesis 8 Female too): fitted to a
    # selected figure of that kind (a Genesis 8.1 Female too), the file's own copy of the figure is not loaded again.
    if wearable and selected is not None and not merge and followers:
        from .match import generation
        mine = generation(selected.layfigure.figure_path or "")
        for f in list(bases):
            theirs = generation(f.path)
            same = f.path.lower() == (selected.layfigure.figure_path or "").lower() or (
                mine and theirs and mine[0] == theirs[0] and (not mine[1] or not theirs[1] or mine[1] == theirs[1]))
            if same and any(x.conform_target == f.id for x in followers):
                created[f.id] = selected
                bases.remove(f)
                msgs.append(f"'{f.label}' in the file is the kind of figure selected: its items go on '{selected.name}'")

    def materials(obj, fig, inst):
        mats = [m for m in scene.materials if m.geometry_inst in (inst.geometry_inst, inst.geometry_id)]
        build.assign_materials(lib, obj, fig, mats)

    def make(inst, target_arm):
        try:
            fig = load_figure(lib, inst.path, inst.node_id, inst.geometry_id)
        except FileNotFoundError:
            msgs.append(f"missing asset: {inst.path}")
            return None
        msgs.extend(fig.warnings)
        if not fig.verts:
            return None
        if target_arm is not None:                         # its bones as the figure's (Genesis 8: lThighBend is lThigh)
            try:
                conform_to(fig, lib.load(target_arm.layfigure.figure_path).get("node_library") or [])
            except (FileNotFoundError, ValueError):
                pass
        # what the file does to this figure's own geometry: a garment's own dials (boots into place,
        # a cape) and Mesh Grabber edits, in its mesh; a figure of its own keeps its dials as sliders
        # (a morph saved in the file, a character's whole shape: runtime.file_morphs) and gets only the edits
        base_fig = target_arm is None and bool(fig.bones)
        try:
            off, notes = applied.own_offsets(lib, lib.load(rel), rel, inst, len(fig.verts), morphs=not base_fig)
        except (FileNotFoundError, ValueError):
            off, notes = None, []
        if off is not None:
            fig.verts = [[v[0] + o[0], v[1] + o[1], v[2] + o[2]] for v, o in zip(fig.verts, off)]
            msgs.append(f"'{inst.label}': " + ", ".join(notes) + " applied to its mesh")
        obj = build.build_mesh(lib, fig, inst.label, collection)
        new_objects[inst.id] = obj
        obj.layfigure_mesh.figure_path = inst.path
        obj.layfigure_mesh.label = inst.label
        obj.layfigure_mesh.source = rel
        obj.layfigure_mesh.geometry_id = inst.geometry_id or ""
        obj.layfigure_mesh.node_id = inst.node_id or ""
        obj.layfigure_mesh.node_inst = inst.id or ""
        obj["layfigure_own_offsets"] = notes                  # (applied: never twice, e.g. by a repair of old scenes)
        materials(obj, fig, inst)
        if target_arm is not None:
            build.add_missing_bones(context, target_arm, fig)
            if fig.lines and not fig.weights:               # strand hair: weighted from the scalp under each root
                from . import hair
                if hair.weight_strands(obj, runtime.base_mesh(target_arm)):
                    msgs.append(f"'{inst.label}': strands follow the head")
            build.bind(obj, target_arm)
            obj.layfigure_mesh.role = "FOLLOWER"
            return target_arm
        if not fig.bones:
            obj.layfigure_mesh.role = "PROP"
            return None
        arm = build.build_armature(context, fig, inst.label + " Rig", collection)
        arm.layfigure.is_figure = True
        arm.layfigure.figure_path = inst.path
        arm.layfigure.source = rel
        build.bind(obj, arm)
        obj.layfigure_mesh.role = "BASE"
        armatures.append((arm, inst))
        return arm

    if merge:
        if selected is None:
            raise CannotMerge("select the figure to merge into first")
        same = next((f for f in bases if f.path.lower() == selected.layfigure.figure_path.lower()), None)
        if same is None:
            raise CannotMerge(f"'{rel.rsplit('/', 1)[-1]}' is built on a different figure than "
                              f"'{selected.name}'; use Load New")
        body = runtime.base_mesh(selected)
        from ..dson.scene import MaterialInst
        skins = [MaterialInst(m.name, None, m.groups, m.channels, m.uv_set) for m in scene.materials
                 if m.geometry_inst in (same.geometry_inst, same.geometry_id)]
        painted = build.apply_material_preset(lib, [body], skins) if body is not None else 0
        st = runtime.state_for(selected.layfigure.figure_path)
        values = {e["id"]: e["default"] for e in st.entries if e["default"]}
        values.update(scene.morph_values.get(same.id, {}))
        if runtime.file_morphs(selected, rel):           # morphs saved in the file (a character's whole shape)
            for m in applied.own_modifiers(lib, lib.load(rel), rel, same):
                if m["kind"] == "morph" and m["in_file"]:
                    values.setdefault(m["id"], m["value"])
            runtime.populate_morphs(selected, {it.name: it.raw for it in selected.layfigure.morphs if it.raw})
        runtime.set_values(selected, values, replace=True)
        selected.layfigure.source = rel
        selected["layfigure_merged_from"] = same.label
        created[same.id] = selected
        followers = [f for f in followers if f.conform_target == same.id]
        bases = []
        msgs.append(f"merged '{same.label}' into '{selected.name}': shape applied, {painted} surfaces painted"
                    + (f", {len(followers)} fitted item(s) added" if followers else ""))

    for inst in bases:
        created[inst.id] = make(inst, None)
    for inst in followers:
        target = created.get(inst.conform_target) or selected
        if target is None:
            msgs.append(f"'{inst.label}' has nothing to fit to; loaded on its own")
        created[inst.id] = make(inst, target)

    # Put set pieces and figures where the scene file places them.
    placed = _world_matrices(lib, scene)
    rigs = {inst.id: arm for arm, inst in armatures}
    for inst in bases:
        m = placed.get(inst.id)
        if m is None:
            continue
        obj = rigs.get(inst.id) or new_objects.get(inst.id)
        if obj is not None:
            obj.matrix_world = m

    # Rigid pieces a wearable pins to a bone of the figure ("name://@selection/head:": hair shells, a scabbard on the
    # chest): parented to that bone where they were placed, so they move with it (unparented they stayed behind).
    for inst in bases:
        obj, bone = new_objects.get(inst.id), getattr(inst, "parent_bone", None)
        target = selected if inst.parent == "@selection" else created.get(inst.parent)
        if obj is None or not bone or target is None or obj.parent is not None or bone not in target.data.bones:
            continue
        mw = obj.matrix_world.copy()
        obj.parent, obj.parent_type, obj.parent_bone = target, "BONE", bone
        obj.matrix_world = mw
        msgs.append(f"'{inst.label}' attached to {target.name}'s {bone}")

    # Pieces on a DAZ Rigid Follow Node (a buckle on a coat's belt tail, holsters and pistols
    # on a gun belt): parented to the followed garment's mesh on three of the node's reference vertices, where they
    # were placed (before the shape below, as DAZ saved them), so they ride those vertices through posing, shape and
    # cloth sim as the follow node does. Unparented they stayed behind as loose props.
    # (the garments were just parented to their figure: their matrix_world is Blender's only after an update - an
    # edit-mode switch adding a garment's own bones had done it, so a figure moved aside put the buckle 2.3 m off)
    context.view_layer.update()
    for inst in bases:
        obj = rigs.get(inst.id) or new_objects.get(inst.id)     # (a rigged prop: its rig follows)
        fo = scene.follows.get(getattr(inst, "follow", None) or "")
        if obj is None or fo is None or obj.parent is not None:
            continue
        # following the figure it is worn on (a piercing on the skin), else a garment this file loads
        on_skin = fo.target == "@selection" and selected is not None
        target = runtime.base_mesh(selected) if on_skin else new_objects.get(fo.target)
        # its DAZ place is in the file's frame; the garment stands where the figure wearing it stands (a figure
        # moved aside, or turned): relative to the garment's own place in that frame
        frame = placed.get(fo.target)
        if target is not None and frame is not None:
            obj.matrix_world = target.matrix_world @ frame.inverted() @ obj.matrix_world
        elif on_skin:
            obj.matrix_world = selected.matrix_world @ obj.matrix_world
        why = follow_vertices(context, obj, target, fo.vertices, fo.vertex_count)
        msgs.append(f"'{inst.label}' follows {target.name}" if why is None and target is not None else
                    f"'{inst.label}' is on a follow node of '{fo.target}' but stays loose: {why}")

    for arm, inst in armatures:
        # (morphs saved in this file for the figure: sliders at the file's values)
        values = dict(scene.morph_values.get(inst.id, {}))
        if runtime.file_morphs(arm, rel):
            for m in applied.own_modifiers(lib, lib.load(rel), rel, inst):
                if m["kind"] == "morph" and m["in_file"]:
                    values.setdefault(m["id"], m["value"])
        runtime.populate_morphs(arm, values)
        runtime.apply(arm)

    options = context.window_manager.layfigure
    if options.auto_skin:
        for arm, inst in armatures:
            body = runtime.base_mesh(arm)
            if body is None or _has_colour_maps(body):
                continue
            skin = default_skin(lib, rel)
            if skin:
                from .common import meshes_of as _meshes
                n = build.apply_material_preset(lib, _meshes(arm), parse_scene(lib, skin["path"]).materials)
                if n:
                    msgs.append(f"'{inst.label}' has no skin of its own; applied '{skin['name']}'")

    if options.add_lights and not rel.strip("/").lower().startswith("people/"):
        lights = 0
        for inst in bases:
            obj = new_objects.get(inst.id)
            if obj is not None and is_light_name(inst.label or inst.id):
                add_light(collection, obj)
                lights += 1
        if lights:
            msgs.append(f"{lights} light(s) added to objects named like lights")
    if new_objects:
        show_textures(context)
        from .hair import is_strands, update_strands
        for obj in new_objects.values():                # strand hair: its shader from its textures
            if obj is not None and is_strands(obj):
                update_strands(obj)

    if scene.type in ("preset_pose", "preset_hierarchical_pose"):
        if selected is None:
            msgs.append("select a figure before applying a pose")
        else:
            from . import pose as _pose
            bones, dials = _pose.apply_preset(selected, scene)
            msgs.append(f"pose applied: {bones} bones, {dials} pose and expression dials")
        return [], msgs

    preset = scene.morph_values.get("@selection")
    if preset:
        if selected is None:
            msgs.append("select a figure before applying a shaping preset")
        else:
            hit = runtime.set_values(selected, preset)
            msgs.append(f"applied {hit} of {len(preset)} preset values")
    elif followers and selected is not None:
        runtime.apply(selected)      # make new clothing follow the current shape
    if followers and selected is not None and any(o.get("layfigure_cloth") for o in selected.children):
        from . import cloth          # (a garment simulated on this figure: does it lie over the new one?)
        cloth.update_collisions(context, selected)

    if not scene.figures and scene.materials:
        if selected is None:
            msgs.append("select a figure before applying a material preset")
        else:
            from .common import meshes_of
            meshes = meshes_of(selected)
            # A plain material preset goes to the selected mesh; a hierarchical one names its targets.
            from .hair import source_of
            active = source_of(context.active_object)     # (hair clicked in the view: its strands or curves)
            if all(m.geometry_inst is None for m in scene.materials):
                if active is not None and active.type == "MESH" and active in meshes:
                    meshes = [active]
            before = {o.name: [s.material for s in o.material_slots] for o in meshes}
            n = build.apply_material_preset(lib, meshes, scene.materials)
            msgs.append(f"{n} material slots updated")
            # hair drawn as strands or curves: their colour is read from the hair's textures, so again for the hair
            # just painted (only that hair: a load or preset painting something else leaves a colour set by hand on
            # the strands or curves alone)
            from .hair import curves_of, hair_material, is_strands, update_strands
            for o in meshes:
                if [s.material for s in o.material_slots] == before[o.name]:
                    continue
                if is_strands(o):
                    update_strands(o)
                elif curves_of(o) is not None:
                    hair_material(o)
            # Say so when the preset was made for something else: only surfaces whose names
            # happen to coincide get painted (a Genesis 8 skin on Genesis 9 hits legs and arms).
            wanted = {g for m in scene.materials for g in m.groups}
            have = {(s.material.get("layfigure_group", s.material.name) if s.material else "")
                    for o in meshes for s in o.material_slots}
            if wanted and len(wanted & have) < len(wanted):
                missing = sorted(wanted - have)
                msgs.append(f"preset only partly fits: {len(wanted & have)} of {len(wanted)} of its surfaces "
                            f"exist here (not found: {', '.join(missing[:5])}{'...' if len(missing) > 5 else ''})")

    if armatures:
        arm = armatures[-1][0]
        for o in context.view_layer.objects:
            o.select_set(False)
        arm.select_set(True)
        context.view_layer.objects.active = arm
    elif not scene.figures and not preset and not scene.materials:
        msgs.append("nothing loadable in this file")
    return [a for a, _ in armatures], msgs


# -- browser rows --------------------------------------------------------------------
def _products(lib):
    """``{lower-case library path: product name}`` from each library's layfigure_library.json manifest."""
    out = {}
    for root in lib.roots:
        try:
            with open(os.path.join(root, "layfigure_library.json"), encoding="utf-8") as f:
                manifest = json.load(f)
        except (OSError, ValueError):
            continue
        for product in manifest.get("products", ()):
            name = product.get("name") or product.get("id") or ""
            for item in product.get("loadable", ()):
                path = item.get("path") if isinstance(item, dict) else None
                if path:                                # (the preferred library's name for a file both hold)
                    out.setdefault("/" + path.strip("/").lower(), name)
    return out


def _folder_product(entry):
    """Fallback parent name: the nearest folder that is not a generic category."""
    generic = {"props", "materials", "poses", "iray", "3delight", "environments", "scenes", "architecture"}
    parts = entry["folder"].split("/")
    for p in reversed(parts[1:]):
        if p.lower() not in generic:
            return p
    return parts[0] if parts else ""


def build_rows(lib, entries):
    """Arrange scan results into browser rows, per tab.

    The Content panel's tabs: characters; clothes, hair and props (things worn or held: wearable_tab); environments,
    grouped under their product. Shapes, poses and material presets are flat lists of their own, browsed apart from
    the models: the Shaping panel's Shape Presets, the Poses panel's Library Poses, and the Textures panel (for the
    selected piece).
    """
    rows = []

    def row(e, tab, depth=0, key="", children=0, name=None):
        rows.append({"name": name or e["name"], "path": e["path"], "kind": e["kind"], "thumb": e["thumb"],
                     "folder": e["folder"], "targets": e.get("targets", ""), "tab": tab, "depth": depth,
                     "key": key, "children": children})

    by_kind = {}
    for e in entries:
        by_kind.setdefault(e["kind"], []).append(e)

    for c in by_kind.get("CHARACTER", []):
        row(c, "CHARACTER", 0, c["path"])

    # Environments: one parent per product, its pieces underneath.
    products = _products(lib)
    groups = {}
    for e in by_kind.get("ENVIRONMENT", []):
        groups.setdefault(products.get(e["path"].lower()) or _folder_product(e), []).append(e)
    for name in sorted(groups, key=str.lower):
        items = sorted(groups[name], key=lambda e: e["name"].lower())
        if len(items) == 1:
            row(items[0], "ENVIRONMENT", 0, "env:" + name)
            continue
        low = name.lower()
        main = next((e for e in items if e["name"].lower() == low), None) or \
            next((e for e in items if e["name"].startswith("!")), None) or \
            next((e for e in items if low.startswith(e["name"].lower()) or e["name"].lower().startswith(low)), None)
        head = dict(main or items[0], name=name, kind="GROUP")
        if main is None:
            head["path"] = ""
        row(head, "ENVIRONMENT", 0, "env:" + name, len(items))
        for e in items:
            row(e, "ENVIRONMENT", 1, "env:" + name)

    for w in sorted(by_kind.get("WEARABLE", []), key=lambda e: (e["folder"].lower(), e["name"].lower())):
        row(w, wearable_tab(w["path"]), 0, w["path"])

    for kind in ("SHAPE", "MATERIAL", "POSE"):
        for e in by_kind.get(kind, []):
            row(e, kind)
    return rows

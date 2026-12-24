"""Turn parsed DSON data into Blender meshes, armatures and materials."""
import json
import os

import bpy
import numpy as np

from ..dson.figure import load_figure, load_uvs
from ..dson.library import parse_url
from ..dson.scene import keep_layers
from .common import SCALE, d2b


def to_blender_array(daz_xyz):
    """(N, 3) DAZ-space array -> Blender space."""
    a = np.asarray(daz_xyz, dtype=np.float32).reshape(-1, 3)
    out = np.empty_like(a)
    out[:, 0] = a[:, 0]
    out[:, 1] = -a[:, 2]
    out[:, 2] = a[:, 1]
    out *= SCALE
    return out


def build_mesh(lib, fig, name, collection):
    mesh = bpy.data.meshes.new(name)
    edges = [(a, b) for line in fig.lines for a, b in zip(line, line[1:])]
    mesh.from_pydata(to_blender_array(fig.verts), edges, fig.polys)
    # strand hair is polylines (a scalp cap at most beside them); a few stray lines in a solid mesh are not (a pistol
    # with 3 two-point lines among 6831 polygons was hidden and drawn as hair)
    if len(fig.lines) >= max(50, len(fig.polys)):
        mesh["layfigure_strands"] = len(fig.lines)
        # each strand's material, on its points (for the hair colour per strand group)
        mat = np.zeros(len(fig.verts), np.int32)
        for line, m in zip(fig.lines, fig.line_material):
            mat[line] = m
        attr = mesh.attributes.new("strand_material", "INT", "POINT")
        attr.data.foreach_set("value", mat)
    n = len(mesh.polygons)
    if n == len(fig.poly_material):
        mesh.polygons.foreach_set("material_index", fig.poly_material)
    mesh.polygons.foreach_set("use_smooth", [True] * n)

    uvs = load_uvs(lib, fig)
    if uvs and len(uvs) == len(mesh.loops):
        layer = mesh.uv_layers.new(name="UVMap")
        mesh["layfigure_uv_default"] = parse_url(fig.uv_url).id or ""
        flat = np.asarray(uvs, dtype=np.float32).ravel()
        try:
            layer.data.foreach_set("uv", flat)
        except (AttributeError, TypeError):
            layer.uv.foreach_set("vector", flat)
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    for bone, weights in fig.weights.items():
        vg = obj.vertex_groups.new(name=bone)
        for vi, w in weights:
            vg.add((vi,), w, "REPLACE")
    return obj


def _activate(context, obj):
    for o in context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def _add_edit_bones(arm_data, bones):
    for b in bones:
        if b.id in arm_data.edit_bones:
            continue
        eb = arm_data.edit_bones.new(b.id)
        eb.head = d2b(b.center)
        eb.tail = d2b(b.end)
        if (eb.tail - eb.head).length < 1e-4:
            eb.tail = (eb.head[0], eb.head[1], eb.head[2] + 0.01)
        if b.parent and b.parent in arm_data.edit_bones:
            eb.parent = arm_data.edit_bones[b.parent]


def build_armature(context, fig, name, collection):
    data = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    _activate(context, obj)
    bpy.ops.object.mode_set(mode="EDIT")
    _add_edit_bones(data, fig.bones)
    bpy.ops.object.mode_set(mode="OBJECT")
    inherit_scale(data, fig.bones)
    return obj


def inherit_scale(data, bones):
    """Each bone inherits its parent's scale as in DAZ: a bone that does not (nearly every figure bone) follows the
    scaled parent with its position but keeps its own size (Blender's "None"). Inheriting it, scales compounded down
    the chain: Kat's head (neck 1.055, 1.07, head 1.092) came out 1.23 and her lip corners 1.61. -> bones changed"""
    n = 0
    for b in bones:
        bone = data.bones.get(b.id)
        want = "FULL" if b.inherits_scale else "NONE"
        if bone is not None and bone.inherit_scale != want:
            bone.inherit_scale = want
            n += 1
    return n


def add_missing_bones(context, arm_obj, fig):
    """Bones a fitted item has that the figure lacks (skirts, hair, extra handles)."""
    missing = [b for b in fig.bones if b.id not in arm_obj.data.bones]
    if not missing:
        return 0
    _activate(context, arm_obj)
    bpy.ops.object.mode_set(mode="EDIT")
    _add_edit_bones(arm_obj.data, missing)
    bpy.ops.object.mode_set(mode="OBJECT")
    inherit_scale(arm_obj.data, missing)
    return len(missing)


def bind(mesh_obj, arm_obj, subsurf=True):
    mesh_obj.parent = arm_obj
    mod = mesh_obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm_obj
    if mesh_obj.type == "MESH" and mesh_obj.data.get("layfigure_strands"):
        from . import hair
        hair.add_strands(mesh_obj)              # strand hair: drawn as hair curves, not subdivided
        return
    if subsurf:
        sub = mesh_obj.modifiers.new("Subdivision", "SUBSURF")
        sub.levels = 0
        sub.render_levels = 1


# -- UV sets -------------------------------------------------------------------------
def ensure_uv_layer(lib, obj, uv_url):
    """Make sure the mesh has the UV set a material was painted for.

    Returns the layer name to use in the material, or None when it is the mesh's default
    layer (or the set cannot be used on this mesh).
    """
    if not uv_url:
        return None
    ref = parse_url(uv_url)
    if not ref.id or not ref.path or ref.id == obj.data.get("layfigure_uv_default", ""):
        return None
    name = ref.id[:60]
    mesh = obj.data
    if name in mesh.uv_layers:
        return name
    try:
        fig = load_figure(lib, obj.layfigure_mesh.figure_path, None, obj.layfigure_mesh.geometry_id or None)
        uvs = load_uvs(lib, fig, uv_url)
    except (FileNotFoundError, ValueError, KeyError):
        return None
    if not uvs or len(uvs) != len(mesh.loops):
        return None                      # made for a different mesh
    active = mesh.uv_layers.active
    layer = mesh.uv_layers.new(name=name)
    flat = np.asarray(uvs, dtype=np.float32).ravel()
    try:
        layer.data.foreach_set("uv", flat)
    except (AttributeError, TypeError):
        layer.uv.foreach_set("vector", flat)
    if active is not None:
        mesh.uv_layers.active = active   # the default set stays the one shown and rendered
    return name


# -- materials -----------------------------------------------------------------------
def _first(channels, *ids):
    for i in ids:
        c = channels.get(i)
        if c is not None:
            return c
    return None


def _image_node(lib, nt, path, non_color, y):
    real = lib.resolve(path) if path else None
    if not real and path and os.path.isfile(path):
        real = path                         # a composited layered image, kept in the cache
    if not real:
        return None
    try:
        img = bpy.data.images.load(real, check_existing=True)
    except RuntimeError:
        return None
    if non_color:
        img.colorspace_settings.name = "Non-Color"
    node = nt.nodes.new("ShaderNodeTexImage")
    node.image = img
    node.location = (-420, y)
    return node


def _set(bsdf, name, value):
    sock = bsdf.inputs.get(name)
    if sock is not None:
        sock.default_value = value


TINT_NODE = "Layfigure Tint"


def _socket(sockets, identifier):
    return next(s for s in sockets if s.identifier == identifier)


def _linear(c):
    """A display (sRGB) colour value in linear colour."""
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def tint_of(mat):
    """The colour (display values, as DAZ gives it) a material's base-colour texture is multiplied by
    (make_material), or None."""
    if mat is None or not mat.node_tree or mat.node_tree.nodes.get(TINT_NODE) is None:
        return None
    t = mat.get("layfigure_tint")
    return tuple(float(x) for x in t) if t is not None else None


def _metal(lib, nt, bsdf, channels):
    """The metallic weight, times its map. Clothes often have the weight at 1 and a map that is black but for buckles
    and zips, so without the map they are metal all over."""
    metal = _first(channels, "Metallic Weight")
    if not metal or not isinstance(metal["value"], (int, float)):
        return
    weight = max(0.0, min(1.0, float(metal["value"])))
    if metal["image"] and weight > 0.0:
        node = _image_node(lib, nt, metal["image"], True, 600)
        if node is None:
            weight = 0.0                    # nothing says where the metal is
        else:
            out = node.outputs["Color"]
            if weight < 0.999:
                times = nt.nodes.new("ShaderNodeMath")
                times.operation, times.location = "MULTIPLY", (-150, 600)
                times.inputs[1].default_value = weight
                nt.links.new(out, times.inputs[0])
                out = times.outputs[0]
            nt.links.new(out, bsdf.inputs["Metallic"])
    _set(bsdf, "Metallic", weight)


DETAIL_NODE = "Layfigure Detail"


def _normal(lib, nt, bsdf, channels):
    """The normal map and the detail normal map, which has the pores of a skin (Genesis 9 skins often have no other).
    The detail is tiled by itself; its slopes are added to those of the normal map in tangent space."""
    normal, detail = _first(channels, "Normal Map"), _first(channels, "Detail Normal Map")
    base = _image_node(lib, nt, normal["image"], True, -300) if normal and normal["image"] else None

    def number(channel, default):
        v = (channels.get(channel) or {}).get("value")
        return float(v) if isinstance(v, (int, float)) else default

    fine, strength = None, number("Detail Normal Map", 1.0) * number("Detail Weight", 1.0)
    if detail and detail["image"] and strength > 0.0 and (channels.get("Detail Enable") or {}).get("value") is not False:
        fine = _image_node(lib, nt, detail["image"], True, -1200)
    if base is None and fine is None:
        return
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.location = (-180, -300)
    out = (base or fine).outputs["Color"]
    if fine is not None:
        fine.name = fine.label = DETAIL_NODE
        tiles = (number("Detail Horizontal Tiles", 1.0), number("Detail Vertical Tiles", 1.0))
        if tiles != (1.0, 1.0):
            scale = nt.nodes.new("ShaderNodeMapping")
            scale.location = (-620, -1200)
            scale.inputs["Scale"].default_value = (*tiles, 1.0)
            nt.links.new(scale.outputs[0], fine.inputs["Vector"])
        if base is None:
            nm.inputs["Strength"].default_value = strength
        else:
            # base + strength * (detail - flat); a flat normal map is (0.5, 0.5, 1)
            slopes, both = nt.nodes.new("ShaderNodeVectorMath"), nt.nodes.new("ShaderNodeVectorMath")
            slopes.operation, slopes.location = "MULTIPLY_ADD", (-150, -1200)
            slopes.inputs[1].default_value = (strength,) * 3
            slopes.inputs[2].default_value = (-0.5 * strength, -0.5 * strength, -strength)
            both.operation, both.location = "ADD", (-150, -600)
            nt.links.new(fine.outputs["Color"], slopes.inputs[0])
            nt.links.new(out, both.inputs[0])
            nt.links.new(slopes.outputs[0], both.inputs[1])
            out = both.outputs[0]
    nt.links.new(out, nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])


def make_material(lib, name, channels, uv_layer=None):
    mat = bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except AttributeError:
        pass
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None) or nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(bsdf.outputs[0], out.inputs[0])

    transparent = False
    diffuse = _first(channels, "diffuse", "Diffuse Color", "Base Color")
    color, given = (0.8, 0.8, 0.8), False
    if diffuse:
        v = diffuse["value"]
        if isinstance(v, (list, tuple)) and len(v) >= 3:
            color = tuple(float(x) for x in v[:3])
            given = bool(diffuse.get("set"))          # (a library default a texture-only preset leaves alone: none)
            _set(bsdf, "Base Color", (*color, 1.0))
        node = _image_node(lib, nt, diffuse["image"], False, 300)
        if node:
            if given and min(color) < 0.995:
                # DAZ multiplies the texture by the colour: colour presets that share one texture and differ only
                # by their tint (Ripley Hair's Green, Purple, Blonde...) are told apart by it
                tint = nt.nodes.new("ShaderNodeMix")
                tint.name = tint.label = TINT_NODE
                tint.data_type, tint.blend_type = "RGBA", "MULTIPLY"
                tint.location = (-150, 300)
                tint.inputs[0].default_value = 1.0
                # DAZ colours are display values; the shader multiplies in linear colour
                _socket(tint.inputs, "B_Color").default_value = (*(_linear(c) for c in color), 1.0)
                mat["layfigure_tint"] = color
                nt.links.new(node.outputs["Color"], _socket(tint.inputs, "A_Color"))
                nt.links.new(_socket(tint.outputs, "Result_Color"), bsdf.inputs["Base Color"])
            else:
                nt.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
            nt.nodes.active = node        # the texture the Solid viewport shows

    rough = _first(channels, "Glossy Roughness", "Specular Lobe 1 Roughness")
    if rough and isinstance(rough["value"], (int, float)):
        _set(bsdf, "Roughness", max(0.0, min(1.0, float(rough["value"]))))
        node = _image_node(lib, nt, rough["image"], True, 0)
        if node:
            nt.links.new(node.outputs["Color"], bsdf.inputs["Roughness"])
    _metal(lib, nt, bsdf, channels)
    _normal(lib, nt, bsdf, channels)

    alpha = 1.0
    opacity = _first(channels, "Cutout Opacity", "opacity", "Opacity Strength")
    if opacity:
        if isinstance(opacity["value"], (int, float)) and opacity["value"] < 0.999:
            alpha, transparent = float(opacity["value"]), True
        node = _image_node(lib, nt, opacity["image"], True, -600)
        if node:
            nt.links.new(node.outputs["Color"], bsdf.inputs["Alpha"])
            transparent = True
    refraction = _first(channels, "Refraction Weight")
    if refraction and isinstance(refraction["value"], (int, float)) and refraction["value"] > 0.5:
        # Corneas, eye moisture, tears: clear shells over the real surface.
        alpha, transparent = min(alpha, 0.08), True
        _set(bsdf, "Roughness", 0.05)
    if transparent:
        if not bsdf.inputs["Alpha"].is_linked:
            _set(bsdf, "Alpha", alpha)
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = "BLENDED"
        elif hasattr(mat, "blend_method"):
            mat.blend_method = "BLEND"
    # Surfaces that glow in DAZ (light panels, bulbs, screens).
    emission = _first(channels, "Emission Color")
    ev = emission["value"] if emission else None
    if isinstance(ev, (list, tuple)) and len(ev) >= 3 and max(float(x) for x in ev[:3]) > 0.001:
        lum = _first(channels, "Luminance")
        lum = float(lum["value"]) if lum and isinstance(lum["value"], (int, float)) else 1500.0
        if lum > 0.0:
            _set(bsdf, "Emission Color", (float(ev[0]), float(ev[1]), float(ev[2]), 1.0))
            _set(bsdf, "Emission Strength", max(0.5, min(50.0, lum / 300.0)))
            node = _image_node(lib, nt, emission["image"], False, -900)
            if node and bsdf.inputs.get("Emission Color") is not None:
                nt.links.new(node.outputs["Color"], bsdf.inputs["Emission Color"])
            mat["layfigure_emissive"] = [float(ev[0]), float(ev[1]), float(ev[2])]

    tiled = [n for n in nt.nodes if n.type == "MAPPING"]
    if uv_layer or tiled:
        uvnode = nt.nodes.new("ShaderNodeUVMap")          # (without a name it is the UV map that is active for rendering)
        uvnode.uv_map = uv_layer or ""
        uvnode.location = (-820, 0)
        for n in nt.nodes:
            if n.type == "MAPPING" or n.type == "TEX_IMAGE" and not n.inputs["Vector"].links:
                nt.links.new(uvnode.outputs["UV"], n.inputs["Vector"])
    mat.diffuse_color = (*color, alpha if transparent else 1.0)
    layers = {name: slot["layers"] for name, slot in channels.items() if slot.get("layers")}
    if layers:
        mat["layfigure_layers"] = json.dumps(layers)     # for a preset that swaps only some of them
    return mat


def assign_materials(lib, mesh_obj, fig, insts):
    """One slot per polygon material group, filled from the scene's material instances."""
    by_group = {}
    for inst in insts:
        for g in inst.groups or [inst.name]:
            by_group[g] = inst
    for group in fig.material_names:
        inst = by_group.get(group)
        layer = ensure_uv_layer(lib, mesh_obj, inst.uv_set) if inst else None
        mat = make_material(lib, group, inst.channels if inst else {}, layer)
        mat["layfigure_group"] = group
        mesh_obj.data.materials.append(mat)


def apply_material_preset(lib, meshes, insts):
    """Replace material slots on ``meshes`` with the ones a material preset describes.

    Presets address surfaces by group name, optionally scoped to one figure's geometry. One that brings only some
    layers of a map (a Genesis 9 iris, or the sclera) keeps the others the surface has.
    Returns the number of slots replaced.
    """
    replaced = 0
    for obj in meshes:
        geo = obj.layfigure_mesh.geometry_id
        for inst in insts:
            if inst.geometry_inst and geo and inst.geometry_inst != geo:
                continue
            for i, slot in enumerate(obj.material_slots):
                old = slot.material
                group = old.get("layfigure_group", old.name) if old else None
                if group in inst.groups:
                    channels = keep_layers(lib, inst.channels, json.loads(old.get("layfigure_layers", "{}")))
                    mat = make_material(lib, group, channels, ensure_uv_layer(lib, obj, inst.uv_set))
                    mat["layfigure_group"] = group
                    obj.material_slots[i].material = mat
                    replaced += 1
    return replaced

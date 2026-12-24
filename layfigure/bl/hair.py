"""Hair as real hair curves: guides traced from DAZ mesh hair, attached to the head, simulated.

DAZ hair is usually made of *cards*: strips and sheets of polygons with a hair texture
painted across them. To Hair Curves turns such an item into Blender hair:

* Guides. Each card's UV layout runs along the hair (one UV direction follows the strands,
  the other crosses them). Several guide strands are traced across each card, each one
  following the card surface from end to end; the end nearest the scalp is its root.
  Pieces that are not hair cards (a scalp cap, a base) are left as they are.
* Attachment. Every guide's root is attached to the body surface (the UV under it), so the
  hair follows the head through poses and morphs (Hair Dynamics does this in both its
  modes: "Animation" only follows, "Physics" simulates as well).
* Strands. Blender's own hair node groups turn the guides into a full head of hair: Hair
  Dynamics moves the guides (roots held, collision with the body surface), Duplicate Hair
  Curves fills each guide out into a clump the width of its card, Set Hair Curve Profile
  makes the strands fine.
* Look. A Principled Hair material coloured from the hair's own texture.
* Stiffness. Styled hair (a fifth or more of the strands end well above their roots: buns,
  spikes, updos) starts stiff; hanging hair starts soft.

The source mesh is hidden, not deleted, so you can go back to it.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector, geometry
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from . import runtime

HAIR_ASSETS = "procedural_hair_node_assets.blend"
DYNAMICS_ASSETS = "geometry_nodes_dynamics_assets.blend"
GUIDE_SPACING = 0.006         # m between guides across a card
POINTS = 16                   # points per guide
STRANDS = 30000               # strands to render per hair item (at density 1)
CAP_WORDS = ("cap", "base", "scalp", "skull")     # not hair cards (caps are also caught by shape)
MODIFIER = "Layfigure Hair"


# -- what is hair ---------------------------------------------------------------------------------
def is_strands(obj):
    """Strand-based hair: a mesh of polylines (one per hair), drawn as curves by its Strands modifier."""
    return obj is not None and obj.type == "MESH" and bool(obj.data.get("layfigure_strands"))


def is_hair(obj):
    if is_strands(obj):
        return True
    if obj.type != "MESH" or not len(obj.data.polygons):
        return False
    src = (obj.layfigure_mesh.source or "").lower()
    names = " ".join(m.name.lower() for m in obj.data.materials if m)
    return "/hair/" in src or "hair" in (obj.layfigure_mesh.label or obj.name).lower() or "hair" in names


def is_anatomy(obj):
    """Eyes, mouth, lashes, brows and other body parts fitted like items: not clothing."""
    src = (obj.layfigure_mesh.source or "").lower()
    return "/anatomy/" in src or any(w in (obj.layfigure_mesh.label or obj.name).lower()
                                     for w in ("eyes", "mouth", "eyelash", "brow", "tear", "teeth", "tongue"))


def looks_like_garment(obj):
    return obj.type == "MESH" and len(obj.data.polygons) > 0 and not is_hair(obj) and not is_anatomy(obj)


def _linked(obj, key):
    """The object ``obj`` names under ``key``, or None. (By name: an object reference in a custom property counts as
    a user, so hair curves deleted with X stayed in the file and the Wearables row kept acting on them.)"""
    name = obj.get(key) if obj is not None else None
    return bpy.data.objects.get(name) if isinstance(name, str) and name else None


def _figure(obj):
    from .common import figure_of
    return figure_of(obj) if obj is not None else None


def curves_of(obj):
    """The hair curves To Hair made from the hair mesh ``obj``: the curves of that name when they name ``obj`` back
    (wherever the user parented them), or - ``obj`` renamed since - when they are on the same figure. Curves of
    that name made from another hair (this hair's deleted, the name taken by another figure's) are not."""
    c = _linked(obj, "layfigure_hair_curves")
    if c is None or c.type != "CURVES":
        return None
    back = c.get("layfigure_hair_source")
    if back == obj.name:
        return c
    # (``obj`` renamed since: the name they point back to is free, or taken by something that does not claim them -
    # another hair fitted later - while the hair that does is not this one)
    other = bpy.data.objects.get(back or "")
    if other is not None and other.get("layfigure_hair_curves") == c.name:
        return None
    return c if _figure(c) is _figure(obj) else None


# -- node groups from Blender's bundled assets -----------------------------------------------------
def _asset_dir():
    """Blender's bundled node assets: $LAYFIGURE_BLENDER_ASSETS, else this Blender's own datafiles (also
    found through its LOCAL / SYSTEM resource folders: portable and distribution builds differ)."""
    import os
    found = [os.environ.get("LAYFIGURE_BLENDER_ASSETS"), bpy.utils.system_resource("DATAFILES", path="assets/nodes")]
    found += [os.path.join(bpy.utils.resource_path(k), "datafiles", "assets", "nodes") for k in ("LOCAL", "SYSTEM")]
    for d in found:
        if d and os.path.isdir(d):
            return d
    raise RuntimeError(f"Blender asset folder with {HAIR_ASSETS} not found; set LAYFIGURE_BLENDER_ASSETS")


def node_group(name, blend):
    ng = bpy.data.node_groups.get(name)
    if ng is not None:
        return ng
    import os
    path = os.path.join(_asset_dir(), blend)
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        if name not in src.node_groups:
            raise RuntimeError(f"Blender's hair assets have no '{name}' node group")
        dst.node_groups = [name]
    return bpy.data.node_groups[name]


# -- shapes ------------------------------------------------------------------------------------------
def shaped_coords(obj, context=None):
    """Vertex positions as the object is evaluated right now (morphs, bone scales and pose),
    without subdivision, in the object's own space. This is what the hair is carried to from
    the unmorphed body, so guides are measured here."""
    context = context or bpy.context
    states = [(m, m.show_viewport) for m in obj.modifiers if m.type == "SUBSURF" or m.name.startswith("Layfigure ")]
    for m, _on in states:
        m.show_viewport = False
    try:
        dg = context.evaluated_depsgraph_get()
        ev = obj.evaluated_get(dg)
        me = ev.to_mesh()
        co = [v.co.copy() for v in me.vertices]
        ev.to_mesh_clear()
    finally:
        for m, on in states:
            m.show_viewport = on
    return co


def strand_guides(obj, co, points=8):
    """Strand hair's own strands as guides (root first), each resampled to ``points`` points."""
    me = obj.data
    nxt, has_prev = {}, set()
    for e in me.edges:
        a, b = e.vertices
        nxt[a] = b
        has_prev.add(b)
    out = []
    for root in nxt:
        if root in has_prev:
            continue
        line, v = [root], root
        while v in nxt and len(line) < 200:
            v = nxt[v]
            line.append(v)
        pts = [co[i].copy() for i in line]
        if _length(pts) > 0.003:
            out.append(_resample(pts, points) or pts)
    return out


# -- tracing guides from cards ---------------------------------------------------------------------
class _Island:
    """One connected card: its triangles in UV and 3D, and a lookup from UV to the surface."""

    def __init__(self, tris_uv, tris_co):
        self.uv = tris_uv              # list of (Vector, Vector, Vector) with z = 0
        self.co = tris_co
        self.kd = KDTree(len(tris_uv))
        for i, t in enumerate(tris_uv):
            self.kd.insert((t[0] + t[1] + t[2]) / 3, i)
        self.kd.balance()
        pts = np.array([[p.x, p.y] for t in tris_uv for p in t])
        self.lo, self.hi = pts.min(axis=0), pts.max(axis=0)

    def at_all(self, u, v):
        """Every surface point at this UV: stacked cards can share one patch of texture."""
        q = Vector((u, v, 0.0))
        out = []
        for _co, i, _d in self.kd.find_n(q, 24):
            a, b, c = self.uv[i]
            if abs((b - a).cross(c - a).z) < 1e-12:     # no UV area (a card with all its UVs on one point)
                continue
            if geometry.intersect_point_tri_2d(q, a, b, c):
                p = geometry.barycentric_transform(q, a, b, c, *self.co[i])
                if all((p - o).length > 0.005 for o in out):
                    out.append(p)
        return out

    def at(self, u, v, near=None):
        pts = self.at_all(u, v)
        if not pts:
            return None
        return pts[0] if near is None else min(pts, key=lambda p: (p - near).length)


def _islands(obj, co=None):
    """The cards of a hair mesh, each as an _Island, with its main material name.

    A card is a UV island: faces joined by an edge whose UVs match on both sides. (Several
    cards are often one connected mesh piece stacked on the same patch of texture, so mesh
    connectivity alone would mix them.)"""
    me = obj.data
    me.calc_loop_triangles()
    uv = me.uv_layers.active.data if me.uv_layers.active else None
    if uv is None:
        return []
    parent = list(range(len(me.polygons)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    seen = {}
    for poly in me.polygons:
        loops = list(poly.loop_indices)
        for k in range(len(loops)):
            l1, l2 = loops[k], loops[(k + 1) % len(loops)]
            v1, v2 = me.loops[l1].vertex_index, me.loops[l2].vertex_index
            a = (v1, round(uv[l1].uv.x, 5), round(uv[l1].uv.y, 5))
            b = (v2, round(uv[l2].uv.x, 5), round(uv[l2].uv.y, 5))
            key = (a, b) if a < b else (b, a)
            other = seen.setdefault(key, poly.index)
            if other != poly.index:
                ra, rb = find(other), find(poly.index)
                if ra != rb:
                    parent[ra] = rb
    groups, mats = {}, {}
    for t in me.loop_triangles:
        root = find(t.polygon_index)
        tu = tuple(Vector((uv[l].uv.x, uv[l].uv.y, 0.0)) for l in t.loops)
        tc = tuple((co[v] if co is not None else me.vertices[v].co).copy() for v in t.vertices)
        g = groups.setdefault(root, ([], []))
        g[0].append(tu)
        g[1].append(tc)
        mats.setdefault(root, {}).setdefault(t.material_index, 0)
        mats[root][t.material_index] += 1
    out = []
    for root, (tu, tc) in groups.items():
        mi = max(mats[root], key=mats[root].get)
        mat = me.materials[mi].name.lower() if mi < len(me.materials) and me.materials[mi] else ""
        out.append((_Island(tu, tc), mat))
    return out


def _uv(island, axis, t, other):
    return (t, other) if axis == 0 else (other, t)


def _path(island, axis, other, n, start=None):
    """3D points along UV ``axis`` (0 = u, 1 = v) at fixed ``other``, staying on one card layer:
    each step takes the surface point nearest the previous one. None where off the card."""
    lo, hi = island.lo[axis], island.hi[axis]
    pts, prev = [], start
    for k in range(n):
        t = lo + (hi - lo) * (k + 0.5) / n
        p = island.at(*_uv(island, axis, t, other), near=prev)
        if p is not None and prev is not None and (p - prev).length > 0.04:
            p = None                                  # a jump to another layer: not this strand
        pts.append(p)
        if p is not None:
            prev = p
    return pts


def _layers(island, axis, other, n):
    """One path per card layer stacked at this UV line."""
    lo, hi = island.lo[axis], island.hi[axis]
    for k in range(n):
        starts = island.at_all(*_uv(island, axis, lo + (hi - lo) * (k + 0.5) / n, other))
        if starts:
            return [_path(island, axis, other, n, start=s) for s in starts]
    return []


def _length(pts):
    good = [p for p in pts if p is not None]
    return sum((b - a).length for a, b in zip(good, good[1:]))


def _resample(pts, n):
    """n points evenly along a polyline, or None if it is too short."""
    seg = [0.0] + list(np.cumsum([(b - a).length for a, b in zip(pts, pts[1:])]))
    total = seg[-1]
    if total < 0.02:
        return None
    out = []
    for k in range(n):
        s = total * k / (n - 1)
        i = max(0, min(len(pts) - 2, int(np.searchsorted(seg, s)) - 1))
        f = (s - seg[i]) / max(seg[i + 1] - seg[i], 1e-9)
        out.append(pts[i].lerp(pts[i + 1], min(1.0, max(0.0, f))))
    return out


def scalp_tree(arm, body, obj, body_co=None):
    """KD tree of the scalp skin (body skin above eye level, on the head), in ``obj``'s space."""
    # the skeleton as it is now (morphs scale bones), in the body's space, like body_co
    to_body = body.matrix_world.inverted() @ arm.matrix_world
    P = arm.pose.bones
    eye = max(((to_body @ P[n].head).z for n in ("l_eye", "r_eye") if n in P), default=None)
    head = P.get("head")
    if eye is None and head is not None:
        eye = (to_body @ head.head.lerp(head.tail, 0.5)).z
    to_obj = obj.matrix_world.inverted() @ body.matrix_world
    centre = (to_body @ head.head) if head is not None else Vector((0, 0, eye or 0))
    body_co = body_co or [v.co for v in body.data.vertices]
    pts = [to_obj @ c for c in body_co if eye is not None and c.z > eye + 0.01 and (c - centre).length < 0.2]
    if not pts:
        return None
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    return kd


def trace_guides(obj, scalp_point, scalp=None, co=None):
    """Guide polylines (object space) for every card of a hair mesh. The root of each is the end
    nearest the scalp skin (``scalp``, a KD tree), else the end nearest ``scalp_point``."""
    guides, skipped = [], 0
    for island, mat in _islands(obj, co):
        if any(w in mat for w in CAP_WORDS) and "hair" not in mat:
            skipped += 1
            continue
        mid = (island.lo + island.hi) / 2
        along_u = _length(_path(island, 0, mid[1], 24))
        along_v = _length(_path(island, 1, mid[0], 24))
        if not (math.isfinite(along_u) and math.isfinite(along_v)):
            skipped += 1                      # no usable UVs (seen: one card's UVs all on one point)
            continue
        axis = 0 if along_u > along_v else 1
        across = 1 - axis
        length, width = max(along_u, along_v), min(along_u, along_v)
        if length < 0.02 or (width > 0 and length / max(width, 1e-6) < 1.5):
            skipped += 1                      # not a strand-like card
            continue
        n_w = int(max(1, min(12, round(width / GUIDE_SPACING))))
        lo, hi = island.lo[across], island.hi[across]
        for j in range(n_w):
            other = lo + (hi - lo) * (j + 0.5) / n_w
            for layer in _layers(island, axis, other, POINTS * 2):
                pts = [p for p in layer if p is not None]
                res = _resample(pts, POINTS) if len(pts) >= 4 else None
                if res is None:
                    continue
                if scalp is not None:
                    flip = scalp.find(res[0])[2] > scalp.find(res[-1])[2]
                else:
                    flip = (res[0] - scalp_point).length > (res[-1] - scalp_point).length
                if flip:
                    res.reverse()                 # root = the end nearest the scalp
                guides.append(res)
    return guides, skipped


# -- material -------------------------------------------------------------------------------------
_VALUE_COLOUR = {}       # hair coloured by a plain value (no texture): object name -> that colour


def _texture_colour(obj):
    """Average colour of the hair texture (weighted by its alpha), or a mid brown."""
    for m in obj.data.materials:
        if m is None or not m.use_nodes or any(w in m.name.lower() for w in CAP_WORDS):
            continue
        # the image that feeds the base colour (not an opacity or bump map)
        bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        linked = [l.from_node for l in bsdf.inputs["Base Color"].links] if bsdf is not None else []
        tint = None
        from .build import TINT_NODE, tint_of
        if linked and linked[0].name == TINT_NODE:              # texture x colour (make_material)
            tint = tint_of(m)
            linked = [l.from_node for s in linked[0].inputs if s.identifier == "A_Color" for l in s.links]
        for n in [x for x in linked if x.type == "TEX_IMAGE"] or [x for x in m.node_tree.nodes if x.type == "TEX_IMAGE"]:
            if n.image is not None and n.image.size[0]:
                img = n.image
                px = np.array(img.pixels[:], dtype=np.float32).reshape(-1, 4)[::97]
                px = px[px[:, 3] > 0.5] if (px[:, 3] > 0.5).sum() > 50 else px
                if not len(px):
                    continue
                # the strands' own colour: the lower-middle of the brightness range (light backgrounds,
                # highlights and the dark gaps between strands would wash it out)
                lum = px[:, :3].mean(axis=1)
                lo, hi = np.percentile(lum, [20, 60])
                mid = px[(lum >= lo) & (lum <= hi)]
                rgb = (mid if len(mid) else px)[:, :3].mean(axis=0)
                if tint is not None:
                    rgb = rgb * np.array(tint, dtype=np.float32)
                return tuple(float(x) for x in rgb)          # as stored (display values)
    # no texture (strand hair is often coloured by value): the material's own base colour
    for m in obj.data.materials:
        if m is None or not m.use_nodes or any(w in m.name.lower() for w in CAP_WORDS):
            continue
        bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None and not bsdf.inputs["Base Color"].links:
            # DAZ colour values are display values. A plain colour value is only a tint in DAZ's
            # hair shader (translucency and gloss bring it to a natural shade): pure red there is
            # auburn, so the colour is pulled well toward its own grey
            rgb = np.array(bsdf.inputs["Base Color"].default_value[:3], dtype=np.float32)
            _VALUE_COLOUR[obj.name] = tuple(float(x) for x in rgb)
            lum = float(rgb.mean())
            return tuple(float(x) for x in lum + (rgb - lum) * 0.45)
    return (0.25, 0.15, 0.08)


def hair_material(obj):
    # the hair's own material, made once and kept by name on the hair (renaming the hair keeps it: the strands and
    # curves already draw with it)
    mat = bpy.data.materials.get(obj.get("layfigure_hair_material", "")) or \
        bpy.data.materials.get(f"Layfigure Hair {obj.name}") or bpy.data.materials.new(f"Layfigure Hair {obj.name}")
    if any(o is not obj and o.get("layfigure_hair_material") == mat.name for o in bpy.data.objects):
        # (a hair mesh duplicated on its own carries its original's material name: colouring one coloured both)
        mat = mat.copy()
        mat.name = f"Layfigure Hair {obj.name}"
        c = curves_of(obj)
        if c is not None and c.data.materials:
            c.data.materials[0] = mat
    obj["layfigure_hair_material"] = mat.name
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfHairPrincipled")
    # The colour of the texture as seen, more saturated (its average is diluted by grey
    # highlights and gaps) and darker the lighter it is (light colours turn almost white once
    # light scatters through many strands)
    _VALUE_COLOUR.pop(obj.name, None)
    rgb = np.array(_texture_colour(obj))
    lum = float(rgb.mean())
    rgb = np.clip(lum + (rgb - lum) * (1.0 + 2.5 * lum), 0.0, 1.0) * (0.55 + 0.45 * (1.0 - lum))
    bsdf.parametrization = "COLOR"
    bsdf.inputs["Color"].default_value = (*[float(x) for x in rgb], 1.0)
    value = _VALUE_COLOUR.get(obj.name)
    if value is not None:
        # a plain colour (strand hair): as real hair pigment, darker colour = more melanin, the share
        # of red = redness (dark pure red is auburn, pale yellow is blonde)
        v = np.array(value)
        vl = float(v.mean())
        bsdf.parametrization = "MELANIN"
        bsdf.inputs["Melanin"].default_value = float(np.clip(1.0 - vl * 2.2, 0.08, 0.95))
        bsdf.inputs["Melanin Redness"].default_value = float(np.clip((v[0] - 0.5 * (v[1] + v[2])) / max(v[0], 1e-3), 0.0, 1.0))
    mat.diffuse_color = (*[float(x) ** 1.4 for x in rgb], 1.0)     # the colour in solid view
    bsdf.inputs["Roughness"].default_value = 0.3
    out.target = "CYCLES"
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    # Eevee only approximates the hair shader (it comes out grey): a plain shader there
    out_e = nt.nodes.new("ShaderNodeOutputMaterial")
    out_e.target = "EEVEE"
    plain = nt.nodes.new("ShaderNodeBsdfPrincipled")
    plain.inputs["Base Color"].default_value = (*[float(x) ** 1.4 for x in rgb], 1.0)
    plain.inputs["Roughness"].default_value = 0.45
    nt.links.new(plain.outputs[0], out_e.inputs["Surface"])
    return mat


# -- strand-based hair ------------------------------------------------------------------------------
STRANDS_MOD = "Layfigure Strands"
STRAND_ROOT, STRAND_TIP = 0.0003, 0.0001         # DAZ's default line widths, 0.06 cm at the root to 0.02       # m radius: rendered strands stand for several real hairs


def _strands_tree(name):
    """Mesh polylines -> hair curves, tapered root to tip, with a material (one tree per hair object)."""
    tree = bpy.data.node_groups.get(name)
    if tree is not None:
        return tree
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    io = tree.interface
    io.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    r = io.new_socket("Root Radius", in_out="INPUT", socket_type="NodeSocketFloat")
    r.default_value = STRAND_ROOT
    t = io.new_socket("Tip Radius", in_out="INPUT", socket_type="NodeSocketFloat")
    t.default_value = STRAND_TIP
    io.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = tree.nodes, tree.links
    gin, gout = N.new("NodeGroupInput"), N.new("NodeGroupOutput")
    to_curve = N.new("GeometryNodeMeshToCurve")
    param = N.new("GeometryNodeSplineParameter")
    mix = N.new("ShaderNodeMix")
    mix.data_type = "FLOAT"
    radius = N.new("GeometryNodeSetCurveRadius")
    setmat = N.new("GeometryNodeSetMaterial")
    setmat.name = "Material"
    L.new(gin.outputs["Geometry"], to_curve.inputs["Mesh"])
    L.new(param.outputs["Factor"], mix.inputs["Factor"])
    L.new(gin.outputs["Root Radius"], mix.inputs["A"])
    L.new(gin.outputs["Tip Radius"], mix.inputs["B"])
    L.new(to_curve.outputs["Curve"], radius.inputs["Curve"])
    L.new(mix.outputs["Result"], radius.inputs["Radius"])
    L.new(radius.outputs[0], setmat.inputs["Geometry"])
    L.new(setmat.outputs[0], gout.inputs["Geometry"])
    return tree


def add_strands(obj):
    """Draw a strand-hair mesh as hair curves (after its Armature, so the strands follow the head).

    The mesh's own modifier turns its polylines into tapered curves, but curves made on a *mesh*
    object are drawn as legacy curves (no thickness: nothing renders). A hair-curves object beside
    it, "<item> Strands", reads that result (Object Info) and draws it as real hair; the mesh itself
    is hidden. Its shape keys and armature still drive the strands."""
    mod = obj.modifiers.get(STRANDS_MOD) or obj.modifiers.new(STRANDS_MOD, "NODES")
    mod.node_group = _strands_tree(f"{STRANDS_MOD} {obj.name}")
    for m in obj.modifiers:
        if m.type == "SUBSURF":
            obj.modifiers.remove(m)
    _strands_draw(obj)
    return mod


def strands_draw_of(obj):
    """The object drawing the strand hair mesh ``obj``: its child of that name, or one that names ``obj`` back."""
    d = _linked(obj, "layfigure_strands_draw")
    return d if d is not None and (d.parent is obj or d.get("layfigure_strands_of") == obj.name) else None


def source_of(obj):
    """The hair mesh behind an object drawn for it (its strands, or the hair curves To Hair made), else ``obj``:
    clicking the hair in the 3D view picks what draws it, while presets and settings belong to the mesh."""
    if obj is None:
        return None
    if obj.get("layfigure_strands_of") and obj.parent is not None and obj.parent.type == "MESH":
        return obj.parent                    # (the strands are drawn by a child of the hair mesh: survives renaming)
    if obj.get("layfigure_hair_source"):        # hair curves: the hair mesh that names them back
        found = _linked(obj, "layfigure_hair_source")
        if found is None or found.get("layfigure_hair_curves") != obj.name:
            # (the hair mesh renamed, or the name now another figure's): the mesh that names these curves, the one
            # on the same figure first
            names = [o for o in bpy.data.objects if o.get("layfigure_hair_curves") == obj.name]
            fig = _figure(obj)
            found = next((o for o in names if _figure(o) is fig), names[0] if names else None)
        return found or obj
    return _linked(obj, "layfigure_strands_of") or obj


def strand_roots(mesh):
    """For each vertex of a strand mesh, the first vertex (root) of its strand (each edge runs root to tip)."""
    n = len(mesh.vertices)
    ev = np.empty(len(mesh.edges) * 2, np.int64)
    mesh.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    prev = np.arange(n)
    prev[ev[:, 1]] = ev[:, 0]
    for _ in range(16):                     # pointer doubling: strands up to 65536 points
        nxt = prev[prev]
        if np.array_equal(nxt, prev):
            break
        prev = nxt
    return prev


def weight_strands(obj, body):
    """Skin weights for strand hair, which carries none of its own (DAZ moves dForce strands with its own follow
    modifier): every strand takes the weights of the skin under its root, so it turns with the head and grows with
    a bigger head (Kat's head bone is scaled 1.09: unweighted, her Pixie Cut stayed the base size, inside her
    head). Morphs still move each strand point by point (runtime._binding), which keeps long hair outside a reshaped
    chest or back. Done once, on a mesh with no vertex groups. -> number of strands weighted"""
    if obj.vertex_groups or body is None or not obj.data.get("layfigure_strands"):
        return 0
    roots = strand_roots(obj.data)
    uniq, inv = np.unique(roots, return_inverse=True)
    # (both meshes are built in the figure's rest frame and parented to its rig as they are: compared as they are,
    # not through world matrices - a hair not yet parented, or hidden with a stale matrix, put every root elsewhere)
    co = np.empty(len(obj.data.vertices) * 3)
    obj.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)[uniq]
    nb = len(body.data.vertices)
    bco = np.empty(nb * 3)
    (body.data.shape_keys.key_blocks[0].data if body.data.shape_keys else body.data.vertices).foreach_get("co", bco)
    tree = KDTree(nb)
    for i, c in enumerate(bco.reshape(-1, 3)):
        tree.insert(c, i)
    tree.balance()
    k = 4
    idx = np.zeros((len(uniq), k), np.int64)
    w = np.zeros((len(uniq), k))
    for r, c in enumerate(co):
        for j, (_c, bi, d) in enumerate(tree.find_n(c, k)):
            idx[r, j], w[r, j] = bi, 1.0 / (d + 1e-5)
    w /= w.sum(axis=1, keepdims=True)
    names = {g.index: g.name for g in body.vertex_groups}
    dense = {}
    for v in body.data.vertices:
        for e in v.groups:
            if e.weight > 0.0:
                dense.setdefault(names[e.group], np.zeros(nb))[v.index] = e.weight
    for name, wb in dense.items():
        at_root = (wb[idx] * w).sum(axis=1)
        if at_root.max() < 0.01:
            continue
        per_vertex = np.round(at_root[inv], 2)              # (grouped by weight: one add() per value)
        g = obj.vertex_groups.new(name=name)
        for value in np.unique(per_vertex):
            if value >= 0.01:
                g.add(np.flatnonzero(per_vertex == value).tolist(), float(value), "REPLACE")
    return len(uniq)


def _strands_draw(obj):
    """The hair-curves object that draws a strand mesh (made once, kept by name on the mesh)."""
    draw = strands_draw_of(obj)
    if draw is None:
        curves = bpy.data.hair_curves.new(f"{obj.name} Strands")
        draw = bpy.data.objects.new(f"{obj.name} Strands", curves)
        for col in obj.users_collection or [bpy.context.collection]:
            col.objects.link(draw)
        draw.parent = obj
        draw.matrix_parent_inverse = obj.matrix_world.inverted()
        draw.matrix_world = obj.matrix_world
        tree = bpy.data.node_groups.new(f"{STRANDS_MOD} Draw {obj.name}", "GeometryNodeTree")
        tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        info = tree.nodes.new("GeometryNodeObjectInfo")
        info.transform_space = "RELATIVE"
        info.inputs["Object"].default_value = obj
        out = tree.nodes.new("NodeGroupOutput")
        tree.links.new(info.outputs["Geometry"], out.inputs["Geometry"])
        draw.modifiers.new(STRANDS_MOD, "NODES").node_group = tree
        draw["layfigure_strands_of"] = obj.name
        obj["layfigure_strands_draw"] = draw.name
    obj.hide_viewport = obj.hide_render = True      # drawn by the hair-curves object
    return draw


def update_strands(obj):
    """(Re)make the strands' hair shader from the hair's own textures (after a colour preset, too); the object
    drawing them is made again if it was deleted."""
    mod = obj.modifiers.get(STRANDS_MOD) or add_strands(obj)
    if strands_draw_of(obj) is None and curves_of(obj) is None:
        _strands_draw(obj)
    if mod.node_group is not None and mod.node_group.users > 1:
        mod.node_group = mod.node_group.copy()          # (shared with a hair duplicated from this one: its own now)
    mat = hair_material(obj)
    node = mod.node_group.nodes.get("Material")
    if node is not None:
        node.inputs["Material"].default_value = mat
    obj.update_tag()
    return mat


# -- the curves object and its node tree --------------------------------------------------------------
def _frame(a, b, c):
    """Orientation of a triangle: first edge, in-plane perpendicular, normal (columns)."""
    from mathutils import Matrix
    t = (b - a).normalized()
    n = (b - a).cross(c - a).normalized()
    return Matrix((t, n.cross(t), n)).transposed()


def _surface_uvs(body, roots_body, co=None):
    """UV of the body surface under each root (body object space)."""
    me = body.data
    me.calc_loop_triangles()
    co = co or [v.co for v in me.vertices]
    tris = [t.vertices[:] for t in me.loop_triangles]
    tree = BVHTree.FromPolygons(co, tris, all_triangles=True)
    uvl = me.uv_layers.active.data
    lt = me.loop_triangles
    out = []
    for p in roots_body:
        loc, _n, i, _d = tree.find_nearest(p)
        if loc is None:
            out.append((0.0, 0.0))
            continue
        t = lt[i]
        a, b, c = (co[v] for v in t.vertices)
        ua, ub, uc = (Vector((uvl[l].uv.x, uvl[l].uv.y, 0.0)) for l in t.loops)
        uv = geometry.barycentric_transform(loc, a, b, c, ua, ub, uc)
        out.append((uv.x, uv.y))
    return out


def _build_tree(name, body, material):
    nt = bpy.data.node_groups.new(name, "GeometryNodeTree")
    nt.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    nt.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N = nt.nodes
    gin, gout = N.new("NodeGroupInput"), N.new("NodeGroupOutput")
    dyn = N.new("GeometryNodeGroup")
    dyn.node_tree = node_group("Hair Dynamics", DYNAMICS_ASSETS)
    dyn.name = "Dynamics"
    interp = N.new("GeometryNodeGroup")
    interp.node_tree = node_group("Duplicate Hair Curves", HAIR_ASSETS)
    interp.name = "Fill"
    profile = N.new("GeometryNodeGroup")
    profile.node_tree = node_group("Set Hair Curve Profile", HAIR_ASSETS)
    profile.name = "Profile"
    setmat = N.new("GeometryNodeSetMaterial")
    setmat.inputs["Material"].default_value = material
    L = nt.links
    L.new(gin.outputs[0], dyn.inputs[0])          # Hair Dynamics follows the surface itself
    L.new(dyn.outputs[0], interp.inputs[0])
    L.new(interp.outputs[0], profile.inputs[0])
    L.new(profile.outputs[0], setmat.inputs[0])
    L.new(setmat.outputs[0], gout.inputs[0])
    for i, n in enumerate((gin, dyn, interp, profile, setmat, gout)):
        n.location = (i * 220, 0)
    return nt


def _set_input(node, name, value):
    sock = node.inputs.get(name)
    if sock is None:
        for s in node.inputs:
            if s.name == name:
                sock = s
                break
    if sock is not None and hasattr(sock, "default_value"):
        sock.default_value = value


def convert(context, hair_obj):
    """Make hair curves from a fitted hair mesh. Returns a report."""
    arm = hair_obj.parent if hair_obj.parent is not None and hair_obj.parent.type == "ARMATURE" else None
    body = runtime.base_mesh(arm) if arm is not None else None
    if body is None:
        raise RuntimeError("this hair is not fitted to a figure")
    if not body.data.uv_layers:
        raise RuntimeError("the figure has no UV map to attach hair to")
    # the scalp: the head bone in rest space, in the hair object's space
    head = arm.pose.bones.get("head")
    scalp = Vector((0, 0, 0))
    if head is not None:
        top = head.head.lerp(head.tail, 0.6)
        scalp = hair_obj.matrix_world.inverted() @ (arm.matrix_world @ top)
    # everything is measured on the figure as it is now (shape and pose); each guide is then
    # stored where it sits on the unmorphed, unposed body
    hair_co = shaped_coords(hair_obj, context)
    body_co = shaped_coords(body, context)
    strands = is_strands(hair_obj)
    if strands:
        # strand hair (dForce): every strand is a real hair already, used as it is
        guides, skipped = strand_guides(hair_obj, hair_co), 0
    else:
        guides, skipped = trace_guides(hair_obj, scalp, scalp_tree(arm, body, hair_obj, body_co), hair_co)
    if not guides:
        raise RuntimeError("no hair cards found in this item (it may be strand-based or a solid cap)")
    to_body = body.matrix_world.inverted() @ hair_obj.matrix_world
    guides = [[to_body @ p for p in g] for g in guides]
    # styled (tips well above where the card starts) or hanging: judged before rooting
    mw = body.matrix_world
    up = sum(1 for g in guides if (mw @ g[-1]).z >= (mw @ g[0]).z + 0.02) / len(guides)
    # cards start a little above the scalp: every guide starts on the skin
    me = body.data
    me.calc_loop_triangles()
    tree = BVHTree.FromPolygons(body_co, [t.vertices[:] for t in me.loop_triangles], all_triangles=True)
    rooted = []
    basis = [v.co for v in me.vertices]
    lt = me.loop_triangles
    for g in guides:
        loc, _n, i, d = tree.find_nearest(g[0])
        if loc is None:
            rooted.append(g)
            continue
        if d > 0.001 and not strands:
            g = _resample([loc] + g, POINTS) or g
        # Hair Dynamics carries each strand rigidly with the skin under its root, from the
        # unmorphed body to the morphed, posed one (moved and turned with that bit of skin).
        # Store the strand as it would sit on the unmorphed body: moved back and turned back.
        a, b, c = (body_co[v] for v in lt[i].vertices)
        a0, b0, c0 = (basis[v] for v in lt[i].vertices)
        root0 = geometry.barycentric_transform(loc, a, b, c, a0, b0, c0)
        turn = _frame(a0, b0, c0) @ _frame(a, b, c).transposed()       # morphed -> unmorphed
        rooted.append([root0 + turn @ (p - loc) for p in g])
    guides = rooted

    old = curves_of(hair_obj)
    if old is not None:
        bpy.data.objects.remove(old)
    curves = bpy.data.hair_curves.new(f"{hair_obj.name} Curves")
    curves.add_curves([len(g) for g in guides])
    flat = [c for g in guides for p in g for c in p]
    curves.attributes["position"].data.foreach_set("vector", flat)
    # the hair follows the skin from the unmorphed, unposed body ("rest_position")
    old_rest = body.data.attributes.get("rest_position")
    if old_rest is not None:
        body.data.attributes.remove(old_rest)
    body.add_rest_position_attribute = True
    curves.surface = body
    curves.surface_uv_map = body.data.uv_layers.active.name
    uvs = _surface_uvs(body, [g[0] for g in guides])          # roots now on the unmorphed body
    attr = curves.attributes.get("surface_uv_coordinate") or curves.attributes.new("surface_uv_coordinate", "FLOAT2", "CURVE")
    attr.data.foreach_set("vector", [c for uv in uvs for c in uv])
    obj = bpy.data.objects.new(f"{hair_obj.layfigure_mesh.label or hair_obj.name} Hair", curves)
    for col in hair_obj.users_collection:
        col.objects.link(obj)
    obj.parent = body
    obj.matrix_parent_inverse = body.matrix_world.inverted()
    obj.matrix_world = body.matrix_world
    mat = hair_material(hair_obj)
    curves.materials.append(mat)
    tree = _build_tree(f"{MODIFIER} {hair_obj.name}", body, mat)
    mod = obj.modifiers.new(MODIFIER, "NODES")
    mod.node_group = tree
    hair_obj["layfigure_hair_curves"] = obj.name
    # cards: each guide stands for a clump; strand hair: each strand is a few real hairs
    obj["layfigure_hair_amount"] = 2 if strands else int(max(8, min(300, round(STRANDS / len(guides)))))
    obj["layfigure_hair_radius"] = STRAND_ROOT * 0.8 if strands else 0.00008
    obj["layfigure_hair_source"] = hair_obj.name
    obj["layfigure_hair_sim"] = True

    # styled (tips up) or hanging
    from . import props
    sim = obj.layfigure_sim
    props.SIM_QUIET[0] = True
    try:
        styled = up >= 0.2 or strands          # strand hair is cut and styled: it holds its shape
        # real hair is springy and heavily damped by the air and by its own strands brushing:
        # it sways with the head and settles, it does not bounce
        sim.stiffness, sim.bend = (0.97, 0.995) if strands else (0.96, 0.99) if styled else (0.93, 0.985)
        sim.weight, sim.drag, sim.gravity, sim.friction, sim.density, sim.collide = 1.0, 0.45, 1.0, 0.3, 1.0, True
    finally:
        props.SIM_QUIET[0] = False
    apply_settings(obj)
    hair_obj.hide_viewport = hair_obj.hide_render = True
    draw = strands_draw_of(hair_obj)
    if draw is not None:
        draw.hide_viewport = draw.hide_render = True
    return {"guides": len(guides), "skipped_pieces": skipped, "styled": styled,
            "length_cm": round(float(np.median([sum((b - a).length for a, b in zip(g, g[1:])) for g in guides])) * 100, 1)}


def apply_settings(obj):
    """Push the hair's simulation controls into its node tree."""
    mod = obj.modifiers.get(MODIFIER)
    if mod is None or mod.node_group is None:
        return
    sim = obj.layfigure_sim
    N = mod.node_group.nodes
    dyn, fill, profile = N.get("Dynamics"), N.get("Fill"), N.get("Profile")
    if dyn is not None:
        # "Animation" only follows the head; "Physics" simulates (roots still follow it)
        _set_input(dyn, "Mode", "Physics (Experimental)" if obj.get("layfigure_hair_sim") else "Animation")
        # bendiness falls off steeply with stiffness: a hairstyle has to hold its shape
        _set_input(dyn, "Bendiness", 0.5 * (1.0 - sim.stiffness) ** 3 + 1e-4)
        _set_input(dyn, "Root Bendiness", 0.2 * (1.0 - sim.bend) ** 3 + 1e-5)
        _set_input(dyn, "Mass", 0.01 * sim.weight)
        _set_input(dyn, "Linear", 1.0 + 20.0 * sim.drag)
        _set_input(dyn, "Angular", 1.0 + 20.0 * sim.drag)
        _set_input(dyn, "Surface Friction", sim.friction)
        _set_input(dyn, "Surface Collision", sim.collide)
        _set_input(dyn, "Deforming", True)
        # enough solver steps that stiff strands stay stiff under gravity (fewer and a
        # hairstyle sags into straight strands)
        _set_input(dyn, "Substeps", 30)
        _set_input(dyn, "Constraint Steps", 40)
        for s in dyn.inputs:
            if s.name == "Gravity" and s.type == "VECTOR":
                s.default_value = (0.0, 0.0, -9.81 * sim.gravity)
    if fill is not None:
        # each guide stands for a clump of its card: copies spread just around it
        per_guide = int(obj.get("layfigure_hair_amount", 40))
        _set_input(fill, "Amount", max(1, int(round(per_guide * sim.density))))
        _set_input(fill, "Viewport Amount", 0.15)
        _set_input(fill, "Radius", 0.9 * GUIDE_SPACING if obj.get("layfigure_hair_amount", 40) > 2 else 0.002)
        _set_input(fill, "Distribution Shape", 0.0)
        _set_input(fill, "Tip Roundness", 0.1)
    if profile is not None:
        _set_input(profile, "Radius", float(obj.get("layfigure_hair_radius", 0.00008)))
        _set_input(profile, "Factor Min", 0.5)      # tips keep half the thickness (thinner vanish)


def set_simulation(obj, on):
    obj["layfigure_hair_sim"] = bool(on)
    apply_settings(obj)


def revert(hair_obj):
    """Remove the curves made from a hair mesh and show the mesh again."""
    c = curves_of(hair_obj)
    if c is not None:
        tree = c.modifiers[MODIFIER].node_group if c.modifiers.get(MODIFIER) else None
        bpy.data.objects.remove(c)
        if tree is not None and tree.users == 0:
            bpy.data.node_groups.remove(tree)
    hair_obj.pop("layfigure_hair_curves", None)
    draw = strands_draw_of(hair_obj)
    if draw is not None:                     # strand hair: its hair-curves object draws it again
        draw.hide_viewport = draw.hide_render = False
    else:
        hair_obj.hide_viewport = hair_obj.hide_render = False

"""Cloth simulation for fitted garments: pin weights, Blender cloth settings, body collision.

Simulate Cloth turns a fitted garment into Blender cloth that follows the figure:

* Pinning. One weight per garment vertex, 1 = held to the body (it simply follows the
  skin), 0 = free to simulate. An item whose maker painted a dForce influence map (which
  parts simulate: a cloak free, its waistband and buttons held) is pinned by that map.
  Otherwise it comes from how close the garment sits to the skin: pinned within 1 cm,
  free from 3 cm, a blend in between, then smoothed over the edges. Either way parts
  bound to the head, hands or feet stay fully pinned (hats, gloves and shoes keep their
  shape), and every separate piece keeps a few pinned vertices so nothing drops off.
  The weights go into the vertex group "layfigure_pin", which you can weight-paint further.
* Settings. Items made for DAZ dForce carry simulation settings per surface (stretch,
  shear and bend stiffness, density, damping, friction, self collision, collision offset,
  dynamics strength); they are mapped onto Blender's cloth. Without them a medium fabric
  is used. A surface's dynamics strength below 1 holds it closer to the body.
* Collision. The body gets a Collision modifier, so the cloth rests on the skin instead of
  sinking through it; the cloth keeps its collision distance from the skin and can collide
  with itself.
* Layers. A simulated garment also stays outside the clothes under it (a shirt over a
  skirt over shorts). Which one is outside is worked out from where they sit along the
  skin's normals (DAZ's Collision Layer breaks a tie); the one under it gets a Collision
  modifier at the end of its own deformation, so the outer one meets the inner one as it
  moves, simulated or not; parts of the outer garment that sit inside it from the start
  are put back outside it. Collision goes one way, inner to outer: two cloths colliding
  with each other is a dependency cycle in Blender. Then every simulated garment has a
  collection of what it collides with (its body, the clothes under it, other figures'
  bodies and props: not other figures' clothes). Two garments that already overlap
  where they were fitted do not collide (reported).

The Cloth modifier goes after the Armature modifier (it simulates on the posed garment)
and before Subdivision, so the simulated cage is smoothed afterwards.
"""
import gzip
import json
import os

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from . import runtime
from ..dson import dforce
from .common import get_library, meshes_of

PIN_GROUP = "layfigure_pin"
CLOTH = "Layfigure Cloth"
COLLISION = "Layfigure Collision"
OUTSIDE = "Layfigure Keep Outside"
GARMENT_COLLISION = "Layfigure Garment Collision"
OVER = "Layfigure Over "             # + the inner garment's name: keeps the outer one outside it
OVER_GROUP = "layfigure_over "
LAYERED_DISTANCE = 0.003          # m: collision distance of a garment over others (each layer adds its distance)
OUTSIDE_SHARE = 0.7               # one garment is over another when this share of where they meet says so
MIN_OVERLAP = 20                  # vertices: fewer, and two garments do not meet
BAND = 0.03                       # m: a vertex this close to the other garment (along the skin's normal) meets it
REACH = 0.04                      # m: how far above the skin another garment is looked for
OVER_BAND = 0.02                  # m: vertices of the outer garment up to this far over the inner one are kept out
NEAR, FAR = 0.01, 0.03            # m: pinned within NEAR of the skin, free beyond FAR
SMOOTH_PASSES = 4
MASS = 0.0005                     # kg a vertex of the medium fabric
KEEP_PINNED = 0.03                # every separate piece keeps this share of vertices pinned
RIGID_BONES = ("head", "hand", "thumb", "index", "mid", "ring", "pinky", "foot", "toe", "metatarsal",
               "eye", "jaw", "brow", "lip", "cheek", "nose", "ear")

# Medium fabric (no simulation settings in the item)
DEFAULT = {"Stretch Stiffness": 0.8, "Shear Stiffness": 0.2, "Bend Stiffness": 0.3, "Density": 180.0,
           "Damping": 0.1, "Friction": 0.3, "Self Collide": True, "Collision Offset": 0.2,
           "Dynamics Strength": 1.0}


# -- the item's own simulation settings ---------------------------------------------------------
def _read_dson(path):
    raw = open(path, "rb").read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8", "replace"))


def item_settings(obj):
    """{surface name: {channel id: value}} from the item's .duf (DAZ dForce surface settings; by id: the labels
    are "Density (GSM)" and "Shear Stiffness (Quads)")."""
    src = obj.layfigure_mesh.source
    if not src:
        return {}
    lib = get_library()
    path = lib.resolve(src) if lib is not None else None
    if not path or not os.path.isfile(path):
        return {}
    try:
        d = _read_dson(path)
    except (OSError, ValueError):
        return {}
    out = {}
    for mod in d.get("modifier_library", []):
        mid = mod.get("id", "")
        extras = mod.get("extra", [])
        if not any(isinstance(e, dict) and "simulation_settings" in e.get("type", "") for e in extras):
            continue
        surface = mid.split("__SPS_", 1)[1] if "__SPS_" in mid else mid
        vals = {}
        for e in extras:
            for c in e.get("channels", []) if isinstance(e, dict) else []:
                ch = c.get("channel", {})
                vals[ch.get("id") or ch.get("label")] = ch.get("current_value", ch.get("value"))
        out[surface] = vals
    return out


def item_influence(obj):
    """The item's painted dForce influence map (numpy, 1 = simulates, 0 = follows the body) and where it was
    found, or (None, why not): none, one never painted (1 everywhere), or one for another vertex count."""
    bm = obj.layfigure_mesh
    lib = get_library()
    if lib is None or not bm.figure_path or not bm.source:
        return None, "no garment file"           # (made here: the simple shirt and skirt carry the body's file)
    node = bm.node_id or None
    if not node:                                    # (a scene from before the node was kept)
        from ..dson.figure import root_of
        try:
            node = root_of(lib.load(bm.figure_path), bm.geometry_id)
        except (FileNotFoundError, ValueError, OSError):
            node = None
    duf = None
    if bm.source:
        try:
            duf = lib.load(bm.source)
        except (FileNotFoundError, ValueError, OSError):
            duf = None
    w, where = dforce.influence(lib, bm.figure_path, node, len(obj.data.vertices), duf, bm.node_inst or None)
    if w is None:
        return None, where
    if not dforce.is_painted(w):
        return None, "a map nobody painted (1 everywhere)"
    return np.array(w, np.float64), where


def _surface_values(obj, settings):
    """Per-material-slot settings (falling back to the medium fabric)."""
    out = []
    for m in obj.data.materials:
        name = m.name.split(".")[0] if m else ""
        s = dict(DEFAULT)
        s.update({k: v for k, v in settings.get(name, {}).items() if v is not None})
        out.append(s)
    return out or [dict(DEFAULT)]


# -- pin weights -----------------------------------------------------------------------------------
def _world_coords(obj, depsgraph):
    ev = obj.evaluated_get(depsgraph)
    me = ev.to_mesh()
    try:
        co = np.empty(len(me.vertices) * 3, np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        m = np.array(obj.matrix_world)
        co = co @ m[:3, :3].T + m[:3, 3]
        tris = [tuple(t.vertices) for t in me.loop_triangles] if me.loop_triangles else None
        if tris is None:
            me.calc_loop_triangles()
            tris = [tuple(t.vertices) for t in me.loop_triangles]
    finally:
        ev.to_mesh_clear()
    return co, tris


def _body_tree(context, body):
    """BVH of the body as it is evaluated right now, before subdivision (world space)."""
    hidden = [m for m in body.modifiers if m.type == "SUBSURF" and m.show_viewport]
    for m in hidden:
        m.show_viewport = False
    try:
        dg = context.evaluated_depsgraph_get()
        co, tris = _world_coords(body, dg)
    finally:
        for m in hidden:
            m.show_viewport = True
    return BVHTree.FromPolygons([tuple(c) for c in co], tris, all_triangles=True)


def pin_weights(context, garment, body, influence=None):
    """Per-vertex pin weights (0..1) for ``garment`` against ``body``. Returns (weights, distances).
    ``influence``: the item's painted map (1 = simulates), which then replaces the distance blend and smoothing."""
    stack = [m for m in garment.modifiers if m.show_viewport and m.type in ("CLOTH", "SUBSURF")]
    for m in stack:
        m.show_viewport = False
    try:
        dg = context.evaluated_depsgraph_get()
        co, _tris = _world_coords(garment, dg)
    finally:
        for m in stack:
            m.show_viewport = True
    tree = _body_tree(context, body)
    n = len(co)
    dist = np.full(n, 1.0)
    for i, p in enumerate(co):
        loc, normal, _idx, d = tree.find_nearest(p)
        if loc is None:
            continue
        inside = (p - np.array(loc)) @ np.array(normal) < 0
        dist[i] = 0.0 if inside else d
    if influence is not None and len(influence) == n:
        w = 1.0 - np.clip(np.asarray(influence, np.float64), 0.0, 1.0)
    else:
        influence = None
        w = np.clip((FAR - dist) / (FAR - NEAR), 0.0, 1.0)

    # parts bound to head, hands or feet keep their shape (by the bone weighing most: not the add-on's own groups)
    names = [g.name.lower() for g in garment.vertex_groups]
    rigid = np.array([any(k in nm for k in RIGID_BONES) and not nm.startswith("layfigure_") for nm in names] + [False])
    best = np.zeros(n)
    owner = np.full(n, -1)
    for v in garment.data.vertices:
        for g in v.groups:
            if g.weight > best[v.index] and not names[g.group].startswith("layfigure_"):
                best[v.index], owner[v.index] = g.weight, g.group
    w = np.where(rigid[owner], 1.0, w)

    # smooth over the edges (a painted map is graded as its maker wanted)
    edges = np.array([e.vertices[:] for e in garment.data.edges], dtype=np.int64).reshape(-1, 2)
    if len(edges) and influence is None:
        deg = np.bincount(edges.ravel(), minlength=n).astype(np.float64)
        for _ in range(SMOOTH_PASSES):
            acc = np.zeros(n)
            np.add.at(acc, edges[:, 0], w[edges[:, 1]])
            np.add.at(acc, edges[:, 1], w[edges[:, 0]])
            w = np.where(deg > 0, 0.5 * w + 0.5 * acc / np.maximum(deg, 1), w)
        w = np.where(rigid[owner], 1.0, w)

    # every separate piece keeps some vertices pinned (the ones nearest the body)
    bm = bmesh.new()
    bm.from_mesh(garment.data)
    seen = np.zeros(n, bool)
    for v in bm.verts:
        if seen[v.index]:
            continue
        part, todo = [], [v]
        seen[v.index] = True
        while todo:
            x = todo.pop()
            part.append(x.index)
            for e in x.link_edges:
                y = e.other_vert(x)
                if not seen[y.index]:
                    seen[y.index] = True
                    todo.append(y)
        part = np.array(part)
        need = max(1, int(np.ceil(KEEP_PINNED * len(part))))
        if (w[part] > 0.5).sum() < need:
            nearest = part[np.argsort(dist[part])[:need]]
            w[nearest] = 1.0
    bm.free()
    return w, dist


# -- set up / remove -----------------------------------------------------------------------------------
def _figure_body(garment):
    arm = garment.parent if garment.parent is not None and garment.parent.type == "ARMATURE" else None
    if arm is None:
        for m in garment.modifiers:
            if m.type == "ARMATURE" and m.object is not None:
                arm = m.object
    body = runtime.base_mesh(arm) if arm is not None else None
    return arm, body


def _place_after_armature(obj, mod):
    """Move ``mod`` right after the Armature modifier (before subdivision and the rest)."""
    names = [m.name for m in obj.modifiers]
    arm_i = next((i for i, m in enumerate(obj.modifiers) if m.type == "ARMATURE"), -1)
    target = arm_i + 1
    cur = names.index(mod.name)
    while cur > target:
        obj.modifiers.move(cur, cur - 1)
        cur -= 1


def add_body_collision(body):
    col = body.modifiers.get(COLLISION) or body.modifiers.new(COLLISION, "COLLISION")
    _place_after_armature(body, col)
    s = body.collision
    s.thickness_outer = 0.004
    s.thickness_inner = 0.01
    s.damping = 0.6
    s.cloth_friction = 5.0
    s.use_culling = True
    s.use_normal = True
    return col


def setup(context, garment, settings=None):
    """Make ``garment`` simulate as cloth on its figure. Returns a report."""
    arm, body = _figure_body(garment)
    if body is None:
        raise RuntimeError("this item is not fitted to a figure")
    settings = item_settings(garment) if settings is None else settings
    per_surface = _surface_values(garment, settings)
    w, mat_of, painted = _pins(context, garment, body, per_surface)

    # one set of fabric settings: the surfaces' values weighted by how many vertices each has
    counts = np.bincount(np.clip(mat_of, 0, len(per_surface) - 1), minlength=len(per_surface)).astype(float)
    counts /= max(counts.sum(), 1)

    def avg(key):
        return float(sum(c * float(s.get(key, DEFAULT[key]) or 0.0) for c, s in zip(counts, per_surface)))

    area = sum(p.area for p in garment.data.polygons) * garment.matrix_world.to_scale().x ** 2
    # per vertex: the fabric's own weight is far below what the cloth settings are made for (a medium fabric: 0.5 g
    # a vertex), so that, made as light or heavy as the item's fabric is (DAZ's density, g/m2) next to it
    dens = max(1.0, avg("Density"))
    garment["layfigure_cloth_mass"] = max(MASS * dens / DEFAULT["Density"],
                                       dens / 1000.0 * area / max(1, len(garment.data.vertices)))
    mod = garment.modifiers.get(CLOTH) or garment.modifiers.new(CLOTH, "CLOTH")
    _place_after_armature(garment, mod)
    pc = mod.point_cache
    pc.frame_start, pc.frame_end = context.scene.frame_start, context.scene.frame_end
    garment["layfigure_cloth"] = True
    garment.pop("layfigure_layered", None)
    # the controls start from the item's own settings
    from . import props
    sim = garment.layfigure_sim
    props.SIM_QUIET[0] = True
    try:
        sim.stiffness = avg("Stretch Stiffness")
        sim.bend = avg("Bend Stiffness")
        sim.weight = 1.0
        sim.drag = min(1.0, avg("Damping"))
        sim.gravity = 1.0
        sim.friction = min(1.0, avg("Friction"))
        sim.distance = max(0.006, avg("Collision Offset") / 100.0 * 2.0)      # DAZ offset is in cm
        sim.self_collision = any(bool(x.get("Self Collide", True)) for x in per_surface)
        sim.collide = True
        sim.pin = 0.5
    finally:
        props.SIM_QUIET[0] = False
    garment["layfigure_item_distance"] = sim.distance
    apply_settings(garment)
    layers = update_collisions(context, arm)
    return {"vertices": len(w), "pinned": int((w > 0.99).sum()), "free": int((w < 0.01).sum()),
            "from_item": bool(settings), "painted_pins": painted, "surfaces": [m.name for m in garment.data.materials],
            "mass_g": round(garment["layfigure_cloth_mass"] * 1000, 3),
            "over": [i for o, i in layers["over"] if o == garment.name],
            "unsure": [x for x in layers["unsure"] if garment.name in x[:2]]}


def _pins(context, garment, body, per_surface):
    """Pin weights into the "layfigure_pin" group: from the item's painted map when it has one (and Painted Pins is
    on), else from the distance to the skin; held closer where a surface's dynamics strength is below 1.
    -> (weights, material index per vertex, painted map used)"""
    infl, _where = item_influence(garment)
    garment["layfigure_painted_map"] = infl is not None
    use = infl if garment.layfigure_sim.item_pins else None
    w, _dist = pin_weights(context, garment, body, use)
    # dynamics strength per surface: pin = 1 - strength x influence (DAZ multiplies the two)
    mat_of = np.zeros(len(garment.data.vertices), np.int64)
    for p in garment.data.polygons:
        for vi in p.vertices:
            mat_of[vi] = p.material_index
    strength = np.array([float(s.get("Dynamics Strength", 1.0) or 0.0) for s in per_surface])
    strength = strength[np.clip(mat_of, 0, len(strength) - 1)]
    w = 1.0 - (1.0 - w) * np.clip(strength, 0.0, 1.0)
    w = np.where(w > 0.97, 1.0, w)          # Blender only holds a vertex fixed at exactly 1
    g = garment.vertex_groups.get(PIN_GROUP) or garment.vertex_groups.new(name=PIN_GROUP)
    for i, x in enumerate(w):
        g.add([i], float(x), "REPLACE")
    return w, mat_of, use is not None


def apply_settings(garment):
    """Push the garment's simulation controls into its Cloth modifier (and the body's collision)."""
    mod = garment.modifiers.get(CLOTH)
    if mod is None:
        return
    sim = garment.layfigure_sim
    c = mod.settings
    c.quality = 10                                       # steps per frame: legs move fast through a skirt
    c.mass = float(garment.get("layfigure_cloth_mass", 0.003)) * sim.weight
    c.tension_stiffness = c.compression_stiffness = 5.0 + 40.0 * sim.stiffness
    c.shear_stiffness = 1.0 + 5.0 * sim.stiffness
    c.bending_stiffness = 0.05 + 2.0 * sim.bend
    c.air_damping = 1.0 + 10.0 * sim.drag
    c.effector_weights.gravity = sim.gravity
    c.vertex_group_mass = PIN_GROUP
    c.pin_stiffness = 0.2 * 25.0 ** sim.pin              # 0.2 .. 1 .. 5
    cs = mod.collision_settings
    cs.use_collision = sim.collide
    cs.distance_min = sim.distance                       # (a garment over others starts at LAYERED_DISTANCE)
    cs.collision_quality = 4
    cs.friction = 2.0 + 15.0 * sim.friction
    cs.use_self_collision = sim.self_collision
    cs.self_distance_min = min(0.002, sim.distance)
    cs.self_friction = 2.0
    _arm, body = _figure_body(garment)
    # Cloth collision can still let a fast limb through; anything left inside the body is
    # put back on the skin (vertices outside are untouched)
    keep = garment.modifiers.get(OUTSIDE)
    if sim.collide and body is not None:
        if keep is None:
            keep = garment.modifiers.new(OUTSIDE, "SHRINKWRAP")
            names = [m.name for m in garment.modifiers]
            cur, want = names.index(OUTSIDE), names.index(CLOTH) + 1
            while cur > want:
                garment.modifiers.move(cur, cur - 1)
                cur -= 1
        keep.target = body
        keep.wrap_method = "NEAREST_SURFACEPOINT"
        keep.wrap_mode = "OUTSIDE"
        keep.offset = 0.5 * sim.distance
    elif keep is not None:
        garment.modifiers.remove(keep)
    if body is not None:
        if sim.collide:
            add_body_collision(body)
            # a thicker shell than the cloth's own distance catches parts the legs sweep into
            body.collision.thickness_outer = max(0.008, 1.2 * sim.distance)
            body.collision.cloth_friction = 2.0 + 15.0 * sim.friction


def repin(context, garment):
    """Recompute the pin weights from where the garment sits on the body now (or from its painted map)."""
    _arm, body = _figure_body(garment)
    w, _m, _painted = _pins(context, garment, body, _surface_values(garment, item_settings(garment)))
    return int((w > 0.99).sum())


def remove(garment, context=None):
    """Cloth off for ``garment``; with ``context``, the figure's layers worked out again."""
    mod = garment.modifiers.get(CLOTH)
    if mod is not None:
        _drop_colliders(mod)
    for name in (CLOTH, OUTSIDE):
        m = garment.modifiers.get(name)
        if m is not None:
            garment.modifiers.remove(m)
    _keep_over(garment, {})
    if garment.get("layfigure_layered"):
        garment.layfigure_sim.distance = garment.get("layfigure_item_distance", garment.layfigure_sim.distance)
    for k in ("layfigure_cloth", "layfigure_layered", "layfigure_layer", "layfigure_layers_unsure"):
        garment.pop(k, None)
    arm, body = _figure_body(garment)
    if body is not None and not any(o.get("layfigure_cloth") for o in meshes_of(arm) if o != garment):
        col = body.modifiers.get(COLLISION)
        if col is not None:
            body.modifiers.remove(col)
    if context is not None and arm is not None:
        update_collisions(context, arm)


# -- layers: garments over garments -----------------------------------------------------------------------------
def _not_skinning(m):
    """A modifier that moves a garment off its skinned shape (simulation, the Keep Outside fixes, subdivision)."""
    return m.type in ("CLOTH", "SUBSURF") or (m.type == "SHRINKWRAP" and m.name.startswith((OUTSIDE, OVER)))


def _skinned(context, objs):
    """{object: (world coordinates, triangles)} of ``objs`` as skinned now, from one evaluation."""
    mods = [m for o in objs for m in o.modifiers if m.show_viewport and _not_skinning(m)]
    for m in mods:
        m.show_viewport = False
    try:
        dg = context.evaluated_depsgraph_get()
        return {o: _world_coords(o, dg) for o in objs}
    finally:
        for m in mods:
            m.show_viewport = True


def _frames(tree, co):
    """Per vertex: the nearest skin point, the skin's normal there, the height above the skin (nan: none)."""
    n = len(co)
    loc, nor, h = np.zeros((n, 3)), np.zeros((n, 3)), np.full(n, np.nan)
    for i, p in enumerate(co):
        p = Vector(p)
        l, nr, _i, _d = tree.find_nearest(p)
        if l is not None:
            loc[i], nor[i], h[i] = l, nr, (p - l).dot(nr)
    return loc, nor, h


def _heights(tree, loc, nor, h):
    """Height of the surface ``tree`` above the skin, along the skin's normal at each point (nan: not in reach)."""
    out = np.full(len(loc), np.nan)
    for i in np.nonzero(np.isfinite(h))[0]:
        nr = Vector(nor[i])
        hit, _n, _j, d = tree.ray_cast(Vector(loc[i]) - 0.003 * nr, nr, REACH + 0.003)
        if hit is not None:
            out[i] = d - 0.003
    return out


def _daz_layer(obj):
    layers = [v.get("Collision Layer") for v in item_settings(obj).values() if v.get("Collision Layer") is not None]
    return max(layers) if layers else None


def layer_order(context, arm, worn, movers):
    """Which of the figure's garments ``worn`` lies over which, for the pairs one of ``movers`` is in.
    -> ({(outer, inner)}, [(a name, b name, share): pairs that overlap where they were fitted], {(outer, inner):
    (outer's heights above the skin, inner's heights under them)})"""
    body = runtime.base_mesh(arm)
    rest = _skinned(context, [body] + list(worn))
    body_tree = BVHTree.FromPolygons([tuple(c) for c in rest[body][0]], rest[body][1], all_triangles=True)
    trees, frames = {}, {}
    for o in worn:
        co, tris = rest[o]
        trees[o] = BVHTree.FromPolygons([tuple(c) for c in co], tris, all_triangles=True)
        frames[o] = _frames(body_tree, co)
    votes, unsure, heights = [], [], {}
    for i, a in enumerate(worn):
        for b in worn[i + 1:]:
            if a not in movers and b not in movers:
                continue
            ha, hb = frames[a][2], frames[b][2]
            b_at_a, a_at_b = _heights(trees[b], *frames[a]), _heights(trees[a], *frames[b])
            heights[(a, b)], heights[(b, a)] = (ha, b_at_a), (hb, a_at_b)
            near_a = np.isfinite(b_at_a) & (np.abs(ha - b_at_a) <= BAND)
            near_b = np.isfinite(a_at_b) & (np.abs(hb - a_at_b) <= BAND)
            n_a, n_b = int(near_a.sum()), int(near_b.sum())
            if max(n_a, n_b) < MIN_OVERLAP:
                continue
            # A over B: A's vertices outside B where they meet it, and B's inside A where they meet it
            share = (float((ha[near_a] > b_at_a[near_a]).sum()) + float((hb[near_b] <= a_at_b[near_b]).sum())) \
                / (n_a + n_b)
            if share >= OUTSIDE_SHARE:
                votes.append((share, a, b))
            elif share <= 1 - OUTSIDE_SHARE:
                votes.append((1 - share, b, a))
            else:
                la, lb = _daz_layer(a), _daz_layer(b)
                if la is not None and lb is not None and la != lb:
                    votes.append((0.5, a, b) if la > lb else (0.5, b, a))
                else:
                    unsure.append((a.name, b.name, round(share, 2)))
    # the surest first; one that would close a cycle (A over B over C over A) is left out
    over = set()

    def under(x, seen=None):
        seen = set() if seen is None else seen
        for o, i in over:
            if o is x and i not in seen:
                seen.add(i)
                under(i, seen)
        return seen

    for _share, outer, inner in sorted(votes, key=lambda v: -v[0]):
        if outer not in under(inner):
            over.add((outer, inner))
    return over, unsure, heights


def _place_after(obj, mod, after):
    """Move ``mod`` right after the last modifier ``after`` accepts (before subdivision and the rest)."""
    idx = [i for i, m in enumerate(obj.modifiers) if m != mod and after(m)]
    names = [m.name for m in obj.modifiers]
    cur, want = names.index(mod.name), (idx[-1] + 1 if idx else 0)
    want = want - 1 if cur < want else want
    while cur > want:
        obj.modifiers.move(cur, cur - 1)
        cur -= 1
    while cur < want:
        obj.modifiers.move(cur, cur + 1)
        cur += 1


def _deforming(m):
    return m.type in ("ARMATURE", "CLOTH") or (m.type == "SHRINKWRAP" and m.name.startswith((OUTSIDE, OVER)))


def _garment_collider(o, need):
    """A Collision modifier on ``o`` at the end of its own deformation (a garment something lies over), or none."""
    col = o.modifiers.get(GARMENT_COLLISION)
    if not need:
        if col is not None:
            o.modifiers.remove(col)
        return
    if col is None:
        if any(m.type == "COLLISION" for m in o.modifiers):
            return                                       # (one of the user's own: Blender allows one)
        col = o.modifiers.new(GARMENT_COLLISION, "COLLISION")
    _place_after(o, col, _deforming)
    c = o.collision
    offsets = [float(v["Collision Offset"]) for v in item_settings(o).values() if v.get("Collision Offset")]
    c.thickness_outer = max(0.002, (max(offsets) if offsets else 0.2) / 100.0)     # DAZ's offset is in cm
    c.thickness_inner = 0.002
    c.damping = 0.6
    c.cloth_friction = 5.0
    c.use_culling = c.use_normal = True                 # one-sided: out along the garment's normals


def _keep_over(o, groups):
    """Shrinkwrap fixes keeping the vertices ``groups`` ({inner garment: vertex indices}) of ``o`` outside them."""
    for m in [m for m in o.modifiers if m.type == "SHRINKWRAP" and m.name.startswith(OVER)]:
        if m.target not in groups or not len(groups[m.target]):
            vg = o.vertex_groups.get(m.vertex_group)
            o.modifiers.remove(m)
            if vg is not None:
                o.vertex_groups.remove(vg)
    for inner, idx in groups.items():
        if not len(idx):
            continue
        m = next((m for m in o.modifiers if m.type == "SHRINKWRAP" and m.name.startswith(OVER)
                  and m.target is inner), None)
        if m is None:
            m = o.modifiers.new(OVER + inner.name, "SHRINKWRAP")
        vg = o.vertex_groups.get(m.vertex_group) or o.vertex_groups.new(name=OVER_GROUP + inner.name)
        vg.remove(list(range(len(o.data.vertices))))
        vg.add([int(i) for i in idx], 1.0, "REPLACE")
        m.target, m.vertex_group = inner, vg.name
        m.wrap_method, m.wrap_mode = "NEAREST_SURFACEPOINT", "OUTSIDE"
        m.offset = 0.5 * o.layfigure_sim.distance
        _place_after(o, m, lambda x: x.type in ("ARMATURE", "CLOTH") or (x.type == "SHRINKWRAP"
                                                                        and x.name.startswith(OUTSIDE)))


def _colliders_of(mod):
    c = mod.collision_settings.collection
    return c if c is not None and c.get("layfigure_colliders") else None


def _drop_colliders(mod):
    """Forget the add-on's collision collection of the Cloth modifier ``mod`` (deleted when nothing else uses it)."""
    c = _colliders_of(mod)
    mod.collision_settings.collection = None
    if c is not None and not any(_colliders_of(m) is c for o in bpy.data.objects if o.type == "MESH"
                                 for m in o.modifiers if m.type == "CLOTH"):
        bpy.data.collections.remove(c)


def _sync_colliders(context, recomputed):
    """The collection every simulated garment in the scene collides with, once garments collide with garments
    (else none: everything with collision, as before). ``recomputed``: {garment: the garments under it} worked out
    now; others keep the ones their collection holds."""
    objs = list(context.scene.objects)
    layers = any(o.type == "MESH" and o.modifiers.get(GARMENT_COLLISION) is not None for o in objs)
    others = [o for o in objs if o.type == "MESH" and o.layfigure_mesh.role != "FOLLOWER"
              and any(m.type == "COLLISION" for m in o.modifiers)]
    cloths = [(o, o.modifiers.get(CLOTH)) for o in objs if o.type == "MESH" and o.get("layfigure_cloth")]
    for g, mod in cloths:
        if mod is None:
            continue
        mine = _colliders_of(mod)
        if not layers:
            if mine is not None:
                _drop_colliders(mod)
            continue
        _arm, body = _figure_body(g)
        under = recomputed[g] if g in recomputed else \
            [o for o in (mine.objects if mine is not None else ()) if o.layfigure_mesh.role == "FOLLOWER"]
        want = []
        for o in [body] + list(under) + others:
            if o is not None and o is not g and o not in want:
                want.append(o)
        if mine is None or any(_colliders_of(m) is mine for o, m in cloths if o is not g and m is not None):
            mine = bpy.data.collections.new(f"Layfigure Colliders {g.name}")     # (not linked to the scene)
            mine["layfigure_colliders"] = True
            mine.use_fake_user = True                    # (a Cloth modifier's collection is no user: kept on save)
        for o in list(mine.objects):
            if o not in want:
                mine.objects.unlink(o)
        for o in want:
            if o.name not in mine.objects:
                mine.objects.link(o)
        mod.collision_settings.collection = mine


def update_collisions(context, arm):
    """Work out the figure's layers again (see the module): which garment lies over which, the Collision modifiers
    of the ones under a simulated garment, the fixes keeping it outside them, its collision distance, what every
    simulated garment collides with, the order they bake in. -> {"over": [(outer, inner)], "unsure": [(a, b,
    share)]} (names)"""
    from . import hair, props
    body = runtime.base_mesh(arm)
    worn = [o for o in garments(arm) if o.type == "MESH" and not hair.is_hair(o) and len(o.data.vertices)]
    sims = [o for o in worn if o.get("layfigure_cloth") and o.modifiers.get(CLOTH) is not None]
    movers = [o for o in sims if o.layfigure_sim.collide_clothes and o.layfigure_sim.collide and not o.hide_viewport]
    over, unsure, heights = set(), [], {}
    shown = [o for o in worn if not o.hide_viewport]
    if movers and body is not None and len(shown) > 1:
        over, unsure, heights = layer_order(context, arm, shown, movers)
    over = {(o, i) for o, i in over if o in movers}
    under = {g: [i for o, i in over if o is g] for g in sims}
    for o in worn:
        _garment_collider(o, any(i is o for _o, i in over))
    for g in sims:
        groups = {}
        for inner in under[g]:
            hg, hi = heights[(g, inner)]
            groups[inner] = np.nonzero(np.isfinite(hi) & (hg - hi < OVER_BAND))[0]
        layered = bool(under[g])
        sim = g.layfigure_sim
        if layered != bool(g.get("layfigure_layered")):
            props.SIM_QUIET[0] = True
            try:
                if layered:
                    g["layfigure_item_distance"] = sim.distance
                    sim.distance = min(sim.distance, LAYERED_DISTANCE)
                else:
                    sim.distance = g.get("layfigure_item_distance", sim.distance)
            finally:
                props.SIM_QUIET[0] = False
        g["layfigure_layered"] = layered
        _keep_over(g, groups)
        g["layfigure_layers_unsure"] = "\n".join(b if a == g.name else a for a, b, _s in unsure if g.name in (a, b))
        apply_settings(g)
    # the bake order: inner first (a garment's layer: the longest chain of garments under it)
    depth = {g: 0 for g in worn}
    for _ in worn:
        for o, i in over:
            depth[o] = max(depth[o], depth[i] + 1)
    for g in worn:
        g["layfigure_layer"] = depth[g]
    _sync_colliders(context, under)
    return {"over": sorted((o.name, i.name) for o, i in over), "unsure": unsure}


class _shown:
    """Show a hidden object for the length of a block (the simulation-cache operators refuse hidden objects)."""

    def __init__(self, obj):
        self.obj, self.was = obj, obj.hide_viewport

    def __enter__(self):
        self.obj.hide_viewport = False
        return self.obj

    def __exit__(self, *exc):
        self.obj.hide_viewport = self.was
        return False


def bake(context, arm, free=False):
    """Record (or with ``free`` forget) the cloth and hair simulations of everything ``arm`` wears, over the
    scene's frame range, so any frame can be shown or rendered straight away. Returns what was baked."""
    from . import hair
    scene = context.scene
    done = []
    for o in sorted(garments(arm), key=lambda g: g.get("layfigure_layer", 0)):      # (inner garments first)
        mod = o.modifiers.get(CLOTH)
        if mod is not None and o.get("layfigure_cloth"):
            pc = mod.point_cache
            with context.temp_override(point_cache=pc, object=o, active_object=o):
                if free:
                    bpy.ops.ptcache.free_bake()
                else:
                    pc.frame_start, pc.frame_end = scene.frame_start, scene.frame_end
                    bpy.ops.ptcache.free_bake()
                    bpy.ops.ptcache.bake(bake=True)
            done.append(o.name)
        c = hair.curves_of(o)
        if c is not None and c.get("layfigure_hair_sim"):
            # (hair hidden with the Wearables eye too: the cache operators refuse a hidden object)
            with _shown(c), context.temp_override(selected_objects=[c], selected_editable_objects=[c], object=c,
                                                   active_object=c):
                bpy.ops.object.simulation_nodes_cache_delete(selected=True)
                if not free:
                    scene.frame_set(scene.frame_start)
                    bpy.ops.object.simulation_nodes_cache_bake(selected=True)
            done.append(c.name)
    scene.frame_set(scene.frame_start)
    return done


def is_baked(arm):
    for o in garments(arm):
        mod = o.modifiers.get(CLOTH)
        if mod is not None and mod.point_cache.is_baked:
            return True
    return False


def garments(arm):
    return [o for o in meshes_of(arm) if o.layfigure_mesh.role == "FOLLOWER"]

"""Collider fitting and soft contact between figures.

Pressers are convex shapes that hug the skin of each body part and each finger bone,
parented to the bones so they follow any pose. A figure with Contact Deform on has its
skin pushed out of the *other* figures' pressers (a hand gripping an arm leaves finger
dents), with a soft falloff around each dent. Pressers never read the deformed skin, so
two figures can press each other without a dependency cycle.
"""
import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import runtime

NODE_GROUP = "Layfigure Contact 5"
MASK = "layfigure_contact"
MODIFIER = "Layfigure Contact"
FINGERS = ("thumb", "index", "mid", "ring", "pinky")
SHRINK = 0.0015          # pressers sit just inside the skin so a figure never dents itself at rest


# -- skin samples ---------------------------------------------------------------------
def skin_points(context, arm):
    """``(points in world space, owning bone name per point)`` from the evaluated body:
    current pose, morphs and all, but without any contact dents."""
    body = runtime.base_mesh(arm)
    if body is None:
        return None, None
    mod = body.modifiers.get(MODIFIER)
    was = mod.show_viewport if mod else None
    if mod:
        mod.show_viewport = False
    dg = context.evaluated_depsgraph_get()
    dg.update()
    ev = body.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        n = len(me.vertices)
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get("co", co)
        pts = co.reshape(-1, 3).astype(np.float64)
        mw = np.array(body.matrix_world)
        pts = pts @ mw[:3, :3].T + mw[:3, 3]
    finally:
        ev.to_mesh_clear()
        if mod:
            mod.show_viewport = was
    groups = [g.name for g in body.vertex_groups]
    best = np.zeros(len(body.data.vertices))
    owner = np.full(len(body.data.vertices), -1, np.int64)
    for v in body.data.vertices:
        for g in v.groups:
            if g.weight > best[v.index]:
                best[v.index], owner[v.index] = g.weight, g.group
    names = np.array(groups + [""], dtype=object)[owner]
    if len(names) != len(pts):          # topology changed by a modifier: cannot map owners
        return None, None
    return pts, names


def _hull_mesh(name, pts, shrink=SHRINK):
    """Convex hull of ``pts`` (local coordinates), pulled in by ``shrink`` metres."""
    pts = np.asarray(pts, dtype=np.float64)
    if len(pts) > 4000:
        pts = pts[np.linspace(0, len(pts) - 1, 4000).astype(np.int64)]
    bm = bmesh.new()
    for p in pts:
        bm.verts.new(p)
    bmesh.ops.convex_hull(bm, input=bm.verts)
    for v in [v for v in bm.verts if not v.link_faces]:
        bm.verts.remove(v)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if shrink:
        centre = sum((v.co for v in bm.verts), Vector()) / max(1, len(bm.verts))
        for v in bm.verts:
            d = v.co - centre
            if d.length > shrink * 2:
                v.co -= d.normalized() * shrink
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = False
    return me


# -- pressers -------------------------------------------------------------------------
def _presser_groups(arm):
    """``[(name, parent bone, bones whose skin it covers)]``: body parts, then fingers."""
    from .marionette import _segments, _descendants
    segs = _segments(arm)
    drive = {s[1] for s in segs}
    finger_bones = [b for b in arm.data.bones
                    if any(b.name[2:].startswith(f) for f in FINGERS) and b.name[:2] in ("l_", "r_")]
    finger_names = {b.name for b in finger_bones}
    out = []
    for name, bone_name, *_rest in segs:
        bone = arm.data.bones[bone_name]
        covered = {b.name for b in _descendants(bone, drive - {bone_name})} - finger_names
        out.append((name, bone_name, covered))
    for b in finger_bones:
        out.append((b.name, b.name, {b.name}))
    return out


def presser_collection(arm, create=False):
    name = f"{arm.name} Pressers"
    col = bpy.data.collections.get(name)
    if col is None and create:
        col = bpy.data.collections.new(name)
        col.use_fake_user = True
    return col


def build_pressers(context, arm):
    """(Re)make the figure's pressers from its current skin. Returns how many."""
    col = presser_collection(arm, create=True)
    for o in list(col.objects):
        me = o.data
        bpy.data.objects.remove(o)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
    pts, owners = skin_points(context, arm)
    if pts is None:
        return 0
    mw = arm.matrix_world
    made = 0
    for name, bone_name, covered in _presser_groups(arm):
        sel = np.isin(owners, list(covered))
        if sel.sum() < 8:
            continue
        pb = arm.pose.bones[bone_name]
        bone_w = mw @ pb.matrix
        inv = np.array(bone_w.inverted())
        local = pts[sel] @ inv[:3, :3].T + inv[:3, 3]
        me = _hull_mesh(f"BP {arm.name} {name}", local)
        obj = bpy.data.objects.new(f"BP {arm.name} {name}", me)
        col.objects.link(obj)
        obj.parent = arm
        obj.parent_type = "BONE"
        obj.parent_bone = bone_name
        obj.matrix_parent_inverse = Matrix.Identity(4)
        # Bone parenting hangs children off the bone's tail; the hull is in head space.
        obj.matrix_basis = Matrix.Translation((0.0, -pb.bone.length, 0.0))
        obj.display_type = "WIRE"
        obj.hide_render = True
        made += 1
    return made


def has_pressers(arm):
    col = presser_collection(arm)
    return col is not None and len(col.objects) > 0


# -- deform ---------------------------------------------------------------------------
def node_group():
    """The contact deform node tree.

    For every skin vertex a ray is cast inward along the skin normal. If the vertex sits
    inside a presser, that ray leaves the presser through its far side (the hit faces away
    from the ray's start); the distance to there is how deep the skin must go. Skin under a
    fingertip is pushed in along its normal, not sideways. The full depth is kept under the
    presser and a widely smoothed copy makes the skin around the dent slope down into it.
    Hands and fingers are masked out (vertex group ``layfigure_contact``): they do the pressing,
    and denting them where they sink into another body would crumple them.
    """
    ng = bpy.data.node_groups.get(NODE_GROUP)
    if ng is not None:
        return ng
    ng = bpy.data.node_groups.new(NODE_GROUP, "GeometryNodeTree")
    it = ng.interface
    it.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    it.new_socket("Pressers", in_out="INPUT", socket_type="NodeSocketCollection")
    s = it.new_socket("Strength", in_out="INPUT", socket_type="NodeSocketFloat")
    s.default_value, s.min_value, s.max_value = 1.0, 0.0, 1.0
    s = it.new_socket("Softness", in_out="INPUT", socket_type="NodeSocketInt")
    s.default_value, s.min_value, s.max_value = 6, 0, 40
    s = it.new_socket("Max Depth", in_out="INPUT", socket_type="NodeSocketFloat")
    s.default_value, s.min_value = 0.03, 0.0
    it.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes, ng.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")
    coll = N.new("GeometryNodeCollectionInfo")
    coll.transform_space = "RELATIVE"
    real = N.new("GeometryNodeRealizeInstances")
    pos = N.new("GeometryNodeInputPosition")
    nrm = N.new("GeometryNodeInputNormal")
    inward = N.new("ShaderNodeVectorMath")
    inward.operation = "SCALE"
    inward.inputs["Scale"].default_value = -1.0
    ray = N.new("GeometryNodeRaycast")
    leaving = N.new("ShaderNodeVectorMath")
    leaving.operation = "DOT_PRODUCT"
    inside = N.new("FunctionNodeCompare")
    inside.data_type, inside.operation = "FLOAT", "GREATER_THAN"
    hit_and_inside = N.new("FunctionNodeBooleanMath")
    hit_and_inside.operation = "AND"
    # Depth along the skin normal, only where the skin is inside a presser.
    depth = N.new("GeometryNodeSwitch")
    depth.input_type = "FLOAT"
    mask = N.new("GeometryNodeInputNamedAttribute")  # 0 on hands: they press, they are not pressed
    mask.data_type = "FLOAT"
    mask.inputs["Name"].default_value = MASK
    masked = N.new("ShaderNodeMath")
    masked.operation = "MULTIPLY"
    wide = N.new("GeometryNodeBlurAttribute")        # the skin around the dent sinks with it
    wide.data_type = "FLOAT"
    wide_iter = N.new("ShaderNodeMath")
    wide_iter.operation = "ADD"
    wide_iter.inputs[1].default_value = 2.0
    keep = N.new("ShaderNodeMath")
    keep.operation = "MAXIMUM"
    amount = N.new("ShaderNodeMath")
    amount.operation = "MULTIPLY"
    offset = N.new("ShaderNodeVectorMath")
    offset.operation = "SCALE"
    setp = N.new("GeometryNodeSetPosition")

    L.new(gi.outputs["Pressers"], coll.inputs["Collection"])
    L.new(coll.outputs["Instances"], real.inputs["Geometry"])
    L.new(nrm.outputs["Normal"], inward.inputs[0])
    L.new(real.outputs["Geometry"], ray.inputs["Target Geometry"])
    L.new(pos.outputs["Position"], ray.inputs["Source Position"])
    L.new(inward.outputs["Vector"], ray.inputs["Ray Direction"])
    L.new(gi.outputs["Max Depth"], ray.inputs["Ray Length"])
    # Leaving the presser: its outward normal points the same way as the ray.
    L.new(ray.outputs["Hit Normal"], leaving.inputs[0])
    L.new(inward.outputs["Vector"], leaving.inputs[1])
    L.new(leaving.outputs["Value"], inside.inputs["A"])
    inside.inputs["B"].default_value = 0.0
    L.new(ray.outputs["Is Hit"], hit_and_inside.inputs[0])
    L.new(inside.outputs["Result"], hit_and_inside.inputs[1])
    L.new(hit_and_inside.outputs["Boolean"], depth.inputs["Switch"])
    L.new(ray.outputs["Hit Distance"], depth.inputs["True"])
    L.new(depth.outputs["Output"], wide.inputs["Value"])
    L.new(gi.outputs["Softness"], wide_iter.inputs[0])
    L.new(wide_iter.outputs["Value"], wide.inputs["Iterations"])
    L.new(depth.outputs["Output"], keep.inputs[0])       # full depth under the presser,
    L.new(wide.outputs["Value"], keep.inputs[1])         # a soft slope around it
    L.new(keep.outputs["Value"], masked.inputs[0])
    L.new(mask.outputs["Attribute"], masked.inputs[1])
    L.new(masked.outputs["Value"], amount.inputs[0])
    L.new(gi.outputs["Strength"], amount.inputs[1])
    L.new(inward.outputs["Vector"], offset.inputs[0])
    L.new(amount.outputs["Value"], offset.inputs["Scale"])
    L.new(gi.outputs["Geometry"], setp.inputs["Geometry"])
    L.new(offset.outputs["Vector"], setp.inputs["Offset"])
    L.new(setp.outputs["Geometry"], go.inputs["Geometry"])
    for i, n in enumerate((gi, coll, real, pos, nrm, inward, ray, leaving, inside, hit_and_inside, depth,
                           wide_iter, wide, keep, mask, masked, amount, offset, setp, go)):
        n.location = (i * 180, 0)
    return ng


def figures(scene):
    return [o for o in scene.objects if o.type == "ARMATURE" and o.layfigure.is_figure]


def contact_collection(arm):
    name = f"{arm.name} Contacts"
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    return col


def refresh(context):
    """Point every figure with Contact Deform at the other figures' pressers."""
    figs = figures(context.scene)
    for arm in figs:
        if not arm.layfigure.contact:
            continue
        col = contact_collection(arm)
        for child in list(col.children):
            col.children.unlink(child)
        for other in figs:
            if other == arm:
                continue
            if not has_pressers(other):
                build_pressers(context, other)
            pc = presser_collection(other)
            if pc is not None and pc.name not in col.children:
                col.children.link(pc)
        body = runtime.base_mesh(arm)
        mod = body.modifiers.get(MODIFIER) if body else None
        if mod is not None and mod.node_group is not None:
            _set_pressers(mod, arm, col)
            mod.show_viewport = True
            body.update_tag()


def _set_pressers(mod, arm, col):
    """Point the figure's contact node tree at ``col``.

    Done on the Collection Info node itself, in a node tree of the figure's own: in Blender
    5.3, assigning a collection to a geometry-nodes *modifier input* from Python and then
    evaluating deadlocks (numbers are fine), so the collection never goes through one.
    """
    ng = mod.node_group
    own = f"{NODE_GROUP} {arm.name}"
    if ng is None or ng.name != own:
        ng = node_group().copy()
        ng.name = own
        mod.node_group = ng
    node = next(n for n in ng.nodes if n.bl_idname == "GeometryNodeCollectionInfo")
    sock = node.inputs["Collection"]
    for link in list(sock.links):
        ng.links.remove(link)
    sock.default_value = col


def _set_input(mod, name, value):
    """Set a geometry-nodes modifier input (Blender 5 moved these under ``properties``)."""
    ident = _socket_ids(mod.node_group)[name]
    props = getattr(mod, "properties", None)
    if props is None or not hasattr(props, "inputs"):
        mod[ident] = value
        return
    # Each input is a small group {"value", "type", "attribute_name"}; write its value.
    try:
        group = props.inputs[ident]
    except KeyError:
        group = None
    if group is not None and hasattr(group, "keys") and "value" in group.keys():
        group["value"] = value
    else:
        props.inputs[ident] = value


def _socket_ids(ng):
    return {s.name: s.identifier for s in ng.interface.items_tree if getattr(s, "in_out", "") == "INPUT"}


def enable(context, arm, on=True):
    body = runtime.base_mesh(arm)
    if body is None:
        return False
    mod = body.modifiers.get(MODIFIER)
    if on:
        if not has_pressers(arm):
            build_pressers(context, arm)
        if mod is None:
            # Armature -> Subdivision -> contact: fingertips are narrower than the spacing of
            # the base mesh, so dents are made on the subdivided skin.
            mod = body.modifiers.new(MODIFIER, "NODES")
            mod.node_group = node_group()
            sub = next((m for m in body.modifiers if m.type == "SUBSURF"), None)
            if sub is not None and sub.levels < 1:
                sub.levels = 1
        _make_mask(body)
        arm.layfigure.contact = True
        apply_settings(arm)
        refresh(context)
    else:
        arm.layfigure.contact = False
        if mod is not None:
            ng = mod.node_group
            body.modifiers.remove(mod)
            if ng is not None and ng.name != NODE_GROUP and ng.users == 0:
                bpy.data.node_groups.remove(ng)
    return True


def _make_mask(body):
    """Vertex group: 1 where the skin can be dented, 0 on hands and fingers."""
    vg = body.vertex_groups.get(MASK) or body.vertex_groups.new(name=MASK)
    hand = {g.index for g in body.vertex_groups
            if g.name[:2] in ("l_", "r_") and (g.name[2:].startswith(("hand", "carpal", "metacarpal")) or
                                               any(g.name[2:].startswith(f) for f in FINGERS))}
    soft, hard = [], []
    for v in body.data.vertices:
        w_hand = sum(g.weight for g in v.groups if g.group in hand)
        (hard if w_hand > 0.5 else soft).append(v.index)
    vg.add(soft, 1.0, "REPLACE")
    if hard:
        vg.add(hard, 0.0, "REPLACE")


def apply_settings(arm):
    body = runtime.base_mesh(arm)
    mod = body.modifiers.get(MODIFIER) if body else None
    if mod is None or mod.node_group is None:
        return
    _set_input(mod, "Strength", arm.layfigure.contact_strength)
    _set_input(mod, "Softness", arm.layfigure.contact_softness)
    _set_input(mod, "Max Depth", arm.layfigure.contact_depth)
    body.update_tag()


# -- adjusting the physics colliders --------------------------------------------------
def adjust_colliders(context, arm, mode):
    """Refit the marionette's physics bodies to the current skin (after morphs).

    ``mode`` "CAPSULE" refits capsules; "SURFACE" replaces them with convex shapes that
    hug the skin of each body part. Pressers are refitted too.
    """
    from . import marionette
    store = arm.layfigure_marionette
    pts, owners = skin_points(context, arm)
    if pts is None:
        return 0
    segs = {s[0]: s for s in marionette._segments(arm)}
    drive = {s[1] for s in segs.values()}
    mw = arm.matrix_world
    done = 0
    for s in store.segments:
        body = bpy.data.objects.get(s.body)
        pivot = bpy.data.objects.get(s.pivot)
        if body is None or pivot is None or s.name not in segs:
            continue
        bone = arm.data.bones[s.bone]
        covered = {b.name for b in marionette._descendants(bone, drive - {s.bone})}
        sel = np.isin(owners, list(covered))
        if sel.sum() < 12:
            continue
        # Skin points into the body's own frame: body = bone @ pivot_local^-1.
        to_local = np.array(pivot.matrix_basis @ (mw @ arm.pose.bones[s.bone].matrix).inverted())
        local = pts[sel] @ to_local[:3, :3].T + to_local[:3, 3]
        a, b = np.array(s.cap_a), np.array(s.cap_b)
        axis = b - a
        length = np.linalg.norm(axis)
        direction = axis / length if length > 1e-6 else np.array([0.0, 1.0, 0.0])
        t = (local - a) @ direction
        perp = np.linalg.norm((local - a) - np.outer(t, direction), axis=1)
        radius = float(np.clip(np.percentile(perp, 60), 0.015, 0.2))
        t0, t1 = float(np.percentile(t, 3)), float(np.percentile(t, 97))
        new_a = a + direction * (t0 + radius * 0.5)
        new_b = a + direction * max(t1 - radius * 0.5, t0 + radius)
        old = body.data
        if mode == "SURFACE":
            me = _hull_mesh(old.name, local, shrink=0.003)
        else:
            me = marionette._capsule_mesh(old.name, Vector(new_a), Vector(new_b), radius)
        body.data = me
        if old.users == 0:
            bpy.data.meshes.remove(old)
        s.cap_a, s.cap_b, s.radius = new_a, new_b, radius
        done += 1
    store.collider_shape = mode
    build_pressers(context, arm)
    refresh(context)
    return done

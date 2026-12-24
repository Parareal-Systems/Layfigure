"""Physics marionette: a ragdoll of capsules driving the figure's bones, held by controllers.

Each body segment (pelvis, chest, upper arm, ...) is a rigid capsule joined to its parent
segment by a limited, springy joint. The figure's bones copy the capsules while physics
runs. Controllers are kinematic handles joined to a segment by springs: a controller that
is on pulls its body part to wherever you drag it; switch it off and that part is left to
gravity and the joints (each controller's position and rotation can be on or off).

Physics runs during animation playback (Blender's rigid body world). "Keep Pose" writes
the simulated result back into the pose and switches physics off again.
"""
import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import runtime

# name, drive bone, parent segment, main child segment (sets the capsule axis), joint kind
SEGMENTS = [
    ("pelvis", "pelvis", None, None, None),
    ("abdomen", "spine1", "pelvis", "chest", "spine"),
    ("chest", "spine3", "abdomen", "neck", "spine"),
    ("neck", "neck1", "chest", "head", "neck"),
    ("head", "head", "neck", None, "head"),
]
for _s in "lr":
    SEGMENTS += [
        (f"{_s}_shoulder", f"{_s}_shoulder", "chest", f"{_s}_upperarm", "collar"),
        (f"{_s}_upperarm", f"{_s}_upperarm", f"{_s}_shoulder", f"{_s}_forearm", "upperarm"),
        (f"{_s}_forearm", f"{_s}_forearm", f"{_s}_upperarm", f"{_s}_hand", "elbow"),
        (f"{_s}_hand", f"{_s}_hand", f"{_s}_forearm", None, "wrist"),
        (f"{_s}_thigh", f"{_s}_thigh", "pelvis", f"{_s}_shin", "hip"),
        (f"{_s}_shin", f"{_s}_shin", f"{_s}_thigh", f"{_s}_foot", "knee"),
        (f"{_s}_foot", f"{_s}_foot", f"{_s}_shin", None, "ankle"),
    ]

# Angular limits in degrees, in a joint frame whose Y runs along the child bone and whose
# Z points to the figure's front. Rotation about +X swings the child's tip forward.
LIMITS = {
    "spine": ((-35, 35), (-30, 30), (-30, 30)),
    "neck": ((-40, 40), (-45, 45), (-35, 35)),
    "head": ((-40, 35), (-50, 50), (-30, 30)),
    "collar": ((-15, 15), (-10, 10), (-20, 20)),
    "upperarm": ((-90, 120), (-80, 80), (-100, 100)),
    "elbow": ((-3, 150), (-80, 80), (-5, 5)),
    "wrist": ((-70, 80), (-20, 20), (-35, 35)),
    "hip": ((-30, 120), (-45, 45), (-55, 55)),
    "knee": ((-150, 3), (-10, 10), (-5, 5)),
    "ankle": ((-45, 40), (-20, 20), (-25, 25)),
}

# name shown, segment, where on the segment ("center" or "joint"), on by default
CONTROLLERS = [
    ("Hip", "pelvis", "center", True),
    ("Chest", "chest", "center", True),
    ("Head", "head", "center", True),
    ("Left Hand", "l_hand", "center", True),
    ("Right Hand", "r_hand", "center", True),
    ("Left Elbow", "l_forearm", "joint", False),
    ("Right Elbow", "r_forearm", "joint", False),
    ("Left Foot", "l_foot", "center", True),
    ("Right Foot", "r_foot", "center", True),
    ("Left Knee", "l_shin", "joint", False),
    ("Right Knee", "r_shin", "joint", False),
]

DENSITY = 1000.0          # kg/m³, about water (only used for parts not in MASSES)
# Body-part masses in kg. These are deliberately lighter and closer to
# each other than real anatomy: a solver copes far better with a 12:1 spread than 40:1.
MASSES = {"pelvis": 6.0, "abdomen": 3.0, "chest": 4.0, "neck": 0.8, "head": 2.5, "shoulder": 1.0,
          "upperarm": 1.6, "forearm": 1.0, "hand": 0.5, "thigh": 4.0, "shin": 2.2, "foot": 0.8}
FRONT = Vector((0.0, -1.0, 0.0))
CTRL_LAYER = 19
# Physics runs on frames far past any animation, with the scene's animation frozen at the
# frame you were on, so the playhead returns to that frame afterwards.
SIM_LANE = 900_000
SIM_END = 1_048_000


# -- helpers -----------------------------------------------------------------------------
def _world():
    scene = bpy.context.scene
    if scene.rigidbody_world is None:
        bpy.ops.rigidbody.world_add()
    rbw = scene.rigidbody_world
    if rbw.collection is None:
        rbw.collection = bpy.data.collections.new("RigidBodyWorld")
    if rbw.constraints is None:
        rbw.constraints = bpy.data.collections.new("RigidBodyConstraints")
    rbw.substeps_per_frame = max(rbw.substeps_per_frame, 12)
    rbw.solver_iterations = max(rbw.solver_iterations, 30)
    return rbw


def _capsule_mesh(name, a, b, radius, rings=4, sides=12):
    """Capsule between local points ``a`` and ``b`` (convex hull is all physics needs)."""
    axis = (b - a)
    length = axis.length
    direction = axis.normalized() if length > 1e-6 else Vector((0, 1, 0))
    rot = direction.to_track_quat("Y", "Z").to_matrix()
    verts = []
    for end, sign in ((a, -1.0), (b, 1.0)):
        for r in range(rings + 1):
            ang = (np.pi / 2) * r / rings
            ring_r, off = radius * np.cos(ang), sign * radius * np.sin(ang)
            for k in range(sides):
                t = 2 * np.pi * k / sides
                p = Vector((ring_r * np.cos(t), off, ring_r * np.sin(t)))
                verts.append(end + rot @ p)
    faces = []
    per = sides
    rows = 2 * (rings + 1)
    order = list(range(rings, -1, -1)) + list(range(rings + 1, rows))
    for i in range(len(order) - 1):
        r0, r1 = order[i] * per, order[i + 1] * per
        for k in range(sides):
            faces.append((r0 + k, r0 + (k + 1) % per, r1 + (k + 1) % per, r1 + k))
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], faces)
    return me


def _descendants(bone, stop):
    out, todo = [], [bone]
    while todo:
        b = todo.pop()
        out.append(b)
        todo.extend(c for c in b.children if c.name not in stop)
    return out


def _joint_frame(direction):
    """Rotation whose Y runs along ``direction`` and whose Z points to the figure's front."""
    y = direction.normalized()
    x = y.cross(FRONT)
    if x.length < 1e-4:                      # bone points straight forward (feet)
        x = Vector((1.0, 0.0, 0.0))
    x.normalize()
    z = x.cross(y).normalized()
    return Matrix((x, y, z)).transposed()


def _store(arm):
    return arm.layfigure_marionette


def collection_of(arm):
    return bpy.data.collections.get(_store(arm).collection)


def is_built(arm):
    return bool(_store(arm).collection) and collection_of(arm) is not None


def _segments(arm):
    have = {b.name for b in arm.data.bones}
    return [s for s in SEGMENTS if s[1] in have and (s[2] is None or any(t[0] == s[2] for t in SEGMENTS))]


# -- build / remove ----------------------------------------------------------------------
def build(context, arm):
    """Create capsules, joints, controllers and a floor for ``arm``."""
    if is_built(arm):
        remove(context, arm)
    rbw = _world()
    store = _store(arm)
    col = bpy.data.collections.new(f"{arm.name} Marionette")
    context.scene.collection.children.link(col)
    store.collection = col.name
    body = runtime.base_mesh(arm)
    segs = _segments(arm)
    drive_bones = {s[1] for s in segs}
    mw = arm.matrix_world

    # Body vertices in armature space, with the bone that weighs most on each.
    verts = owner = None
    if body is not None:
        n = len(body.data.vertices)
        co = np.empty(n * 3, np.float32)
        body.data.vertices.foreach_get("co", co)
        verts = co.reshape(-1, 3).astype(np.float64)
        best = np.zeros(n)
        owner = np.full(n, -1, np.int64)
        names = [g.name for g in body.vertex_groups]
        for v in body.data.vertices:
            for g in v.groups:
                if g.weight > best[v.index]:
                    best[v.index], owner[v.index] = g.weight, g.group
        owner_names = np.array(names + [""], dtype=object)[owner]
    built = {}
    for name, drive, parent, child, kind in segs:
        bone = arm.data.bones[drive]
        head = bone.head_local.copy()
        if child and any(s[0] == child for s in segs):
            end = arm.data.bones[next(s[1] for s in segs if s[0] == child)].head_local.copy()
        else:
            end = bone.tail_local.copy()
        axis = end - head
        if axis.length < 1e-4:
            axis = bone.tail_local - bone.head_local
        direction = axis.normalized()
        length = axis.length
        radius, t0, t1 = 0.04, 0.0, length
        if verts is not None:
            mine = {b.name for b in _descendants(bone, drive_bones - {drive})}
            sel = np.isin(owner_names, list(mine))
            if sel.sum() > 20:
                rel = verts[sel] - np.array(head)
                t = rel @ np.array(direction)
                perp = np.linalg.norm(rel - np.outer(t, np.array(direction)), axis=1)
                radius = float(np.clip(np.percentile(perp, 60), 0.02, 0.2))
                t0 = float(np.clip(np.percentile(t, 3), -0.3 * length, 0.5 * length))
                t1 = float(np.clip(np.percentile(t, 97), 0.5 * length, max(1.5 * length, 0.08)))
        a_w, b_w = head + direction * (t0 + radius * 0.5), head + direction * max(t1 - radius * 0.5, t0 + radius)
        centre = (a_w + b_w) / 2
        frame = bone.matrix_local.to_3x3()
        obj_m = mw @ (Matrix.Translation(centre) @ frame.to_4x4())
        inv = obj_m.inverted()
        me = _capsule_mesh(f"MB {name}", inv @ (mw @ a_w), inv @ (mw @ b_w), radius)
        obj = bpy.data.objects.new(f"MB {arm.name} {name}", me)
        col.objects.link(obj)
        obj.matrix_world = obj_m
        obj.display_type = "WIRE"
        obj.hide_render = True
        obj.hide_set(True)
        rbw.collection.objects.link(obj)
        rb = obj.rigid_body
        rb.type = "ACTIVE"
        rb.collision_shape = "CONVEX_HULL"
        rb.use_margin = True
        rb.collision_margin = 0.002
        key = name[2:] if name[:2] in ("l_", "r_") else name
        rb.mass = MASSES.get(key) or max(0.3, DENSITY * (np.pi * radius ** 2 * (b_w - a_w).length
                                                         + 4 / 3 * np.pi * radius ** 3))
        rb.friction, rb.restitution = 0.8, 0.0
        rb.linear_damping, rb.angular_damping = 0.4, 0.8
        layers = [False] * 20
        layers[len(built) % CTRL_LAYER] = True          # own layer; see _set_layers
        rb.collision_collections = layers
        # Where the bone sits relative to the capsule; the bone copies this pivot.
        pivot = bpy.data.objects.new(f"MB {arm.name} {name} pivot", None)
        col.objects.link(pivot)
        pivot.empty_display_size = 0.02
        pivot.hide_set(True)
        pivot.parent = obj
        pivot.matrix_parent_inverse = Matrix.Identity(4)
        pivot.matrix_basis = inv @ (mw @ bone.matrix_local)
        pb = arm.pose.bones[drive]
        con = pb.constraints.new("COPY_TRANSFORMS")
        con.name = "Marionette"
        con.target = pivot
        con.influence = 0.0
        built[name] = (obj, kind, parent, drive)
        item = store.segments.add()
        item.name, item.body, item.bone, item.pivot, item.parent = name, obj.name, drive, pivot.name, parent or ""
        item.cap_a, item.cap_b, item.radius = inv @ (mw @ a_w), inv @ (mw @ b_w), radius

    # Joints between segments.
    masses = {n: o.rigid_body.mass for n, (o, *_r) in built.items()}
    carried = dict(masses)
    for name in reversed([s[0] for s in segs]):
        parent = built[name][2]
        if parent in carried:
            carried[parent] += carried[name]
    for name, (obj, kind, parent, drive) in built.items():
        if parent is None or parent not in built:
            continue
        bone = arm.data.bones[drive]
        pivot_w = mw @ bone.head_local
        direction = (mw.to_3x3() @ (bone.tail_local - bone.head_local)).normalized()
        e = bpy.data.objects.new(f"MJ {arm.name} {name}", None)
        col.objects.link(e)
        e.empty_display_size = 0.03
        e.hide_set(True)
        e.matrix_world = Matrix.Translation(pivot_w) @ _joint_frame(direction).to_4x4()
        rbw.constraints.objects.link(e)
        c = e.rigid_body_constraint
        c.type = "GENERIC_SPRING"
        c.spring_type = "SPRING2"
        c.object1, c.object2 = built[parent][0], obj
        c.disable_collisions = True
        for ax in "xyz":
            setattr(c, f"use_limit_lin_{ax}", True)
            setattr(c, f"limit_lin_{ax}_lower", 0.0)
            setattr(c, f"limit_lin_{ax}_upper", 0.0)
        for ax, (lo, hi) in zip("xyz", LIMITS[kind]):
            # The solver measures the angle the other way round from LIMITS' convention (the
            # parent turning against the child), so the range is mirrored: without this, knees
            # bent only backwards and elbows the wrong way.
            setattr(c, f"use_limit_ang_{ax}", True)
            setattr(c, f"limit_ang_{ax}_lower", np.radians(-hi))
            setattr(c, f"limit_ang_{ax}_upper", np.radians(-lo))
            setattr(c, f"use_spring_ang_{ax}", True)
        item = store.joints.add()
        item.name, item.empty, item.carried = name, e.name, carried[name]

    # Controllers.
    for label, seg, where, on in CONTROLLERS:
        if seg not in built:
            continue
        body_obj, _k, _p, drive = built[seg]
        point = (mw @ arm.data.bones[drive].head_local) if where == "joint" else body_obj.matrix_world.translation
        m = Matrix.Translation(point) @ body_obj.matrix_world.to_3x3().to_4x4()
        size = 0.06 if label in ("Hip", "Chest") else 0.045 if label == "Head" else 0.035
        me = _capsule_mesh(f"MC {label}", Vector((0, -0.001, 0)), Vector((0, 0.001, 0)), size, rings=3, sides=10)
        ctrl = bpy.data.objects.new(f"{arm.name} {label}", me)
        col.objects.link(ctrl)
        ctrl.matrix_world = m
        ctrl.display_type = "WIRE"
        ctrl.show_in_front = True
        ctrl.hide_render = True
        rbw.collection.objects.link(ctrl)
        ctrl.rigid_body.type = "PASSIVE"
        ctrl.rigid_body.kinematic = True
        layers = [False] * 20
        layers[CTRL_LAYER] = True
        ctrl.rigid_body.collision_collections = layers
        e = bpy.data.objects.new(f"MS {arm.name} {label}", None)
        col.objects.link(e)
        e.empty_display_size = 0.02
        e.hide_set(True)
        e.matrix_world = m
        rbw.constraints.objects.link(e)
        c = e.rigid_body_constraint
        c.type = "GENERIC_SPRING"
        c.spring_type = "SPRING2"
        c.object1, c.object2 = ctrl, body_obj
        c.disable_collisions = True
        item = store.controllers.add()
        item.name, item.segment, item.handle, item.spring = label, seg, ctrl.name, e.name
        item.offset = [x for row in (body_obj.matrix_world.inverted() @ m) for x in row]
        item.position, item.rotation = on, on

    # Floor at the soles.
    lowest = min((o.matrix_world @ Vector(c)).z for o, *_r in built.values() for c in o.bound_box)
    me = bpy.data.meshes.new("Marionette Floor")
    s = 20.0
    me.from_pydata([(-s, -s, -0.05), (s, -s, -0.05), (s, s, -0.05), (-s, s, -0.05),
                    (-s, -s, 0.0), (s, -s, 0.0), (s, s, 0.0), (-s, s, 0.0)], [],
                   [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)])
    floor = bpy.data.objects.new(f"{arm.name} Floor", me)
    col.objects.link(floor)
    floor.location = (mw.translation.x, mw.translation.y, min(lowest, mw.translation.z + 0.02))
    # the capsules round the feet reach below the soles: the physics floor is under them, the ground the
    # figure stands on (walk.floor_height) is where the soles were (the armature's origin)
    floor["layfigure_soles_above"] = max(0.0, mw.translation.z - floor.location.z)
    floor.display_type = "WIRE"
    floor.hide_render = True
    floor.hide_set(True)
    rbw.collection.objects.link(floor)
    floor.rigid_body.type = "PASSIVE"
    floor.rigid_body.collision_shape = "BOX"
    floor.rigid_body.friction = 0.9
    floor.rigid_body.collision_collections = [i != CTRL_LAYER for i in range(20)]
    store.floor = floor.name
    from . import size
    arm["layfigure_marionette_size"] = size.factor(arm)
    apply_settings(arm)
    for o in context.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    context.view_layer.objects.active = arm
    return len(built), len(store.controllers)


def remove(context, arm):
    stop(context, arm, keep=False)
    store = _store(arm)
    for pb in arm.pose.bones:
        for c in [c for c in pb.constraints if c.name.startswith("Marionette")]:
            pb.constraints.remove(c)
    col = collection_of(arm)
    if col is not None:
        for o in list(col.objects):
            data = o.data
            bpy.data.objects.remove(o)
            if data is not None and data.users == 0:
                bpy.data.meshes.remove(data)
        bpy.data.collections.remove(col)
    store.collection = ""
    store.segments.clear()
    store.joints.clear()
    store.controllers.clear()
    store.floor = ""
    store.excluded = ""


# -- settings ---------------------------------------------------------------------------
def _carried(store):
    """Mass each body part holds up: itself plus everything hanging off it (kg)."""
    mass = {s.name: bpy.data.objects[s.body].rigid_body.mass for s in store.segments
            if bpy.data.objects.get(s.body) and bpy.data.objects[s.body].rigid_body}
    carried = dict(mass)
    order = [s for s in store.segments if s.name in mass]
    for s in reversed(order):
        if s.parent in carried:
            carried[s.parent] += carried[s.name]
    return mass, carried


def apply_settings(arm):
    """Push joint hold, controller strength and controller on/off states into the springs.

    Every spring is critically damped for the mass it moves (a hold spring paired with a
    damper): parts are pulled to their target without overshooting.
    """
    store = _store(arm)
    hold = store.joint_hold
    mass, carried = _carried(store)
    size_k = float(arm.get("layfigure_marionette_size", 1.0))   # longer limbs need stronger joints
    for j in store.joints:
        e = bpy.data.objects.get(j.empty)
        if e is None or e.rigid_body_constraint is None:
            continue
        c = e.rigid_body_constraint
        load = carried.get(j.name, j.carried)
        k = max(0.5, hold * 60.0 * load * size_k)        # N·m/rad: enough to hold what hangs below
        inertia = load * (0.25 * size_k) ** 2            # kg·m², what swings about this joint
        damp = 2.0 * np.sqrt(k * inertia) + 0.5 * load   # critical, plus a little friction even when limp
        for ax in "xyz":
            setattr(c, f"use_spring_ang_{ax}", True)
            setattr(c, f"spring_stiffness_ang_{ax}", k)
            setattr(c, f"spring_damping_ang_{ax}", damp)
    for item in store.controllers:
        e = bpy.data.objects.get(item.spring)
        if e is None or e.rigid_body_constraint is None:
            continue
        c = e.rigid_body_constraint
        load = carried.get(item.segment, 1.0)
        own = mass.get(item.segment, 1.0)
        k_lin = store.strength * (1500.0 + 400.0 * load)            # N/m
        d_lin = 2.0 * np.sqrt(k_lin * min(load, 4.0 * own + 2.0))  # N·s/m
        k_ang = store.strength * (30.0 + 15.0 * load)               # N·m/rad
        d_ang = 2.0 * np.sqrt(k_ang * min(load, 4.0 * own + 2.0) * 0.2 ** 2)
        for ax in "xyz":
            setattr(c, f"use_spring_{ax}", item.position)
            setattr(c, f"spring_stiffness_{ax}", k_lin)
            setattr(c, f"spring_damping_{ax}", d_lin)
            setattr(c, f"use_spring_ang_{ax}", item.rotation)
            setattr(c, f"spring_stiffness_ang_{ax}", k_ang)
            setattr(c, f"spring_damping_ang_{ax}", d_ang)
        handle = bpy.data.objects.get(item.handle)
        if handle is not None:
            handle.color = (0.2, 0.9, 0.3, 1.0) if item.position else (0.9, 0.3, 0.2, 1.0)
    floor = bpy.data.objects.get(store.floor)
    if floor is not None and floor.rigid_body is not None:
        floor.rigid_body.enabled = store.use_floor
        floor.rigid_body.collision_collections = [store.use_floor and i != CTRL_LAYER for i in range(20)]
    _set_layers(arm)


SHARED_LAYER = 18


def _set_layers(arm):
    """Self collision off: every body part on its own layer, so parts only meet the floor.
    On: all parts share a layer as well; pairs excluded at start are kept apart by
    disabled-collision constraints."""
    store = _store(arm)
    for i, s in enumerate(store.segments):
        body = bpy.data.objects.get(s.body)
        if body is None or body.rigid_body is None:
            continue
        layers = [False] * 20
        layers[i % SHARED_LAYER] = True
        if store.self_collision:
            layers[SHARED_LAYER] = True
        if list(body.rigid_body.collision_collections) != layers:
            body.rigid_body.collision_collections = layers
    for name in filter(None, store.excluded.split("\n")):
        e = bpy.data.objects.get(name)
        if e is not None and e.rigid_body_constraint is not None:
            e.rigid_body_constraint.enabled = store.self_collision


def _capsule_world(s):
    body = bpy.data.objects.get(s.body)
    if body is None:
        return None
    m = body.matrix_world
    return np.array(m @ Vector(s.cap_a)), np.array(m @ Vector(s.cap_b)), s.radius


def _segment_distance(p1, q1, p2, q2):
    """Closest distance between segments p1-q1 and p2-q2."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = d1 @ d1, d2 @ d2, d2 @ r
    if a < 1e-12 and e < 1e-12:
        return float(np.linalg.norm(r))
    if a < 1e-12:
        s, t = 0.0, np.clip(f / e, 0, 1)
    else:
        c = d1 @ r
        if e < 1e-12:
            t, s = 0.0, np.clip(-c / a, 0, 1)
        else:
            b = d1 @ d2
            den = a * e - b * b
            s = np.clip((b * f - c * e) / den, 0, 1) if den > 1e-12 else 0.0
            t = (b * s + f) / e
            if t < 0:
                t, s = 0.0, np.clip(-c / a, 0, 1)
            elif t > 1:
                t, s = 1.0, np.clip((b - c) / a, 0, 1)
    return float(np.linalg.norm((p1 + d1 * s) - (p2 + d2 * t)))


def touching_pairs(arm, margin=0.01):
    """Pairs of body parts that are not joined but touch or overlap right now."""
    store = _store(arm)
    segs = list(store.segments)
    caps = {s.name: _capsule_world(s) for s in segs}
    joined = {frozenset((s.name, s.parent)) for s in segs if s.parent}
    out = []
    for i, s1 in enumerate(segs):
        for s2 in segs[i + 1:]:
            if frozenset((s1.name, s2.name)) in joined or caps[s1.name] is None or caps[s2.name] is None:
                continue
            (a1, b1, r1), (a2, b2, r2) = caps[s1.name], caps[s2.name]
            gap = _segment_distance(a1, b1, a2, b2) - r1 - r2
            if gap < margin:
                out.append((s1.name, s2.name, gap))
    return out


def _rebuild_exclusions(context, arm):
    """Recreate the "keep these two apart" constraints for parts touching in the start pose."""
    store = _store(arm)
    col = collection_of(arm)
    rbw = _world()
    for name in filter(None, store.excluded.split("\n")):
        e = bpy.data.objects.get(name)
        if e is not None:
            bpy.data.objects.remove(e)
    names = []
    bodies = {s.name: bpy.data.objects.get(s.body) for s in store.segments}
    for a, b, _gap in touching_pairs(arm):
        e = bpy.data.objects.new(f"MX {arm.name} {a} {b}", None)
        col.objects.link(e)
        e.hide_set(True)
        e.matrix_world = bodies[a].matrix_world
        rbw.constraints.objects.link(e)
        c = e.rigid_body_constraint
        c.type = "GENERIC"             # no limits: it only switches collision off for the pair
        c.object1, c.object2 = bodies[a], bodies[b]
        c.disable_collisions = True
        c.enabled = store.self_collision
        names.append(e.name)
    store.excluded = "\n".join(names)
    return len(names)


def _segment_point(item):
    body = bpy.data.objects.get(next((s.body for s in item.id_data.layfigure_marionette.segments
                                      if s.name == item.segment), ""))
    if body is None:
        return None
    off = Matrix([item.offset[i * 4:(i + 1) * 4] for i in range(4)])
    return body.matrix_world @ off


def sync_handle(item):
    """Move a controller's handle to its body part (used before switching it on)."""
    m = _segment_point(item)
    handle = bpy.data.objects.get(item.handle)
    if m is not None and handle is not None:
        loc, rot, _scale = m.decompose()
        handle.rotation_mode = "QUATERNION"
        handle.location, handle.rotation_quaternion = loc, rot


# -- running ----------------------------------------------------------------------------
def running(arm):
    return _store(arm).running


def _animated(scene):
    """Every ID in the scene that plays an action: objects and their shape keys."""
    out = []
    for o in scene.objects:
        if o.animation_data and o.animation_data.action:
            out.append(o)
        keys = getattr(o.data, "shape_keys", None) if o.data is not None else None
        if keys is not None and keys.animation_data and keys.animation_data.action:
            out.append(keys)
    return out


def freeze_time(scene, store):
    """Hold the whole scene at the current frame: take each action off its owner (its last
    evaluated values stay in place) and remember it for ``thaw_time``."""
    import json
    held = []
    for idb in _animated(scene):
        ad = idb.animation_data
        slot = getattr(ad, "action_slot", None)
        held.append({"kind": "key" if isinstance(idb, bpy.types.Key) else "object", "name": idb.name,
                     "action": ad.action.name, "slot": slot.identifier if slot is not None else ""})
        ad.action = None
    store.frozen = json.dumps(held)


def thaw_time(store):
    import json
    try:
        held = json.loads(store.frozen or "[]")
    except ValueError:
        held = []
    for h in held:
        idb = (bpy.data.shape_keys if h["kind"] == "key" else bpy.data.objects).get(h["name"])
        act = bpy.data.actions.get(h["action"])
        if idb is None or act is None:
            continue
        if idb.animation_data is None:
            idb.animation_data_create()
        idb.animation_data.action = act
        if h["slot"] and hasattr(idb.animation_data, "action_slot"):
            slot = next((s for s in getattr(act, "slots", ()) if s.identifier == h["slot"]), None)
            if slot is not None:
                idb.animation_data.action_slot = slot
    store.frozen = ""


def start(context, arm):
    """Start physics from the figure's current pose, at the current frame."""
    store = _store(arm)
    scene = context.scene
    rbw = _world()
    rbw.enabled = True
    if not store.running:
        store.saved_frames = (scene.frame_start, scene.frame_end, scene.frame_current)
        freeze_time(scene, store)
        # cloth is simulated along the timeline; physics runs on frames far past it, where the
        # cloth has nothing to show: pause it while physics runs
        paused = []
        for o in [c for c in arm.children_recursive if c.type == "MESH"]:
            for m in o.modifiers:
                if m.type == "CLOTH" and m.show_viewport:
                    m.show_viewport = False
                    paused.append(f"{o.name}\t{m.name}")
        arm["layfigure_paused_cloth"] = "\n".join(paused)
    store.running = True
    scene.frame_end = SIM_END
    rbw.point_cache.frame_start, rbw.point_cache.frame_end = SIM_LANE, SIM_END
    scene.frame_set(SIM_LANE)
    for pb in arm.pose.bones:
        for c in pb.constraints:
            if c.name == "Marionette":
                c.influence = 0.0
    context.view_layer.update()
    mw = arm.matrix_world
    for s in store.segments:
        body = bpy.data.objects.get(s.body)
        pivot = bpy.data.objects.get(s.pivot)
        if body is None or pivot is None:
            continue
        bone_w = mw @ arm.pose.bones[s.bone].matrix
        body.rotation_mode = "QUATERNION"
        loc, rot, _sc = (bone_w @ pivot.matrix_basis.inverted()).decompose()
        body.location, body.rotation_quaternion = loc, rot
    context.view_layer.update()
    for item in store.controllers:
        sync_handle(item)
    # Joints take their rest relation from the start pose, so place their frames there too.
    for j in store.joints:
        e = bpy.data.objects.get(j.empty)
        s = next((x for x in store.segments if x.name == j.name), None)
        if e is None or s is None:
            continue
        bone_w = mw @ arm.pose.bones[s.bone].matrix
        rest_dir = (mw.to_3x3() @ (arm.data.bones[s.bone].tail_local - arm.data.bones[s.bone].head_local)).normalized()
        # Keep the limits in the bone's own frame: carry the rest-pose joint frame with the bone.
        frame = (bone_w.to_3x3() @ (mw.to_3x3() @ arm.data.bones[s.bone].matrix_local.to_3x3()).inverted()
                 @ _joint_frame(rest_dir))
        e.matrix_world = Matrix.Translation(bone_w.translation) @ frame.to_4x4()
    for item in store.controllers:
        e = bpy.data.objects.get(item.spring)
        m = _segment_point(item)
        if e is not None and m is not None:
            e.matrix_world = m
    context.view_layer.update()
    _rebuild_exclusions(context, arm)
    apply_settings(arm)
    for pb in arm.pose.bones:
        for c in pb.constraints:
            if c.name == "Marionette":
                c.influence = 1.0
    context.view_layer.update()


def _views(context):
    screen = getattr(context, "screen", None)
    return [a.spaces.active for a in (screen.areas if screen else ()) if a.type == "VIEW_3D"]


def enter_handling(context, arm):
    """Handling while physics runs: clicking selects controllers (the
    figure itself is made unclickable) and the selected one shows move and rotate gizmos."""
    import json
    store = _store(arm)
    views = _views(context)
    saved = {"views": [(v.show_gizmo_object_translate, v.show_gizmo_object_rotate) for v in views],
             "locked": []}
    for v in views:
        v.show_gizmo_object_translate = v.show_gizmo_object_rotate = True
    for o in [arm] + [c for c in arm.children if c.type == "MESH"]:
        if not o.hide_select:
            o.hide_select = True
            saved["locked"].append(o.name)
    for item in store.controllers:
        h = bpy.data.objects.get(item.handle)
        if h is not None:
            h.hide_set(False)
            h.hide_select = False
            h.rotation_mode = "QUATERNION"
    store.saved_ui = json.dumps(saved)


def leave_handling(context, arm):
    import json
    store = _store(arm)
    try:
        saved = json.loads(store.saved_ui or "{}")
    except ValueError:
        saved = {}
    for v, (t, r) in zip(_views(context), saved.get("views", [])):
        v.show_gizmo_object_translate, v.show_gizmo_object_rotate = t, r
    for name in saved.get("locked", []):
        o = bpy.data.objects.get(name)
        if o is not None:
            o.hide_select = False
    store.saved_ui = ""
    if context.view_layer.objects.active is not None and context.view_layer.objects.active != arm \
            and any(c.handle == context.view_layer.objects.active.name for c in store.controllers):
        for o in context.view_layer.objects:
            o.select_set(False)
        arm.select_set(True)
        context.view_layer.objects.active = arm


def selected_controller(context, arm):
    obj = context.active_object
    if obj is None:
        return None
    return next((c for c in _store(arm).controllers if c.handle == obj.name), None)


def follow_handles(arm):
    """Controllers that are fully off ride along with their body part."""
    for item in _store(arm).controllers:
        if not item.position and not item.rotation:
            sync_handle(item)


def stop(context, arm, keep=True):
    """Stop physics and go back to the frame physics started on.

    With ``keep`` the simulated pose becomes the figure's pose there, and with the
    marionette's Auto Key on it is keyframed on that frame, so poses made one after another
    at different frames blend into each other.
    """
    store = _store(arm)
    if not store.running:
        return 0
    scene = context.scene
    context.view_layer.update()
    mw_inv = arm.matrix_world.inverted()
    targets = {}
    if keep:
        for s in store.segments:
            pivot = bpy.data.objects.get(s.pivot)
            if pivot is not None:
                targets[s.bone] = mw_inv @ pivot.matrix_world
    held_pose = {pb.name: (pb.rotation_mode, tuple(pb.rotation_quaternion), tuple(pb.rotation_euler),
                           tuple(pb.location)) for pb in arm.pose.bones}
    for pb in arm.pose.bones:
        for c in pb.constraints:
            if c.name == "Marionette":
                c.influence = 0.0
    store.running = False
    for line in filter(None, arm.get("layfigure_paused_cloth", "").split("\n")):
        oname, mname = line.split("\t")
        o = bpy.data.objects.get(oname)
        if o is not None and o.modifiers.get(mname) is not None:
            o.modifiers[mname].show_viewport = True
    arm["layfigure_paused_cloth"] = ""
    start_f, end_f, cur = store.saved_frames
    if end_f:
        scene.frame_start, scene.frame_end = int(start_f), int(end_f)
    rbw = scene.rigidbody_world
    if rbw is not None:
        rbw.point_cache.frame_start, rbw.point_cache.frame_end = scene.frame_start, scene.frame_end
    thaw_time(store)
    frame = int(cur) if end_f else scene.frame_start
    scene.frame_set(frame)
    context.view_layer.update()
    posed = 0
    if keep and targets:
        # The pose physics started from (fingers, face...) is what the figure held while frozen.
        for pb in arm.pose.bones:
            mode, q, e, loc = held_pose[pb.name]
            pb.rotation_mode = mode
            pb.rotation_quaternion, pb.rotation_euler, pb.location = q, e, loc
        context.view_layer.update()
        for pb in sorted(arm.pose.bones, key=lambda p: len(p.parent_recursive)):
            m = targets.get(pb.name)
            if m is None:
                continue
            pb.rotation_mode = "QUATERNION"
            pb.matrix = m
            context.view_layer.update()
            posed += 1
        if store.auto_key:
            from . import blend, pose
            if arm.layfigure.blend_edits:
                # where the body is already animated (a walk), fade the new pose in and out
                before = blend.capture(arm, [pb.name for pb in arm.pose.bones], frame)
                blend.blend(arm, frame, before, arm.layfigure.blend_frames, key_unchanged=True)
            else:
                pose.key_pose(arm, frame)
    return posed


def figures_running(scene):
    return [o for o in scene.objects if o.type == "ARMATURE" and getattr(o, "layfigure_marionette", None)
            and o.layfigure_marionette.running]


def _tick():
    """Advance physics one frame. Driven by a timer rather than timeline playback, because
    Blender hides the move/rotate gizmos while the timeline plays."""
    scene = bpy.context.scene
    if scene is None or not figures_running(scene):
        return None
    if scene.frame_current < SIM_END - 1:
        scene.frame_set(scene.frame_current + 1)
    return 1.0 / max(1, scene.render.fps)


def run_live():
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.0)


@bpy.app.handlers.persistent
def on_frame(scene, _depsgraph=None):
    for arm in figures_running(scene):
        follow_handles(arm)


def register():
    if on_frame not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(on_frame)


def unregister():
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    if on_frame in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(on_frame)

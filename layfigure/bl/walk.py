"""Walk the figure to a point, played through the marionette.

The figure's pose at the start frame is its stance: every controller is measured relative to a ground frame
under the hips. The planner (motion/locomotion.py) moves that frame along the path, and
the controllers ride on it: the hip bobs, sways and turns, the chest counter-turns, the
hands swing, and the feet step from one planted spot to the next. The marionette plays it
with physics (so the body hangs naturally between the controllers), and the planted feet
are locked onto their spots afterwards so nothing slides.

A walk sets off from standing; get_ready brings the figure there from any pose first (it lands
from the air, stands up from sitting, kneeling or lying). bl/posture.py says what it is doing.
"""
import math

from mathutils import Matrix, Vector

from ..motion import locomotion as L
from . import perform

SIDES = ("l", "r")
LAST_LOCKS = None       # foot locks of the last walk (for tests)
PROCEDURAL = "PROCEDURAL"   # the planner's own gait; any other style is a captured one (motion/styles.py)
CTRL = {"hip": "Hip", "chest": "Chest", "head": "Head", "hand.l": "Left Hand", "hand.r": "Right Hand",
        "foot.l": "Left Foot", "foot.r": "Right Foot"}


def rot_z(a):
    return Matrix.Rotation(a, 4, "Z")


def ground_frame(pos, yaw):
    return Matrix.Translation(Vector(pos)) @ rot_z(yaw)


def _offset(r, u, f):
    """(right, up, forward) in the character frame -> vector in that frame's axes."""
    return Vector((-r, -f, u))


def _rot(m):
    return m.to_quaternion().to_matrix().to_4x4()


def _blend(a, b, t):
    """Matrix between a and b: positions lerped, rotations slerped."""
    loc = a.translation.lerp(b.translation, t)
    q = a.to_quaternion().slerp(b.to_quaternion(), t)
    return Matrix.Translation(loc) @ q.to_matrix().to_4x4()


def facing(context, arm):
    """(ground point under the hips, yaw) of the figure right now, in world space."""
    context.view_layer.update()
    mw = arm.matrix_world
    P = arm.pose.bones
    right = (mw @ P["r_thigh"].head) - (mw @ P["l_thigh"].head)
    fwd = Vector((0, 0, 1)).cross(right)
    fwd.z = 0
    yaw = L.yaw_of(fwd.x, fwd.y) if fwd.length > 1e-6 else 0.0
    hip = mw @ P["hip"].head
    return Vector((hip.x, hip.y, floor_height(arm))), yaw


def floor_height(arm):
    """The ground the figure stands on (world z): where its soles were on the marionette's floor (the physics
    floor itself lies a little lower, under the capsules round the feet), else the armature's origin."""
    import bpy
    floor = bpy.data.objects.get(arm.layfigure_marionette.floor)
    if floor is None:
        return arm.matrix_world.translation.z
    return floor.matrix_world.translation.z + float(floor.get("layfigure_soles_above", 0.0))


def leg_reach(arm):
    """Hip joint -> ankle along the joints, per side (m), in world scale."""
    b = arm.data.bones
    s = arm.matrix_world.to_scale().z
    out = {}
    for x in SIDES:
        pts = [b[f"{x}_thigh"].head_local, b[f"{x}_shin"].head_local, b[f"{x}_foot"].head_local]
        out[x] = sum((q - p).length for p, q in zip(pts, pts[1:])) * s
    return out


def build_track(context, arm, goal, goal_yaw=None, settings=None):
    """The controller track and foot locks for walking from the current pose to ``goal`` (world)."""
    s = settings or L.WalkSettings()
    scene = context.scene
    fps = scene.render.fps / scene.render.fps_base
    mw = arm.matrix_world
    P = arm.pose.bones
    base = perform.controller_matrices(context, arm)
    missing = [v for v in CTRL.values() if v not in base]
    if missing:
        raise RuntimeError(f"the marionette has no {', '.join(missing)} controller")
    pos0, yaw0 = facing(context, arm)
    F0_inv = ground_frame(pos0, yaw0).inverted()
    snap = {k: F0_inv @ base[v] for k, v in CTRL.items()}
    # the foot bones (what gets locked) relative to their controllers
    foot_in_ctrl = {x: base[CTRL[f"foot.{x}"]].inverted() @ (mw @ P[f"{x}_foot"].matrix) for x in SIDES}
    thigh_in_hip = {x: base["Hip"].inverted() @ (mw @ P[f"{x}_thigh"].head) for x in SIDES}
    # Relaxed arms: hands that start held out from the body (the rest A-pose) are brought to hang
    # by the sides, a hand's width out and a touch forward, the hand turned with the arm.
    relaxed = {}
    if s.relax_arms:
        for x in SIDES:
            sh = F0_inv @ (mw @ P[f"{x}_upperarm"].head)
            hand = snap[f"hand.{x}"]
            v = hand.translation - sh
            length = v.length
            out = 1.0 if x == "l" else -1.0                 # the figure's left is +x in its ground frame
            hang = Vector((out * 0.11, -0.04, -1.0)).normalized() * length
            if abs(v.x) > 0.6 * abs(v.z) or v.angle(hang) > math.radians(20):   # held out, or not hanging
                turn = v.rotation_difference(hang).to_matrix().to_4x4()
                relaxed[x] = Matrix.Translation(sh + hang) @ turn @ _rot(hand)
    stance = {}
    for x in SIDES:
        t = snap[f"foot.{x}"].translation
        stance[x] = (-t.x, t.z, -t.y)
    from . import size
    k = size.factor(arm)
    # The planner scales lengths and speeds by s.scale. Real bodies: lengths grow with size,
    # speeds and turning with its square root, acceleration not at all (gravity is the same).
    s.scale = k
    root = math.sqrt(k)
    s.speed /= root
    s.accel /= k
    s.decel /= k
    s.turn_speed /= root
    s.settle *= root
    plan = L.plan_walk(tuple(pos0), yaw0, (goal.x, goal.y, pos0.z), goal_yaw, s, fps=fps)
    feet = L.plan_feet(plan, stance)

    frames = []
    for i, fr in enumerate(plan.frames):
        Fi = ground_frame(fr.pos, fr.yaw)
        body = L.body_pose(fr, s)
        off = _offset(*body["hip_offset"])
        hip = Fi @ Matrix.Translation(snap["hip"].translation + off) @ rot_z(body["hip_yaw"]) @ _rot(snap["hip"])
        t = {"Hip": hip}
        ease = min(1.0, fr.t / max(1e-3, s.relax_time))
        ease = ease * ease * (3.0 - 2.0 * ease)
        for x in SIDES:
            hand = snap[f"hand.{x}"]
            if x in relaxed:
                hand = _blend(hand, relaxed[x], ease)
            # the hand tilts with the swinging arm (about the character's left-right axis), the wrist trailing a little
            tilt = Matrix.Rotation(-0.8 * body["hand_pitch"][x], 4, "X")
            t[CTRL[f"hand.{x}"]] = (Fi @ Matrix.Translation(hand.translation + off + _offset(*body["hand_offset"][x]))
                                    @ tilt @ _rot(hand))
            fx, fy, fz, fyaw = feet[x][i]
            # plan_feet works in the start frame's ground coordinates plus the stance height
            t[CTRL[f"foot.{x}"]] = Matrix.Translation(Vector((fx, fy, fz))) @ rot_z(fyaw) @ _rot(snap[f"foot.{x}"])
        chest = snap["chest"]
        t["Chest"] = Fi @ Matrix.Translation(chest.translation + off) @ rot_z(body["chest_yaw"]) @ _rot(chest)
        t["Head"] = Fi @ Matrix.Translation(snap["head"].translation + off) @ _rot(snap["head"])
        frames.append((t, fr))

    # Lower the hips where a leg could not reach its foot (real walks dip at heel strike).
    reach = leg_reach(arm)
    raw = []
    for t, fr in frames:
        need = 0.012 * s.scale * fr.amp
        for x in SIDES:
            joint = t["Hip"] @ thigh_in_hip[x]
            ankle = (t[CTRL[f"foot.{x}"]] @ foot_in_ctrl[x]).translation
            v = ankle - joint
            lmax = 0.94 * reach[x]               # a little margin: physics carries the hips a touch high
            if v.length > lmax:
                vz = -math.sqrt(max(lmax * lmax - v.x * v.x - v.y * v.y, 0.0))
                need = max(need, vz - v.z if v.z < vz else 0.0)
        raw.append(need)
    w = 3
    mx = [max(raw[max(0, i - w):i + w + 1]) for i in range(len(raw))]
    drops = [sum(mx[max(0, i - w):i + w + 1]) / len(mx[max(0, i - w):i + w + 1]) for i in range(len(mx))]
    track, locks = [], {f"{x}_foot": [] for x in SIDES}
    for (t, fr), d in zip(frames, drops):
        down = Matrix.Translation(Vector((0, 0, -d)))
        for k in ("Hip", "Chest", "Head", "Left Hand", "Right Hand"):
            t[k] = down @ t[k]
        track.append(t)
        for x, off in (("l", 0.0), ("r", 0.5)):
            planted = (fr.phase + off) % 1.0 < 0.5 or fr.amp < 0.05
            locks[f"{x}_foot"].append(t[CTRL[f"foot.{x}"]] @ foot_in_ctrl[x] if planted else None)
    info = {"seconds": round(plan.frames[-1].t, 2), "arrived": plan.arrived,
            "distance": round((Vector((goal.x, goal.y)) - Vector((pos0.x, pos0.y))).length, 2),
            "max_hip_drop_cm": round(max(drops) * 100, 1), "plan": plan}
    return track, locks, info


LAND_MIN = 0.02          # m: a pose further than this in the air is set down on the floor before moving off
GRAVITY = 9.81


def land(context, arm, frame, drop):
    """Set a pose that is in the air down onto the floor: the whole figure falls ``drop`` metres from
    ``frame`` the way a body falls (slowly at first), its pose held. Keyed; returns the frame it
    touches down on."""
    from . import pose as _pose
    scene = context.scene
    fps = scene.render.fps / scene.render.fps_base
    n = max(3, int(round(math.sqrt(2.0 * drop / GRAVITY) * fps)))
    P = arm.pose.bones
    root = next(pb for pb in P if pb.parent is None)
    scene.frame_set(frame)
    _pose.key_pose(arm, frame)                  # the pose as it is, so nothing drifts while it falls
    mw = arm.matrix_world
    top = mw @ root.matrix
    for i in range(1, n + 1):
        u = i / n
        m = top.copy()
        m.translation.z -= drop * u * u
        root.matrix = mw.inverted() @ m
        root.keyframe_insert("location", frame=frame + i, group=root.name)
    _pose.key_pose(arm, frame + n)
    scene.frame_set(frame + n)
    return frame + n


def get_ready(context, arm, frame, report=None):
    """Bring the figure from whatever pose it has at ``frame`` to standing, ready to set off: a pose in the
    air is set down on the floor first, a sitting, kneeling or lying figure stands up through the marionette
    (built for it when it is not yet). Keyed from ``frame``; returns the frame the walk starts on. A standing
    pose is left as it is: the walk itself steps out of it. ``report`` gets what was done."""
    from . import marionette, posture, transition
    rep = report if report is not None else {}
    scene = context.scene
    scene.frame_set(frame)
    now = posture.classify(context, arm)
    if now.airborne and now.gap > LAND_MIN:
        frame = land(context, arm, frame, now.gap)
        rep["landed_cm"] = round(now.gap * 100, 1)
        now = posture.classify(context, arm)
    if now.kind == "STAND":
        return frame
    if marionette.running(arm):
        raise RuntimeError("physics is running: Keep Pose or Revert first")
    if not marionette.is_built(arm):
        marionette.build(context, arm)               # standing up plays through it
        rep["built_marionette"] = True
    info = transition.change_posture(context, arm, "STAND", frame_start=frame)
    rep["route"] = info.get("route", [])
    frame = info.get("frame_end", frame)
    scene.frame_set(frame)
    reached = posture.classify(context, arm)
    if reached.kind != "STAND":
        raise RuntimeError(f"tried to stand up ({' -> '.join(r.title() for r in rep['route'])}) but the figure "
                           f"is still {posture.DOING[reached.kind]}")
    return frame


def walk_to(context, arm, goal, goal_yaw=None, settings=None, frame_start=None, style=PROCEDURAL, pace=1.0,
            look_ahead=True):
    """Bake a walk from frame_start (default: the current frame) to the world point ``goal``, from
    whatever pose the figure has there (get_ready: it lands, or stands up, first).

    style: PROCEDURAL (the planner's own gait, played through the marionette) or the id of a
    captured walk style (motion/styles.py; played as captured, no marionette needed).
    look_ahead: the eyes and head lead along the path (skipped while a Look At target is on).
    The info has "walk_start", the frame the walk itself starts on ("frame_start" is where getting
    ready started), and what getting ready did ("landed_cm", "route", "built_marionette")."""
    scene = context.scene
    begin = scene.frame_current if frame_start is None else int(frame_start)
    scene.frame_set(begin)
    ready = {}
    with perform.meshes_hidden(arm):          # no skinning, hair or cloth evaluation while baking
        start = get_ready(context, arm, begin, ready)
        if style and style != PROCEDURAL:
            from . import style_walk
            info = style_walk.walk(context, arm, Vector(goal), goal_yaw, style, pace, frame_start=start)
            plan = info.pop("plan")
            locks = info["locks"]
        else:
            track, locks, info = build_track(context, arm, Vector(goal), goal_yaw, settings)
            plan = info.pop("plan")
            rep = {}
            perform.perform(context, arm, track, start, locks=locks, report=rep)
            end = start + len(track) - 1
            if scene.frame_end < end:
                scene.frame_end = end
            info.update(rep, frame_end=end, locks=locks)
        info["look_ahead"] = look_ahead and look_where_going(context, arm, plan, start) > 0
    info.update(ready, frame_start=begin, walk_start=start)
    global LAST_LOCKS
    LAST_LOCKS = locks
    return info


# ---- look where you're going --------------------------------------------------------------------------------------

LOOK_AHEAD = 1.8                                      # m along the path, for a person of normal size
LOOK_SHARE = (("neck2", 0.3), ("head", 0.45))         # the neck's and head's share of the turn; eyes do the rest
LOOK_MAX = math.radians(70.0)                         # the most the gaze leads the body
EYE_MAX = math.radians(30.0)                          # the eyes' share, within what eyes can do
LOOK_SMOOTH = 0.15                                    # s


def look_where_going(context, arm, plan, frame_start):
    """Turn the eyes, head and neck toward a point a little way along the path ahead, so the gaze
    leads every turn and settles on the final facing. Only the lead over the body's own heading is
    added, so the walk's own head motion stays. Keyed on top of the walk; skipped while a Look At
    target is on (that target wins). Returns how many frames were changed."""
    from . import look
    if arm.layfigure.look_enabled and look.target_of(arm) is not None:
        return 0
    P = arm.pose.bones
    bones = [b for b, _s in LOOK_SHARE] + [e for e in look.EYES]
    if any(b not in P for b in bones[:2]):
        return 0
    frames = plan.frames
    n = len(frames)
    k = plan.settings.scale
    fps = plan.fps
    # distance along the path
    dist = [0.0]
    for a, b in zip(frames, frames[1:]):
        dist.append(dist[-1] + math.hypot(b.pos[0] - a.pos[0], b.pos[1] - a.pos[1]))
    ahead = LOOK_AHEAD * k
    raw = []
    j = 0
    for i, fr in enumerate(frames):
        want = dist[i] + ahead
        while j < n - 1 and dist[j] < want:
            j += 1
        if dist[j] >= want and j > 0:
            a, b = frames[j - 1], frames[j]
            seg = max(1e-9, dist[j] - dist[j - 1])
            u = (want - dist[j - 1]) / seg
            gx, gy = a.pos[0] + (b.pos[0] - a.pos[0]) * u, a.pos[1] + (b.pos[1] - a.pos[1]) * u
        else:                                          # past the end: on along the final facing
            last = frames[-1]
            fx, fy = L.forward(last.yaw)
            extra = want - dist[-1]
            gx, gy = last.pos[0] + fx * extra, last.pos[1] + fy * extra
        dx, dy = gx - fr.pos[0], gy - fr.pos[1]
        lead = L.wrap_angle(L.yaw_of(dx, dy) - fr.yaw) if math.hypot(dx, dy) > 0.05 * k else 0.0
        raw.append(max(-LOOK_MAX, min(LOOK_MAX, lead)))
    # smooth both ways (no lag), and ease in from the pose the walk starts in
    a = 1.0 - math.exp(-1.0 / (fps * LOOK_SMOOTH))
    fwd, acc = [], raw[0]
    for v in raw:
        acc += (v - acc) * a
        fwd.append(acc)
    acc = fwd[-1]
    lead = [0.0] * n
    for i in range(n - 1, -1, -1):
        acc += (fwd[i] - acc) * a
        lead[i] = acc
    for i, fr in enumerate(frames):
        e = min(1.0, fr.t / 0.4)
        lead[i] *= e * e * (3.0 - 2.0 * e)
    if max(abs(v) for v in lead) < math.radians(1.0):
        return 0
    scene = context.scene
    mw3 = arm.matrix_world.to_3x3().normalized()
    up = (mw3.inverted() @ Vector((0.0, 0.0, 1.0))).normalized()     # world up, in armature space
    for b in bones:
        if b in P:
            P[b].rotation_mode = "QUATERNION"
    # first the walk's own pose of these bones on every frame (before anything is keyed: bones the
    # walk does not key, such as the eyes, would otherwise carry the previous frame's turn along)
    base = []
    for i in range(n):
        scene.frame_set(frame_start + i)
        base.append({b: P[b].matrix.copy() for b in bones if b in P})
    for i in range(n):
        scene.frame_set(frame_start + i)
        d = lead[i]
        shares = [d * s for _b, s in LOOK_SHARE]
        eye = max(-EYE_MAX, min(EYE_MAX, d - sum(shares)))
        turns = []                                    # (pivot bone, angle), applied down the chain
        targets = {}
        for (b, _s), ang in zip(LOOK_SHARE, shares):
            turns.append((b, ang))
            targets[b] = _turned(base[i], b, turns, up)
        for e in look.EYES:
            if e in P:
                targets[e] = _turned(base[i], e, turns + [(e, eye)], up)
        basis = perform._pose_basis(arm, targets)
        for b, m in basis.items():                    # every frame is keyed, so nothing holds a stale turn
            P[b].rotation_quaternion = m.to_quaternion()
            P[b].keyframe_insert("rotation_quaternion", frame=frame_start + i, group=b)
    scene.frame_set(frame_start)
    return n


def _turned(mats, bone, turns, up):
    """Armature-space matrix of ``bone`` (from ``mats``, the untouched pose) after each (pivot
    bone, angle) turn about the up axis, in order (a parent's turn carries the pivots below it)."""
    m = mats[bone].copy()
    done = Matrix.Identity(4)
    for pivot, ang in turns:
        p = done @ mats[pivot].translation
        r = Matrix.Translation(p) @ Matrix.Rotation(ang, 4, up) @ Matrix.Translation(-p)
        done = r @ done
    return done @ m

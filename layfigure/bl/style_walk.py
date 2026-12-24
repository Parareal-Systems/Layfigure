"""Walk in a motion-captured style: the planner decides where and when, the style decides how.

The walk planner (motion/locomotion.py) gives, for every frame, where the walker is, which way
it faces, its gait phase and how far into its stride it is (0 standing, 1 walking). The style
(motion/styles.py) gives the body's pose at that phase, blended with its standing pose, as joint
rotations relative to the heading. Those are fitted onto the figure bone by bone:

- a bone takes its joint's rotation after its rest direction is turned onto the actor's (the
  figure rests in an A-pose, the actor's skeleton in a T-pose);
- the neck, head, ankles and toes instead count the actor's neutral standing pose as the figure's rest
  (the capture suit's zero pose has the head pitched down, and its toe ends are not anatomical):
  a level head and flat feet;
- the hips ride on the planner's path, with the actor's sway and bob scaled to the figure's legs.

The planner steps one gait cycle per actor stride (scaled to the figure), so the feet move with
the ground; they are then locked exactly onto where they land (bl/perform.py). The fingers get
the chosen hand shape. No physics is involved: the motion is the captured one.

From a pose of the figure's own (a lunge, mid-stride, a foot raised), the feet first step one at a
time onto the style's standing stance while the body eases into the style's standing pose (the
lead-in), and the walk sets off from there: a planted foot is never held where the style's legs
cannot reach it, and nothing jumps when it lifts.
"""
import math

from mathutils import Matrix, Quaternion, Vector

from ..motion import locomotion as L
from ..motion import styles as S

MAP = {
    "Hips": "hip",
    "Chest": "spine1", "Chest2": "spine2", "Chest3": "spine3", "Chest4": "spine4",
    "Neck": "neck1", "Head": "head",
    "LeftCollar": "l_shoulder", "LeftShoulder": "l_upperarm", "LeftElbow": "l_forearm", "LeftWrist": "l_hand",
    "RightCollar": "r_shoulder", "RightShoulder": "r_upperarm", "RightElbow": "r_forearm", "RightWrist": "r_hand",
    "LeftHip": "l_thigh", "LeftKnee": "l_shin", "LeftAnkle": "l_foot", "LeftToe": "l_toes",
    "RightHip": "r_thigh", "RightKnee": "r_shin", "RightAnkle": "r_foot", "RightToe": "r_toes",
}
RIDERS = ("pelvis", "neck2")       # between mapped bones: they keep their rest relation to the parent
RELAX = 0.6                        # s: from the figure's own pose into the style's
SIDES = ("l", "r")
STEP_MIN = 0.03                    # m: a foot further than this from the style's stance steps into it first
STEP_TURN = math.radians(15.0)     # ... or turned further than this
STEP_TIME = 0.4                    # s for one such step, for a person of normal size


def _q(v):
    return Quaternion(v)


def yaw_of_object(arm):
    f = arm.matrix_world.to_3x3() @ Vector((0.0, -1.0, 0.0))
    return L.yaw_of(f.x, f.y)


class Fit:
    """A style fitted onto one figure (its proportions and rest pose)."""

    def __init__(self, arm, style):
        self.arm, self.style = arm, style
        B = arm.data.bones
        missing = [b for b in list(MAP.values()) + list(RIDERS) if b not in B]
        if missing:
            raise RuntimeError(f"this figure has no {', '.join(missing[:3])} bone: walk styles need Genesis 9")
        sk = style["skeleton"]
        self.rest = {b.name: b.matrix_local.to_3x3().normalized() for b in B}
        self.align = {}
        for j, t in MAP.items():
            d = sk["dir"].get(j)
            if d is None:
                self.align[t] = Matrix.Identity(3)
                continue
            d_t = (B[t].tail_local - B[t].head_local).normalized()
            self.align[t] = d_t.rotation_difference(Vector(d)).to_matrix()
        # the standing pose of these joints is the figure's rest (level head)
        # what counts as level for these joints (Neutral's standing pose; the style's own if absent)
        level = style.get("level") or style["idle"]["joints"]
        self.calib = {j: _q(level[j]).to_matrix().transposed() for j in style.get("calibrate", [])}
        # proportions (armature units): the legs set the scale
        leg = sum(((B[f"{x}_shin"].head_local - B[f"{x}_thigh"].head_local).length
                   + (B[f"{x}_foot"].head_local - B[f"{x}_shin"].head_local).length) for x in SIDES) / 2
        self.k = leg / sk["leg"]
        self.thigh_mid = (B["l_thigh"].head_local + B["r_thigh"].head_local) / 2
        # heights: above the ankles the legs set the scale; the ankles keep the figure's own height
        # (DAZ figures stand with their soles on the armature's z = 0)
        self.ankle_src = sk["hip_height"] - sk["leg"]
        self.ankle_tgt = sum(B[f"{x}_foot"].head_local.z for x in SIDES) / 2
        hip = B["hip"]
        self.hip_off = self.rest["hip"].transposed() @ (hip.head_local - self.thigh_mid)
        # the bones this touches, parents first
        need = set(MAP.values()) | set(RIDERS)
        for name in list(need):
            need.update(p.name for p in B[name].parent_recursive)
        self.bones = sorted(need, key=lambda n: len(B[n].parent_recursive))
        self.Lrest = {n: (B[n].parent.matrix_local.inverted() @ B[n].matrix_local) if B[n].parent else B[n].matrix_local
                      for n in self.bones}
        self.target_of = {t: j for j, t in MAP.items()}
        self.root = next(n for n in self.bones if B[n].parent is None)

    def basis(self, pos_a, yaw_a, floor_a, joints, hips):
        """Pose-bone rotations (and the root's location) for one frame: {bone: (loc or None, Quaternion)}.
        pos_a, yaw_a, floor_a: the walker's ground point, heading and floor height in armature space."""
        P = self.arm.pose.bones
        H = Matrix.Rotation(yaw_a, 3, "Z")
        world = {}
        for t, j in self.target_of.items():
            rel = _q(joints[j]).to_matrix()
            if j in self.calib:
                world[t] = H @ rel @ self.calib[j] @ self.rest[t]
            else:
                world[t] = H @ rel @ self.align[t] @ self.rest[t]
        hx, hy, hz = hips
        joint = Vector((pos_a.x, pos_a.y, 0.0)) + H @ Vector((hx * self.k, hy * self.k, 0.0))
        joint.z = floor_a + (hz - self.ankle_src) * self.k + self.ankle_tgt
        out, pose = {}, {}
        for n in self.bones:
            pb = P[n]
            _l, _r, scale = pb.matrix_basis.decompose()
            if n == self.root:
                R = world.get(n, self.rest[n])
                head = joint + R @ self.hip_off
                m = Matrix.Translation(head) @ R.to_4x4()
                b = self.Lrest[n].inverted() @ m
                loc, rot, _s = b.decompose()
                out[n] = (loc, rot)
                pose[n] = self.Lrest[n] @ Matrix.LocRotScale(loc, rot, scale)
                continue
            local = pose[self.arm.data.bones[n].parent.name] @ self.Lrest[n]
            if n in world:
                rot = (local.to_3x3().normalized().inverted() @ world[n]).to_quaternion()
            elif n in RIDERS:
                rot = Quaternion()
            else:
                rot = pb.matrix_basis.to_quaternion()
            out[n] = (None, rot)
            pose[n] = local @ Matrix.LocRotScale(None, rot, scale)
        return out


def plan(context, arm, goal, goal_yaw, style, pace=1.0):
    """The planner's walk for this style: steps one actor stride (scaled) per gait cycle."""
    from . import size, walk
    scene = context.scene
    fps = scene.render.fps / scene.render.fps_base
    pos0, yaw0 = walk.facing(context, arm)
    k = size.factor(arm)
    fit = Fit(arm, style)
    k_world = fit.k * arm.matrix_world.to_scale().z           # actor metres -> world metres
    stride_w = S.stride(style) * k_world
    speed_w = S.speed(style) * math.sqrt(k_world) * pace       # bigger walkers: longer strides, slower steps
    s = L.WalkSettings()
    s.scale = k
    s.speed = speed_w / k
    s.step_length = 0.5 * stride_w / k
    root = math.sqrt(k)
    s.accel /= k
    s.decel /= k
    s.turn_speed /= root
    s.settle *= root
    p = L.plan_walk(tuple(pos0), yaw0, (goal.x, goal.y, pos0.z), goal_yaw, s, fps=fps)
    return p, fit


MIN_STEP = 0.35          # shortest step, as a share of the full stride (starting and stopping)


def gait_phases(pl):
    """The gait phase per frame, advanced by the distance covered over the stride actually taken:
    the full stride while walking, shorter steps as the pose blends toward standing (the captured
    stride shrinks with it), so planted feet and the body agree when starting and stopping."""
    s = pl.settings
    k = s.scale
    full = 2.0 * max(0.05, s.step_length * k)
    out = [pl.frames[0].phase]
    for a, b in zip(pl.frames, pl.frames[1:]):
        d = math.hypot(b.pos[0] - a.pos[0], b.pos[1] - a.pos[1])
        turn = abs(L.wrap_angle(b.yaw - a.yaw)) * 0.2 * k
        taken = full * max(MIN_STEP, b.amp)
        out.append((out[-1] + (d + turn) / taken) % 1.0)
    return out


def _contact_points(arm):
    """Heel and ball of each foot as points in the foot bone's own space (armature units): the
    floor under the back of the heel, and the floor under the toe joint, in the rest pose."""
    B = arm.data.bones
    out = {}
    for x in SIDES:
        foot, toes = B[f"{x}_foot"], B[f"{x}_toes"]
        inv = foot.matrix_local.inverted()
        back = (foot.head_local - toes.head_local)
        back.z = 0.0
        heel = foot.head_local + back.normalized() * 0.04 * (foot.length / 0.13)
        heel.z = 0.0
        ball = toes.head_local.copy()
        ball.z = 0.0
        out[x] = (inv @ heel, inv @ ball)
    return out


def on_floor(m, contact, floor_w):
    """A foot's world matrix ``m`` moved straight up or down so its heel (or the ball, when the heel is
    up) is on the floor, as the walk pins a planted foot. ``contact``: (heel, ball) in the foot bone."""
    heel, ball = m @ contact[0], m @ contact[1]
    here = heel if heel.z <= ball.z + 0.01 else ball
    return Matrix.Translation(Vector((0.0, 0.0, floor_w - here.z))) @ m


def _stance_feet(context, arm, fit, style, fr0, yaw_obj, floor_w):
    """The feet as the style stands at the plan's first frame (world matrices, on the floor), from its
    standing pose set for a moment on the figure; the figure's own pose is put back."""
    P = arm.pose.bones
    mw_inv = arm.matrix_world.inverted()
    joints, hips, _c = S.sample(style, 0.0, 0.0)
    pos_a = mw_inv @ Vector(fr0.pos)
    floor_a = (mw_inv @ Vector((fr0.pos[0], fr0.pos[1], floor_w))).z
    b = fit.basis(pos_a, L.wrap_angle(fr0.yaw - yaw_obj), floor_a, joints, hips)
    held = {n: (P[n].rotation_mode, P[n].matrix_basis.copy()) for n in b}
    pts = _contact_points(arm)
    try:
        for n, (loc, rot) in b.items():
            P[n].rotation_mode = "QUATERNION"
            P[n].rotation_quaternion = rot
            if loc is not None:
                P[n].location = loc
        context.view_layer.update()
        return {x: on_floor(arm.matrix_world @ P[f"{x}_foot"].matrix, pts[x], floor_w) for x in SIDES}
    finally:
        for n, (mode, m) in held.items():
            P[n].rotation_mode = mode
            P[n].matrix_basis = m
        context.view_layer.update()


def lead_in(context, arm, fit, style, fr0, yaw_obj, floor_w, fps):
    """How the feet get from the figure's own pose onto the style's standing stance before the walk
    sets off: (frames, {side: [world Matrix per lead-in frame]}, steps). A foot off the floor steps
    first, then the one further from its place; one at a time, lifted on the way. A foot already
    within STEP_MIN of its place just settles there. No lead-in (0 frames) when neither foot needs
    a step: the walk starts at once, as from the rest pose."""
    from . import posture, size
    P = arm.pose.bones
    mw = arm.matrix_world
    now = {x: mw @ P[f"{x}_foot"].matrix for x in SIDES}
    want = _stance_feet(context, arm, fit, style, fr0, yaw_obj, floor_w)
    need = {}
    for x in SIDES:
        d = (want[x].translation - now[x].translation).to_2d().length
        turn = now[x].to_quaternion().rotation_difference(want[x].to_quaternion()).angle
        up = posture.sole_level(arm, x) - floor_w
        if d > STEP_MIN or turn > STEP_TURN or up > STEP_MIN:
            need[x] = (up > STEP_MIN, d)
    if not need:
        return 0, {}, 0
    order = sorted(need, key=lambda x: need[x], reverse=True)      # in the air first, then the furthest
    step_n = max(4, int(round(STEP_TIME * size.slower(arm) * fps)))
    n = max(int(round(RELAX * fps)), step_n * len(order) + int(round(0.1 * fps)))
    windows = {x: (k * step_n, (k + 1) * step_n) for k, x in enumerate(order)}
    out = {}
    for x in SIDES:
        a, b = windows.get(x, (0, n - 1))
        s, t = now[x], want[x]
        dist = (t.translation - s.translation).length
        lift = min(0.05 * size.factor(arm), 0.3 * dist) if x in windows else 0.0
        seq = []
        for i in range(n):
            u = min(1.0, max(0.0, (i - a) / max(1, b - a)))
            e = u * u * (3.0 - 2.0 * u)
            loc = s.translation.lerp(t.translation, e)
            loc.z += lift * math.sin(math.pi * e)
            q = s.to_quaternion().slerp(t.to_quaternion(), e)
            seq.append(Matrix.Translation(loc) @ q.to_matrix().to_4x4())
        out[x] = seq
    return n, out, len(order)


def feet_on_floor(context, arm, contact, start, floor_w, settle_from=None, lead=None):
    """Per-frame foot locks for the planted frames: the heel is pinned where it landed while it is
    down, then the ball of the foot while the heel rises, each on the floor; the foot keeps its
    captured rotation (so it rolls heel to toe). A foot that would dip under the floor mid-swing
    is lifted onto it (never held back). From ``settle_from`` (arrived) the pins ease onto the
    standing stance under the body. ``lead``: {side: [world Matrix]} for the first frames (the
    lead-in's steps), taken as they are. Returns {foot bone: [world Matrix or None]}."""
    scene = context.scene
    mw = arm.matrix_world
    P = arm.pose.bones
    pts = _contact_points(arm)
    n = len(contact)
    locks = {f"{x}_foot": [None] * n for x in SIDES}
    for si, x in enumerate(SIDES):
        heel_l, ball_l = pts[x]
        pin = None                 # (which point, world target)
        first = lead.get(x, []) if lead else []
        for i in range(n):
            if i < len(first):
                locks[f"{x}_foot"][i] = first[i]
                continue
            scene.frame_set(start + i)
            m = mw @ P[f"{x}_foot"].matrix
            heel, ball = m @ heel_l, m @ ball_l
            if not contact[i][si]:
                pin = None
                low = min(heel.z, ball.z)
                if low < floor_w:          # swinging through the floor: lift it, never hold it back
                    locks[f"{x}_foot"][i] = Matrix.Translation(Vector((0.0, 0.0, floor_w - low))) @ m
                continue
            point = "heel" if heel.z <= ball.z + 0.01 else "ball"
            here = heel if point == "heel" else ball
            if pin is None:
                pin = (point, Vector((here.x, here.y, floor_w)))
            elif pin[0] != point:
                # hand over to the other point, continuing from where the foot is now held
                held = locks[f"{x}_foot"][i - 1]
                other = (held @ (heel_l if point == "heel" else ball_l))
                pin = (point, Vector((other.x, other.y, floor_w)))
            fix = pin[1] - here
            locks[f"{x}_foot"][i] = Matrix.Translation(fix) @ m
        # settle: from where the foot is held, onto the stance the standing pose puts it in
        if settle_from is not None and settle_from < n:
            held = locks[f"{x}_foot"][settle_from - 1] if settle_from > 0 else None
            if held is None:
                continue
            scene.frame_set(start + n - 1)
            m_end = mw @ P[f"{x}_foot"].matrix
            heel = m_end @ heel_l
            m_end = Matrix.Translation(Vector((0.0, 0.0, floor_w - heel.z))) @ m_end
            span = max(1, n - 1 - settle_from)
            dist = (m_end.translation - held.translation).length
            for i in range(settle_from, n):
                u = (i - settle_from) / span
                e = u * u * (3.0 - 2.0 * u)
                loc = held.translation.lerp(m_end.translation, e)
                if dist > 0.03:          # a real step: the foot lifts a little on the way
                    loc.z += min(0.04, 0.3 * dist) * math.sin(math.pi * e)
                q = held.to_quaternion().slerp(m_end.to_quaternion(), e)
                locks[f"{x}_foot"][i] = Matrix.Translation(loc) @ q.to_matrix().to_4x4()
    return locks


def feet_above_floor(context, arm, start, n, floor_w, margin=0.004):
    """Keep every part of the feet out of the floor: where a point would go under (a foot landing
    on its edge, toes pushing off), tilt the foot about the ankle just enough, toward whatever
    side is low, then bend the toes up if a tip is still under. Re-keys what it changes."""
    from . import perform
    scene = context.scene
    mw = arm.matrix_world
    m3 = mw.to_3x3().normalized()
    m3_inv = m3.inverted()
    P = arm.pose.bones
    up = Vector((0.0, 0.0, 1.0))
    level = floor_w + margin
    fixed = 0

    def raise_by(pivot, low_pt):
        """Rotation (world, about pivot) that lifts low_pt onto the floor level."""
        v = low_pt - pivot
        axis = v.cross(up)
        if axis.length < 1e-6 or v.length < 1e-4:
            return None
        axis.normalize()
        ang = math.asin(min(1.0, (level - low_pt.z) / v.length))
        for sign in (1.0, -1.0):
            r = Matrix.Rotation(sign * ang, 3, axis)
            if (pivot + r @ v).z > low_pt.z:
                return r
        return None

    for i in range(n):
        scene.frame_set(start + i)
        for x in SIDES:
            foot, toes = P[f"{x}_foot"], P[f"{x}_toes"]
            parts = foot.children_recursive
            pts = [mw @ pb.head for pb in parts] + [mw @ pb.tail for pb in parts]
            if min(p.z for p in pts) >= level:
                continue
            ankle = mw @ foot.head
            r_foot = Matrix.Identity(3)
            low = min(pts, key=lambda p: p.z)
            if low.z < level:
                r_foot = raise_by(ankle, low) or r_foot
            moved = lambda p: ankle + r_foot @ (p - ankle)          # noqa: E731
            # then the toes, about their (moved) joint
            tips = toes.children_recursive
            r_toes = Matrix.Identity(3)
            joint = moved(mw @ toes.head)
            if tips:
                tip_pts = [moved(mw @ pb.tail) for pb in tips]
                low_t = min(tip_pts, key=lambda p: p.z)
                if low_t.z < level:
                    side_axis = (m3 @ arm.data.bones[f"{x}_foot"].matrix_local.to_3x3()).col[0].normalized()
                    v = low_t - joint
                    if v.length > 1e-4:
                        ang = math.asin(min(1.0, (level - low_t.z) / v.length))
                        for sign in (1.0, -1.0):
                            r = Matrix.Rotation(sign * ang, 3, side_axis)
                            if (joint + r @ v).z > low_t.z:
                                r_toes = r
                                break

            def arm_turn(r, pivot_w, m):
                """Turn an armature-space bone matrix by world rotation r about world pivot."""
                ra = m3_inv @ r @ m3
                pa = mw.inverted() @ pivot_w
                return Matrix.Translation(pa) @ ra.to_4x4() @ Matrix.Translation(-pa) @ m

            targets = {foot.name: arm_turn(r_foot, ankle, foot.matrix.copy())}
            t_m = arm_turn(r_foot, ankle, toes.matrix.copy())
            targets[toes.name] = arm_turn(r_toes, joint, t_m)
            basis = perform._pose_basis(arm, targets)
            for name in (foot.name, toes.name):
                pb = P[name]
                pb.rotation_quaternion = basis[name].to_quaternion()
                pb.keyframe_insert("rotation_quaternion", frame=start + i, group=name)
            fixed += 1
    return fixed


def walk(context, arm, goal, goal_yaw=None, style_id="neutral", pace=1.0, frame_start=None):
    """Bake a walk in a captured style from frame_start to the world point ``goal``, from a standing
    pose (walk.get_ready brings the figure there). Returns the info dict (as walk.walk_to) plus "plan";
    "lead_in" is how many frames the feet took to step into the style's stance first."""
    from dataclasses import replace

    from . import hands, perform
    scene = context.scene
    start = scene.frame_current if frame_start is None else int(frame_start)
    scene.frame_set(start)
    style = S.load(style_id)
    pl, fit = plan(context, arm, goal, goal_yaw, style, pace)
    fps = pl.fps
    mw = arm.matrix_world
    mw_inv = mw.inverted()
    yaw_obj = yaw_of_object(arm)
    from . import walk as W
    floor_w = W.floor_height(arm)
    P = arm.pose.bones
    # where the figure is now: the walk eases out of it, stepping into the style's stance first if need be
    start_rot = {n: P[n].matrix_basis.to_quaternion() for n in fit.bones}
    start_loc = P[fit.root].matrix_basis.to_translation()
    n_lead, lead, steps = lead_in(context, arm, fit, style, pl.frames[0], yaw_obj, floor_w, fps)
    if n_lead:                     # the plan waits where it starts while the feet step
        pl.frames = ([replace(pl.frames[0], t=i / fps) for i in range(n_lead)]
                     + [replace(fr, t=fr.t + n_lead / fps) for fr in pl.frames])
    relax = max(RELAX, n_lead / fps)
    frames = pl.frames
    phases = gait_phases(pl)
    keyed = {}
    contact = []
    for i, fr in enumerate(frames):
        joints, hips, cont = S.sample(style, phases[i], fr.amp)
        contact.append(cont if fr.amp > 0.05 else (True, True))
        pos_a = mw_inv @ Vector((fr.pos[0], fr.pos[1], fr.pos[2]))
        floor_a = (mw_inv @ Vector((fr.pos[0], fr.pos[1], floor_w))).z
        b = fit.basis(pos_a, L.wrap_angle(fr.yaw - yaw_obj), floor_a, joints, hips)
        e = min(1.0, fr.t / relax)
        e = e * e * (3.0 - 2.0 * e)
        for n, (loc, rot) in b.items():
            if e < 1.0:
                rot = start_rot[n].slerp(rot, e)
                if loc is not None:
                    loc = start_loc.lerp(loc, e)
            keyed.setdefault(n, []).append((loc, rot))
    for n in fit.bones:
        P[n].rotation_mode = "QUATERNION"
    n_frames = len(frames)
    for n, seq in keyed.items():
        pb = P[n]
        for i, (loc, rot) in enumerate(seq):
            pb.rotation_quaternion = rot
            pb.keyframe_insert("rotation_quaternion", frame=start + i, group=n)
            if loc is not None:
                pb.location = loc
                pb.keyframe_insert("location", frame=start + i, group=n)
    # lock planted feet where they touch the floor, keeping the captured roll
    settle_from = next((i for i, fr in enumerate(frames) if pl.arrived and fr.t >= frames[-1].t - pl.settings.settle),
                       n_frames)
    locks = feet_on_floor(context, arm, contact, start, floor_w, settle_from, lead)
    perform.lock_feet(context, arm, locks, start, n_frames)
    feet_above_floor(context, arm, start, n_frames, floor_w)
    store = arm.layfigure_marionette
    contacts = 0
    if store.hand_shape != "NONE":
        contacts = hands.pose_hands(context, arm, list(range(start, start + n_frames)),
                                    shape=store.hand_shape, grip=store.auto_grip)
    scene.frame_set(start)
    end = start + n_frames - 1
    if scene.frame_end < end:
        scene.frame_end = end
    info = {"style": style_id, "seconds": round(frames[-1].t, 2), "arrived": pl.arrived,
            "distance": round((Vector((goal.x, goal.y)) - Vector(frames[0].pos[:2])).length, 2),
            "frames": n_frames, "frame_start": start, "frame_end": end, "finger_contacts": contacts,
            "locks": locks, "plan": pl, "lead_in": n_lead, "lead_steps": steps}
    return info

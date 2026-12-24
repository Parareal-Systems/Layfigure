"""Changing posture through the marionette: stand up, sit down, lie down, kneel.

A change of posture is never a straight blend from one pose to the other (that drags the
body through the floor and slides the feet). Each step between two neighbouring postures
is a short choreographed move with an anchor that stays put and waypoints on the way:

    stand -> sit     lean over the feet, lower the hips back and down     (feet stay)
    sit   -> stand   lean forward over the feet, push up, straighten      (feet stay)
    sit   -> lay     hands back to the floor, lean back, lie down         (hips stay)
    lay   -> sit     push up on the hands, sit up                         (hips stay)
    stand -> kneel   squat, then lower the knees to where the feet were
    kneel -> stand   up onto the feet, rise
    kneel <-> sit    hands down, hips to the floor beside / back onto the knees

Longer changes go through the postures in between (posture.route). The key poses are
built from the figure's own measurements (leg, torso, arm lengths), as controller targets
in a ground frame under the hips; a pose of your own can be the final target instead.
The track is played through the marionette (perform.py) like a walk.
"""
import math

from mathutils import Matrix, Quaternion, Vector

from . import perform, posture, walk

KEYS = ("Hip", "Chest", "Head", "Left Hand", "Right Hand", "Left Foot", "Right Foot", "Left Knee", "Right Knee")
KNEES = ("Left Knee", "Right Knee")
SECONDS = {("STAND", "SIT"): 2.0, ("SIT", "STAND"): 2.2, ("SIT", "LAY"): 2.0, ("LAY", "SIT"): 2.2,
           ("STAND", "KNEEL"): 1.8, ("KNEEL", "STAND"): 2.0, ("KNEEL", "SIT"): 1.6, ("SIT", "KNEEL"): 1.8}


def _v(r, u, f):
    """(right, up, forward) in the ground frame -> frame-local vector."""
    return Vector((-r, -f, u))


def lean(deg):
    """Tilt the top toward the front (negative: backwards), in the ground frame."""
    return Matrix.Rotation(math.radians(deg), 4, "X")


class Body:
    """The figure's measurements and its reference stance, in its own ground frame."""

    def __init__(self, context, arm):
        from . import pose as _pose
        self.arm = arm
        held = _pose.capture(arm)
        try:
            _pose.rest(arm)                            # the rest pose is the reference stance
            context.view_layer.update()
            base = perform.controller_matrices(context, arm)
            pos, yaw = walk.facing(context, arm)
            F_inv = walk.ground_frame(pos, yaw).inverted()
            self.ref = {k: F_inv @ base[k] for k in KEYS if k in base}
            mw, b = arm.matrix_world, arm.data.bones
            self.thigh_joint_z = (F_inv @ (mw @ b["l_thigh"].head_local)).z
            self.ankle_ref = {key: F_inv @ (mw @ b[f"{x}_foot"].head_local)
                              for key, x in (("Left Foot", "l"), ("Right Foot", "r"))}
            s = mw.to_scale().z
            self.thigh = (b["l_shin"].head_local - b["l_thigh"].head_local).length * s
            self.shin = (b["l_foot"].head_local - b["l_shin"].head_local).length * s
            self.ankle = posture.ankle_height(arm)
            self.hip_h = posture.standing_hip_height(arm)
            self.torso = (b["neck1"].head_local - b["hip"].head_local).length * s
            self.shoulders = (b["l_upperarm"].head_local - b["r_upperarm"].head_local).length * s
            self.hip_w = (b["l_thigh"].head_local - b["r_thigh"].head_local).length * s
            toe = max((c for c in b["l_foot"].children_recursive), key=lambda c: (c.tail_local - b["l_foot"].head_local).length,
                      default=b["l_foot"])
            self.foot = (toe.tail_local - b["l_foot"].head_local).length * s      # ankle to toe tip
        finally:
            _pose.restore(arm, held)
            context.view_layer.update()

    def rot(self, key, *turns):
        m = Matrix.Identity(4)
        for t in turns:
            m = m @ t
        return m @ self.ref[key].to_quaternion().to_matrix().to_4x4()

    def place(self, key, at, *turns):
        return Matrix.Translation(at) @ self.rot(key, *turns)

    # -- key poses, in the ground frame (origin on the floor under the standing hips) ---------
    def upper(self, hip_at, tilt, hands=None, hip_tilt=None):
        """Hip, chest and head stacked on hip_at, the torso tilted forward by ``tilt``."""
        rh, rc, rhd = (self.ref[k].translation for k in ("Hip", "Chest", "Head"))
        L = lean(tilt).to_3x3()
        out = {"Hip": self.place("Hip", hip_at, lean(tilt * 0.6 if hip_tilt is None else hip_tilt)),
               "Chest": self.place("Chest", hip_at + L @ (rc - rh), lean(tilt)),
               "Head": self.place("Head", hip_at + L @ (rhd - rh), lean(tilt * 0.8))}
        for side, key in (("l", "Left Hand"), ("r", "Right Hand")):
            if hands is not None:
                out[key] = self.place(key, hands[side], lean(min(tilt, 60)))
        return out

    def feet(self, f=0.0, u=None, turn=0.0):
        out = {}
        for key in ("Left Foot", "Right Foot"):
            t = self.ref[key].translation.copy()
            t.y -= f
            if u is not None:
                t.z = u
            out[key] = self.place(key, t, lean(turn))
        return out

    def hands_at(self, r, u, f):
        return {"l": _v(-r, u, f), "r": _v(r, u, f)}

    def stand(self):
        rh = self.ref["Hip"].translation
        out = self.upper(rh.copy(), 0.0)
        for key in ("Left Hand", "Right Hand"):
            out[key] = self.ref[key].copy()
        out.update(self.feet())
        return out

    def sit(self):
        """Sitting on the floor, knees up, hands resting on the floor beside the hips."""
        hip = _v(0, 0.16 * self.hip_h, -0.42 * self.hip_h)
        out = self.upper(hip, 8.0, self.hands_at(0.5 * self.shoulders + 0.06, 0.05 * self.hip_h, -0.38 * self.hip_h))
        out.update(self.feet(0.0))
        return out

    def lay(self):
        """On the back, legs out straight, arms by the sides."""
        hip = _v(0, 0.11 * self.hip_h, -0.42 * self.hip_h)
        out = self.upper(hip, -88.0, self.hands_at(0.5 * self.shoulders + 0.1, 0.06 * self.hip_h, -0.50 * self.hip_h),
                         hip_tilt=-85.0)
        reach = 0.95 * (self.thigh + self.shin)
        out.update(self.feet(-0.42 * self.hip_h + reach, u=self.ankle * 0.9 + 0.02, turn=-60.0))
        return out

    def knees(self, u, f, bend):
        """Knee controllers at height u, f forward, the shins swung back by ``bend`` degrees."""
        out = {}
        for key in KNEES:
            if key in self.ref:
                t = self.ref[key].translation.copy()
                t.z, t.y = u, t.y - f
                out[key] = self.place(key, t, lean(bend))
        return out

    def kneel(self):
        """Upright on the knees, up on tucked toes. The feet stay where they stood and rise onto the
        toes; the knees go down in front of them and the hips come forward over the knees (moving
        the feet back instead would drag them against the floor)."""
        knee_z = 0.05 * self.hip_h
        rise = math.asin(max(0.0, min(0.9, (self.foot * 0.8 - knee_z) / max(self.shin, 1e-3))))
        knee_f = self.shin * math.cos(rise)
        hip = _v(0, knee_z + self.thigh + (self.ref["Hip"].translation.z - self.thigh_joint_z), knee_f)
        out = self.upper(hip, 0.0)
        for key in ("Left Hand", "Right Hand"):
            r = self.ref[key].translation
            out[key] = Matrix.Translation(r + Vector((0, -knee_f, hip.z - self.ref["Hip"].translation.z))) @ self.rot(key)
        out.update(self.knees(knee_z, knee_f, 90.0 - math.degrees(rise)))
        for key in ("Left Foot", "Right Foot"):
            ankle = self.ankle_ref[key].copy()
            ankle.z = knee_z + self.shin * math.sin(rise)
            out[key] = self.foot_at(key, ankle, 70.0)
        return out

    def foot_at(self, key, ankle, turn):
        """Foot controller for the ankle at ``ankle``, the foot pitched toes-down by ``turn``."""
        off = self.ref[key].translation - self.ankle_ref[key]
        return Matrix.Translation(ankle + lean(turn).to_3x3() @ off) @ self.rot(key, lean(turn))

    def key_pose(self, kind):
        return {"STAND": self.stand, "SIT": self.sit, "LAY": self.lay, "KNEEL": self.kneel}[kind]()

    # -- waypoints between neighbouring postures ----------------------------------------
    def between(self, a, b):
        """[(fraction of the move, targets, controllers off)] between key poses a and b."""
        A, B = self.key_pose(a), self.key_pose(b)
        hh = self.hip_h
        if (a, b) == ("STAND", "SIT"):
            w = self.upper(_v(0, 0.55 * hh, -0.22 * hh), 38.0, self.hands_at(0.5 * self.shoulders, 0.75 * hh, 0.3 * hh))
            w.update(self.feet())
            w2 = self.upper(_v(0, 0.3 * hh, -0.38 * hh), 25.0, self.hands_at(0.5 * self.shoulders + 0.06, 0.12 * hh, -0.36 * hh))
            w2.update(self.feet())
            return [(0.45, w, ()), (0.75, w2, ())]
        if (a, b) == ("SIT", "STAND"):
            w = self.upper(_v(0, 0.18 * hh, -0.34 * hh), 50.0, self.hands_at(0.5 * self.shoulders, 0.06 * hh, -0.05 * hh))
            w.update(self.feet())
            w2 = self.upper(_v(0, 0.5 * hh, -0.12 * hh), 45.0, self.hands_at(0.5 * self.shoulders, 0.45 * hh, 0.2 * hh))
            w2.update(self.feet())
            return [(0.35, w, ()), (0.65, w2, ())]
        if (a, b) == ("SIT", "LAY"):
            hip = A["Hip"].translation
            w = self.upper(hip.copy(), -40.0, self.hands_at(0.5 * self.shoulders + 0.08, 0.05 * hh, hip.y * -1 - 0.2 * hh))
            w.update({k: A[k] for k in ("Left Foot", "Right Foot")})
            return [(0.45, w, ("Left Foot", "Right Foot"))]
        if (a, b) == ("LAY", "SIT"):
            hip = B["Hip"].translation
            w = self.upper(hip.copy(), -45.0, self.hands_at(0.5 * self.shoulders + 0.08, 0.05 * hh, hip.y * -1 - 0.2 * hh))
            w.update({k: B[k] for k in ("Left Foot", "Right Foot")})
            return [(0.5, w, ("Left Foot", "Right Foot"))]
        if (a, b) == ("STAND", "KNEEL"):
            w = self.upper(_v(0, 0.66 * hh, -0.08 * hh), 20.0, self.hands_at(0.5 * self.shoulders, 0.6 * hh, 0.25 * hh))
            w.update(self.feet())
            lunge = self.upper(_v(0, 0.45 * hh, 0.12 * hh), 10.0, self.hands_at(0.5 * self.shoulders, 0.45 * hh, 0.3 * hh))
            lunge.update(self.feet())
            lunge.update(self.knees(0.2 * hh, 0.3 * hh, 45.0))
            return [(0.4, w, ()), (0.7, lunge, ())]
        if (a, b) == ("KNEEL", "STAND"):
            up = self.upper(_v(0, 0.45 * hh, 0.12 * hh), 15.0, self.hands_at(0.5 * self.shoulders, 0.45 * hh, 0.3 * hh))
            up.update(self.feet())
            up.update(self.knees(0.2 * hh, 0.3 * hh, 45.0))
            w = self.upper(_v(0, 0.64 * hh, -0.06 * hh), 25.0, self.hands_at(0.5 * self.shoulders, 0.6 * hh, 0.25 * hh))
            w.update(self.feet())
            return [(0.35, up, ()), (0.65, w, ())]
        if (a, b) == ("KNEEL", "SIT"):
            w = self.upper(_v(0.2 * hh, 0.35 * hh, -0.15 * hh), 20.0, self.hands_at(0.5 * self.shoulders, 0.05 * hh, -0.1 * hh))
            w.update({k: A[k] for k in ("Left Foot", "Right Foot")})
            return [(0.5, w, ("Left Foot", "Right Foot"))]
        if (a, b) == ("SIT", "KNEEL"):
            w = self.upper(_v(0.15 * hh, 0.3 * hh, -0.15 * hh), 30.0, self.hands_at(0.5 * self.shoulders, 0.05 * hh, 0.05 * hh))
            w.update({k: A[k] for k in ("Left Foot", "Right Foot")})
            return [(0.5, w, ("Left Foot", "Right Foot"))]
        return []


# -- building the track ----------------------------------------------------------------------
def _smooth(u):
    return u * u * (3.0 - 2.0 * u)


def _blend(m0, m1, u):
    l0, r0, _ = m0.decompose()
    l1, r1, _ = m1.decompose()
    return Matrix.Translation(l0.lerp(l1, u)) @ r0.slerp(r1, u).to_matrix().to_4x4()


def _catmull(p0, p1, p2, p3, u):
    u2, u3 = u * u, u * u * u
    return 0.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u2 + (-p0 + 3 * p1 - 3 * p2 + p3) * u3)


def segment_track(keys, n):
    """keys: [(t 0..1, {controller: Matrix}, off)] -> n per-frame target dicts. Positions run on a
    smooth curve through the keys, eased at both ends; rotations ease from key to key."""
    out = []
    times = [k[0] for k in keys]
    for i in range(n):
        t = _smooth(i / max(1, n - 1))
        j = max(0, min(len(keys) - 2, next((q for q in range(len(keys) - 1) if t <= times[q + 1]), len(keys) - 2)))
        u = (t - times[j]) / max(1e-6, times[j + 1] - times[j])
        frame = {}
        off = set(keys[j][2]) | set(keys[j + 1][2]) if 0 < u < 1 else set(keys[j][2] if u <= 0 else keys[j + 1][2])
        for c in KEYS:
            # a controller is on between two keys only if both place it
            if c in off or c not in keys[j][1] or c not in keys[j + 1][1]:
                continue
            m0, m1 = keys[j][1][c], keys[j + 1][1][c]
            p0 = keys[j - 1][1][c].translation if j > 0 and c in keys[j - 1][1] else m0.translation
            p3 = keys[j + 2][1][c].translation if j + 2 < len(keys) and c in keys[j + 2][1] else m1.translation
            pos = _catmull(p0, m0.translation, m1.translation, p3, u)
            rot = m0.to_quaternion().slerp(m1.to_quaternion(), _smooth(u))
            frame[c] = Matrix.Translation(pos) @ rot.to_matrix().to_4x4()
        out.append(frame)
    return out


def _level(way, start, end):
    """A waypoint of the first move kept on the way: getting up, never below where the hips start (from
    a chair or a crouch the built-in moves would first go down toward a seat on the floor); getting down,
    never above them. The whole upper body and the hands shift with the hips; feet and knees stay."""
    if "Hip" not in way or "Hip" not in start or "Hip" not in end:
        return way
    h0, h1, hw = start["Hip"].translation.z, end["Hip"].translation.z, way["Hip"].translation.z
    dz = h0 - hw if (h1 > h0 > hw) or (h1 < h0 < hw) else 0.0
    if abs(dz) < 1e-4:
        return way
    up = Matrix.Translation(Vector((0.0, 0.0, dz)))
    return {k: m if k in ("Left Foot", "Right Foot") + KNEES else up @ m for k, m in way.items()}


def build_track(context, arm, goal_kind, final=None, seconds=None):
    """Track from the current pose to posture ``goal_kind`` (or a pose of your own: ``final`` =
    {controller: world Matrix} for its end). Returns (track, locks, info)."""
    scene = context.scene
    fps = scene.render.fps / scene.render.fps_base
    now = posture.classify(context, arm)
    path = posture.route(now.kind, goal_kind)
    body = Body(context, arm)
    pos, yaw = walk.facing(context, arm)
    F = walk.ground_frame(pos, yaw)
    start = {k: F.inverted() @ m for k, m in perform.controller_matrices(context, arm).items() if k in KEYS}
    # The figure's current hips define where the key poses go: their ground frame sits so the
    # anchor (feet when standing / sitting down, hips when lying / sitting up) stays put.
    anchor = Vector((0, 0, 0))
    if now.kind in ("SIT", "LAY"):
        k = body.key_pose(now.kind)["Hip"].translation
        anchor = Vector((start["Hip"].translation.x - k.x, start["Hip"].translation.y - k.y, 0.0))
    G = F @ Matrix.Translation(anchor)
    F_inv = F.inverted()
    to_start = F_inv @ G                               # key-pose frame -> start frame
    track, ends = [], []
    current = start
    for a, b in zip(path, path[1:]):
        end = {k: to_start @ m for k, m in body.key_pose(b).items()}
        if final is not None and b == path[-1]:
            # a pose of your own, in its own ground frame: put its hips where the built-in pose
            # of that posture would have them (so it happens here, facing this way)
            want = body.key_pose(b)["Hip"].translation
            have = final["Hip"].translation
            shift = Matrix.Translation(Vector((want.x - have.x, want.y - have.y, 0.0)))
            end = {k: to_start @ shift @ m for k, m in final.items() if k in KEYS}
        mids = [(t, {k: to_start @ m for k, m in w.items()}, off) for t, w, off in body.between(a, b)]
        if current is start:
            mids = [(t, _level(w, start, end), off) for t, w, off in mids]
        keys = [(0.0, current, ())] + mids + [(1.0, end, ())]
        from . import size
        n = int(round((seconds or SECONDS.get((a, b), 2.0) * size.slower(arm)) * fps))   # big figures move slower
        seg = segment_track(keys, n)
        track += seg if not track else seg[1:]
        current = end
        ends.append(b)
    if not track:
        return [], {}, {"route": path, "frames": 0}
    # hold the end a moment so physics settles there
    from . import size as _size
    track += [track[-1]] * int(0.4 * fps * _size.slower(arm))
    world = [{k: F @ m for k, m in fr.items()} for fr in track]
    # feet that stand still on the floor are locked onto their spot
    mw = arm.matrix_world
    foot_in_ctrl = {}
    base = perform.controller_matrices(context, arm)
    for x, key in (("l", "Left Foot"), ("r", "Right Foot")):
        foot_in_ctrl[x] = base[key].inverted() @ (mw @ arm.pose.bones[f"{x}_foot"].matrix)
    floor = now.floor
    locks = {"l_foot": [], "r_foot": []}
    for i, fr in enumerate(world):
        for x, key in (("l", "Left Foot"), ("r", "Right Foot")):
            m = fr.get(key)
            prev = world[i - 1].get(key) if i else m
            still = m is not None and prev is not None and (m.translation - prev.translation).length < 0.002
            low = m is not None and m.translation.z - floor < body.ankle + 0.05
            # flat on the floor like a standing foot (not up on the toes)
            level = (F @ to_start @ body.ref[key]).to_quaternion() if key in body.ref else base[key].to_quaternion()
            upright = m is not None and abs(m.to_quaternion().rotation_difference(level).angle) < 0.35
            locks[f"{x}_foot"].append(m @ foot_in_ctrl[x] if still and low and upright else None)
    return world, locks, {"route": path, "frames": len(world)}


def pose_targets(context, arm, data):
    """Posture and controller targets (in the pose's own ground frame) of a saved pose, without
    leaving it applied."""
    from . import pose as _pose
    held = _pose.capture(arm)
    try:
        _pose.restore(arm, data)
        context.view_layer.update()
        kind = posture.classify(context, arm).kind
        pos, yaw = walk.facing(context, arm)
        F_inv = walk.ground_frame(pos, yaw).inverted()
        final = {k: F_inv @ m for k, m in perform.controller_matrices(context, arm).items() if k in KEYS}
    finally:
        _pose.restore(arm, held)
        context.view_layer.update()
    return kind, final


def move_to_pose(context, arm, data, seconds=None):
    """Go from the current pose to a saved pose through the postures in between; the fingers
    arrive at the pose's fingers."""
    from . import hands
    kind, final = pose_targets(context, arm, data)
    names = set(hands.hand_bones(arm, "l") + hands.hand_bones(arm, "r"))
    fingers = {b: Quaternion(v[:4]) for b, v in data.items() if b in names}
    for b in names - set(fingers):
        fingers[b] = Quaternion()
    return change_posture(context, arm, kind, final=final, seconds=seconds, hand_end=fingers)


def change_posture(context, arm, goal_kind, final=None, seconds=None, frame_start=None, hand_end=None):
    scene = context.scene
    start = scene.frame_current if frame_start is None else int(frame_start)
    scene.frame_set(start)
    track, locks, info = build_track(context, arm, goal_kind, final, seconds)
    if not track:
        return info
    rep = {}
    perform.perform(context, arm, track, start, locks=locks, report=rep, hand_end=hand_end,
                    ease_out=perform.LOCK_EASE)
    end = start + len(track) - 1
    if scene.frame_end < end:
        scene.frame_end = end
    scene.frame_set(end)
    info.update(rep, frame_start=start, frame_end=end, reached=posture.classify(context, arm).kind)
    # (last: cloth and hair simulate again on the finished keys, from the start frame)
    perform.refresh_simulations([o for o in arm.children_recursive if o.type in ("MESH", "CURVES")
                                 and not o.hide_viewport])
    return info

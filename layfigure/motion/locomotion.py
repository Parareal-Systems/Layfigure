"""Walk-to-a-point planner: root path, turning, acceleration and a procedural gait.

The plan: turn toward the goal, accelerate, brake to stop on the spot, turn to the final
heading; the feet step on a phase clock driven by speed (and by turning, so turning on the
spot still steps); hips bob and sway, the chest counter-turns,
hands swing opposite their own foot. Baking offline, the whole path is known, so
`plan_feet` locks each foot to the world point where it landed (no skating).

In Layfigure the result drives the marionette's controllers (bl/walk.py).

Coordinates are Blender's: Z up, metres. A character at yaw 0 faces -Y (Blender's front
view) with its right side toward -X. Positive yaw turns counter-clockwise seen from above.
"Local" offsets are (right, up, forward) in the character's frame.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

FWD0 = (0.0, -1.0)     # forward on the ground at yaw 0
RIGHT0 = (-1.0, 0.0)   # right on the ground at yaw 0


@dataclass
class WalkSettings:
    speed: float = 0.8          # m/s, top speed
    step_length: float = 0.5    # m, one step (a full cycle covers two)
    step_height: float = 0.07   # m, foot lift at mid-swing
    hip_bob: float = 0.02       # m
    hip_sway: float = 0.02      # m, sideways shift over the standing foot
    hip_yaw: float = 4.0        # degrees of pelvis turn per step
    arm_swing: float = 0.15     # m, hand travel forward / back at a full stride
    arm_lag: float = 0.07       # gait cycles the arms trail the legs (loose arms are pulled along)
    arm_length: float = 0.62    # m, shoulder to hand, for the swing's arc
    relax_arms: bool = True     # arms held out (the A-pose of a fresh figure) drop to hang at the sides
    relax_time: float = 0.6     # s, how long they take to drop
    turn_speed: float = 150.0   # degrees per second
    accel: float = 1.5          # m/s²
    decel: float = 1.5          # m/s²
    scale: float = 1.0          # character size factor (1 = ~1.7 m adult); scales lengths and speeds
    settle: float = 0.35        # s, feet and body ease back into the stance after arriving
    max_time: float = 120.0     # s, safety stop


@dataclass
class WalkFrame:
    t: float
    pos: tuple          # root on the floor (x, y, z)
    yaw: float          # radians
    phase: float        # left foot's gait phase 0..1 (0–0.5 stance, 0.5–1 swing)
    amp: float          # gait amplitude 0..1 (0 = standing)
    stride: float       # 0..1, how much of a full step length is used
    speed: float        # m/s
    turn_rate: float    # rad/s


@dataclass
class WalkPlan:
    frames: list = field(default_factory=list)
    fps: float = 30.0
    arrived: bool = False
    settings: WalkSettings = field(default_factory=WalkSettings)


# ---- small 2-D helpers ----------------------------------------------------------------------------------------------

def yaw_of(dx: float, dy: float) -> float:
    """Yaw that makes the character face along (dx, dy)."""
    return math.atan2(dx, -dy)


def forward(yaw: float) -> tuple:
    return (math.sin(yaw), -math.cos(yaw))


def right(yaw: float) -> tuple:
    return (-math.cos(yaw), -math.sin(yaw))


def wrap_angle(a: float) -> float:
    return (a + math.pi) % (2.0 * math.pi) - math.pi


def to_world(pos, yaw, local):
    """(right, up, forward) offset in the character frame → world point, relative to root pos."""
    r, u, f = local
    fx, fy = forward(yaw)
    rx, ry = right(yaw)
    return (pos[0] + r * rx + f * fx, pos[1] + r * ry + f * fy, pos[2] + u)


def _move_towards(cur, target, max_delta):
    dx, dy = target[0] - cur[0], target[1] - cur[1]
    d = math.hypot(dx, dy)
    if d <= max_delta or d < 1e-12:
        return target
    return (cur[0] + dx / d * max_delta, cur[1] + dy / d * max_delta)


def _clamp01(x):
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


# ---- root path and gait clock ---------------------------------------------------------------------------------------

def plan_walk(start_pos, start_yaw: float, goal_pos, goal_yaw: float | None = None,
              s: WalkSettings | None = None, fps: float = 30.0, substeps: int = 4,
              start_phase: float = 0.25) -> WalkPlan:
    """Simulate the walk at fps × substeps and return one WalkFrame per output frame (frame 0 = start).

    goal_yaw: final facing in radians, or None to keep the heading of travel. The plan ends `settings.settle`
    seconds after arrival so the gait can fade out.
    """
    s = s or WalkSettings()
    k = s.scale
    dt = 1.0 / fps / substeps
    pos = (float(start_pos[0]), float(start_pos[1]))
    z0, z1 = float(start_pos[2]), float(goal_pos[2])
    goal = (float(goal_pos[0]), float(goal_pos[1]))
    yaw = start_yaw
    vel = (0.0, 0.0)
    phase, amp = start_phase, 0.0
    total = math.hypot(goal[0] - pos[0], goal[1] - pos[1])
    turn_step = math.radians(s.turn_speed) * dt
    if goal_yaw is None:
        goal_yaw = yaw_of(goal[0] - pos[0], goal[1] - pos[1]) if total > 0.15 * k else yaw

    plan = WalkPlan(fps=fps, settings=s)
    t = 0.0
    speed = turn_rate = stride = 0.0
    arrived_at = None
    n_sub = 0
    plan.frames.append(WalkFrame(0.0, (pos[0], pos[1], z0), yaw, phase, amp, 0.0, 0.0, 0.0))
    while True:
        max_speed = max(0.05, s.speed * k)
        to = (goal[0] - pos[0], goal[1] - pos[1])
        dist = math.hypot(*to)
        far = dist > 0.03 * k
        # 1. facing
        want = yaw_of(*to) if dist > 0.15 * k else goal_yaw
        diff = wrap_angle(want - yaw)
        dyaw = max(-turn_step, min(turn_step, diff))
        yaw = wrap_angle(yaw + dyaw)
        turn_rate = abs(dyaw) / dt
        # 2. desired velocity: full speed within 30° of the goal direction, none at 90° or more
        desired = (0.0, 0.0)
        if far:
            fwd = forward(yaw)
            gate = 1.0
            if dist > 0.15 * k:
                cosang = (fwd[0] * to[0] + fwd[1] * to[1]) / dist
                ang = math.degrees(math.acos(max(-1.0, min(1.0, cosang))))
                gate = _clamp01(1.0 - (ang - 30.0) / 60.0)
            brake = math.sqrt(2.0 * s.decel * k * max(0.0, dist - 0.03 * k))
            v = min(max_speed, brake) * gate
            desired = (to[0] / dist * v, to[1] / dist * v)
        rate = s.accel * k if math.hypot(*desired) > math.hypot(*vel) else s.decel * k
        vel = _move_towards(vel, desired, rate * dt)
        # 3. position (never past the goal)
        step = (vel[0] * dt, vel[1] * dt)
        sl = math.hypot(*step)
        if sl > dist and sl > 0:
            step = (step[0] / sl * dist, step[1] / sl * dist)
        pos = (pos[0] + step[0], pos[1] + step[1])
        speed = math.hypot(*vel)
        # 4. gait clock
        step_len = max(0.05, s.step_length * k)
        ref_speed = max(0.05, 0.5 * max_speed)
        drive = speed + turn_rate * 0.2 * k
        phase = (phase + drive * dt / (2.0 * step_len)) % 1.0
        target_amp = _clamp01(drive / ref_speed)
        if arrived_at is not None:
            target_amp = 0.0
        amp = amp + max(-3.0 * dt, min(3.0 * dt, target_amp - amp))
        stride = _clamp01(speed / (0.15 * k))
        t += dt
        n_sub += 1
        # 5. arrival, then settle
        if arrived_at is None and not far and speed < 0.02 and abs(wrap_angle(goal_yaw - yaw)) < math.radians(2.0) \
                and amp < 0.05:
            arrived_at = t
            plan.arrived = True
        done = (arrived_at is not None and t >= arrived_at + s.settle) or t >= s.max_time
        if n_sub % substeps == 0 or done:
            remaining = math.hypot(goal[0] - pos[0], goal[1] - pos[1])
            z = z0 + (z1 - z0) * (_clamp01(1.0 - remaining / total) if total > 1e-9 else 1.0)
            plan.frames.append(WalkFrame(t, (pos[0], pos[1], z), yaw, phase, amp, stride, speed, turn_rate))
        if done:
            break
    if arrived_at is not None:
        _settle_onto_goal(plan, arrived_at, (goal[0], goal[1], z1), goal_yaw, s.settle)
    return plan


def _settle_onto_goal(plan: WalkPlan, arrived_at: float, goal, goal_yaw: float, settle: float):
    """After arrival, glide the root the last few centimetres exactly onto the goal and its heading."""
    i0 = next((i for i, fr in enumerate(plan.frames) if fr.t >= arrived_at), len(plan.frames) - 1)
    p0, y0 = plan.frames[i0].pos, plan.frames[i0].yaw
    dyaw = wrap_angle(goal_yaw - y0)
    for fr in plan.frames[i0:]:
        u = _clamp01((fr.t - arrived_at) / max(settle, 1e-6))
        e = u * u * (3.0 - 2.0 * u)
        fr.pos = tuple(p0[j] + (goal[j] - p0[j]) * e for j in range(3))
        fr.yaw = y0 + dyaw * e


# ---- gait shapes ----------------------------------------------------------------------------------------------------

def _amplitudes(fr: WalkFrame, s: WalkSettings):
    k = s.scale
    step_len = max(0.05, s.step_length * k)
    half = 0.5 * step_len * fr.stride * _clamp01(2.0 * fr.amp)
    lift = s.step_height * k * fr.amp
    return half, lift


def foot_offset(p: float, half: float, lift: float) -> tuple:
    """Nominal foot offset (right, up, forward) at foot phase p: stance slides back, swing arcs forward."""
    if p < 0.5:
        return (0.0, 0.0, half + (-half - half) * (p / 0.5))
    w = (p - 0.5) / 0.5
    e = w * w * (3.0 - 2.0 * w)
    return (0.0, lift * math.sin(math.pi * w), -half + 2.0 * half * e)


def body_pose(fr: WalkFrame, s: WalkSettings) -> dict:
    """Hip offset (right, up, forward), hip / abdomen / chest yaw (radians, relative to the root), and each hand's
    forward offset."""
    k = s.scale
    ang = 2.0 * math.pi * fr.phase
    bob = s.hip_bob * k * fr.amp
    sway = s.hip_sway * k * fr.amp
    swing = s.arm_swing * k * fr.amp * fr.stride
    half, lift = _amplitudes(fr, s)
    yaw = math.radians(s.hip_yaw) * fr.amp * fr.stride * math.cos(ang)
    # Arms swing like loose pendulums from the shoulders, opposite their own foot: a smooth
    # swing (not the foot's flat slide), trailing the legs a little; the hand rises along the
    # arc, the elbow bends more on the way forward (lifting and bringing the hand in), and the
    # hand tilts with the arm.
    hands, pitch = {}, {}
    r = s.arm_length * k
    for side, off in (("l", 0.0), ("r", 0.5)):
        # a foot is forward-most at heel strike (phase 0 of its own cycle): its own hand is then
        # back-most, the other hand forward (arms swing opposite their own leg)
        c = math.cos(2.0 * math.pi * ((fr.phase + off) % 1.0 - s.arm_lag))
        fwd = -swing * c                                   # + forward
        th = math.asin(max(-0.9, min(0.9, fwd / r))) if r > 1e-9 else 0.0
        up = r * (1.0 - math.cos(th)) + (0.30 if fwd > 0 else 0.08) * abs(fwd)
        inward = 0.25 * max(0.0, fwd)
        hands[side] = (inward if side == "l" else -inward, up, fwd)
        pitch[side] = th
    return {
        # sideways toward the standing foot (left stance first), highest at mid-stance
        "hip_offset": (-sway * math.sin(ang), -0.5 * bob * math.cos(2.0 * ang), 0.0),
        "hip_yaw": yaw,
        "abdomen_yaw": 0.3 * yaw,
        "chest_yaw": -0.8 * yaw,
        "hand_offset": hands,        # (right, up, forward)
        "hand_pitch": pitch,         # radians, + = hand swung forward
    }


def plan_feet(plan: WalkPlan, stance: dict) -> dict:
    """World foot placement per frame with planting.

    stance: {"l": (right, up, forward), "r": (...)} — each foot's resting offset from the root.
    Returns {"l": [(x, y, z, yaw), ...], "r": [...]} aligned with plan.frames.
    """
    s = plan.settings
    frames = plan.frames
    out = {}
    for side, off in (("l", 0.0), ("r", 0.5)):
        base = stance[side]
        phases = [(fr.phase + off) % 1.0 for fr in frames]
        nominal = []
        for fr, p in zip(frames, phases):
            half, lift = _amplitudes(fr, s)
            f = foot_offset(p, half, lift)
            nominal.append(to_world(fr.pos, fr.yaw, (base[0] + f[0], base[1], base[2] + f[2])))
        stance_flags = [p < 0.5 for p in phases]
        # segments of consecutive stance / swing frames
        segs = []
        start = 0
        for i in range(1, len(frames) + 1):
            if i == len(frames) or stance_flags[i] != stance_flags[start]:
                segs.append((start, i, stance_flags[start]))
                start = i
        placed = [None] * len(frames)
        plant = (nominal[0], frames[0].yaw)
        for si, (a, b, is_stance) in enumerate(segs):
            if is_stance:
                plant = (nominal[a], frames[a].yaw) if si > 0 else (nominal[0], frames[0].yaw)
                for i in range(a, b):
                    placed[i] = (*plant[0], plant[1])
            else:
                p0, y0 = plant
                if si + 1 < len(segs):
                    nxt = segs[si + 1][0]
                    p1, y1 = nominal[nxt], frames[nxt].yaw
                else:
                    p1, y1 = nominal[b - 1], frames[b - 1].yaw
                p_start = phases[a]
                for i in range(a, b):
                    w = _clamp01((phases[i] - 0.5) / 0.5)
                    if p_start > 0.5:  # walk began mid-swing: progress from where this swing started
                        w = _clamp01((phases[i] - p_start) / max(1e-6, 1.0 - p_start))
                    e = w * w * (3.0 - 2.0 * w)
                    _, lift = _amplitudes(frames[i], s)
                    x = p0[0] + (p1[0] - p0[0]) * e
                    y = p0[1] + (p1[1] - p0[1]) * e
                    z = p0[2] + (p1[2] - p0[2]) * e + lift * math.sin(math.pi * w)
                    placed[i] = (x, y, z, y0 + wrap_angle(y1 - y0) * e)
        # settle: after arrival ease into the exact stance under the final root
        if plan.arrived:
            t_end = frames[-1].t
            t0 = t_end - s.settle
            final = to_world(frames[-1].pos, frames[-1].yaw, base)
            first_settle = next((i for i, fr in enumerate(frames) if fr.t >= t0), len(frames) - 1)
            hold = placed[first_settle]
            for i in range(first_settle, len(frames)):
                u = _clamp01((frames[i].t - t0) / max(s.settle, 1e-6))
                e = u * u * (3.0 - 2.0 * u)
                h = hold
                placed[i] = (h[0] + (final[0] - h[0]) * e, h[1] + (final[1] - h[1]) * e,
                             h[2] + (final[2] - h[2]) * e, h[3] + wrap_angle(frames[-1].yaw - h[3]) * e)
        out[side] = placed
    return out

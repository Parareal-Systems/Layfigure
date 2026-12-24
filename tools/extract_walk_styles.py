"""Make Layfigure's walk styles from the 100STYLE motion capture dataset.

    blender -b --factory-startup --python tools/extract_walk_styles.py -- <100STYLE folder> [Style ...]

For each style it reads <Style>/<Style>_FW.bvh (walking forwards) and <Style>/<Style>_ID.bvh
(standing), with the frame ranges from Frame_Cuts.csv, and writes
layfigure/motion/styles/<style>.json:

- cycle: one gait cycle, the average of the straightest cycles in the clip (time-normalised,
  starting at the left heel strike, which is the planner's phase 0). Every joint's rotation is
  stored relative to the walker's heading, the hips' position relative to a straight root line,
  and per foot whether it is on the ground.
- idle: the mean standing pose, same layout (where the walk comes to rest).
- level: Neutral's standing neck, head, ankles and toes. They count as the figure's rest (a level
  head, flat feet) when retargeting, since the suit's zero pose has the head pitched down and its
  toe end sites are not anatomical; Neutral's, so a style's bowed head or tiptoe stance stays.
- skeleton: each joint's rest bone direction, and the leg length and hip height that scale it.

Axes are Blender's, in the walker's frame: Z up, forward -Y, left +X. Rotations are
quaternions (w, x, y, z). Lengths are metres of the original actor.

Source: the 100STYLE dataset, https://doi.org/10.5281/zenodo.8127870 (its credit, licence and the
changes made: layfigure/ATTRIBUTIONS.md).
"""
import csv
import json
import math
import os
import sys

from mathutils import Matrix, Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "layfigure", "motion", "styles")

# The styles that ship: steady, symmetric, useful for characters.
DEFAULT_STYLES = ["Neutral", "Proud", "Strutting", "Depressed", "Old", "Tiptoe", "HandsInPockets",
                  "ArmsBehindBack", "Akimbo", "Rushed", "Elated", "Stiff"]
JOINTS = ["Hips", "Chest", "Chest2", "Chest3", "Chest4", "Neck", "Head",
          "LeftCollar", "LeftShoulder", "LeftElbow", "LeftWrist",
          "RightCollar", "RightShoulder", "RightElbow", "RightWrist",
          "LeftHip", "LeftKnee", "LeftAnkle", "LeftToe",
          "RightHip", "RightKnee", "RightAnkle", "RightToe"]
# standing pose = the figure's rest for these: a level head, flat feet
CALIBRATE = ["Neck", "Head", "LeftAnkle", "LeftToe", "RightAnkle", "RightToe"]
CALIBRATION_STYLE = "Neutral"
SAMPLES = 32           # per gait cycle

# BVH (Y up, faces +Z, left +X, cm) -> Blender (Z up, faces -Y, left +X, m)
C = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
C_T = C.transposed()


# ---------------------------------------------------------------------------------------- BVH
def parse_bvh(path):
    with open(path) as fh:
        tok = fh.read().split()
    joints, stack, order = {}, [], []
    i, cur = 0, None
    while tok[i] != "MOTION":
        t = tok[i]
        if t in ("ROOT", "JOINT"):
            name = tok[i + 1]
            joints[name] = {"parent": stack[-1] if stack else None, "offset": None, "channels": [],
                            "children": [], "end": None}
            if stack:
                joints[stack[-1]]["children"].append(name)
            order.append(name)
            cur = name
            i += 2
        elif t == "End":
            cur = None
            i += 2
        elif t == "{":
            stack.append(cur if cur is not None else stack[-1] + "#end")
            i += 1
        elif t == "}":
            stack.pop()
            i += 1
        elif t == "OFFSET":
            v = Vector([float(x) for x in tok[i + 1:i + 4]])
            if stack[-1].endswith("#end"):
                joints[stack[-1][:-4]]["end"] = v
            else:
                joints[stack[-1]]["offset"] = v
            i += 4
        elif t == "CHANNELS":
            n = int(tok[i + 1])
            joints[stack[-1]]["channels"] = tok[i + 2:i + 2 + n]
            i += 2 + n
        else:
            i += 1
    n_frames, ft = int(tok[i + 2]), float(tok[i + 5])
    vals = tok[i + 6:]
    width = sum(len(joints[j]["channels"]) for j in order)
    frames = [[float(x) for x in vals[k * width:(k + 1) * width]] for k in range(n_frames)]
    return joints, order, frames, ft


def world_pose(joints, order, row):
    """{joint: (rotation 3x3, position)} in Blender axes and metres."""
    out, k = {}, 0
    for j in order:
        jd = joints[j]
        ch = jd["channels"]
        vals = row[k:k + len(ch)]
        k += len(ch)
        R = Matrix.Identity(3)
        for c, v in zip(ch, vals):
            if c.endswith("rotation"):
                R = R @ Matrix.Rotation(math.radians(v), 3, c[0])
        if jd["parent"] is None:
            pos = Vector([vals[ch.index(a)] for a in ("Xposition", "Yposition", "Zposition")])
            out[j] = (R, pos)
        else:
            PR, PP = out[jd["parent"]]
            out[j] = (PR @ R, PP + PR @ jd["offset"])
    return {j: (C @ R @ C_T, C @ p / 100.0) for j, (R, p) in out.items()}


# ---------------------------------------------------------------------------------------- helpers
def yaw_of(v):
    """Heading of a horizontal direction: 0 faces -Y, counter-clockwise positive (as motion/locomotion.py)."""
    return math.atan2(v.x, -v.y)


def heading_matrix(yaw):
    return Matrix.Rotation(yaw, 3, "Z")


def hips_yaw(R):
    f = R @ Vector((0, -1, 0))
    return yaw_of(Vector((f.x, f.y, 0)))


def qavg(qs):
    q0 = qs[0]
    acc = [0.0, 0.0, 0.0, 0.0]
    for q in qs:
        s = -1.0 if q.dot(q0) < 0 else 1.0
        for i, c in enumerate((q.w, q.x, q.y, q.z)):
            acc[i] += s * c
    return Quaternion(acc).normalized()


def toe_tip(w, joints, side):
    R, p = w[f"{side}Toe"]
    end = joints[f"{side}Toe"]["end"]
    return p + R @ (C @ end / 100.0)


def rnd(v, n=5):
    return [round(x, n) for x in v]


# ---------------------------------------------------------------------------------------- extraction
_standing = {}


def standing_pose(folder, style, cuts):
    """Mean standing pose of a style's idle capture: joint rotations relative to the hips'
    heading, and the hips' height over the floor."""
    if style in _standing:
        return _standing[style]
    ij, io, ifr, ift = parse_bvh(os.path.join(folder, style, f"{style}_ID.bvh"))
    ia, ib = cuts[style]["ID"]
    ip = [world_pose(ij, io, ifr[i]) for i in range(ia, min(ib, len(ifr)), 3)]
    ifloor = sorted(min(toe_tip(w, ij, s).z for s in ("Left", "Right")) for w in ip)[len(ip) // 2]
    rel = {j: [] for j in JOINTS}
    hips_off = []
    for w in ip:
        Hinv = heading_matrix(hips_yaw(w["Hips"][0])).transposed()
        for j in JOINTS:
            rel[j].append((Hinv @ w[j][0]).to_quaternion())
        hips_off.append(w["Hips"][1].z - ifloor)
    pose = {"joints": {j: rnd(qavg(rel[j])) for j in JOINTS},
            "hips": [0.0, 0.0, round(sum(hips_off) / len(hips_off), 4)]}
    _standing[style] = pose
    return pose


def extract(folder, style, cuts):
    joints, order, frames, ft = parse_bvh(os.path.join(folder, style, f"{style}_FW.bvh"))
    a, b = cuts[style]["FW"]
    poses = [world_pose(joints, order, frames[i]) for i in range(a, min(b, len(frames)))]
    fps = 1.0 / ft
    n = len(poses)
    # floor: low percentile of the toe tips and ankles
    lows = sorted(min(toe_tip(w, joints, s).z for s in ("Left", "Right")) for w in poses)
    floor = lows[int(0.02 * n)]
    ank_low = {s: sorted(w[f"{s}Ankle"][1].z for w in poses)[int(0.02 * n)] for s in ("Left", "Right")}

    def down(i, side):
        """The foot is on the ground: heel (ankle) or toe low and still."""
        w0, w1 = poses[max(0, i - 1)], poses[min(n - 1, i + 1)]
        res = False
        for pt, lo in ((lambda w: w[f"{side}Ankle"][1], ank_low[side]), (lambda w: toe_tip(w, joints, side), floor)):
            v = (pt(w1) - pt(w0)) * (fps / 2.0)
            v.z = 0.0
            if pt(poses[i]).z - lo < 0.035 and v.length < 0.35:
                res = True
        return res

    contact = {s: [down(i, s) for i in range(n)] for s in ("Left", "Right")}
    strikes = [i for i in range(1, n) if contact["Left"][i] and not contact["Left"][i - 1]]
    cycles = []
    for s0, s1 in zip(strikes, strikes[1:]):
        dur = (s1 - s0) / fps
        if not 0.6 < dur < 2.2:
            continue
        p0, p1 = poses[s0]["Hips"][1], poses[s1]["Hips"][1]
        travel = Vector((p1.x - p0.x, p1.y - p0.y, 0.0))
        if travel.length < 0.3:
            continue
        # straightness: the hips' heading at the ends against the travel direction
        h = yaw_of(travel)
        bend = max(abs(math.remainder(hips_yaw(poses[i]["Hips"][0]) - h, math.tau)) for i in (s0, s1))
        def step_dir(i):
            d = poses[min(i + 6, s1)]["Hips"][1] - poses[i]["Hips"][1]
            return yaw_of(Vector((d.x, d.y, 0.0)))
        path_bend = max(abs(math.remainder(step_dir(i) - h, math.tau)) for i in range(s0, s1 - 6, 6))
        cycles.append((path_bend + 0.5 * bend, s0, s1, travel, h))
    cycles.sort(key=lambda c: c[0])
    use = [c for c in cycles if c[0] < math.radians(20)][:16] or cycles[:6]
    if not use:
        raise RuntimeError(f"{style}: no clean gait cycles found")

    samples = []          # per cycle: list of SAMPLES dicts
    strides, durs = [], []
    for _score, s0, s1, travel, h in use:
        Hinv = heading_matrix(h).transposed()
        p0 = poses[s0]["Hips"][1]
        cyc = []
        for k in range(SAMPLES):
            x = s0 + (s1 - s0) * k / SAMPLES
            i = int(x)
            t = x - i
            wa, wb = poses[i], poses[min(i + 1, n - 1)]
            frac = k / SAMPLES
            line = p0 + travel * frac                      # straight, steady root line
            d = {}
            for j in JOINTS:
                qa, qb = wa[j][0].to_quaternion(), wb[j][0].to_quaternion()
                d[j] = (Hinv @ qa.slerp(qb, t).to_matrix()).to_quaternion()
            hp = wa["Hips"][1].lerp(wb["Hips"][1], t)
            off = Hinv @ Vector((hp.x - line.x, hp.y - line.y, 0.0))
            d["_hips"] = Vector((off.x, off.y, hp.z - floor))
            d["_contact"] = (contact["Left"][min(n - 1, round(x))], contact["Right"][min(n - 1, round(x))])
            cyc.append(d)
        samples.append(cyc)
        strides.append(travel.length)
        durs.append((s1 - s0) / fps)
    cycle = {"duration": round(sum(durs) / len(durs), 4), "stride": round(sum(strides) / len(strides), 4),
             "samples": SAMPLES, "cycles_averaged": len(samples), "joints": {}, "hips": [],
             "contact": {"l": [], "r": []}}
    for j in JOINTS:
        cycle["joints"][j] = [rnd(qavg([c[k][j] for c in samples])) for k in range(SAMPLES)]
    for k in range(SAMPLES):
        hp = sum((c[k]["_hips"] for c in samples), Vector()) / len(samples)
        cycle["hips"].append(rnd(hp, 4))
        cycle["contact"]["l"].append(int(sum(c[k]["_contact"][0] for c in samples) * 2 >= len(samples)))
        cycle["contact"]["r"].append(int(sum(c[k]["_contact"][1] for c in samples) * 2 >= len(samples)))

    # idle: the mean standing pose (where the walk comes to rest)
    idle = standing_pose(folder, style, cuts)

    # skeleton: rest bone directions (the first child, or the end site)
    dirs = {}
    for j in JOINTS:
        jd = joints[j]
        tip = joints[jd["children"][0]]["offset"] if jd["children"] else jd["end"]
        if tip is not None and j != "Hips":
            dirs[j] = rnd((C @ tip).normalized(), 4)
    leg = (joints["LeftKnee"]["offset"].length + joints["LeftAnkle"]["offset"].length) / 100.0
    hip_h = leg + (-joints["LeftToe"]["offset"].y - joints["LeftToe"]["end"].y) / 100.0
    speed = cycle["stride"] / cycle["duration"]
    # level head, flat feet: Neutral's standing pose (the suit's offset is the same in every
    # recording; a style's own standing pose may bow the head or stand on tiptoe)
    level = standing_pose(folder, CALIBRATION_STYLE, cuts)
    return {"name": style, "speed": round(speed, 3), "cycle": cycle, "idle": idle,
            "skeleton": {"dir": dirs, "leg": round(leg, 4), "hip_height": round(hip_h, 4)},
            "calibrate": CALIBRATE, "level": {j: level["joints"][j] for j in CALIBRATE}}


def read_cuts(folder):
    cuts = {}
    with open(os.path.join(folder, "Frame_Cuts.csv")) as fh:
        for row in csv.DictReader(fh):
            c = {}
            for kind in ("FW", "ID"):
                try:
                    c[kind] = (int(row[f"{kind}_START"]), int(row[f"{kind}_STOP"]))
                except ValueError:
                    pass
            cuts[row["STYLE_NAME"]] = c
    descr = {}
    with open(os.path.join(folder, "Dataset_List.csv"), encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            descr[row["Style Name"]] = row["Description"].strip()
    return cuts, descr


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    folder = argv[0]
    styles = argv[1:] or DEFAULT_STYLES
    cuts, descr = read_cuts(folder)
    os.makedirs(OUT, exist_ok=True)
    for st in styles:
        d = extract(folder, st, cuts)
        d["description"] = descr.get(st, "")
        path = os.path.join(OUT, f"{st.lower()}.json")
        with open(path, "w") as fh:
            json.dump(d, fh, separators=(",", ":"))
        cyc = d["cycle"]
        print(f"STYLE {st}: {cyc['cycles_averaged']} cycles, stride {cyc['stride']} m in {cyc['duration']} s "
              f"({d['speed']} m/s), contact l {sum(cyc['contact']['l'])}/{SAMPLES} "
              f"r {sum(cyc['contact']['r'])}/{SAMPLES}, "
              f"{os.path.getsize(path) // 1024} KB")


main()

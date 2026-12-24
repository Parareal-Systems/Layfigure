"""Walk styles: motion-captured gait cycles and standing poses (no Blender needed).

Each style is a JSON file in styles/ made by tools/extract_walk_styles.py from the 100STYLE
dataset (credits: ATTRIBUTIONS.md). A style holds one gait cycle (the
average of many real cycles), the standing pose, and the actor's proportions. Rotations are
relative to the walker's heading, in Blender's axes with the walker facing -Y; lengths are
metres of the original actor. bl/style_walk.py fits them onto a figure.

Phase 0 of a cycle is the left heel strike, as in motion/locomotion.py.
"""
from __future__ import annotations

import json
import math
import os

STYLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "styles")
FIRST = "neutral"           # listed first: the everyday walk
_cache: dict = {}


def available() -> list:
    """[(id, name, description)] of the styles that ship, Neutral first."""
    out = []
    if os.path.isdir(STYLE_DIR):
        for fn in sorted(os.listdir(STYLE_DIR)):
            if fn.endswith(".json"):
                sid = fn[:-5]
                d = load(sid)
                out.append((sid, _title(d["name"]), d.get("description", "")))
    out.sort(key=lambda t: (t[0] != FIRST, t[1]))
    return out


def _title(name: str) -> str:
    """'HandsInPockets' -> 'Hands In Pockets'."""
    words, cur = [], ""
    for ch in name:
        if ch.isupper() and cur and not cur[-1].isupper():
            words.append(cur)
            cur = ch
        else:
            cur += ch
    words.append(cur)
    return " ".join(words)


def load(style_id: str) -> dict:
    d = _cache.get(style_id)
    if d is None:
        with open(os.path.join(STYLE_DIR, f"{style_id}.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        _cache[style_id] = d
    return d


# ---- quaternions (w, x, y, z) ------------------------------------------------------------------------------------

def slerp(a, b, t: float):
    d = sum(x * y for x, y in zip(a, b))
    if d < 0.0:
        b, d = [-x for x in b], -d
    if d > 0.9995:
        q = [x + (y - x) * t for x, y in zip(a, b)]
    else:
        th = math.acos(d)
        s = math.sin(th)
        wa, wb = math.sin((1.0 - t) * th) / s, math.sin(t * th) / s
        q = [wa * x + wb * y for x, y in zip(a, b)]
    n = math.sqrt(sum(x * x for x in q)) or 1.0
    return [x / n for x in q]


# ---- sampling -----------------------------------------------------------------------------------------------------

def sample(style: dict, phase: float, amount: float = 1.0):
    """The pose at gait ``phase`` (0..1), blended with the standing pose by ``amount`` (0 = standing,
    1 = full stride). Returns (joints {name: (w, x, y, z)}, hips (x, y, z), contact (left, right))."""
    cyc, idle = style["cycle"], style["idle"]
    n = cyc["samples"]
    x = (phase % 1.0) * n
    i0 = int(x) % n
    i1 = (i0 + 1) % n
    t = x - int(x)
    joints = {}
    for j, seq in cyc["joints"].items():
        q = slerp(seq[i0], seq[i1], t)
        joints[j] = slerp(idle["joints"][j], q, amount) if amount < 1.0 else q
    h0, h1 = cyc["hips"][i0], cyc["hips"][i1]
    hips = [a + (b - a) * t for a, b in zip(h0, h1)]
    hips = [a + (b - a) * amount for a, b in zip(idle["hips"], hips)]
    near = i0 if t < 0.5 else i1
    contact = (bool(cyc["contact"]["l"][near]), bool(cyc["contact"]["r"][near]))
    return joints, hips, contact


def stride(style: dict) -> float:
    """Distance of one full gait cycle (two steps), metres of the original actor."""
    return style["cycle"]["stride"]


def speed(style: dict) -> float:
    """The actor's own walking speed (m/s)."""
    return style["speed"]

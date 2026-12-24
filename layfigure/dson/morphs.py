"""Morph discovery, cached index, delta loading and ERC formula evaluation. No bpy.

A figure's morphs live in ``<figure dir>/Morphs/**.dsf``. Each file holds one or more
modifiers: a slider channel, optional vertex deltas, and optional formulas linking the
slider to other sliders or to bone properties (DAZ calls this ERC).
"""
from __future__ import annotations

import hashlib
import re
import json
import os
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from .library import Library, parse_url, read_dson

INDEX_VERSION = 5


# -- index ---------------------------------------------------------------------------
def _ops(operations):
    out = []
    for op in operations or ():
        kind = op.get("op")
        if kind == "push":
            if "url" in op:
                r = parse_url(op["url"])
                out.append(["u", r.id or r.node or "", r.prop or "value"])
            else:
                out.append(["v", op.get("val", 0)])
        else:
            out.append(["o", kind])
    return out


def _num(v, default):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def _is_slider(mod):
    """Only numeric channels are sliders; file/string/alias channels are tool settings."""
    ch = mod.get("channel")
    return "id" in mod and isinstance(ch, dict) and ch.get("type", "float") in ("float", "int", "bool")


_GROUP_SEX = re.compile(r"(?:^|/)(feminine|female|women|masculine|male|men)(?:/|$)", re.I)
_NAME_FEM = re.compile(r"feminin|female|basefeminine|animef_|vagin|labia|clitor|areola", re.I)
_NAME_MAS = re.compile(r"masculin|(?<!fe)male|basemasculine|animem_|penis|scrot|testic|beard", re.I)


def morph_sex(group, path, ident, label):
    """"F", "M" or "" (for everyone). DAZ tags most sexed morphs in their group path
    (/People/Feminine, /Full Body/People/Masculine, /Masculine ...); names are the fallback."""
    m = _GROUP_SEX.search(group or "")
    if m:
        return "F" if m.group(1).lower().startswith(("fem", "wom")) else "M"
    text = " ".join((ident, label, (path or "").rsplit("/", 1)[-1]))
    fem, mas = bool(_NAME_FEM.search(text)), bool(_NAME_MAS.search(text))
    return "F" if fem and not mas else "M" if mas and not fem else ""


def _entry(mod, rel):
    ch = mod.get("channel") or {}
    pres = mod.get("presentation") or {}
    morph = mod.get("morph") or {}
    formulas = []
    for f in mod.get("formulas") or ():
        r = parse_url(f.get("output", ""))
        target = r.id or r.node
        if not target or not r.prop:
            continue
        formulas.append([target, r.prop, f.get("stage", "sum"), _ops(f.get("operations"))])
    label = ch.get("label") or mod.get("name") or mod["id"]
    return {
        "id": mod["id"],
        "name": mod.get("name") or mod["id"],
        "label": label,
        "group": mod.get("group") or "",
        "region": mod.get("region") or "",
        "type": pres.get("type") or "",
        "min": _num(ch.get("min"), 0.0),
        "max": _num(ch.get("max"), 1.0),
        "clamped": bool(ch.get("clamped", False)),
        "default": _num(ch.get("value"), 0.0),
        "visible": bool(ch.get("visible", True)),
        "deltas": int((morph.get("deltas") or {}).get("count", 0) or 0),
        "file": rel,
        "formulas": formulas,
        "sex": morph_sex(mod.get("group") or "", rel, mod["id"], label),
    }


def _scan_file(args):
    rel, real = args
    try:
        doc = read_dson(real)
    except (OSError, ValueError, EOFError) as e:
        return [], f"{rel}: {e}"
    return [_entry(m, rel) for m in doc.get("modifier_library") or () if _is_slider(m)], None


def build_index(lib: Library, morph_dir: str, cache_dir: str | None = None, progress=None):
    """Return ``{"entries": [...], "errors": [...]}`` for every morph under ``morph_dir``.

    The result is cached on disk and reused while the set of files is unchanged.
    """
    files = sorted(lib.walk(morph_dir, (".dsf",)))
    sig = hashlib.sha1()
    sig.update(f"{INDEX_VERSION}|{morph_dir.lower()}".encode())
    for rel, real in files:
        try:
            st = os.stat(real)
            sig.update(f"{rel}|{st.st_size}|{int(st.st_mtime)}".encode())
        except OSError:
            pass
    key = sig.hexdigest()
    cache_file = os.path.join(cache_dir, f"morphs-{key[:20]}.json") if cache_dir else None
    if cache_file and os.path.isfile(cache_file):
        try:
            with open(cache_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass

    entries, errors = [], []
    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 2))) as pool:
        for i, (found, err) in enumerate(pool.map(_scan_file, files)):
            entries.extend(found)
            if err:
                errors.append(err)
            if progress and i % 50 == 0:
                progress(i, len(files))
    index = {"entries": entries, "errors": errors}
    if cache_file:
        os.makedirs(cache_dir, exist_ok=True)
        tmp = cache_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(index, f, separators=(",", ":"))
        os.replace(tmp, cache_file)
    return index


# -- deltas --------------------------------------------------------------------------
_delta_cache: OrderedDict = OrderedDict()


def load_deltas(lib: Library, entry):
    """``[[vertex, dx, dy, dz], ...]`` in DAZ space (cm) for one morph, or ``[]``."""
    key = (entry["file"], entry["id"])
    hit = _delta_cache.get(key)
    if hit is not None:
        return hit
    real = lib.resolve(entry["file"])
    values = []
    if real:
        doc = read_dson(real)
        for m in doc.get("modifier_library") or ():
            if m.get("id") == entry["id"]:
                values = ((m.get("morph") or {}).get("deltas") or {}).get("values") or []
                break
    _delta_cache[key] = values
    while len(_delta_cache) > 64:
        _delta_cache.popitem(last=False)
    return values


# -- formula evaluation --------------------------------------------------------------
def _spline(points, x):
    pts = sorted((p[0], p[1]) for p in points if isinstance(p, (list, tuple)) and len(p) >= 2)
    if not pts:
        return 0.0
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


class MorphGraph:
    """Evaluates slider values through the formula network.

    ``evaluate(raw)`` takes the user-set values and returns the effective value of every
    affected morph plus the accumulated bone property changes.
    """

    def __init__(self, entries):
        self.by_id = {}
        for e in entries:
            self.by_id.setdefault(e["id"], e)
        self.by_name = {}
        for e in entries:
            self.by_name.setdefault(e["name"], e["id"])
        self.into = {}        # morph id -> [(stage, ops)]
        self.bone_formulas = []   # (bone, prop, stage, ops, input ids)
        self.forward = {}     # morph id -> set(morph ids it drives)
        self.bone_by_input = {}
        for e in entries:
            for target, prop, stage, ops in e["formulas"]:
                inputs = [self.canon(o[1]) for o in ops if o[0] == "u" and o[2] == "value"]
                if prop == "value":
                    tid = self.canon(target)
                    self.into.setdefault(tid, []).append((stage, ops))
                    for i in inputs:
                        self.forward.setdefault(i, set()).add(tid)
                else:
                    idx = len(self.bone_formulas)
                    self.bone_formulas.append((target, prop, stage, ops))
                    for i in inputs:
                        self.bone_by_input.setdefault(i, []).append(idx)

    def canon(self, ident):
        """Formulas reference morphs by id; fall back to the name when ids differ."""
        if ident in self.by_id:
            return ident
        return self.by_name.get(ident, ident)

    def _run(self, ops, value_of):
        stack = []
        for op in ops:
            k = op[0]
            if k == "u":
                # Bone-pose inputs (rotation driven correctives) are treated as rest pose.
                stack.append(value_of(self.canon(op[1])) if op[2] == "value" else 0.0)
            elif k == "v":
                stack.append(op[1])
            else:
                name = op[1]
                try:
                    if name in ("mult", "add", "sub", "div"):
                        b, a = stack.pop(), stack.pop()
                        stack.append(a * b if name == "mult" else a + b if name == "add"
                                     else a - b if name == "sub" else (a / b if b else 0.0))
                    elif name == "inv":
                        a = stack.pop()
                        stack.append(1.0 / a if a else 0.0)
                    elif name == "neg":
                        stack.append(-stack.pop())
                    elif name in ("spline_tcb", "spline_linear", "spline_constant"):
                        n = int(stack.pop())
                        pts = [stack.pop() for _ in range(n)]
                        stack.append(_spline(pts, stack.pop()))
                    else:
                        return 0.0
                except (IndexError, TypeError):
                    return 0.0
        v = stack[-1] if stack else 0.0
        return float(v) if isinstance(v, (int, float)) else 0.0

    def evaluate(self, raw):
        raw = {self.canon(k): v for k, v in raw.items() if v}
        memo, busy = {}, set()

        def value_of(mid):
            if mid in memo:
                return memo[mid]
            if mid in busy:           # formula cycle: break it with the raw value
                return raw.get(mid, 0.0)
            busy.add(mid)
            total, factor = raw.get(mid, 0.0), 1.0
            for stage, ops in self.into.get(mid, ()):
                r = self._run(ops, value_of)
                if stage == "mult":
                    factor *= r
                else:
                    total += r
            v = total * factor
            e = self.by_id.get(mid)
            if e and e["clamped"]:
                v = max(e["min"], min(e["max"], v))
            busy.discard(mid)
            memo[mid] = v
            return v

        # Everything reachable from a non-zero slider.
        active, todo = set(), list(raw)
        while todo:
            m = todo.pop()
            if m in active:
                continue
            active.add(m)
            todo.extend(self.forward.get(m, ()))
        values = {m: value_of(m) for m in active}

        bones = {}
        for idx in sorted({i for m in active for i in self.bone_by_input.get(m, ())}):
            bone, prop, stage, ops = self.bone_formulas[idx]
            r = self._run(ops, value_of)
            slot = bones.setdefault((bone, prop), [0.0, 1.0])
            if stage == "mult":
                slot[1] *= r
            else:
                slot[0] += r
        return values, bones


def classify(entry) -> str:
    """Coarse kind for UI filtering: SHAPE, POSE or CORRECTIVE."""
    t = entry.get("type", "")
    if "Corrective" in t or entry["group"].startswith("/Hidden"):
        return "CORRECTIVE"
    if "Pose" in t:
        return "POSE"
    return "SHAPE"

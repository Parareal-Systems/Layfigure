"""What a .duf does to a figure's own geometry when it loads it (no bpy):

- dials on the figure itself: a scene modifier whose parent is the figure, its geometry instance or its geometry,
  at the scene's value (else the morph's own current value). One boots file dials the boots' own
  "boots_00" to 1 (the whole boot 4.65 cm down and 3.1 cm forward, into place); a cloak's file dials "Cape
  Back"; a character file can carry its whole shape as a morph saved in the file itself.
- Mesh Grabber edits (a plugin's per-vertex offsets kept in the file: "mf_deltas"): seen on bodysuits,
  gloves and hair.

Unread, a piece sat as modelled: the boots high and behind the feet, the cape spread out.
"""
from __future__ import annotations

from urllib.parse import unquote

from .library import Library, parse_url

MESH_GRAB = "studio/modifier/manfriday_mesh_grab_modifier"
_SKIP = ("studio/modifier/smoothing", "studio/modifier/dynamic_simulation", "studio/simulation_settings")


def _frag(ref):
    return unquote(ref.split("#", 1)[1]) if ref and "#" in ref else None


def _value(m, lib_mod):
    """A scene modifier's dial value: its own channel, else the library modifier's current value; within the morph's
    range when DAZ clamps it (Angus's bag file sets "One-Handed Mode", clamped 0..1, to -0.94: DAZ shows 0)."""
    lch = (lib_mod or {}).get("channel") or {}
    for ch in (m.get("channel") or {}, lch):
        v = ch.get("current_value", ch.get("value")) if ch else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = float(v)
            if lch.get("clamped"):
                lo, hi = lch.get("min"), lch.get("max")
                v = max(v, float(lo)) if isinstance(lo, (int, float)) else v
                v = min(v, float(hi)) if isinstance(hi, (int, float)) else v
            return v
    return None


def _driven(lib_mod):
    """Does a formula of the morph set its own value (an ERC / joint corrective DAZ evaluates from a bone)?"""
    mid = lib_mod.get("id")
    for f in lib_mod.get("formulas") or ():
        out = parse_url(f.get("output") or "")
        if out.id == mid and (out.prop or "").startswith("value"):
            return True
    return False


def own_modifiers(lib: Library, doc: dict, path: str, inst) -> list:
    """The scene modifiers of ``doc`` (the .duf at ``path``) acting on ``inst``'s own geometry (a
    dson FigureInst): [dict(id, kind "morph" | "grab", value, deltas [[vertex, dx, dy, dz], ...] DAZ cm, label,
    in_file (saved in this .duf), url)]. Skin bindings, smoothing and dForce are not geometry, and a morph whose
    value DAZ drives by formula (a joint corrective: zero at rest) is not dialed.
    By the instance's own ids only: its geometry's id is the .dsf's, "geometry" for many, so the Panties of Basic
    Wear 01 ("geometry-1", geometry id "geometry") would have taken a dial on the Bra ("geometry")."""
    owners = {x for x in (inst.id, inst.geometry_inst) if x}
    out = []
    for m in (doc.get("scene") or {}).get("modifiers") or ():
        url = m.get("url") or ""
        if _frag(m.get("parent")) not in owners or not url or url.startswith("name:"):
            continue
        ref = parse_url(url)
        in_file = not ref.path or ref.path == path
        try:
            src = doc if in_file else lib.load(ref.path)
        except (FileNotFoundError, ValueError):
            continue
        lm = next((x for x in src.get("modifier_library") or () if x.get("id") == ref.id), None)
        if lm is None or lm.get("skin"):
            continue
        types = [e.get("type") for e in lm.get("extra") or () if isinstance(e, dict)]
        if any(str(t).startswith(_SKIP) for t in types):
            continue
        grab = next((e for e in lm.get("extra") or () if isinstance(e, dict) and e.get("type") == MESH_GRAB), None)
        if grab is not None:
            vals = (grab.get("mf_deltas") or {}).get("values") or []
            if vals:
                out.append(dict(id=ref.id, kind="grab", value=1.0, deltas=vals, label="Mesh Grabber edit",
                                in_file=in_file, url=url))
            continue
        vals = ((lm.get("morph") or {}).get("deltas") or {}).get("values") or []
        if _driven(lm):
            continue                    # (G3M Basic Wear Briefs' pJCMThighFwd: saved at 1, the thigh bend's at rest)
        v = _value(m, lm)
        if vals and v:
            label = (lm.get("channel") or {}).get("label") or lm.get("name") or ref.id
            out.append(dict(id=ref.id, kind="morph", value=v, deltas=vals, label=label, in_file=in_file, url=url,
                            modifier=lm))
    return out


def own_offsets(lib: Library, doc: dict, path: str, inst, n: int, morphs=True):
    """(offsets, notes): the sum of own_modifiers on ``n`` vertices as [[dx, dy, dz]] * n (DAZ cm), or None when
    there are none. ``morphs`` False: the Mesh Grabber edits only (a base figure's dials go to its sliders)."""
    mods = [m for m in own_modifiers(lib, doc, path, inst) if morphs or m["kind"] == "grab"]
    if not mods:
        return None, []
    off = [[0.0, 0.0, 0.0] for _ in range(n)]
    notes = []
    for m in mods:
        used = 0
        for row in m["deltas"]:
            i = int(row[0])
            if 0 <= i < n:
                o = off[i]
                o[0] += m["value"] * row[1]
                o[1] += m["value"] * row[2]
                o[2] += m["value"] * row[3]
                used += 1
        notes.append(f"{m['label']}" + (f" at {m['value']:g}" if m["kind"] == "morph" else "") + f" ({used} vertices)")
    return off, notes

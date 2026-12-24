"""DAZ dForce influence maps: which parts of a garment its author painted to simulate.

A garment made for dForce carries a "dForce Simulation" modifier in its .dsf (``modifier_library``, ``parent`` the
garment's node, an ``extra`` of type ``studio/modifier/dynamic_simulation``). Its ``influence_weights`` are the
painted map: ``{"count": n, "values": [[vertex index, weight], ...]}``, indices into the same file's geometry (the
order the mesh is built in), weights 0..1 - 1 simulates, 0 follows the skinned mesh. The list is sparse: a vertex it
leaves out is 0 (a waistband, a flag's pole edge). A modifier without ``influence_weights`` is 1 everywhere, and so,
in effect, is a map DAZ filled with 1 and nobody painted.

A wearable .duf instances the modifier (``scene.modifiers``, ``parent`` the garment's instance); a scene saved after
painting could keep its own map there, so that is read first. A file holding its own geometry keeps the modifier in
its own ``modifier_library``.
"""
from urllib.parse import unquote

SIM_TYPE = "studio/modifier/dynamic_simulation"


def _frag(url):
    return unquote(url.split("#", 1)[1]) if isinstance(url, str) and "#" in url else None


def _sim_extra(mod):
    for e in mod.get("extra") or ():
        if isinstance(e, dict) and e.get("type") == SIM_TYPE:
            return e
    return None


def _weights(extra, n):
    """[weight per vertex], or None: no map, or one made for another vertex count."""
    iw = extra.get("influence_weights")
    if not isinstance(iw, dict):
        return None
    vc = extra.get("vertex_count")
    if vc is not None and int(vc) != n:
        return None
    w = [0.0] * n                                   # (not listed: not simulated)
    for pair in iw.get("values") or ():
        try:
            vi, x = int(pair[0]), float(pair[1])
        except (TypeError, ValueError, IndexError):
            continue
        if 0 <= vi < n:
            w[vi] = min(1.0, max(0.0, x))
    return w


def influence(lib, dsf_path, node_id, n_verts, duf=None, node_inst=None):
    """The painted map of a garment: ([weight per vertex], where it came from), or (None, why there is none).

    ``dsf_path``: library path of the garment's .dsf; ``node_id``: its node there (None: the file's only dForce
    modifier); ``duf``/``node_inst``: the loaded wearable .duf and the garment's instance id in it."""
    if duf is not None:
        for m in (duf.get("scene") or {}).get("modifiers") or ():
            e = _sim_extra(m)
            if e is not None and (node_inst is None or _frag(m.get("parent")) in (node_inst, node_id)):
                w = _weights(e, n_verts)
                if w is not None:
                    return w, "the scene file"
        for m in duf.get("modifier_library") or ():
            e = _sim_extra(m)
            if e is not None and (not node_id or _frag(m.get("parent")) == node_id):
                w = _weights(e, n_verts)
                if w is not None:
                    return w, "the scene file"
    try:
        doc = lib.load(dsf_path)
    except (FileNotFoundError, ValueError, OSError):
        return None, "garment file not found"
    mods = [m for m in doc.get("modifier_library") or () if _sim_extra(m) is not None]
    if node_id:
        mine = [m for m in mods if _frag(m.get("parent")) == node_id]
        mods = mine or (mods if len(mods) == 1 else [])
    if not mods:
        return None, "no dForce modifier"
    e = _sim_extra(mods[0])
    if "influence_weights" not in e:
        return None, "no painted map"
    w = _weights(e, n_verts)
    if w is None:
        return None, f"a map for {e.get('vertex_count')} vertices, the mesh has {n_verts}"
    return w, "the garment file"


def is_painted(w):
    """Anything below 1? (DAZ fills a new map with 1: Lenu Dress and the Apocalyptic scarf keep it so.)"""
    return w is not None and any(x < 0.999 for x in w)

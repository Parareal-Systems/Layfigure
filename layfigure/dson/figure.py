"""Parse a DSON figure/prop file (.dsf): geometry, skeleton, skin weights, UVs. No bpy."""
from __future__ import annotations

from dataclasses import dataclass, field

from .library import Library, parse_url, vec3


@dataclass
class Bone:
    id: str
    label: str
    parent: str | None
    center: list[float]          # DAZ space, centimetres
    end: list[float]
    orientation: list[float]
    rotation_order: str
    inherits_scale: bool = True    # DAZ: False for nearly every figure bone (each keeps its own scale; dials scale the
    #                                children themselves): its position follows the scaled parent, its size does not


@dataclass
class FigureData:
    path: str                    # library-relative .dsf path
    id: str
    label: str
    verts: list = field(default_factory=list)        # [[x, y, z], ...] DAZ space
    polys: list = field(default_factory=list)        # [[v0, v1, v2(, v3)], ...]
    poly_material: list = field(default_factory=list)  # material index per polygon
    lines: list = field(default_factory=list)        # strand hair: [[v0, v1, ...], ...] root first
    line_material: list = field(default_factory=list)  # material index per strand
    material_names: list = field(default_factory=list)
    bones: list = field(default_factory=list)        # parents before children
    weights: dict = field(default_factory=dict)      # bone id -> [[vertex, weight], ...]
    uv_url: str | None = None
    warnings: list = field(default_factory=list)

    @property
    def morph_dir(self) -> str:
        return self.path.rsplit("/", 1)[0] + "/Morphs"


def _frag(ref):
    return parse_url(ref).id if ref else None


def load_figure(lib: Library, path: str, node_id: str | None = None,
                geometry_id: str | None = None) -> FigureData:
    doc = lib.load(path)
    nodes = doc.get("node_library") or []
    if not node_id and geometry_id:
        node_id = root_of(doc, geometry_id)
    root = None
    for n in nodes:
        if (node_id and n.get("id") == node_id) or (not node_id and n.get("type") in ("figure", None, "node")):
            root = n
            break
    if root is None and nodes:
        root = nodes[0]
    fig = FigureData(path=path, id=(root or {}).get("id", ""),
                     label=(root or {}).get("label") or (root or {}).get("name", ""))

    geos = doc.get("geometry_library") or []
    geo = next((g for g in geos if geometry_id and g.get("id") == geometry_id), geos[0] if geos else None)
    if geo:
        fig.verts = geo["vertices"]["values"]
        fig.material_names = list(geo.get("polygon_material_groups", {}).get("values", []))
        for p in (geo.get("polylist") or {}).get("values", []):
            fig.poly_material.append(p[1])
            fig.polys.append(p[2:])
        # strand-based hair: polylines [group, material, v0, v1, ...]
        for p in (geo.get("polyline_list") or {}).get("values", []):
            if len(p) > 3:
                fig.line_material.append(p[1])
                fig.lines.append(p[2:])
        fig.uv_url = geo.get("default_uv_set")
    else:
        fig.warnings.append("no geometry in " + path)

    # Skeleton: every bone whose parent chain reaches the figure root.
    members, mine = {fig.id}, []
    for n in nodes:
        if n.get("type") != "bone":
            continue
        parent = _frag(n.get("parent"))
        if parent not in members:
            continue
        members.add(n["id"])
        mine.append((n, parent))
    rename = suffixed_ids([n for n, _p in mine])
    for n, parent in mine:
        fig.bones.append(Bone(
            id=rename.get(n["id"], n["id"]), label=n.get("label") or n["id"],
            parent=None if parent == fig.id else rename.get(parent, parent),
            center=vec3(n.get("center_point")), end=vec3(n.get("end_point")),
            orientation=vec3(n.get("orientation")),
            rotation_order=n.get("rotation_order", "XYZ"),
            inherits_scale=bool(n.get("inherits_scale", True))))

    for mod in own_skins(doc, geo.get("id") if geo else None, fig.id)[:1]:
        skin = mod["skin"]
        legacy = False
        for j in skin.get("joints", []):
            nw = j.get("node_weights")
            if nw:
                # The node reference is the bone id; the joint's own id can be a display name.
                bone = _frag(j.get("node")) or j.get("id")
                fig.weights[rename.get(bone, bone)] = nw["values"]
            elif j.get("local_weights") or j.get("scale_weights"):
                legacy = True
        if legacy:
            fig.warnings.append("legacy TriAx weight maps are not supported; figure is unskinned")
    return fig


def root_of(doc, geometry_id):
    """The figure node a geometry belongs to in a file that holds several (a full outfit: a reader given
    only the geometry took the first figure's skeleton for every garment): the node its skin binds, else the node
    the file's own scene gives that geometry. None for a file with one figure (its first figure node is the one)."""
    nodes = doc.get("node_library") or []
    if sum(1 for n in nodes if n.get("type") == "figure") < 2:
        return None
    ids = {n.get("id") for n in nodes}
    for m in doc.get("modifier_library") or ():
        skin = m.get("skin") or {}
        if _frag(skin.get("geometry")) == geometry_id and _frag(skin.get("node")) in ids:
            return _frag(skin.get("node"))
    for n in (doc.get("scene") or {}).get("nodes") or ():
        geoms = n.get("geometries") or ()
        if geoms and _frag(geoms[0].get("url")) == geometry_id and _frag(n.get("url")) in ids:
            return _frag(n.get("url"))
    return None


def suffixed_ids(bones):
    """{bone id: its name} for one figure's bone nodes whose id is the name with DAZ's "-<n>" suffix: a file holding
    several figures gives each bone id once, so the second garment's shin is "lShin-2" (named "lShin"); by its id it
    matched no bone of the figure it is worn on. Only where the figure has no bone with that id already (the Bardot
    skirt's own "lShin", named "cb_lShin", beside "lShin-1" named "lShin": both kept)."""
    ids = {n.get("id") for n in bones}
    out = {}
    for n in bones:
        i, name = n.get("id") or "", n.get("name") or ""
        if name and name not in ids and i.startswith(name + "-") and i[len(name) + 1:].isdigit():
            out[i] = name
    twice = {v for v in out.values() if list(out.values()).count(v) > 1}
    return {i: v for i, v in out.items() if v not in twice}


def own_skins(doc, geometry_id=None, node_id=None):
    """The skin modifiers of a file that bind this figure, best first: the one whose skin names this geometry (or
    whose parent is this geometry or figure node). A file with several figures and their geometry in it (a
    full outfit: five garments, a SkinBinding each) gave every garment the first one, the coat's: the boots bent
    with the chest, and the outfit's buckle (no skin of its own) carried the coat's weights. A file with one skin
    that names neither keeps it, as before; with several, none."""
    skins = [m for m in doc.get("modifier_library") or () if m.get("skin")]
    ids = {i for i in (geometry_id, node_id) if i}
    mine = [m for m in skins if ids and (_frag(m["skin"].get("geometry")) in ids or _frag(m["skin"].get("node")) in ids
                                         or _frag(m.get("parent")) in ids)]
    return mine or (skins if len(skins) == 1 else [])


def load_uvs(lib: Library, fig: FigureData, url: str | None = None):
    """Per-polygon-corner UVs as a list (one [u, v] per corner, polygon order), or None.

    ``url`` selects a UV set other than the geometry's default one.
    """
    url = url or fig.uv_url
    if not url:
        return None
    ref = parse_url(url)
    path = ref.path or fig.path            # "#default": the UV set is in the figure's own file
    try:
        doc = lib.load(path)
    except (FileNotFoundError, ValueError):
        fig.warnings.append("UV set not found: " + path)
        return None
    sets = doc.get("uv_set_library") or []
    uvset = next((u for u in sets if u.get("id") == ref.id), sets[0] if sets else None)
    if not uvset:
        return None
    uvs = uvset["uvs"]["values"]
    # Default: UV index == vertex index. Seams are listed as [polygon, vertex, uv] overrides.
    override = {(p, v): u for p, v, u in uvset.get("polygon_vertex_indices", [])}
    out = []
    n = len(uvs)
    for pi, poly in enumerate(fig.polys):
        for v in poly:
            u = override.get((pi, v), v)
            out.append(uvs[u] if u < n else (0.0, 0.0))
    return out


def bone_names(nodes):
    """({bone name: id}, {ids}) of a figure's node_library."""
    names = {n.get("name"): n.get("id") for n in nodes if n.get("name") and n.get("id")}
    return names, {n.get("id") for n in nodes if n.get("id")}


def bone_alias(names, ids, keys):
    """A worn item's bone -> the bone id of the figure it is worn on. Items name their bones (DAZ conforms them by
    name), the figure's own bones and weight maps use its ids, and Genesis 3 / 8 have ids that are not their names -
    some are other bones' names (lThigh is named lThighBend; the left lCarpal4's id is lCarpal2, lCarpal2's is
    lCarpal2-1). A map is read by id only when it uses an id that is no name. ``names``, ``ids``: bone_names() of the
    figure; ``keys``: the map's bones."""
    name_of = {v: k for k, v in names.items()}
    named = {name_of.get(i, i) for i in ids}
    if any(k in ids and k not in named for k in keys):
        return lambda k: k if k in ids else names.get(k, k)
    return lambda k: names[k] if names.get(k) in ids else k


def conform_to(fig, nodes):
    """A worn item (``fig``) in the bone ids of the figure it is worn on (``nodes``: that figure's node_library), in
    place: its weight maps and its bones, so each of its vertex groups is a bone of the figure. By its own names a
    Genesis 8 garment's "lThighBend" was a bone of its own beside the figure's lThigh, which never moved it (a
    glove's forearm stayed behind the posed arm). Bones of its own (a skirt's, a cape's) keep their ids, parented on
    the figure's. -> the number of bones renamed."""
    from dataclasses import replace
    names, ids = bone_names(nodes)
    if not names:
        return 0
    to = bone_alias(names, ids, list(fig.weights) or [b.id for b in fig.bones])
    weights = {}
    for k, v in fig.weights.items():
        weights.setdefault(to(k), []).extend(v)                # (two names of one bone: both maps on it)
    for k, v in weights.items():
        if len(v) > len({i for i, _w in v}):
            acc = {}
            for i, w in v:
                acc[i] = acc.get(i, 0.0) + w
            weights[k] = [[i, w] for i, w in acc.items()]
    fig.weights = weights
    renamed = sum(1 for b in fig.bones if to(b.id) != b.id)
    fig.bones = [replace(b, id=to(b.id), parent=to(b.parent) if b.parent else None) for b in fig.bones]
    return renamed

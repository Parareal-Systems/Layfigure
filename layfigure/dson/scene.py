"""Parse user-facing .duf files (characters, scenes, wearables, shaping presets). No bpy."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from .library import Library, cache_root, channel_value, parse_url, read_head


@dataclass
class FigureInst:
    id: str
    label: str
    path: str                 # figure .dsf
    node_id: str | None
    geometry_id: str | None   # id inside the .dsf
    geometry_inst: str | None  # instance id used by materials in this scene
    conform_target: str | None  # instance id, "@selection", or None
    parent: str | None
    parent_bone: str | None = None  # "name://@selection/head:": a rigid piece riding on that bone of the figure
    follow: str | None = None  # the rigid follow node (SceneData.follows) it rides on, through its parent chain


@dataclass
class Follow:
    """A DAZ Rigid Follow Node: it moves as the polygons of another figure's mesh under ``vertices`` move, carrying
    the pieces parented to it (a belt buckle on a coat's belt tail, holsters on a gun belt)."""
    id: str                    # its scene instance id
    target: str | None         # the instance id of the figure it follows ("Follow Target")
    vertices: list             # the target mesh's reference vertices (DAZ order)
    vertex_count: int | None   # the target mesh's vertex count they index
    rotation_mode: str | None = None


@dataclass
class MaterialInst:
    name: str
    geometry_inst: str | None
    groups: list
    channels: dict            # channel id -> {"value": ..., "image": path or None}, and "layers" (its image_library
                              # entry) for a layered image, "partial" when the preset brings only some of them
    uv_set: str | None = None  # URL of the UV set these maps were painted for, if stated


@dataclass
class NodeXform:
    """Placement of one scene node, as stored in the .duf (DAZ space, cm and degrees)."""
    id: str
    parent: str | None
    path: str | None           # asset the node comes from, for its defaults
    node_id: str | None
    translation: dict          # axis -> value, only the axes the scene sets
    rotation: dict
    scale: dict
    general_scale: float | None
    # its own origin, when the scene moves it (a hair preset turning the hair about the crown, not the .dsf's
    # origin at the hips: rotated about the wrong point the hair floated 15 cm beside the head)
    center: dict = field(default_factory=dict)


@dataclass
class SceneData:
    path: str
    type: str
    nodes: dict = field(default_factory=dict)          # node id -> NodeXform, every scene node
    figures: list = field(default_factory=list)
    bone_channels: dict = field(default_factory=dict)  # (bone, "rotation/x") -> value, from pose presets
    morph_values: dict = field(default_factory=dict)   # instance id (or "@selection") -> {morph id: value}
    materials: list = field(default_factory=list)
    follows: dict = field(default_factory=dict)        # instance id -> Follow, the rigid follow nodes


_BONE_CHANNEL = re.compile(r".*/([^/:#?]+):\?(rotation|translation)/([xyz])/value$")
_TYPE_RE = re.compile(r'"asset_info"\s*:\s*\{.*?"type"\s*:\s*"([^"]+)"', re.S)


def asset_type(real_path: str) -> str:
    m = _TYPE_RE.search(read_head(real_path))
    return m.group(1) if m else ""


_log = logging.getLogger(__name__)
_warned: set = set()


OVER, PLUS, MULTIPLY = "over", "plus", "multiply"
_OPERATIONS = {"blend_source_over": OVER, "alpha_blend": OVER, "blend_plus": PLUS, "add": PLUS,
               "multiply": MULTIPLY, "blend_multiply": MULTIPLY}


def _layered_image(lib, entry):
    """An image_library entry -> one image path. A single map is that file; several (a layered image: eyes = sclera
    with the iris laid over it, a face with makeup) are composited in order into a cached PNG, as DAZ's Layered Image
    Editor does: image layers and colour layers (a colour fill, makeup and lipstick), each through its mask and at its
    opacity, laid over the layers below, added to them or multiplied with them, a layer given an offset placed there
    at its own size (a decal), one that has another shape than the map placed at the top left (_parts), and mirrored
    when it says so. OpenImageIO reads and writes the images (official Blender
    ships it), else Pillow; with neither the first layer is kept and a warning logged."""
    import hashlib
    import json
    import os
    maps = [m for m in entry.get("map") or () if m.get("active", True) and (m.get("url") or m.get("color"))]
    if not any(m.get("url") for m in maps):
        return None

    def real(url):
        return lib.resolve(_url_path(url)) if url else None

    paths = [_url_path(m["url"]) for m in maps if m.get("url")]
    if len(maps) == 1:
        return paths[0]
    layers = []
    for m in maps:
        mask = m.get("mask") if isinstance(m.get("mask"), dict) and m["mask"].get("active", True) else None
        layers.append({"real": real(m.get("url")), "url": m.get("url"), "mask": real((mask or {}).get("url")),
                       "operation": _OPERATIONS.get(m.get("operation", ""), OVER),
                       "opacity": float(m.get("transparency", 1.0)),
                       "color": [float(x) for x in (m.get("color") or (1, 1, 1))[:3]],
                       "offset": (int(m.get("xoffset") or 0), int(m.get("yoffset") or 0)),
                       "mirror": (bool(m.get("xmirror")), bool(m.get("ymirror")))})
    if any(x["url"] and not x["real"] for x in layers):
        return next((lib.resolve(p) and p for p in paths if lib.resolve(p)), None)
    cache = cache_root()
    size = _parts(entry, layers)
    key = hashlib.sha1(json.dumps([{k: v for k, v in x.items() if k != "url"} for x in layers] + ([size] if size else []),
                                  sort_keys=True).encode()).hexdigest()[:16]
    out = os.path.join(cache, "layered", f"{key}.png")
    if os.path.isfile(out):
        return out
    io = _image_io()
    if io is None:
        if key not in _warned:
            _warned.add(key)
            _log.warning("layered image %r: no OpenImageIO or Pillow in this Python, only its first layer "
                         "is used (%d dropped)", entry.get("id"), len(maps) - 1)
        return paths[0]
    tmp = f"{out[:-4]}.{os.getpid()}.tmp.png"   # renamed when whole: a failed write never becomes the cache
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        _composite(layers, tmp, *io, size=size)
        os.replace(tmp, out)
    except Exception as e:  # noqa: BLE001 - a layer that will not read leaves the first layer, as before
        if key not in _warned:
            _warned.add(key)
            _log.warning("layered image %r: %s; only its first layer is used", entry.get("id"), e)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return paths[0]
    return out


def _parts(entry, layers):
    """Marks the layers that cover only a part of the map ("part"): their picture has another shape than the map, and
    no offset. Genesis 9 irises are 4096 x 2048 for the upper half of a 4096 x 4096 map: stretched over all of it they
    miss the pupil. One of the same shape is only a smaller picture of the whole map. Returns the map's [width, height]
    when there is such a layer, else None."""
    wide, high = (int(n) for n in (entry.get("map_size") or (0, 0)))
    if wide < 1 or high < 1:
        return None
    for x in layers:
        if x["real"] and x["offset"] == (0, 0):
            w, h = _image_size(x["real"]) or (wide, high)
            if w * high != h * wide and w <= wide and h <= high:
                x["part"] = True
    return [wide, high] if any(x.get("part") for x in layers) else None


# The layers of a Genesis 9 eye, bottom first, as the maps with all of them have them
_LAYER_ORDER = ("Base", "Sclera", "Iris")


def _on_plain_colour(entry):
    """Whether the lowest layer of a layered image is only a colour, to be covered by the others."""
    lowest = next((m for m in entry.get("map") or () if m.get("active", True)), {})
    return bool(lowest.get("color")) and not lowest.get("url") and not lowest.get("mask")


def keep_layers(lib, channels, before):
    """The channels of a preset, for a surface whose maps have the layers ``before`` ({channel id: "layers"}).

    Genesis 9 sclera and iris presets are layered images with only their own layer on a plain colour, and swap that
    layer in the eye's map. So the layers of other labels stay: an iris put on after a sclera keeps it, and the other
    way round. Any other preset, and any other map under it, replaces the map as a whole."""
    out = dict(channels)
    for name, slot in channels.items():
        old, new = before.get(name), slot.get("layers")
        if not slot.get("partial") or not old or not _on_plain_colour(old):
            continue
        labels = {m.get("label") for m in new["map"]}
        kept = [m for m in old["map"] if m.get("label") not in labels]
        if kept:
            entry = dict(new, map=sorted([*new["map"], *kept], key=lambda m: _LAYER_ORDER.index(m.get("label"))
                                         if m.get("label") in _LAYER_ORDER else len(_LAYER_ORDER)))
            path = _layered_image(lib, entry)
            if path:
                out[name] = dict(slot, image=path, layers=entry)
    return out


def _image_size(path):
    """(width, height) from the head of an image file, or None."""
    try:
        try:
            import OpenImageIO as oiio
        except ImportError:
            from PIL import Image
            with Image.open(path) as im:
                return im.size
        inp = oiio.ImageInput.open(path)
        if inp is None:
            oiio.geterror()                                     # (read, or it is printed at exit)
            return None
        spec = inp.spec()
        inp.close()
        return spec.width, spec.height
    except (ImportError, OSError):
        return None


def _url_path(url):
    from urllib.parse import unquote
    return unquote(parse_url(url).path)


def _image_io():
    """(read, write): OpenImageIO's, else Pillow's, else None. Official Blender bundles OpenImageIO but not Pillow;
    distro Blenders on the system Python may have either. read(path) -> straight-alpha float32 (rows, columns, 4),
    top row first; write(path, uint8 (rows, columns, 4))."""
    try:
        import OpenImageIO  # noqa: F401
        return _read_oiio, _write_oiio
    except ImportError:
        pass
    try:
        from PIL import Image  # noqa: F401
        return _read_pil, _write_pil
    except ImportError:
        return None


def _read_oiio(path):
    import OpenImageIO as oiio
    from OpenImageIO import ImageBufAlgo as iba
    # straight alpha as stored, in float: OIIO's default read premultiplies a PNG in its own 8 bits, up to 127
    # levels off in the colour of an iris PNG's faint edges
    config = oiio.ImageSpec()
    config.attribute("oiio:UnassociatedAlpha", 1)
    buf = oiio.ImageBuf(path, 0, 0, config)
    if not buf.read(subimage=0, miplevel=0, force=True, convert=oiio.FLOAT):
        raise OSError((buf.geterror() or oiio.geterror() or path).strip().splitlines()[0])
    spec = buf.spec()
    rgb = (0, 0, 0) if spec.nchannels < 3 else (0, 1, 2)       # grey -> RGB, like Pillow's convert
    alpha = spec.alpha_channel if spec.alpha_channel >= 0 else 1.0  # no alpha: opaque
    buf = iba.channels(buf, rgb + (alpha,), ("R", "G", "B", "A"))
    return buf.get_pixels(oiio.FLOAT)


def _write_oiio(path, pixels):
    import OpenImageIO as oiio
    h, w = pixels.shape[:2]
    spec = oiio.ImageSpec(w, h, 4, oiio.UINT8)     # a plain RGBA PNG, none of the sources' metadata
    spec.attribute("oiio:UnassociatedAlpha", 1)
    o = oiio.ImageOutput.create(path)
    if o is None:
        raise OSError(f"{path}: {oiio.geterror()}")
    ok = o.open(path, spec) and o.write_image(pixels)
    err = o.geterror()
    o.close()
    if not ok:
        raise OSError(f"{path}: {err}")


def _read_pil(path):
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGBA"), dtype=np.float32) / 255.0


def _write_pil(path, pixels):
    from PIL import Image
    Image.fromarray(pixels, "RGBA").save(path)


def _composite(layers, out, read, write, size=None):
    """The layers (dicts from _layered_image), first at the bottom, composited into the PNG ``out``. In premultiplied
    float, as DAZ's (Qt's) composition modes: over (source over), plus (added, clipped) and multiply. The picture's
    size is ``size`` ([width, height], given when a layer covers only a part of it), else its first image layer's; a
    layer of another size is stretched to it (Lanczos, as Pillow) unless it gives an offset (a decal) or is such a
    part: then it is placed there at its own size, top left first. On the library's 163 plain layered
    images this differs from the Pillow 8-bit result of before by at most 3 levels."""
    import numpy as np
    first = next(x for x in layers if x["real"])
    base_straight = read(first["real"])
    w, h = size or base_straight.shape[1::-1]
    canvas = np.zeros((h, w, 4), np.float32)

    def luminance(path, shape):
        m = read(path)
        if m.shape[:2] != shape:
            m = _lanczos_resize(_premultiply(m), shape[1], shape[0])
        return (m[..., :3].mean(axis=2) * m[..., 3]).astype(np.float32)

    for x in layers:
        if x["real"]:
            px = base_straight.copy() if x is first else read(x["real"])
        else:                                       # a colour layer: the colour everywhere its mask lets it
            px = np.empty((h, w, 4), np.float32)
            px[..., :3] = x["color"]
            px[..., 3] = 1.0
        if x["mirror"][0]:
            px = px[:, ::-1]
        if x["mirror"][1]:
            px = px[::-1]
        px = _premultiply(px)
        placed = x["offset"] != (0, 0) or x.get("part", False)
        if not placed and px.shape[:2] != (h, w):
            # (not iba.resize: enlarging, its Lanczos weights differ from Pillow's - a 1157 x 608 layer stretched to
            # 4096 came out up to 24 levels off, against 3 for this; shrinking they agree)
            px = _lanczos_resize(px, w, h)
        scale = np.float32(x["opacity"])
        if x["mask"]:
            scale = luminance(x["mask"], px.shape[:2])[..., None] * scale
        if not (isinstance(scale, np.float32) and scale == 1.0):
            px *= scale                             # premultiplied: scales the alpha and what it covers
        # where the layer lands on the picture (clipped to it)
        x0, y0 = x["offset"] if placed else (0, 0)
        x1, y1 = min(w, x0 + px.shape[1]), min(h, y0 + px.shape[0])
        sx, sy = max(0, -x0), max(0, -y0)
        x0, y0 = max(0, x0), max(0, y0)
        if x1 <= x0 or y1 <= y0:
            continue
        src = px[sy:sy + (y1 - y0), sx:sx + (x1 - x0)]
        dst = canvas[y0:y1, x0:x1]
        sa, da = src[..., 3:], dst[..., 3:]
        if x["operation"] == PLUS:
            np.minimum(dst + src, 1.0, out=dst)
        elif x["operation"] == MULTIPLY:
            dst[...] = src * dst + src * (1.0 - da) + dst * (1.0 - sa)
        else:
            dst *= 1.0 - sa
            dst += src
        del px, src
    alpha = canvas[..., 3:]
    rgb = np.divide(canvas[..., :3], alpha, out=np.zeros_like(canvas[..., :3]), where=alpha > 0)
    pixels = np.empty((h, w, 4), np.uint8)
    pixels[..., :3] = np.clip(rgb * 255.0 + 0.5, 0, 255)
    pixels[..., 3] = np.clip(alpha[..., 0] * 255.0 + 0.5, 0, 255)
    clear = pixels[..., 3] == 0
    if clear.any() and base_straight.shape[:2] == (h, w):
        # where nothing covers a transparent base Pillow keeps the base's colour, premultiplying loses it: a decal
        # atlas (99.6 % transparent, colour kept under it) came out black there
        pixels[clear, :3] = np.clip(base_straight[clear, :3] * 255.0 + 0.5, 0, 255)
    write(out, pixels)


def _premultiply(px):
    px[..., :3] *= px[..., 3:]
    return px


def _lanczos_resize(px, w, h):
    """A premultiplied (rows, columns, 4) float array resampled to h x w as Pillow's LANCZOS does:
    3 lobes, widened by the factor when shrinking, cut at the edges and renormalised, then clipped
    as Pillow's 8 bits are (colour within 0 and its alpha)."""
    import numpy as np
    for axis, size in ((1, w), (0, h)):            # columns first, as Pillow
        n = px.shape[axis]
        if n == size:
            continue
        scale = n / size
        support = 3.0 * max(scale, 1.0)
        centre = (np.arange(size) + 0.5) * scale
        lo = np.maximum((centre - support + 0.5).astype(int), 0)
        hi = np.minimum((centre + support + 0.5).astype(int), n)
        idx = lo[:, None] + np.arange(int(np.ceil(support)) * 2 + 1)
        x = (idx + 0.5 - centre[:, None]) / max(scale, 1.0)
        wt = np.where((idx < hi[:, None]) & (x >= -3.0) & (x < 3.0), np.sinc(x) * np.sinc(x / 3.0), 0.0)
        wt = (wt / wt.sum(1, keepdims=True)).astype(np.float32)
        idx = np.minimum(idx, n - 1)
        shape = (-1, 1, 1) if axis == 0 else (1, -1, 1)
        out = None
        for j in range(idx.shape[1]):              # one tap at a time: no (size x n) matrix
            part = np.take(px, idx[:, j], axis=axis)
            part *= wt[:, j].reshape(shape)
            if out is None:
                out = part
            else:
                out += part
        px = np.clip(out, 0.0, 1.0, out=out)       # each pass, as Pillow's 8 bits: else up to 31 levels off
    np.minimum(px[..., :3], px[..., 3:], out=px[..., :3])
    return np.ascontiguousarray(px, dtype=np.float32)


def _channels(mat, images=None, explicit=True) -> dict:
    """{channel id: {"value", "image", "set"}}; "set": the value is given here - a current value in a material of the
    scene, as opposed to a library material's default or the bare default a scene material's stub channel repeats
    (PBR texture-only presets), which a preset swapping only a texture leaves as DAZ had it."""
    out = {}

    def put(ch):
        if not isinstance(ch, dict) or "id" not in ch:
            return
        img = ch.get("image_file")
        path = parse_url(img).path if img else None
        ref = ch.get("image")
        if path is None and isinstance(ref, str) and ref.startswith("#") and images:
            from urllib.parse import unquote
            path = images.get(unquote(ref[1:]))        # a layered image in the file's image_library
        out[ch["id"]] = {"value": channel_value(ch, None), "image": path, "set": explicit and "current_value" in ch}

    for key, val in mat.items():
        if isinstance(val, dict) and isinstance(val.get("channel"), dict):
            put(val["channel"])
    for extra in mat.get("extra") or ():
        for c in extra.get("channels") or ():
            put(c.get("channel"))
    return out


def _axes(channels) -> dict:
    out = {}
    for c in channels or ():
        if isinstance(c, dict) and c.get("id") in ("x", "y", "z"):
            v = channel_value(c, None)
            if isinstance(v, (int, float)):
                out[c["id"]] = float(v)
    return out


def _bone(ref: str | None):
    """The bone of a "name://@selection/<bone>:" parent (hair and props pinned to the head, a scabbard to the chest)."""
    if not ref or "@selection/" not in ref:
        return None
    from urllib.parse import unquote
    return unquote(ref.split("@selection/", 1)[1].split(":", 1)[0].split("?", 1)[0]) or None


def _target(ref: str | None):
    if not ref:
        return None
    if "@selection" in ref:
        return "@selection"
    return parse_url(ref).id


RIGID_FOLLOW = "studio/node/rigid_follow"


def _follows(lib, doc, path, scene, out):
    """out.follows from the scene's rigid follow nodes, and each figure's ``follow``: the first of them up its parent
    chain. The scene node says what it follows (its "Follow Target" channel); its library node holds the reference
    vertices (rigidity_group)."""
    for n in scene.get("nodes") or ():
        extra = n.get("extra") or ()
        if not n.get("id") or not any(isinstance(e, dict) and e.get("type") == RIGID_FOLLOW for e in extra):
            continue
        target = None
        for e in extra:
            for c in (e.get("channels") or ()) if isinstance(e, dict) else ():
                ch = c.get("channel") or {}
                if ch.get("id") == "Follow Target" and ch.get("node"):
                    target = _target(ch["node"])
        ref = parse_url(n["url"]) if n.get("url") else None
        group, count, mode = {}, None, None
        try:
            src = doc if ref is None or not ref.path or ref.path == path else lib.load(ref.path)
        except (FileNotFoundError, ValueError):
            src = {}
        lib_node = next((x for x in src.get("node_library") or () if ref is not None and x.get("id") == ref.id), {})
        for e in lib_node.get("extra") or ():
            if isinstance(e, dict) and e.get("type") == RIGID_FOLLOW:
                group, count = e.get("rigidity_group") or {}, e.get("vertex_count")
                mode = group.get("rotation_mode")
        verts = [int(v) for v in ((group.get("reference_vertices") or {}).get("values") or ())]
        out.follows[n["id"]] = Follow(id=n["id"], target=target or _target(n.get("parent")), vertices=verts,
                                      vertex_count=int(count) if count is not None else None, rotation_mode=mode)
    if not out.follows:
        return
    for f in out.figures:
        p, seen = f.parent, set()
        while p and p not in seen and p != "@selection":
            if p in out.follows:
                f.follow = p
                break
            seen.add(p)
            p = out.nodes[p].parent if p in out.nodes else None


def find_figure(figures, path, geometry_id=None):
    """The scene figure (FigureInst) a built piece came from: its file and its geometry. A .duf can hold several
    garments with their geometry in it (a full outfit: five, all with the .duf as their path): by path alone
    every one of them was the first, the coat. The geometry decides when it is known; else the path."""
    want = (path or "").lower()
    same = [f for f in figures if f.path.lower() == want]
    if geometry_id:
        hit = next((f for f in same if f.geometry_id == geometry_id), None)
        if hit is not None:
            return hit
    return same[0] if same else None


def parse_scene(lib: Library, path: str) -> SceneData:
    doc = lib.load(path)
    out = SceneData(path=path, type=(doc.get("asset_info") or {}).get("type", ""))
    scene = doc.get("scene") or {}

    node_geo = {}
    for n in scene.get("nodes") or ():
        geoms = n.get("geometries")
        if geoms:
            node_geo[n.get("id")] = geoms[0].get("id")
        if n.get("id") and not str(n.get("url", "")).startswith("name:"):
            nref = parse_url(n["url"]) if n.get("url") else None
            gs = n.get("general_scale")
            out.nodes[n["id"]] = NodeXform(
                id=n["id"], parent=_target(n.get("parent")),
                path=(nref.path or path) if nref else None, node_id=nref.id if nref else None,
                translation=_axes(n.get("translation")), rotation=_axes(n.get("rotation")),
                scale=_axes(n.get("scale")),
                general_scale=float(channel_value(gs, 1.0)) if isinstance(gs, dict) else None,
                center=_axes(n.get("center_point")))
        # "name://@selection..." nodes only address existing figures (material/pose presets).
        if not geoms or not n.get("url") or n["url"].startswith("name:"):
            continue
        ref = parse_url(n["url"])
        gref = parse_url(geoms[0].get("url", ""))
        out.figures.append(FigureInst(
            id=n["id"], label=n.get("label") or n.get("name") or n["id"],
            # "#id" with no file: the node is in this file's own libraries (a wearable saved with its geometry)
            path=ref.path or path, node_id=ref.id,
            geometry_id=gref.id, geometry_inst=geoms[0].get("id"),
            conform_target=_target(n.get("conform_target")),
            parent=_target(n.get("parent")), parent_bone=_bone(n.get("parent"))))

    _follows(lib, doc, path, scene, out)

    for m in scene.get("modifiers") or ():
        ch = m.get("channel")
        if not ch or not m.get("url"):
            continue
        ref = parse_url(m["url"])
        if not ref.id or ref.id == "SkinBinding":
            continue
        owner = _target(m.get("parent")) or "@selection"
        v = channel_value(ch, 0.0)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue            # a file / string / list channel (e.g. a script path in a saved scene), not a dial
        out.morph_values.setdefault(owner, {})[ref.id] = float(v or 0.0)

    # Dials may be addressed to a figure's geometry instance ("#Genesis9-1") rather than its node ("#Genesis9"),
    # as some saved characters do: they belong to that figure.
    for f in out.figures:
        if f.geometry_inst and f.geometry_inst != f.id and f.geometry_inst in out.morph_values:
            moved = out.morph_values.pop(f.geometry_inst)
            out.morph_values.setdefault(f.id, {}).update({k: v for k, v in moved.items()
                                                          if k not in out.morph_values[f.id]})

    # Pose presets store bone channels as single-key animations:
    #   name://@selection/<bone>:?rotation/x/value
    for a in scene.get("animations") or ():
        m = _BONE_CHANNEL.match(a.get("url", ""))
        keys = a.get("keys") or ()
        if m and keys and len(keys[0]) > 1 and isinstance(keys[0][1], (int, float)):
            from urllib.parse import unquote as _uq
            out.bone_channels[(_uq(m.group(1)), f"{m.group(2)}/{m.group(3)}")] = float(keys[0][1])

    # Presets store slider values as single-key "animations":
    #   name://@selection#<morph id>:?value/value
    for a in scene.get("animations") or ():
        url, keys = a.get("url", ""), a.get("keys") or ()
        if "#" not in url or not keys or not url.endswith("?value/value"):
            continue
        frag = url.split("#", 1)[1].rsplit("?", 1)[0].rstrip(":")
        value = keys[0][1] if len(keys[0]) > 1 else 0.0
        if frag and isinstance(value, (int, float)):
            from urllib.parse import unquote
            out.morph_values.setdefault("@selection", {})[unquote(frag)] = float(value)

    lib_mats = {m["id"]: m for m in doc.get("material_library") or () if "id" in m}
    images = {}
    for entry in doc.get("image_library") or ():
        if entry.get("id"):
            try:
                images[entry["id"]] = _layered_image(lib, entry)
            except Exception:  # noqa: BLE001 - a broken image entry must not stop the load
                images[entry["id"]] = None
    for m in scene.get("materials") or ():
        channels = {}
        base = None
        ref = parse_url(m.get("url", "")) if m.get("url") else None
        if ref and ref.id:
            base = lib_mats.get(ref.id)
            if base is None and ref.path:
                try:
                    ext = lib.load(ref.path)
                    base = next((x for x in ext.get("material_library") or () if x.get("id") == ref.id), None)
                except (FileNotFoundError, ValueError):
                    base = None
            if base:
                channels.update(_channels(base, images, explicit=False))
        channels.update(_channels(m, images))
        uv_set = m.get("uv_set") or ((base or {}).get("uv_set") if ref and ref.id else None)
        groups = m.get("groups") or []
        out.materials.append(MaterialInst(
            name=groups[0] if groups else m.get("id", "Material"),
            geometry_inst=_target(m.get("geometry")), groups=groups, channels=channels,
            uv_set=uv_set if isinstance(uv_set, str) else None))

    # Material presets repeat (and sometimes only carry) channel values as animation keys:
    #   <node>#materials/<group>:?extra/studio_material_channels/channels/<channel>/<value|image_file>
    #   <node>#materials/<group>:?<channel>/image   = "#<image_library id>"
    from urllib.parse import unquote
    for a in scene.get("animations") or ():
        url, keys = a.get("url", ""), a.get("keys") or ()
        if "#materials/" not in url or "?" not in url or not keys or len(keys[0]) < 2:
            continue
        left, rest = url.split("#materials/", 1)
        group, _, prop = rest.partition("?")
        group = unquote(group.rstrip(":"))
        parts = prop.split("/")
        attr = parts[-1]
        if prop == "uv_set" and isinstance(keys[0][1], str):
            geo = None if "@selection" in left or not left else node_geo.get(unquote(left))
            for m in out.materials:
                if group in m.groups and (geo is None or m.geometry_inst in (None, geo)):
                    m.uv_set = keys[0][1]
            continue
        if attr not in ("value", "image_file", "image") or len(parts) < 2:
            continue
        chan = unquote(parts[-2])
        geo = None if "@selection" in left or not left else node_geo.get(unquote(left))
        value = keys[0][1]
        for m in out.materials:
            if group in m.groups and (geo is None or m.geometry_inst in (None, geo)):
                slot = m.channels.setdefault(chan, {"value": None, "image": None, "set": False})
                if attr == "value":
                    slot["value"] = value
                    slot["set"] = True
                elif attr == "image" and isinstance(value, str) and value.startswith("#"):
                    # a (layered) image of this file's image_library, e.g. eyes: iris over sclera
                    hit = images.get(unquote(value[1:]))
                    if hit:
                        slot["image"] = hit
                elif isinstance(value, str) and value:
                    slot["image"] = parse_url(value).path

    layered = {images[e["id"]]: {"map_size": e.get("map_size"), "map": e["map"]} for e in doc.get("image_library") or ()
               if len(e.get("map") or ()) > 1 and images.get(e.get("id"))}
    for m in out.materials:
        for slot in m.channels.values():
            if slot["image"] in layered:
                slot["layers"] = layered[slot["image"]]
                slot["partial"] = out.type == "preset_layered_image" and _on_plain_colour(slot["layers"])
    return out

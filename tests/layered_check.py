"""Layered images (DAZ's Layered Image Editor): layers that cover a part of the map and presets that swap only their
own layers, on a made-up library; colour layers through masks, multiply, mirrored layers and decals placed at an
offset, composited from a real library (no Blender needed; OpenImageIO or Pillow).

    LAYFIGURE_LIBRARY=/path/to/library python3 -I tests/layered_check.py
"""
import importlib.util
import json
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "layfigure", "dson")
spec = importlib.util.spec_from_file_location("lf_dson", os.path.join(PKG, "__init__.py"), submodule_search_locations=[PKG])
mod = importlib.util.module_from_spec(spec)
sys.modules["lf_dson"] = mod
spec.loader.exec_module(mod)
import lf_dson.library  # noqa: E402
import lf_dson.scene as sc  # noqa: E402

roots = [r for r in (os.environ.get("LAYFIGURE_LIBRARY") or "").split(os.pathsep) if r]
assert roots, "set LAYFIGURE_LIBRARY"
os.environ["LAYFIGURE_CACHE"] = tempfile.mkdtemp(prefix="lf-layered-")
lib = lf_dson.library.Library(roots)
io = sc._image_io()
assert io is not None, "neither OpenImageIO nor Pillow here"
read, write = io

# A made-up eye, 64 x 64: a grey sclera over all of the map, and a red iris in a 64 x 32 picture of its upper half
made = tempfile.mkdtemp(prefix="lf-layered-lib-")
sclera, iris = np.full((64, 64, 4), 255, np.uint8), np.zeros((32, 64, 4), np.uint8)
sclera[..., :3] = 128
iris[12:20, 28:36] = (255, 0, 0, 255)
write(os.path.join(made, "sclera.png"), sclera)
write(os.path.join(made, "iris.png"), iris)
BASE = {"label": "Base", "active": True, "color": [1, 1, 1]}
LAYERS = {"Sclera": {"label": "Sclera", "url": "/sclera.png", "color": [0, 0, 0]},
          "Iris": {"label": "Iris", "url": "/iris.png", "color": [0, 0, 0]}}


def preset(name, labels, kind="preset_layered_image", base=BASE):
    doc = {"asset_info": {"type": kind},
           "image_library": [{"id": "Eye Color-1", "map_size": [64, 64], "map": [base] + [LAYERS[x] for x in labels]}],
           "scene": {"materials": [{"id": "Eye Left-1", "groups": ["Eye Left"]}],
                     "animations": [{"url": "name://@selection#materials/Eye%20Left:?diffuse/image",
                                     "keys": [[0, "#Eye%20Color-1"]]}]}}
    with open(os.path.join(made, name), "w") as f:
        json.dump(doc, f)
    return "/" + name


def put_on(*presets):
    """The map after these presets, one after the other: (its size, the middle of the iris, beside it, below it)."""
    before = {}
    for rel in presets:
        channels = sc.keep_layers(small, sc.parse_scene(small, rel).materials[0].channels, before)
        before = {k: v["layers"] for k, v in channels.items() if v.get("layers")}
    px = read(channels["diffuse"]["image"])
    return px.shape[:2], *(tuple(int(round(float(c) * 255)) for c in px[y, x, :3]) for y, x in ((16, 32), (16, 4), (48, 32)))


RED, GREY, WHITE = (255, 0, 0), (128, 128, 128), (255, 255, 255)
i, s, both = preset("iris.duf", ["Iris"]), preset("sclera.duf", ["Sclera"]), preset("both.duf", ["Sclera", "Iris"], "character")
whole = preset("whole.duf", ["Iris"], "preset_material")
painted = preset("painted.duf", ["Iris"], base=dict(LAYERS["Sclera"], label="Face"))
small = lf_dson.library.Library([made])
assert put_on(both) == ((64, 64), RED, GREY, GREY), put_on(both)    # the iris at its own size in the upper half
assert put_on(i) == ((64, 64), RED, WHITE, WHITE), put_on(i)        # also when it is the only picture
assert put_on(s, i) == put_on(i, s) == put_on(both), (put_on(s, i), put_on(i, s))
assert put_on(both, i) == put_on(both, s) == put_on(both)
# any other preset, or one with a picture at the bottom, replaces the whole map
assert put_on(s, whole) == put_on(i), put_on(s, whole)
assert put_on(painted, s) == ((64, 64), GREY, GREY, GREY), put_on(painted, s)
print("PARTS: an iris in the upper half of the map, and presets that keep the other layers")


def entry(rel, image_id):
    try:
        doc = lib.load(rel)
    except FileNotFoundError:
        return None
    return next((e for e in doc.get("image_library") or () if e.get("id") == image_id), None)


def first_layer(e):
    return read(lib.resolve(sc._url_path(e["map"][0]["url"])))


checked = 1
# a decal at an offset: placed at its own size there, the rest of the map as the base layer
e = entry("/People/Genesis 2 Male/Materials/Phillip Face 03.duf", "M5PhillipFace03B-2")
if e:
    out, base = read(sc._layered_image(lib, e)), first_layer(e)
    decal = read(lib.resolve(sc._url_path(e["map"][1]["url"])))
    x0, y0 = e["map"][1]["xoffset"], e["map"][1]["yoffset"]
    changed = np.abs(out[..., :3] - base[..., :3]).max(axis=2) > 2 / 255
    ys, xs = np.nonzero(changed)
    print(f"DECAL {decal.shape[1]}x{decal.shape[0]} at ({x0}, {y0}): changed pixels within x {xs.min()}..{xs.max()}, "
          f"y {ys.min()}..{ys.max()}")
    assert xs.min() >= x0 and ys.min() >= y0 and xs.max() < x0 + decal.shape[1] and ys.max() < y0 + decal.shape[0]
    checked += 1
# colour layers through masks (eyebrows, eyeliner): they change the face
e = entry("/People/Genesis 9 Toon/Genesis 9 Base Anime Feminine.duf", "AnimeBase9_Head_D_1001 35")
if e:
    colour = [m for m in e["map"] if not m.get("url")]
    out, base = read(sc._layered_image(lib, e)), first_layer(e)
    diff = np.abs(out[..., :3] - base[..., :3]).max(axis=2)
    print(f"COLOUR LAYERS {len(colour)} of {len(e['map'])}: {np.mean(diff > 2 / 255) * 100:.2f}% of the map changed")
    assert colour and np.mean(diff > 2 / 255) > 0.001
    checked += 1
# multiply: never lighter than the base under it
e = entry("/People/Genesis 9/Characters/Khaoklong/Rosie G9/Materials/MAKE UP/Blush/Blush 01.duf",
          "G9Feminine01_Head_D_1001 2")
if e:
    out, base = read(sc._layered_image(lib, e)), first_layer(e)
    lighter = (out[..., :3] - base[..., :3]).max()
    darker = (base[..., :3] - out[..., :3]).max()
    print(f"MULTIPLY: darkest change {darker:.3f}, lightest {lighter:.4f}")
    assert darker > 0.02 and lighter < 2 / 255
    checked += 1
# a mirrored layer: the result is the composite of the flipped layer
e = entry("/People/Genesis 8 Female/Characters/BG3D/BG3D June G8/MATS/ADD-LAST LAYERED MATS/Freckles.duf",
          "G8 Face_FrekLight")
if e:
    flipped = dict(e, map=[dict(m, xmirror=False) for m in e["map"]])
    a, b = read(sc._layered_image(lib, e)), read(sc._layered_image(lib, flipped))
    print(f"MIRROR: {np.mean(np.abs(a - b).max(axis=2) > 2 / 255) * 100:.2f}% of the map differs from unmirrored")
    assert np.abs(a - b).max() > 2 / 255
    checked += 1
assert checked > 1, "none of the examples is in this library"
print(f"LAYERED OK ({checked} checks)")

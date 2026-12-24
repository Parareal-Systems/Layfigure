"""Shared helpers: library access, cache location, figure lookup."""
import os

import bpy

from ..dson.library import Library, cache_root

ROOT_PKG = __package__.rsplit(".", 1)[0]
SCALE = 0.01   # DAZ centimetres -> Blender metres

_library = None
_library_key = None


def prefs():
    addon = bpy.context.preferences.addons.get(ROOT_PKG)
    return addon.preferences if addon else None


def get_roots():
    roots = []
    p = prefs()
    if p:
        roots += [bpy.path.abspath(r.path) for r in p.roots if r.path]
    env = os.environ.get("LAYFIGURE_LIBRARY")
    if env:
        roots += env.split(os.pathsep)
    seen, out = set(), []
    for r in roots:
        r = os.path.abspath(os.path.expanduser(r))           # ("~/LayfigureLibrary" as typed, or from fish)
        if r not in seen and os.path.isdir(r):
            seen.add(r)
            out.append(r)
    return out


def get_library(refresh=False) -> Library:
    global _library, _library_key
    key = tuple(get_roots())
    if _library is None or key != _library_key or refresh:
        _library, _library_key = Library(key), key
    return _library


def cache_dir():
    d = cache_root()
    os.makedirs(d, exist_ok=True)
    return d


def d2b(v):
    """DAZ (Y up, cm) -> Blender (Z up, m)."""
    return (v[0] * SCALE, -v[2] * SCALE, v[1] * SCALE)


def figure_of(obj):
    """The figure armature an object belongs to (itself, its parent, or its armature modifier)."""
    seen = 0
    while obj is not None and seen < 4:
        if obj.type == "ARMATURE" and obj.layfigure.is_figure:
            return obj
        if obj.type == "MESH":
            for m in obj.modifiers:
                if m.type == "ARMATURE" and m.object and m.object.layfigure.is_figure:
                    return m.object
        obj, seen = obj.parent, seen + 1
    return None


def meshes_of(arm):
    return [c for c in arm.children if c.type == "MESH" and c.layfigure_mesh.figure_path]

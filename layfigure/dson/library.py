"""Content library access: case-insensitive paths, DSON (JSON / gzip JSON) loading, URL parsing.

Pure Python, no bpy. A library is one or more unpacked DAZ content roots
(directories containing ``data/``, ``People/``, ``Runtime/`` ...).
"""
from __future__ import annotations

import gzip
import json
import logging
import os
from collections import OrderedDict
from dataclasses import dataclass
from urllib.parse import unquote

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Ref:
    """A parsed DSON reference: ``[node:]/path/file.dsf#id?property``."""
    node: str | None
    path: str
    id: str | None
    prop: str | None


def parse_url(url: str) -> Ref:
    prop = frag = node = None
    if "?" in url:
        url, prop = url.split("?", 1)
    if "#" in url:
        url, frag = url.split("#", 1)
    if ":" in url:
        head, tail = url.split(":", 1)
        if "/" not in head:
            node, url = head, tail
    return Ref(unquote(node) if node else None, unquote(url),
               unquote(frag) if frag else None, prop)


def read_dson(path: str):
    """Load a DSON file. They are JSON, optionally gzip-compressed whatever the extension."""
    with open(path, "rb") as f:
        magic = f.read(2)
    opener = gzip.open if magic == b"\x1f\x8b" else open
    with opener(path, "rt", encoding="utf-8-sig") as f:
        return json.load(f)


def read_head(path: str, size: int = 4096) -> str:
    """First bytes of a DSON file as text, without parsing it (asset_info sits at the top)."""
    try:
        with open(path, "rb") as f:
            magic = f.read(2)
        opener = gzip.open if magic == b"\x1f\x8b" else open
        with opener(path, "rb") as f:
            return f.read(size).decode("utf-8", "replace")
    except (OSError, EOFError):
        return ""


def _key(path: str) -> str:
    """A path as the file system sees it: links resolved, case folded where the system ignores case."""
    return os.path.normcase(os.path.realpath(path))


def _in_home(path: str) -> bool:
    home = os.path.expanduser("~")
    if not home or home == "~":
        return False
    return _under(_key(path), _key(home))


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(os.path.join(root, ""))


class Library:
    def __init__(self, roots):
        # Libraries in the home folder first (otherwise in the order given): when two libraries hold the same file,
        # the one at home is the one listed and loaded. ("~/..." is expanded; the same folder given twice, also by
        # another spelling or through a link, is kept once.)
        found, seen = [], set()
        for r in roots:
            r = os.path.abspath(os.path.expanduser(r)) if r else ""
            if r and os.path.isdir(r) and _key(r) not in seen:
                seen.add(_key(r))
                found.append(r)
        self.roots = sorted(found, key=lambda r: not _in_home(r))
        self._ls: dict[str, dict[str, list[str]]] = {}
        self._json: OrderedDict[str, object] = OrderedDict()

    # -- case-insensitive resolution -------------------------------------------------
    def _list(self, d: str):
        m = self._ls.get(d)
        if m is None:
            m = {}
            try:
                for n in os.listdir(d):
                    m.setdefault(n.lower(), []).append(n)
            except OSError:
                pass
            self._ls[d] = m
        return m

    def resolve_all(self, rel: str) -> list[str]:
        """Every real path matching ``rel`` case-insensitively, across all roots, the preferred library's first.

        Several results are normal: libraries often hold ``data/DAZ 3D`` next to ``data/Daz 3D``, and the same
        product can be installed in two libraries.
        """
        parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
        cur = list(self.roots)
        for p in parts:
            key = p.lower()
            cur = [os.path.join(d, n) for d in cur for n in self._list(d).get(key, ())]
            if not cur:
                break
        return cur

    def resolve(self, rel: str) -> str | None:
        # DSON paths start with "/" too, so only treat a path as a real one if it is inside a root.
        if any(rel.startswith(os.path.join(r, "")) for r in self.roots) and os.path.exists(rel):
            return rel
        hits = self.resolve_all(rel)
        return hits[0] if hits else None

    def relpath(self, real: str) -> str:
        """Library-relative path (leading slash, forward slashes) for a real file."""
        real = os.path.abspath(real)
        # The longest root wins: a library may hold another root (e.g. LayfigureLibrary/dependencies).
        for r in sorted(self.roots, key=len, reverse=True):
            if real.startswith(os.path.join(r, "")):            # (a drive's root, "E:\\", ends in a separator)
                return "/" + os.path.relpath(real, r).replace(os.sep, "/")
        return real

    def walk(self, reldir: str, suffixes=(".dsf",)):
        """Yield ``(rel, real)`` for files under ``reldir`` in all roots and case variants.

        ``rel`` keeps the on-disk spelling; duplicates differing only by case are yielded once.
        """
        seen = set()
        for top in self.resolve_all(reldir):
            for d, _dirs, files in os.walk(top):
                for n in files:
                    if n.lower().endswith(suffixes):
                        real = os.path.join(d, n)
                        rel = self.relpath(real)
                        if rel.lower() not in seen:
                            seen.add(rel.lower())
                            yield rel, real

    # -- loading ---------------------------------------------------------------------
    def load(self, rel: str, cache: int = 6):
        real = self.resolve(rel) if rel and rel.strip("/") else None
        if real is None or not os.path.isfile(real):
            raise FileNotFoundError(f"not in library: {rel!r}")
        hit = self._json.get(real)
        if hit is not None:
            self._json.move_to_end(real)
            return hit
        data = read_dson(real)
        self._json[real] = data
        while len(self._json) > cache:
            self._json.popitem(last=False)
        return data

    def invalidate(self):
        self._ls.clear()
        self._json.clear()


def cache_root() -> str:
    """Where Layfigure keeps its caches (not created here): LAYFIGURE_CACHE, then
    $XDG_CACHE_HOME/layfigure, then ~/.cache/layfigure."""
    d = os.environ.get("LAYFIGURE_CACHE")
    if d:
        return d
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "layfigure")


def write_cache(path, data):
    """Keep ``data`` as JSON for later sessions. It is written under a name of this process's own and renamed when
    whole, so sessions that fill the same cache at once don't take each other's file away. Whoever calls has the data
    already: a cache that can't be written (disk full, folder read-only, the file open elsewhere on Windows) is logged,
    never an error."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        if parent := os.path.dirname(path):
            os.makedirs(parent, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError as e:
        _log.warning("cache %s not written: %s", path, e)
        try:
            os.remove(tmp)
        except OSError:
            pass


def channel_value(ch, default=0.0):
    """Current value of a DSON channel dict."""
    if not isinstance(ch, dict):
        return default
    v = ch.get("current_value", ch.get("value", default))
    return default if v is None else v


def vec3(channels, default=(0.0, 0.0, 0.0)):
    """DSON stores vectors as a list of x/y/z channel dicts."""
    out = list(default)
    for c in channels or ():
        i = "xyz".find(str(c.get("id", "")))
        if i >= 0:
            out[i] = float(channel_value(c, default[i]))
    return out

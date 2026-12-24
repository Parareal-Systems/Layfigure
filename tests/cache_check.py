"""The morph index's cache when several sessions fill it at once, and when it can't be written: every session gets its
index. A made-up library; needs neither Blender nor content.

    python3 -I tests/cache_check.py
"""
import importlib.util
import json
import logging
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "layfigure", "dson")
spec = importlib.util.spec_from_file_location("lf_dson", os.path.join(PKG, "__init__.py"), submodule_search_locations=[PKG])
mod = importlib.util.module_from_spec(spec)
sys.modules["lf_dson"] = mod
spec.loader.exec_module(mod)
import lf_dson.library  # noqa: E402
import lf_dson.morphs  # noqa: E402

MORPHS, COUNT = "/data/Made Up/Figure/Morphs", 40


def index(root, cache):
    return lf_dson.morphs.build_index(lf_dson.library.Library([root]), MORPHS, cache)


if len(sys.argv) > 1:                                    # another session, started below
    assert len(index(*sys.argv[1:])["entries"]) == COUNT
    sys.exit(0)

logging.disable(logging.WARNING)                         # the caches that can't be written are meant to fail
work = tempfile.mkdtemp(prefix="lf-cache-check-")
root = os.path.join(work, "library")
os.makedirs(root + MORPHS)
for i in range(COUNT):
    with open(f"{root}{MORPHS}/m{i}.dsf", "w", encoding="utf-8") as f:
        json.dump({"modifier_library": [{"id": f"m{i}", "channel": {"type": "float", "label": f"Morph {i}"}}]}, f)


def other_session(cache):
    return subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), root, cache])


def whole(cache):
    """The cache holds one finished index, and nothing half done."""
    names = os.listdir(cache)
    assert len(names) == 1 and names[0].endswith(".json"), names
    with open(os.path.join(cache, names[0]), encoding="utf-8") as f:
        assert len(json.load(f)["entries"]) == COUNT


# Another session does all of its work between this one's writing and its renaming: the worst moment, every time
cache, rename, met = os.path.join(work, "met"), os.replace, []


def late(a, b):
    if not met:
        met.append(other_session(cache).wait())
    rename(a, b)


os.replace = late
try:
    assert len(index(root, cache)["entries"]) == COUNT
finally:
    os.replace = rename
assert met == [0], "the other session failed"
whole(cache)
print("CACHE two sessions at the worst moment: both have the index")

# Many at once, as they come
cache = os.path.join(work, "many")
assert [s.wait() for s in [other_session(cache) for _ in range(6)]] == [0] * 6
whole(cache)
print("CACHE 6 sessions at once: all have the index")

# No place for it: a file is where the folder should be, and the renaming is refused, as Windows does with an open file
blocked = os.path.join(work, "blocked")
open(blocked, "w").close()
assert len(index(root, os.path.join(blocked, "cache"))["entries"]) == COUNT


def refused(a, b):
    raise PermissionError(13, "in use", b)


cache, os.replace = os.path.join(work, "refused"), refused
try:
    assert len(index(root, cache)["entries"]) == COUNT
finally:
    os.replace = rename
assert os.listdir(cache) == [], "a file that couldn't be renamed stays behind"
print("CACHE that can't be written: the index is there all the same")

# A path without a folder is a file in the current one
here = os.getcwd()
os.chdir(work)
try:
    lf_dson.library.write_cache("bare.json", {"entries": 1})
    with open("bare.json", encoding="utf-8") as f:
        assert json.load(f) == {"entries": 1}
finally:
    os.chdir(here)
print("CACHE in the current folder")
print("CACHE OK")

"""Libraries and preset lists: a file two libraries hold is listed once, from (and loaded from) the library in the
home folder; Shape Presets and Library Poses list what fits the selected figure.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/library_check.py
"""
import json
import os
import sys
import tempfile

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import content, match  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402
from layfigure.dson.library import Library  # noqa: E402

# -- duplicates across libraries ----------------------------------------------------------------------------------
tmp = tempfile.mkdtemp(prefix="lf-libs-")
home, elsewhere = os.path.join(tmp, "home"), os.path.join(tmp, "mnt")
REL = "People/Genesis 9/Clothing/Test/Test Shirt.duf"


def put(root, rel, ident, thumb=False):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"file_version": "0.6.0.0", "asset_info": {"id": "/" + rel, "type": "wearable"},
                   "scene": {"nodes": []}, "note": ident}, f)
    if thumb:
        open(path[:-4] + ".png", "wb").close()


put(os.path.join(home, "Lib"), REL, "home", thumb=True)
put(os.path.join(elsewhere, "Lib"), REL.replace("Test Shirt", "test shirt").lower(), "elsewhere")   # (any case)
put(os.path.join(elsewhere, "Lib"), "People/Genesis 9/Hair/Test/Test Hair.duf", "only elsewhere")
saved_home, saved_cache = os.environ.get("HOME"), os.environ.get("LAYFIGURE_CACHE")
os.environ["HOME"] = home
os.environ["LAYFIGURE_CACHE"] = os.path.join(tmp, "cache")
try:
    lib = Library([os.path.join(elsewhere, "Lib"), os.path.join(home, "Lib")])      # (given elsewhere first)
    print("ROOTS", lib.roots)
    assert lib.roots[0] == os.path.join(home, "Lib"), "the library at home comes first"
    real = lib.resolve("/" + REL)
    assert real and real.startswith(os.path.join(home, "Lib") + os.sep), real
    assert json.load(open(real))["note"] == "home"
    entries = content.scan(lib)
    names = sorted((e["name"], e["path"]) for e in entries)
    print("ENTRIES", names)
    shirts = [e for e in entries if e["name"].lower() == "test shirt"]
    assert len(shirts) == 1, shirts
    assert shirts[0]["thumb"].startswith(os.path.join(home, "Lib")), shirts[0]
    assert any(e["name"] == "Test Hair" for e in entries), "a file only one library holds is still listed"
    assert {content.wearable_tab(e["path"]) for e in entries} == {"CLOTHES", "HAIR"}
    # a library typed with "~", and the home folder reached through a link: still the one at home, first
    link = os.path.join(tmp, "homelink")
    os.symlink(home, link)
    os.environ["HOME"] = link
    lib2 = Library([os.path.join(elsewhere, "Lib"), "~/Lib"])
    print("ROOTS (home through a link, ~)", lib2.roots)
    assert os.path.realpath(lib2.roots[0]) == os.path.realpath(os.path.join(home, "Lib")), lib2.roots
    os.environ["HOME"] = home
    lib3 = Library([os.path.join(elsewhere, "Lib"), os.path.join(link, "Lib")])      # (the root through the link)
    assert os.path.realpath(lib3.roots[0]) == os.path.realpath(os.path.join(home, "Lib")), lib3.roots
    assert len(Library([os.path.join(home, "Lib"), os.path.join(link, "Lib")]).roots) == 1, "the same library twice"
    # a picture only the other library's copy has; the product name the home library gives
    put(os.path.join(home, "Lib"), "People/Genesis 9/Clothing/Test/Test Skirt.duf", "home")
    put(os.path.join(elsewhere, "Lib"), "People/Genesis 9/Clothing/Test/Test Skirt.duf", "elsewhere", thumb=True)
    for root, product in ((os.path.join(home, "Lib"), "Home Product"), (os.path.join(elsewhere, "Lib"), "Other")):
        with open(os.path.join(root, "layfigure_library.json"), "w", encoding="utf-8") as f:
            json.dump({"products": [{"name": product, "loadable": [{"path": REL}]}]}, f)
    entries = content.scan(lib)
    skirt = next(e for e in entries if e["name"] == "Test Skirt")
    assert skirt["thumb"].startswith(os.path.join(elsewhere, "Lib")), skirt
    assert content._products(lib)["/" + REL.lower()] == "Home Product"
finally:
    for k, v in (("HOME", saved_home), ("LAYFIGURE_CACHE", saved_cache)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
print("DEDUPE OK")

# -- Shape Presets and Library Poses -----------------------------------------------------------------------------
layfigure.register()
ctx = bpy.context
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
bpy.ops.layfigure.scan()
ui = ctx.window_manager.layfigure
assert match.presets(ctx, "SHAPE") == (None, []), "no figure, no presets"
bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
arm = figure_of(ctx.active_object)
for kind in ("SHAPE", "POSE"):
    got, rows = match.presets(ctx, kind)
    assert got == arm and rows, kind
    assert all(ui.content[i].tab == kind for i in rows)
    fams = {match.family_of(ui.content[i].path) for i in rows}
    print(f"{kind}: {len(rows)} for {arm.name}; families {sorted(f or '-' for f in fams)}; "
          f"first {[ui.content[i].name for i in rows[:3]]}")
    assert not any(f and f.startswith("genesis 8") for f in fams), "another figure's presets offered"
poses = [ui.content[i].name for i in match.presets(ctx, "POSE")[1]]
assert any(n.startswith("G9 Base Pose") for n in poses)
# a character dial in use puts that character's own presets first (Kat's: none are shapes; skins in Textures)
from layfigure.bl import runtime  # noqa: E402
kat = next((m for m in arm.layfigure.morphs if m.label == "Kat"), None)
if kat is not None:
    runtime.set_values(arm, {kat.name: 1.0})
    _arm, rows = match.presets(ctx, "SHAPE")
    assert rows, "the list survives a dial change"
# applying one from the list
pose = next(ui.content[i].path for i in match.presets(ctx, "POSE")[1] if "Standing" in ui.content[i].name)
assert bpy.ops.layfigure.load(path=pose) == {"FINISHED"}
moved = sum(1 for pb in arm.pose.bones if pb.rotation_quaternion[0] < 0.9999 or any(abs(x) > 1e-4 for x in pb.rotation_euler))
print(f"APPLIED {pose.rsplit('/', 1)[-1]}: {moved} bones turned")
assert moved > 5
print("LIBRARY OK")

"""Selection-aware browser filtering against a real library.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/match_check.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import match  # noqa: E402
from layfigure.bl.common import figure_of, meshes_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
import time
t = time.time()
bpy.ops.layfigure.scan()
ctx = bpy.context
ui = ctx.window_manager.layfigure
mats = [i for i in ui.content if i.tab == "MATERIAL"]
print(f"SCAN {len(ui.content)} rows, {len(mats)} material presets, {sum(1 for m in mats if m.targets)} with surface lists ({time.time()-t:.1f}s)")


def show(title):
    mesh, idx = match.textures(ctx)
    allowed, label = match.allowed(ctx)
    assert not any(ui.content[i].tab == "MATERIAL" for i in allowed), "materials in the Content list"
    label = mesh.name
    folders = {}
    for i in idx:
        key = "/".join(ui.content[i].path.strip("/").split("/")[:5])
        folders[key] = folders.get(key, 0) + 1
    print(f"{title}: {len(idx)} of {len(mats)} material presets for '{label}'")
    for k, v in sorted(folders.items(), key=lambda kv: -kv[1])[:6]:
        print(f"      {v:4d}  {k}")
    return [ui.content[i] for i in idx], allowed


assert match.allowed(ctx)[0] is None, "nothing selected should not filter"
assert match.textures(ctx) == (None, []), "nothing selected has no textures"
bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
arm = figure_of(ctx.active_object)
body_items, allowed = show("BODY (rig selected)")
assert body_items, "no skins offered for the body"
bad = [i.path for i in body_items if any(x in i.path.lower() for x in ("/clothing/", "/hair/", "/props/", "/environments/"))]
assert not bad, bad[:3]
assert all(match.same_family(match.family_of(i.path), "genesis 9") for i in body_items), "other-generation skins offered"
wear = [ui.content[i] for i in allowed if ui.content[i].kind == "WEARABLE" and ui.content[i].depth == 0]
allwear = [i for i in ui.content if i.kind == "WEARABLE" and i.depth == 0]
print(f"WEARABLES for Genesis 9: {len(wear)} of {len(allwear)}; families {sorted({match.family_of(i.path) or 'non-people' for i in wear})}")
assert not any((match.family_of(i.path) or "").startswith("genesis 8") for i in wear)

garment = os.environ.get("LAYFIGURE_TEST_WEARABLE") or next(
    i.path for i in wear if "/clothing/" in i.path.lower() and any(
        m.path.lower().startswith(i.path.rsplit("/", 1)[0].lower() + "/") for m in mats))
ctx.view_layer.objects.active = arm
bpy.ops.layfigure.load(path=garment)
g = [m for m in meshes_of(arm) if m.layfigure_mesh.role == "FOLLOWER"][-1]
for o in ctx.view_layer.objects:
    o.select_set(False)
g.select_set(True)
ctx.view_layer.objects.active = g
print("GARMENT", garment, "surfaces", sorted(match.mesh_groups(g)))
g_items, _ = show("GARMENT (mesh selected)")
assert g_items, "no materials offered for the garment"
assert not ({i.path for i in g_items} & {i.path for i in body_items}), "garment list contains body skins"
root = garment.rsplit("/", 1)[0].lower()
print("      inside the garment's own folder:", sum(1 for i in g_items if i.path.lower().startswith(root + "/")), "of", len(g_items))
before = [s.material.name for s in g.material_slots]
assert bpy.ops.layfigure.load(path=g_items[0].path) == {"FINISHED"}
print("      applied", g_items[0].name, "->", [s.material.name for s in g.material_slots] != before)

ctx.view_layer.objects.active = arm
again, _ = show("BODY again (rig selected)")
assert {i.path for i in again} == {i.path for i in body_items}
ui.match_selection = False
assert match.allowed(ctx)[0] is None
assert match.textures(ctx)[1], "Textures follow the selection whatever For Selection says"
print("MATCH OK")

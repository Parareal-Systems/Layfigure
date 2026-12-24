"""Hair links and colours: colour presets that differ only by tint, a figure's hair curves never taken for another
figure's after names are reused, renaming the hair, and DAZ's dForce Mohawk sample fitted to the figure.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/hair_links_check.py
"""
import os
import sys

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import build, common, hair, runtime, ui  # noqa: E402

layfigure.register()
ctx = bpy.context
wm = ctx.window_manager.layfigure
bpy.ops.layfigure.scan()
wm.auto_skin = False
RIPLEY = "/People/Genesis 9/Hair/Daz Originals/Ripley Hair/Ripley Hair.duf"


def clear():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)


def figure(x=0.0):
    for o in list(ctx.view_layer.objects):
        if o is not None:
            o.select_set(False)
    ctx.view_layer.objects.active = None
    bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf", mode="NEW")
    arm = common.figure_of(ctx.active_object)
    arm.location.x = x
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path=RIPLEY)
    card = max((o for o in arm.children if o.type == "MESH" and o.layfigure_mesh.role == "FOLLOWER" and hair.is_hair(o)),
               key=lambda o: len(o.data.polygons))
    bpy.ops.layfigure.hair_convert(name=card.name)
    return arm, card


def base_colour(mat):
    p = next(n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    return tuple(round(x, 3) for x in p.inputs["Base Color"].default_value[:3])


# -- tints: Ripley's colours share one texture
clear()
arm, card = figure()
cv = hair.curves_of(card)
bpy.ops.layfigure.texture_target(name=card.name)
_mesh, rows = ui.texture_rows(ctx)
colours = {}
for i in rows:
    name = wm.content[i].name
    if any(w in name for w in ("Green", "Purple", "Orange Red", "Brown Light", "Blonde Light")):
        bpy.ops.layfigure.texture_target(name=card.name)
        assert bpy.ops.layfigure.load(path=wm.content[i].path) == {"FINISHED"}
        colours[name] = base_colour(cv.data.materials[0])
print("TINTS", colours)
assert len(colours) >= 4 and len(set(colours.values())) == len(colours), "tinted colours come out the same"
assert any(build.tint_of(s.material) for s in card.material_slots if s.material)
body = runtime.base_mesh(arm)
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Daz Originals/Kat G9/Materials/Kat G9 All MAT.duf")
assert not any(build.tint_of(s.material) for s in body.material_slots if s.material), "a white skin got a tint"

# -- names reused: another figure's curves are never this hair's
clear()
(a, ha), (b, hb) = figure(0.0), figure(1.5)
bpy.data.objects.remove(hair.curves_of(ha))                 # X-delete A's curves
bpy.ops.layfigure.hair_revert(name=hb.name)
bpy.ops.layfigure.hair_convert(name=hb.name)                    # B's new curves take the freed name
cb = hair.curves_of(hb)
assert ha.get("layfigure_hair_curves") == cb.name and hair.curves_of(ha) is None
assert hair.source_of(cb) is hb
bpy.ops.layfigure.wearable_visible(name=ha.name)
assert not cb.hide_viewport, "A's eye hid B's hair"
bpy.ops.layfigure.wearable_remove(name=ha.name)
assert cb.name in bpy.data.objects, "removing A's hair deleted B's"
hb.name = "B Hair Renamed"
assert hair.curves_of(hb) is cb and hair.source_of(cb) is hb
for o in ctx.view_layer.objects:
    if o is not None:
        o.select_set(False)
cb.select_set(True)
ctx.view_layer.objects.active = cb
mesh, rows = ui.texture_rows(ctx)
assert mesh is hb and rows, (mesh, len(rows))
print("NAMES OK: reused name ignored, eye and remove on A leave B alone, rename followed")

# -- the dForce Mohawk sample: fitted to its figure (and to a selected one), turning with the head
MOH = "/People/Genesis 8 Female/Hair/Strand-Based Hair Samples/G8F dForce Hair Mohawk.duf"
for select_first in (False, True):
    clear()
    arm = None
    if select_first:
        bpy.ops.layfigure.load(path="/People/Genesis 8 Female/Genesis 8 Basic Female.duf")
        arm = common.figure_of(ctx.active_object)
        arm.location = (1.0, 2.0, 0.0)
        ctx.view_layer.objects.active = arm
    try:
        bpy.ops.layfigure.load(path=MOH)
    except RuntimeError as e:
        print("MOHAWK skipped:", e)
        break
    rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    arm = arm or common.figure_of(ctx.active_object)
    moh = next(o for o in arm.children_recursive if o.type == "MESH" and "Mohawk" in o.name)
    assert len(rigs) == 1 and moh.layfigure_mesh.role == "FOLLOWER" and moh.parent is arm, \
        ([r.name for r in rigs], moh.layfigure_mesh.role, moh.parent)
    pb = arm.pose.bones["head"]
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (0.3, 0.0, 0.7)
    dg = ctx.evaluated_depsgraph_get()
    body = runtime.base_mesh(arm)
    bvh, inv = BVHTree.FromObject(body, dg), body.matrix_world.inverted()
    src = hair.strands_draw_of(moh) or moh
    ev = src.evaluated_get(dg)
    if ev.type == "CURVES":
        pts = [src.matrix_world @ p.position for p in ev.data.points][::50]
    else:
        me = ev.to_mesh()
        pts = [src.matrix_world @ v.co for v in me.vertices][::50]
        ev.to_mesh_clear()
    d = np.array([(inv @ c - loc).dot(n) for c in pts for (loc, n, _i, _d) in [bvh.find_nearest(inv @ c)]
                  if loc is not None])
    print(f"MOHAWK ({'on the selected figure' if select_first else 'its own figure'}): head turned, "
          f"{100 * np.mean(d < -0.002):.0f}% inside, median {np.median(np.abs(d)):.3f} m off the skin")
    assert np.mean(d < -0.002) < 0.05 and np.median(np.abs(d)) < 0.05
# -- a hair renamed, then the same hair fitted to another figure (taking the freed name): still linked
clear()
(a, ha), _b = figure(0.0), (None, None)
ca = hair.curves_of(ha)
ha.name = "A Hair Renamed"
for o in list(ctx.view_layer.objects):
    if o is not None:
        o.select_set(False)
bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf", mode="NEW")
b = common.figure_of(ctx.active_object)
ctx.view_layer.objects.active = b
bpy.ops.layfigure.load(path=RIPLEY)
assert any(o.name == ca["layfigure_hair_source"] for o in b.children), "the freed name was not taken (test set-up)"
assert hair.curves_of(ha) is ca, "the renamed hair lost its curves to a newcomer of the old name"
print("RENAMED, NAME TAKEN: the renamed hair keeps its curves")

# -- a hair mesh duplicated on its own colours on its own
clear()
arm, card = figure()
bpy.ops.layfigure.hair_revert(name=card.name)
for o in ctx.view_layer.objects:
    if o is not None:
        o.select_set(False)
card.select_set(True)
ctx.view_layer.objects.active = card
bpy.ops.object.duplicate()
twin = ctx.active_object
for h in (card, twin):
    bpy.ops.layfigure.hair_convert(name=h.name)
bpy.ops.layfigure.texture_target(name=twin.name)
_mesh, rows = ui.texture_rows(ctx)
green = next(wm.content[i].path for i in rows if wm.content[i].name.endswith("Green"))
before = base_colour(hair.curves_of(card).data.materials[0])
bpy.ops.layfigure.load(path=green)
assert base_colour(hair.curves_of(card).data.materials[0]) == before, "colouring the twin coloured the original"
assert hair.curves_of(twin).data.materials[0] is not hair.curves_of(card).data.materials[0]
print("TWIN HAIR: coloured on its own")

# -- a texture-only preset keeps the colour DAZ had (no darkening by the library default)
clear()
MARJ = "/People/Genesis 9/Characters/Q321/Marjatta/Materials/Iray/Q321 Marjatta Lips Pink.duf"
if any(it.path == MARJ for it in wm.content):
    bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
    arm = common.figure_of(ctx.active_object)
    ctx.view_layer.objects.active = arm
    assert bpy.ops.layfigure.load(path=MARJ) == {"FINISHED"}
    tinted = [s.material.name for s in runtime.base_mesh(arm).material_slots if s.material and build.tint_of(s.material)]
    print("TEXTURE-ONLY PRESET: tinted", tinted)
    assert not tinted, tinted
WENDY = "/People/Genesis 9/Characters/Mousso/Wendy/Materials/L.I.E Makeup/MSO Wendy L.I.E OFF PBR.duf"
if any(it.path == WENDY for it in wm.content):
    clear()
    bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
    arm = common.figure_of(ctx.active_object)
    ctx.view_layer.objects.active = arm
    assert bpy.ops.layfigure.load(path=WENDY) == {"FINISHED"}
    tinted = [s.material.name for s in runtime.base_mesh(arm).material_slots if s.material and build.tint_of(s.material)]
    print("PBR TEXTURE-ONLY PRESET: tinted", tinted)
    assert not tinted, tinted

# -- the Mohawk on a Genesis 8.1 Female; a Scene Builder character keeps its own figure
clear()
bpy.ops.layfigure.load(path="/People/Genesis 8 Female/Genesis 8.1 Basic Female.duf")
arm = common.figure_of(ctx.active_object)
ctx.view_layer.objects.active = arm
bpy.ops.layfigure.load(path=MOH)
rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
assert rigs == [arm] and any("Mohawk" in o.name for o in arm.children_recursive), [r.name for r in rigs]
LUMBER = "/Scene Builder/Starter Essentials/Lumberjack.duf"
if any(it.path == LUMBER for it in wm.content):
    clear()
    bpy.ops.layfigure.load(path="/People/Genesis 2 Male/Genesis 2 Base Male.duf")
    arm = common.figure_of(ctx.active_object)
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path=LUMBER, mode="NEW")
    rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    print("LUMBERJACK with a Genesis 2 Male selected:", [r.name for r in rigs])
    assert len(rigs) >= 2, "the scene file's character was dropped"
print("HAIR LINKS OK")

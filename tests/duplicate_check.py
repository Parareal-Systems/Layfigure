"""A figure copied with Blender's own Duplicate gets its own hidden pieces (hair meshes drawn by curves or strands),
its own hair node trees, surface and materials, and no share in the original's marionette.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/duplicate_check.py
"""
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import cloth, common, duplicate, hair, marionette, ui  # noqa: E402

layfigure.register()

ctx = bpy.context
wm = ctx.window_manager.layfigure
bpy.ops.layfigure.scan()
wm.auto_skin = False


def fresh():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
    arm = common.figure_of(ctx.active_object)
    ctx.view_layer.objects.active = arm
    return arm


def shift_d(arm, visible_too=False):
    """Duplicate as a user would: the figure and what Select Hierarchy (or a box select) picks; hidden pieces can't
    be picked. Then what the add-on's handler does once the operator is done."""
    for o in ctx.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    ctx.view_layer.objects.active = arm
    if visible_too:
        for o in arm.children_recursive:
            if not o.hide_viewport:
                o.select_set(True)
    else:
        bpy.ops.object.select_grouped(type="CHILDREN_RECURSIVE", extend=True)
    bpy.ops.object.duplicate()
    copy = ctx.active_object
    copy.location.x += 1.5
    done = duplicate.repair()
    assert [c for c, _o, _a in done] == [copy], done
    print(f"   {copy.name}: added {done[0][2]}")
    return copy


def centre(o):
    ev = o.evaluated_get(ctx.evaluated_depsgraph_get())
    d = ev.data
    co = np.empty(len(d.points) * 3, np.float32)
    d.attributes["position"].data.foreach_get("vector", co)
    co = co.reshape(-1, 3)
    mw = np.array(ev.matrix_world)
    return (co @ mw[:3, :3].T + mw[:3, 3]).mean(axis=0)


def tree_objects(o):
    mod = next(m for m in o.modifiers if m.type == "NODES")
    return {s.default_value for n in mod.node_group.nodes for s in n.inputs
            if getattr(s, "default_value", None).__class__.__name__ == "Object" and s.default_value}


# -- card hair made into curves, cloth shorts, a marionette
print("== converted card hair")
arm = fresh()
bpy.ops.layfigure.load(path="/People/Genesis 9/Hair/Daz Originals/Ripley Hair/Ripley Hair.duf")
ripley = max((o for o in arm.children if o.type == "MESH" and o.layfigure_mesh.role == "FOLLOWER" and hair.is_hair(o)),
             key=lambda o: len(o.data.polygons))
bpy.ops.layfigure.hair_convert(name=ripley.name)
ctx.view_layer.objects.active = arm
bpy.ops.layfigure.load(path="/People/Genesis 9/Clothing/Daz Originals/Base Clothing/G9 Base Shorts.duf")
cloth.setup(ctx, next(o for o in arm.children if "Shorts" in o.name))
ctx.view_layer.objects.active = arm
marionette.build(ctx, arm)
duplicate.repair()                                      # (ids, as the handler gives them while objects are added)
copy = shift_d(arm)
cc = next(o for o in copy.children_recursive if o.type == "CURVES")
oc = hair.curves_of(ripley)
src = hair.source_of(cc)
assert common.figure_of(src) is copy and hair.curves_of(src) is cc, (src, hair.curves_of(src))
assert cc.data.surface is not oc.data.surface
assert common.figure_of(cc.data.surface) is copy
assert cc.data.materials[0] is not oc.data.materials[0], "the copy's hair shares the original's material"
assert next(m for m in cc.modifiers if m.type == "NODES").node_group is not \
    next(m for m in oc.modifiers if m.type == "NODES").node_group
assert sorted(o.layfigure_mesh.label or o.name for _k, o in ui._worn(copy)) == \
    sorted(o.layfigure_mesh.label or o.name for _k, o in ui._worn(arm))
assert not marionette.is_built(copy)
assert not any(c.name.startswith("Marionette") for pb in copy.pose.bones for c in pb.constraints)
assert any(c.name.startswith("Marionette") for pb in arm.pose.bones for c in pb.constraints)
a0, b0 = centre(oc), centre(cc)
pb = copy.pose.bones["head"]
pb.rotation_mode = "XYZ"
pb.rotation_euler = (0.0, 0.0, 0.9)
ctx.view_layer.update()
moved_orig, moved_copy = np.linalg.norm(centre(oc) - a0), np.linalg.norm(centre(cc) - b0)
print(f"   head turn on the copy: its hair moved {moved_copy * 100:.1f} cm, the original's {moved_orig * 100:.1f} cm")
assert moved_copy > 0.03 and moved_orig < 1e-4

# -- strand hair (not converted): its drawing object, duplicated or not
for visible_too in (False, True):
    print(f"== strand hair, {'box select' if visible_too else 'Select Hierarchy'}")
    arm = fresh()
    bpy.ops.layfigure.load(path="/People/Genesis 9/Hair/Daz Originals/Base Hair/G9 Base dForce Pixie Hair.duf")
    duplicate.repair()
    copy = shift_d(arm, visible_too)
    draws = [o for o in bpy.data.objects if o.get("layfigure_strands_of")]
    assert len(draws) == 2, [d.name for d in draws]
    for d in draws:
        mesh = hair.source_of(d)
        assert mesh is not d and hair.strands_draw_of(mesh) is d and tree_objects(d) == {mesh}, d.name
    assert {common.figure_of(hair.source_of(d)) for d in draws} == {arm, copy}

# -- a prop parented by hand (no id yet: the count did not change), and a linked duplicate's shared data
print("== a hand-parented prop; a linked duplicate")
arm = fresh()
bpy.ops.layfigure.load(path="/People/Genesis 9/Hair/Daz Originals/Ripley Hair/Ripley Hair.duf")
ripley = max((o for o in arm.children if o.type == "MESH" and o.layfigure_mesh.role == "FOLLOWER" and hair.is_hair(o)),
             key=lambda o: len(o.data.polygons))
bpy.ops.layfigure.hair_convert(name=ripley.name)
duplicate.repair()
bpy.ops.mesh.primitive_cube_add(size=0.1, location=(0.3, 0.0, 1.0))
cube = ctx.active_object
cube.parent = arm                                 # (Ctrl+P: no id)
light = bpy.data.objects.new("Some Light", bpy.data.lights.new("Some Light", "POINT"))
ctx.scene.collection.objects.link(light)
oc = hair.curves_of(ripley)
surface, material = oc.data.surface, oc.data.materials[0]
for o in ctx.view_layer.objects:
    o.select_set(False)
arm.select_set(True)
ctx.view_layer.objects.active = arm
bpy.ops.object.select_grouped(type="CHILDREN_RECURSIVE", extend=True)
bpy.ops.object.duplicate(linked=True)
copy = ctx.active_object
duplicate.repair()
assert light.parent is None and cube.parent is arm, (light.parent, cube.parent)
assert oc.data.surface is surface and oc.data.materials[0] is material, "the original's hair was changed"
cc = next(o for o in copy.children_recursive if o.type == "CURVES")
assert common.figure_of(cc.data.surface) is copy
print("   prop and light untouched; the original's hair data as it was; the copy's hair on the copy")

# -- a rig duplicated alone stays bare; a garment duplicated inside its figure keeps out of a later copy
print("== a rig alone; a second garment")
arm = fresh()
bpy.ops.layfigure.load(path="/People/Genesis 9/Hair/Daz Originals/Base Hair/G9 Base dForce Pixie Hair.duf")
bpy.ops.layfigure.load(path="/People/Genesis 9/Clothing/Daz Originals/Base Clothing/G9 Base Shorts.duf")
duplicate.repair()
for o in ctx.view_layer.objects:
    o.select_set(False)
arm.select_set(True)
ctx.view_layer.objects.active = arm
bpy.ops.object.duplicate()
rig = ctx.active_object
done = duplicate.repair()
assert done and done[0][0] is rig and not done[0][2], done
assert not rig.children_recursive, [o.name for o in rig.children_recursive]
print("   a rig duplicated alone: nothing added")
bpy.data.objects.remove(rig)
shorts = next(o for o in arm.children if "Shorts" in o.name)
for o in ctx.view_layer.objects:
    o.select_set(False)
shorts.select_set(True)
ctx.view_layer.objects.active = shorts
bpy.ops.object.duplicate()
second = ctx.active_object
duplicate.repair()
assert second.get(duplicate.UID) != shorts.get(duplicate.UID), "a second garment kept the first one's id"
copy = shift_d(arm, visible_too=True)
assert second.parent is arm and shorts.parent is arm, (second.parent, shorts.parent)
draw = next(o for o in copy.children_recursive if o.get("layfigure_strands_of"))
gap = (draw.matrix_world.translation - hair.source_of(draw).matrix_world.translation).length
print(f"   second garment stays on the original; the copy's strands object {gap * 100:.1f} cm from its mesh")
assert gap < 1e-4, gap

# -- a linked duplicate (Alt+D) is completed too
print("== Alt+D")
arm = fresh()
bpy.ops.layfigure.load(path="/People/Genesis 9/Hair/Daz Originals/Base Hair/G9 Base dForce Pixie Hair.duf")
duplicate.repair()
for o in ctx.view_layer.objects:
    o.select_set(False)
arm.select_set(True)
ctx.view_layer.objects.active = arm
bpy.ops.object.select_grouped(type="CHILDREN_RECURSIVE", extend=True)
bpy.ops.object.duplicate(linked=True)
copy = ctx.active_object
duplicate.repair()
draws = [o for o in bpy.data.objects if o.get("layfigure_strands_of")]
assert {common.figure_of(hair.source_of(d)) for d in draws} == {arm, copy}, [d.name for d in draws]
print("   the linked copy has strand hair of its own")

print("DUPLICATE OK")

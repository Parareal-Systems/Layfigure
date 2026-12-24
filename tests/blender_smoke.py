"""Headless end-to-end check. Run with a real library:

    LAYFIGURE_LIBRARY=/path/to/library blender -b --factory-startup --python tests/blender_smoke.py

Optional: LAYFIGURE_TEST_CHARACTER (library-relative .duf), LAYFIGURE_TEST_OUT (dir for a .blend and render).
"""
import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import runtime  # noqa: E402
from layfigure.bl.common import figure_of, get_library, meshes_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)

lib = get_library()
assert lib.roots, "set LAYFIGURE_LIBRARY"
ctx = bpy.context

t = time.time()
assert bpy.ops.layfigure.scan() == {"FINISHED"}
ui = ctx.window_manager.layfigure
kinds = {}
for it in ui.content:
    kinds[it.kind] = kinds.get(it.kind, 0) + 1
print(f"SCAN {len(ui.content)} items {kinds} thumbs={sum(1 for i in ui.content if i.thumb)} ({time.time()-t:.1f}s)")

char = os.environ.get("LAYFIGURE_TEST_CHARACTER") or next(
    (i.path for i in ui.content if i.kind == "CHARACTER" and i.path.endswith("/Genesis 9.duf")), None) or next(
    i.path for i in ui.content if i.kind == "CHARACTER")
t = time.time()
assert bpy.ops.layfigure.load(path=char) == {"FINISHED"}
arm = figure_of(ctx.active_object)
assert arm is not None, "no figure created"
meshes = meshes_of(arm)
base = runtime.base_mesh(arm)
print(f"LOAD {char}: rig '{arm.name}' {len(arm.data.bones)} bones; meshes "
      f"{[(m.name, len(m.data.vertices), len(m.vertex_groups), len(m.data.materials)) for m in meshes]} ({time.time()-t:.1f}s)")
assert base and len(base.data.vertices) > 1000 and len(arm.data.bones) > 20
assert base.data.uv_layers, "no UVs"
imgs = [n.image.name for m in base.data.materials for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image]
print(f"MATERIALS {[m.name for m in base.data.materials]} textures={len(imgs)}")
dims = base.dimensions
print(f"SIZE {dims.x:.2f} x {dims.y:.2f} x {dims.z:.2f} m")
assert 1.0 < dims.z < 2.5, "figure should be human sized and upright"

morphs = arm.layfigure.morphs
used = [(m.label, round(m.raw, 3)) for m in morphs if m.raw]
print(f"SLIDERS {len(morphs)} total; preset values: {used[:8]}")
keys0 = [k.name for k in base.data.shape_keys.key_blocks] if base.data.shape_keys else []
print(f"KEYS after load: {keys0}")

# Drive a visible shaping slider that has vertex deltas and check the mesh really moves.
st = runtime.state_for(arm.layfigure.figure_path)
dg = ctx.evaluated_depsgraph_get()


def snapshot():
    dg.update()
    ev = base.evaluated_get(dg)
    return [v.co.copy() for v in ev.data.vertices]


before = snapshot()
target = next(m for m in morphs if m.kind == "SHAPE" and not m.hidden and not m.raw
              and st.graph.by_id[m.name]["deltas"] > 500)
t = time.time()
target.value = 1.0
after = snapshot()
moved = sum(1 for a, b in zip(before, after) if (a - b).length > 1e-5)
print(f"SLIDER '{target.label}' = {target.raw}: {moved} vertices moved ({time.time()-t:.2f}s)")
assert moved > 100

# A controller (formulas only) must fan out to other morphs.
ctrl = next((m for m in morphs if m.kind == "SHAPE" and not m.hidden and not m.raw
             and not st.graph.by_id[m.name]["deltas"] and st.graph.by_id[m.name]["formulas"]), None)
if ctrl:
    ctrl.value = 1.0
    values, bones = runtime.evaluate(arm)[1]
    print(f"CONTROLLER '{ctrl.label}': {len(values)} active morphs, {len(bones)} bone channels, "
          f"keys={len(base.data.shape_keys.key_blocks) - 1}")

# Limits.
target.value = 99.0
assert target.raw <= target.vmax + 1e-6, "limits not applied"
arm.layfigure.use_limits = False
target.value = target.vmax + 0.5
assert abs(target.raw - (target.vmax + 0.5)) < 1e-6
arm.layfigure.use_limits = True
target.value = 1.0

heads = {b.name: b.head_local.copy() for b in arm.data.bones}
assert bpy.ops.layfigure.fit_rig() == {"FINISHED"}
shifted = sum(1 for b in arm.data.bones if (b.head_local - heads[b.name]).length > 1e-5)
print(f"FIT RIG: {shifted} joints moved; pending==applied: {arm.layfigure.rig_pending == arm.layfigure.rig_applied}")

# Posing must deform the mesh through the armature.
pb = arm.pose.bones.get("l_upperarm") or arm.pose.bones[len(arm.pose.bones) // 2]
rest = snapshot()
pb.rotation_mode = "XYZ"
pb.rotation_euler = (0.0, 0.0, 0.8)
posed = snapshot()
print(f"POSE '{pb.name}': {sum(1 for a, b in zip(rest, posed) if (a - b).length > 1e-4)} vertices follow")
assert any((a - b).length > 1e-3 for a, b in zip(rest, posed))
pb.rotation_euler = (0.0, 0.0, 0.0)

out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    os.makedirs(out, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "smoke.blend"))
    print("SAVED", os.path.join(out, "smoke.blend"))

ctx.view_layer.objects.active = arm
assert bpy.ops.layfigure.reset_morphs() == {"FINISHED"}
assert not any(m.raw for m in morphs)
assert all(abs(k.value) < 1e-6 for k in base.data.shape_keys.key_blocks[1:])
assert bpy.ops.layfigure.clean_keys() == {"FINISHED"}
print(f"RESET+CLEAN: {len(base.data.shape_keys.key_blocks) - 1 if base.data.shape_keys else 0} keys left")
# Fitted items: attach to the figure, share its rig, and follow its shape.
wear = os.environ.get("LAYFIGURE_TEST_WEARABLE") or next(
    (i.path for i in ui.content if i.kind == "WEARABLE" and "Genesis 9 Eyelashes" in i.name), None) or next(
    (i.path for i in ui.content if i.kind == "WEARABLE" and "/Genesis 9/" in i.path), None)
if wear:
    ctx.view_layer.objects.active = arm
    assert bpy.ops.layfigure.load(path=wear) == {"FINISHED"}
    fol = [m for m in meshes_of(arm) if m.layfigure_mesh.role == "FOLLOWER"]
    assert fol, "wearable did not attach to the figure"
    f = fol[-1]
    assert any(m.type == "ARMATURE" and m.object == arm for m in f.modifiers)

    def fsnap():
        dg.update()
        return [v.co.copy() for v in f.evaluated_get(dg).data.vertices]

    a = fsnap()
    big = next(m for m in morphs if m.label == "Proportion Larger") if any(
        m.label == "Proportion Larger" for m in morphs) else target
    big.value = 1.0
    b = fsnap()
    n = sum(1 for x, y in zip(a, b) if (x - y).length > 1e-5)
    print(f"WEARABLE {wear}: '{f.name}' {len(f.data.vertices)} verts, {n} follow '{big.label}', "
          f"keys={[k.name for k in f.data.shape_keys.key_blocks][1:4] if f.data.shape_keys else []}")
    assert n > 0, "fitted item does not follow the figure's shape"
    big.value = 0.0

mat = os.environ.get("LAYFIGURE_TEST_MATERIAL") or next(
    (i.path for i in ui.content if i.kind == "MATERIAL" and i.name.endswith("All MAT")), None)
if mat:
    ctx.view_layer.objects.active = arm
    before_mats = [s.material.name for s in base.material_slots]
    assert bpy.ops.layfigure.load(path=mat) == {"FINISHED"}
    after_mats = [s.material.name for s in base.material_slots]
    tex = sum(1 for s in base.material_slots for n in s.material.node_tree.nodes if n.type == "TEX_IMAGE")
    print(f"MATERIAL {mat}: {sum(1 for x, y in zip(before_mats, after_mats) if x != y)} base slots replaced, {tex} textures")
    assert before_mats != after_mats

shape = os.environ.get("LAYFIGURE_TEST_SHAPE") or next((i.path for i in ui.content if i.kind == "SHAPE"), None)
if shape:
    ctx.view_layer.objects.active = arm
    assert bpy.ops.layfigure.load(path=shape) == {"FINISHED"}
    print(f"SHAPE PRESET {shape}: {sum(1 for m in morphs if m.raw)} sliders now in use")

layfigure.unregister()
print("SMOKE OK")

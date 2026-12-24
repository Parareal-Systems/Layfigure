"""Load an environment scene and check the set pieces are spread out, then render a top view.

    LAYFIGURE_LIBRARY=... LAYFIGURE_TEST_OUT=dir blender -b --factory-startup --python tests/env_check.py
"""
import math
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
bpy.ops.layfigure.scan()
ui = bpy.context.window_manager.layfigure
kinds = {}
for it in ui.content:
    if it.depth == 0 and it.tab == it.kind:
        kinds[it.kind] = kinds.get(it.kind, 0) + 1
print("KINDS", kinds)
print("CHARACTERS", sorted({i.folder.split("/")[0] for i in ui.content if i.kind == "CHARACTER"}))
print("ENVIRONMENTS", sorted({i.folder.split("/")[0] for i in ui.content if i.kind == "ENVIRONMENT"}))
assert not any(i.folder.split("/")[0] in ("Environments", "Props", "Scenes") for i in ui.content if i.kind == "CHARACTER")

env = os.environ.get("LAYFIGURE_TEST_ENV") or max(
    (i for i in ui.content if i.kind == "ENVIRONMENT" and i.path and i.folder.startswith("Environments")),
    key=lambda i: os.path.getsize(os.path.join(os.environ["LAYFIGURE_LIBRARY"].split(":")[0], i.path.strip("/")))).path
assert bpy.ops.layfigure.load(path=env) == {"FINISHED"}
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
lights = [o for o in bpy.data.objects if o.type == "LIGHT"]
print("LIGHTS", [(l.name, [round(c, 1) for c in l.matrix_world.translation]) for l in lights][:12], "of", len(lights))
print("LABELS", sorted(o.name for o in meshes))
emissive = sorted({s.material.name for o in meshes for s in o.material_slots if s.material and "layfigure_emissive" in s.material})
print("EMISSIVE", len(emissive), emissive[:10])
from layfigure.bl.content import is_light_name
for n, want in (("Ceiling Light 02", True), ("DeskLamp", True), ("street_lamp", True), ("Lightning Rod", False), ("Light Switch", False), ("Highlight", False), ("Flight Deck", False), ("OSL Sofa", False)):
    assert is_light_name(n) == want, n
locs = [o.matrix_world.translation for o in meshes]
xs, ys = [l.x for l in locs], [l.y for l in locs]
moved = sum(1 for l in locs if l.length > 0.01)
print(f"ENV {env}: {len(meshes)} meshes, {moved} placed away from the origin, "
      f"extent {max(xs)-min(xs):.1f} x {max(ys)-min(ys):.1f} m, rotated {sum(1 for o in meshes if abs(o.matrix_world.to_euler().z) > 0.01)}")
assert len(meshes) > 1 and moved > 1, "set pieces were not placed"

out = os.environ.get("LAYFIGURE_TEST_OUT")
if out:
    os.makedirs(out, exist_ok=True)
    scene = bpy.context.scene
    lo = [min(c) for c in zip(*[(o.matrix_world @ __import__("mathutils").Vector(b)) for o in meshes for b in o.bound_box])]
    hi = [max(c) for c in zip(*[(o.matrix_world @ __import__("mathutils").Vector(b)) for o in meshes for b in o.bound_box])]
    cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    span = max(hi[0] - lo[0], hi[1] - lo[1])
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.clip_end = 1000
    cam.location = (cx + span * 0.55, cy - span * 0.75, hi[2] + span * 0.55)
    d = (cx - cam.location.x, cy - cam.location.y, (lo[2] + hi[2]) / 2 - cam.location.z)
    cam.rotation_euler = (math.atan2(math.hypot(d[0], d[1]), -d[2]), 0, math.atan2(d[1], d[0]) - math.pi / 2)
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 4.0
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    scene.collection.objects.link(sun)
    scene.render.resolution_x, scene.render.resolution_y = 1200, 800
    scene.render.filepath = os.path.join(out, "env")
    bpy.ops.render.render(write_still=True)
    print("RENDER", scene.render.filepath + ".png")
print("ENV OK")

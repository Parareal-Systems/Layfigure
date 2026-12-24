"""Render a loaded character for a visual check.

    LAYFIGURE_LIBRARY=... LAYFIGURE_TEST_OUT=dir [LAYFIGURE_TEST_CHARACTER=...] [LAYFIGURE_TEST_MORPHS="Label=1,Other=0.5"] \
        blender -b --factory-startup --python tests/render_preview.py
"""
import math
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import runtime  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
out = os.environ["LAYFIGURE_TEST_OUT"]
os.makedirs(out, exist_ok=True)
char = os.environ.get("LAYFIGURE_TEST_CHARACTER", "/People/Genesis 9/Genesis 9.duf")
bpy.ops.layfigure.load(path=char)
arm = figure_of(bpy.context.active_object)
for extra in filter(None, os.environ.get("LAYFIGURE_TEST_EXTRA", "").split("|")):
    bpy.context.view_layer.objects.active = arm
    print("EXTRA", extra, bpy.ops.layfigure.load(path=extra))
print("MESHES", [(m.name, [(s.material.name, sum(1 for n in s.material.node_tree.nodes if n.type == "TEX_IMAGE")) for s in m.material_slots]) for m in arm.children])

scene = bpy.context.scene
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
scene.collection.objects.link(cam)
scene.camera = cam
cam.data.lens = 70
sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
sun.data.energy = 3.0
sun.rotation_euler = (math.radians(55), 0, math.radians(25))
scene.collection.objects.link(sun)
fill = bpy.data.objects.new("Fill", bpy.data.lights.new("Fill", "SUN"))
fill.data.energy = 1.2
fill.rotation_euler = (math.radians(70), 0, math.radians(-60))
scene.collection.objects.link(fill)
scene.world = scene.world or bpy.data.worlds.new("W")
scene.render.resolution_x, scene.render.resolution_y = 700, 1100
scene.render.image_settings.file_format = "PNG"
for eng in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "CYCLES"):
    try:
        scene.render.engine = eng
        break
    except TypeError:
        continue
if scene.render.engine == "CYCLES":
    scene.cycles.samples = 24


def shot(name, pos, target):
    cam.location = pos
    d = [target[i] - pos[i] for i in range(3)]
    cam.rotation_euler = (math.atan2(math.hypot(d[0], d[1]), -d[2]), 0, math.atan2(d[1], d[0]) - math.pi / 2)
    scene.render.filepath = os.path.join(out, name)
    bpy.ops.render.render(write_still=True)
    print("RENDER", scene.render.filepath + ".png", scene.render.engine)


tag = os.environ.get("LAYFIGURE_TEST_TAG", "base")
shot(f"{tag}_full", (0.0, -5.2, 0.95), (0.0, 0.0, 0.9))
shot(f"{tag}_face", (0.25, -1.1, 1.66), (0.0, 0.0, 1.64))
spec = os.environ.get("LAYFIGURE_TEST_MORPHS", "")
if spec:
    want = dict(x.split("=") for x in spec.split(","))
    for m in arm.layfigure.morphs:
        if m.label in want:
            m.value_signed = float(want.pop(m.label))
    print("UNMATCHED", want)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.layfigure.fit_rig()
    shot(f"{tag}_morphed_full", (0.0, -5.2, 0.95), (0.0, 0.0, 0.9))
    shot(f"{tag}_morphed_face", (0.25, -1.1, 1.66), (0.0, 0.0, 1.64))

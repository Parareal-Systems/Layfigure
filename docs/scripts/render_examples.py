"""Render the guide's illustration strips (walk, postures): a dressed character, from Genesis 9 Starter Essentials.

With DOCS_HAIR=<library path of a hairstyle made of hair cards>, also the strip that compares it with the strands
To Hair makes (hair.png); Starter Essentials has no such hair. DOCS_ONLY_HAIR=1 stops after it.

    cd Layfigure
    LAYFIGURE_LIBRARY=~/LayfigureLibrary DOCS_SHOTS=docs/public/shots \\
        blender -b --factory-startup --python docs/scripts/render_examples.py
"""
import math
import os
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
import layfigure  # noqa: E402
from layfigure.bl import hair, transition, walk  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

OUT = os.path.abspath(os.environ.get("DOCS_SHOTS", "docs/public/shots"))
TMP = os.path.join(OUT, "_frames")
os.makedirs(TMP, exist_ok=True)
layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
for p in ("/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Eyes.duf",
          "/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Mouth.duf",
          "/People/Genesis 9/Clothing/Daz Originals/Base Clothing/G9 Base Shirt.duf",
          "/People/Genesis 9/Clothing/Daz Originals/Base Clothing/G9 Base Shorts.duf",
          os.environ.get("DOCS_HAIR", "/People/Genesis 9/Hair/Daz Originals/Base Hair/G9 Base dForce Pixie Hair.duf")):
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path=p)
# the character's own eye colour (a material preset, applied to the eyes)
eyes = next((o for o in arm.children if o.type == "MESH" and "Eyes" in o.name), None)
if eyes is not None:
    bpy.context.view_layer.objects.active = eyes
    bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Daz Originals/Kat G9/Materials/Kat G9 Eyes.duf")
    bpy.context.view_layer.objects.active = arm
hair_mesh = next(o for o in arm.children if o.type == "MESH" and hair.is_hair(o))

# lights and camera
world = scene.world or bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.08, 0.085, 0.1, 1)
for name, energy, rot in (("Key", 3.5, (50, 0, 35)), ("Fill", 1.2, (70, 0, -60)), ("Rim", 2.0, (60, 0, 180))):
    sun = bpy.data.objects.new(name, bpy.data.lights.new(name, "SUN"))
    sun.data.energy = energy
    sun.rotation_euler = [math.radians(a) for a in rot]
    scene.collection.objects.link(sun)
bpy.ops.mesh.primitive_plane_add(size=30)
ground = ctx.active_object
mat = bpy.data.materials.new("Ground")
mat.use_nodes = True
mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.35, 0.36, 0.38, 1)
ground.data.materials.append(mat)
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
scene.collection.objects.link(cam)
scene.camera = cam
scene.render.engine = "BLENDER_EEVEE"
scene.render.resolution_x, scene.render.resolution_y = 520, 640
ctx.view_layer.objects.active = arm


def shot(name, target, offset, lens=50):
    cam.data.lens = lens
    cam.location = target + offset
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = os.path.join(TMP, name)
    bpy.ops.render.render(write_still=True)
    return scene.render.filepath + ".png"


def strip(files, out, w=420):
    from PIL import Image
    ims = [Image.open(f).convert("RGB") for f in files]
    ims = [im.resize((w, int(im.height * w / im.width))) for im in ims]
    sheet = Image.new("RGB", (w * len(ims), ims[0].height))
    for i, im in enumerate(ims):
        sheet.paste(im, (i * w, 0))
    sheet.save(os.path.join(OUT, out), optimize=True)
    print("STRIP", out)


# -- hair: the mesh and the strands -------------------------------------------------------------
head = arm.matrix_world @ arm.pose.bones["head"].head + Vector((0, 0, 0.06))
scene.render.resolution_x, scene.render.resolution_y = 520, 520
if os.environ.get("DOCS_HAIR"):
    a = shot("hair_mesh", head, Vector((-0.45, -0.75, 0.08)), lens=70)
bpy.ops.layfigure.hair_convert(name=hair_mesh.name)
if os.environ.get("DOCS_HAIR"):
    b = shot("hair_curves", head, Vector((-0.45, -0.75, 0.08)), lens=70)
    strip([a, b], "hair.png", w=520)
strands = hair.curves_of(hair_mesh)
if strands is not None and strands.get("layfigure_hair_sim"):
    hair.set_simulation(strands, False)       # 20 000 strands over every frame take many GB, and do not show here
if os.environ.get("DOCS_ONLY_HAIR"):
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
    print("RENDER EXAMPLES OK")
    raise SystemExit(0)

# -- motion: walk, then sit, lie down, sit up, stand ----------------------------------------------
bpy.ops.layfigure.marionette_build()
for o in bpy.data.objects:                    # the marionette's helpers never render
    if o.name.startswith(("MB ", "MJ ", "MS ", "MX ")) or "Floor" in o.name:
        o.hide_render = True
for c in arm.layfigure_marionette.controllers:
    h = bpy.data.objects.get(c.handle)
    if h:
        h.hide_render = True
scene.frame_set(1)
pos0, _yaw = walk.facing(ctx, arm)
w_info = walk.walk_to(ctx, arm, pos0 + Vector((0, -1.6, 0)))
scene.frame_set(w_info["frame_end"])          # carry on from where the walk ends (as the button does)
marks = []
for goal in ("SIT", "LAY", "SIT", "STAND"):
    info = transition.change_posture(ctx, arm, goal)
    marks.append((goal, info["frame_start"] + info["frames"] // 2, info["frame_end"]))
scene.frame_start, scene.frame_end = 1, marks[-1][2]
scene.frame_set(1)
scene.render.resolution_x, scene.render.resolution_y = 480, 640
walk_frames = [1 + k * (w_info["frame_end"] - 1) // 5 for k in range(1, 6)]
want = {f: f"walk_{f}" for f in walk_frames}
for goal, mid, end in marks:
    want[end] = f"posture_{end}"
files = {}
for f in range(1, scene.frame_end + 1):       # in order
    scene.frame_set(f)
    if f in want:
        hip = arm.matrix_world @ arm.pose.bones["pelvis"].head
        files[f] = shot(want[f], Vector((hip.x, hip.y, 0.75)), Vector((-3.4, -0.6, 0.15)), lens=50)
strip([files[f] for f in walk_frames], "walk.png")
strip([files[end] for _g, _m, end in marks], "postures.png")
import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)          # the single frames are only for the strips
print("RENDER EXAMPLES OK")

"""Metallic and detail normal maps: metal only where its map says so, the pores of a skin alone and over a normal map,
tiled, at their strength, and switched off. Made-up maps, rendered with Cycles; needs no library.

    blender -b --factory-startup --python-exit-code 1 --python tests/maps_check.py
"""
import os
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from layfigure.bl.build import make_material  # noqa: E402

HERE, SIZE = tempfile.mkdtemp(prefix="layfigure-maps-"), 32


class Files:
    """The one thing make_material asks of a library."""

    def resolve(self, path):
        full = os.path.join(HERE, path)
        return full if os.path.isfile(full) else None


def picture(name, left, right):
    """A map with one colour in its left half and one in its right."""
    image = bpy.data.images.new(name, 64, 64, is_data=True, float_buffer=False)
    px = np.ones((64, 64, 4), np.float32)
    px[:, :32, :3], px[:, 32:, :3] = left, right
    image.pixels.foreach_set(px.ravel())
    image.filepath_raw, image.file_format = os.path.join(HERE, name), "PNG"
    image.save()
    bpy.data.images.remove(image)
    return name


def sloped(x, y):
    """The colour of a normal that leans by x and y."""
    n = np.array([x, y, 1.0])
    return n / np.linalg.norm(n) * 0.5 + 0.5


def channel(value, image=None):
    return {"value": value, "image": image}


for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
bpy.ops.mesh.primitive_plane_add(size=2)
plane, scene = bpy.context.object, bpy.context.scene
camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
scene.collection.objects.link(camera)
camera.location, camera.data.type, camera.data.ortho_scale, scene.camera = (0, 0, 3), "ORTHO", 2, camera
scene.render.engine, scene.cycles.samples, scene.cycles.use_denoising = "CYCLES", 1, False
scene.render.resolution_x = scene.render.resolution_y = SIZE
scene.view_settings.view_transform = "Raw"
scene.render.image_settings.file_format, scene.render.image_settings.color_depth = "PNG", "16"


def seen(material, socket):
    """What reaches an input of the shader at every point of the plane, rendered as light. Normals as n / 2 + 0.5."""
    tree = material.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    end = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL")
    light, into = tree.nodes.new("ShaderNodeEmission"), shader.inputs[socket]
    if not into.links:
        return None
    source = into.links[0].from_socket
    if socket == "Normal":
        half = tree.nodes.new("ShaderNodeVectorMath")
        half.operation, half.inputs[1].default_value, half.inputs[2].default_value = "MULTIPLY_ADD", (0.5,) * 3, (0.5,) * 3
        tree.links.new(source, half.inputs[0])
        source = half.outputs[0]
    tree.links.new(source, light.inputs["Color"])
    tree.links.new(light.outputs[0], end.inputs["Surface"])
    plane.data.materials.clear()
    plane.data.materials.append(material)
    scene.render.filepath = os.path.join(HERE, "seen.png")
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(scene.render.filepath)
    image.colorspace_settings.name = "Non-Color"
    px = np.array(image.pixels[:], np.float32).reshape(SIZE, SIZE, -1)[..., :3]
    bpy.data.images.remove(image)
    return px


def halves(px):
    return px[4:-4, 3:13].mean((0, 1)), px[4:-4, 19:29].mean((0, 1))


def lean(color):
    n = color * 2 - 1
    return n[:2] / n[2]


FLAT, lib = (0.5, 0.5, 1.0), Files()
buckle = picture("buckle.png", (0, 0, 0), (1, 1, 1))

# Metal
mat = make_material(lib, "Belt", {"Metallic Weight": channel(1, buckle)})
left, right = halves(seen(mat, "Metallic"))
print("METAL", left.round(2), right.round(2))
assert left.max() < 0.02 and right.min() > 0.98, "only the buckle is metal"
left, right = halves(seen(make_material(lib, "Worn", {"Metallic Weight": channel(0.5, buckle)}), "Metallic"))
assert left.max() < 0.02 and abs(right.mean() - 0.5) < 0.02, right
for weight, image, metal in ((1, None, 1.0), (0, buckle, 0.0), (1, "lost.png", 0.0)):
    shader = next(n for n in make_material(lib, "Plain", {"Metallic Weight": channel(weight, image)}).node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    assert not shader.inputs["Metallic"].links and shader.inputs["Metallic"].default_value == metal, (weight, image)

# Pores
folds, pores = picture("folds.png", sloped(0.4, 0), sloped(0.4, 0)), picture("pores.png", FLAT, sloped(0, 0.3))
detail = {"Detail Normal Map": channel(1, pores), "Detail Weight": channel(1), "Detail Enable": channel(True)}


def slopes(channels, uv=None):
    return [lean(h) for h in halves(seen(make_material(lib, "Skin", channels, uv), "Normal"))]


left, right = slopes(detail)
print("PORES", left.round(2), right.round(2))
assert np.allclose(left, 0, atol=0.02) and np.allclose(right, (0, 0.3), atol=0.02)
left, right = slopes({"Normal Map": channel(1, folds)} | detail)
print("OVER FOLDS", left.round(2), right.round(2))
assert np.allclose(left, (0.4, 0), atol=0.02) and np.allclose(right, (0.4, 0.3), atol=0.04)
half = slopes({"Normal Map": channel(1, folds)} | detail | {"Detail Weight": channel(0.5)})[1]
assert np.allclose(half, (0.4, 0.15), atol=0.03), half
assert np.allclose(slopes({"Normal Map": channel(1, folds)}), (0.4, 0), atol=0.02), "a normal map alone stays as it was"
# DAZ files hold switches as true and false or as 1 and 0; one that says nothing is on
for on in ({"Detail Enable": channel(1)}, {"Detail Enable": channel(None)}):
    assert np.allclose(slopes(detail | on)[1], (0, 0.3), atol=0.02), on
for off in ({"Detail Enable": channel(False)}, {"Detail Enable": channel(0)}, {"Detail Enable": channel(0.0)}, {"Detail Weight": channel(0)}, {"Detail Normal Map": channel(1, "lost.png")}):
    assert seen(make_material(lib, "Off", detail | off), "Normal") is None, off

# Tiled twice across: the first quarter is flat, the second leans, and so on. With the UV map named, and without
for uv in (None, plane.data.uv_layers.active.name):
    px = seen(make_material(lib, "Tiled", detail | {"Detail Horizontal Tiles": channel(2)}, uv), "Normal")
    quarters = [lean(px[4:-4, k * 8 + 2:k * 8 + 6].mean((0, 1)))[1] for k in range(4)]
    print("TILED", np.round(quarters, 2))
    assert np.allclose(quarters, (0, 0.3, 0, 0.3), atol=0.03), quarters
print("MAPS OK")

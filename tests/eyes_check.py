"""Genesis 9 eyes: the iris lies over the pupil of the mesh, and iris and sclera presets keep each other's layer, in either
order, on both eyes.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python-exit-code 1 --python tests/eyes_check.py
"""
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl.common import figure_of, get_library, meshes_of  # noqa: E402

G9 = "/People/Genesis 9/"
PRESETS = G9 + "Materials/Daz Originals/Base Materials/Eyes/"
EYES, SCLERA, IRIS = (G9 + "Anatomy/Daz Originals/Base Anatomy/Genesis 9 Eyes.duf", PRESETS + "Sclera/G9 Sclera 01 Light.duf",
                      PRESETS + "Iris Brown/G9 Iris 02 Hazel.duf")

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
bpy.ops.layfigure.scan()
if not all(get_library().resolve(p) for p in (EYES, SCLERA, IRIS)):
    print("SKIP: the Genesis 9 eyes of the Starter Essentials are not in this library")
    sys.exit(0)
bpy.ops.layfigure.load(path=G9 + "Genesis 9.duf")
arm = figure_of(bpy.context.active_object)


def put_on(path):
    bpy.context.view_layer.objects.active = arm
    assert bpy.ops.layfigure.load(path=path) == {"FINISHED"}, path


def looks():
    """For each eye: the brightness of its map in the middle of the eye, in the iris, and the colour of the white."""
    eyes, out = next(o for o in meshes_of(arm) if "Eyes" in o.name), {}
    uv = np.empty(len(eyes.data.loops) * 2, np.float32)
    eyes.data.uv_layers.active.uv.foreach_get("vector", uv)
    uv = uv.reshape(-1, 2)
    for i, slot in enumerate(eyes.material_slots):
        node = next((n for n in slot.material.node_tree.nodes if n.type == "TEX_IMAGE" and n.outputs["Color"].links
                     and n.outputs["Color"].links[0].to_socket.name == "Base Color"), None)
        if node is None:
            continue
        loops = [k for p in eyes.data.polygons if p.material_index == i for k in p.loop_indices]
        x, y = (uv[loops].min(0) + uv[loops].max(0)) / 2 * 512
        small = node.image.copy()
        small.scale(512, 512)
        px = np.array(small.pixels[:], np.float32).reshape(512, 512, -1)[..., :3]
        bpy.data.images.remove(small)
        yy, xx = np.mgrid[:512, :512]
        r = np.hypot(yy - y, xx - x)
        out[slot.material.get("layfigure_group")] = (float(px[r < 6].mean()), float(px[(r > 20) & (r < 35)].mean()),
                                                     tuple(px[(r > 75) & (r < 95)].mean(0).round(2).tolist()))
    return out


put_on(EYES)
put_on(IRIS)
alone = looks()
put_on(SCLERA)
after = looks()
put_on(IRIS)
again = looks()
print("IRIS", alone, "\nTHEN SCLERA", after, "\nTHEN IRIS", again)
assert set(alone) == set(after) == {"Eye Left", "Eye Right"}, alone
for eye in alone:
    for seen in (alone[eye], after[eye], again[eye]):
        assert seen[0] < 0.25 and seen[1] < 0.6, f"{eye}: no pupil in the middle of the eye {seen}"
    assert min(alone[eye][2]) > 0.95 and max(after[eye][2]) < 0.9, f"{eye}: the sclera is missing"
    assert np.allclose(after[eye][2], again[eye][2], atol=0.01), f"{eye}: the iris preset took the sclera away"
print("EYES OK")

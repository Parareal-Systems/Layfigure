"""Hair: mesh hair becomes hair curves attached to the head; they follow it and simulate.

    LAYFIGURE_LIBRARY=... [LAYFIGURE_TEST_OUT=dir] blender -b --factory-startup --python tests/hair_check.py
"""
import math
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import hair, runtime  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
ctx, scene = bpy.context, bpy.context.scene
scene.render.fps = 24
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(ctx.active_object)
body = runtime.base_mesh(arm)
for top in ("/People/Genesis 9/Clothing/Bardot Outfit/Bardot Top.duf",):
    ctx.view_layer.objects.active = arm
    if os.path.exists(os.environ["LAYFIGURE_LIBRARY"] + top):
        bpy.ops.layfigure.load(path=top)
HAIRS = os.environ.get("LAYFIGURE_TEST_HAIRS", "/People/Genesis 9/Hair/Toulouse Hair/Toulouse Hair.duf;"
                                            "/People/Genesis 9/Hair/Aldora/Aldora Hair.duf").split(";")
out = os.environ.get("LAYFIGURE_TEST_OUT")
for path in HAIRS:
    ctx.view_layer.objects.active = arm
    before = {o.name for o in bpy.data.objects}
    bpy.ops.layfigure.load(path=path)
    mesh = next(o for o in bpy.data.objects if o.name not in before and o.type == "MESH" and hair.is_hair(o))
    t0 = time.time()
    assert bpy.ops.layfigure.hair_convert(name=mesh.name) == {"FINISHED"}
    curves = hair.curves_of(mesh)
    dg = ctx.evaluated_depsgraph_get()
    ev = curves.evaluated_get(dg)
    n_eval = len(ev.data.curves)
    print(f"HAIR {os.path.basename(path)}: {len(curves.data.curves)} guides -> {n_eval} strands in {time.time() - t0:.1f} s; "
          f"styled {curves.layfigure_sim.stiffness > 0.9}")

    def roots_gap():
        dg = ctx.evaluated_depsgraph_get()
        evb = body.evaluated_get(dg)
        me = evb.to_mesh()
        me.calc_loop_triangles()
        from mathutils.bvhtree import BVHTree
        tree = BVHTree.FromPolygons([body.matrix_world @ v.co for v in me.vertices], [t.vertices[:] for t in me.loop_triangles], all_triangles=True)
        evb.to_mesh_clear()
        evc = curves.evaluated_get(dg).data
        pos = np.empty(len(evc.points) * 3)
        evc.attributes["position"].data.foreach_get("vector", pos)
        pos = pos.reshape(-1, 3)
        offs = np.empty(len(evc.curves) + 1, np.int64)
        offs[:-1] = [c.first_point_index for c in evc.curves]
        roots = pos[offs[:-1]]
        mw = curves.matrix_world
        gaps = [tree.find_nearest(mw @ Vector(p))[3] for p in roots[:: max(1, len(roots) // 400)]]
        return float(np.median(gaps)), float(np.percentile(gaps, 95)), len(roots)

    med, p95, n = roots_gap()
    print(f"  at rest: strand roots {med * 1000:.1f} mm from the skin (95% within {p95 * 1000:.1f} mm), {n} strands")
    assert med < 0.02
    # turn the head: the hair goes with it
    hb = arm.pose.bones["head"]
    hb.rotation_mode = "QUATERNION"
    hb.rotation_quaternion = Matrix.Rotation(math.radians(35), 4, "Z").to_quaternion()
    med2, p95_2, _n = roots_gap()
    print(f"  head turned 35 deg: roots {med2 * 1000:.1f} mm from the skin (95% within {p95_2 * 1000:.1f} mm)")
    assert med2 < 0.02
    hb.rotation_quaternion = (1, 0, 0, 0)
    # simulate a few frames from the start
    scene.frame_start, scene.frame_end = 1, 30
    for f in range(1, 31):
        if f == 10:
            hb.rotation_quaternion = Matrix.Rotation(math.radians(30), 4, "Z").to_quaternion()
            hb.keyframe_insert("rotation_quaternion", frame=10)
        scene.frame_set(f)
    def tips():
        evc = curves.evaluated_get(ctx.evaluated_depsgraph_get()).data
        pos = np.empty(len(evc.points) * 3)
        evc.attributes["position"].data.foreach_get("vector", pos)
        return pos.reshape(-1, 3)
    sim_pos = tips()
    # the same frames following the head only: the difference is the hair's own motion
    curves["layfigure_hair_sim"] = False
    hair.apply_settings(curves)
    scene.frame_set(1)
    scene.frame_set(30)
    follow = tips()
    moved = np.linalg.norm(sim_pos - follow, axis=1)
    curves["layfigure_hair_sim"] = True
    hair.apply_settings(curves)
    print(f"  simulated 30 frames: finite {np.isfinite(sim_pos).all()}; the hair's own motion after the head "
          f"turn: median {np.median(moved) * 1000:.1f} mm, most {np.percentile(moved, 99) * 1000:.0f} mm")
    assert np.isfinite(sim_pos).all() and np.percentile(moved, 99) > 0.002 and np.median(moved) < 0.05
    if out:
        scene.frame_set(1)
        cam = bpy.data.objects.get("Cam") or bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        if cam.name not in scene.collection.objects:
            scene.collection.objects.link(cam)
        scene.camera = cam
        if "Sun" not in bpy.data.objects:
            sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN")); sun.data.energy = 3
            scene.collection.objects.link(sun); sun.rotation_euler = (math.radians(40), 0, math.radians(30))
        h = arm.matrix_world @ arm.pose.bones["head"].head
        cam.data.lens = 60
        cam.location = h + Vector((-0.55, -0.75, 0.15))
        cam.rotation_euler = (h + Vector((0, 0, 0.05)) - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.engine = "BLENDER_EEVEE"; scene.render.resolution_x, scene.render.resolution_y = 360, 360
        for tag, show_mesh in (("curves", False), ("mesh", True)):
            mesh.hide_render = not show_mesh
            curves.hide_render = show_mesh
            scene.render.filepath = os.path.join(out, f"hair_{os.path.basename(path)[:-4]}_{tag}")
            bpy.ops.render.render(write_still=True)
        mesh.hide_render, curves.hide_render = True, False
    curves.hide_viewport = curves.hide_render = True        # one hair at a time in the renders
    mesh.hide_render = True
print("HAIR OK")

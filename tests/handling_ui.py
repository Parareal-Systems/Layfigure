"""Real window: start physics through the operator, select the Head controller like a click
would, nudge it, and screenshot the panel and gizmos.

    LAYFIGURE_LIBRARY=... LAYFIGURE_TEST_OUT=dir blender --factory-startup <any .blend> --python tests/handling_ui.py

Use --factory-startup so your own Blender profile and installed add-ons stay out of it; passing a
.blend file skips the splash screen.

Windowed runs must not touch your own Blender profile (recent files, window layout): point
BLENDER_USER_CONFIG and BLENDER_USER_SCRIPTS at a throwaway folder, e.g.
    BLENDER_USER_CONFIG=<scratch>/config BLENDER_USER_SCRIPTS=<scratch>/scripts blender --factory-startup ...
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import marionette, ui  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

ui._Panel.bl_category = "Item"
ui.LAYFIGURE_PT_content.bl_options = {"DEFAULT_CLOSED"}
ui.LAYFIGURE_PT_shaping.bl_options = {"DEFAULT_CLOSED"}
ui.LAYFIGURE_PT_marionette.bl_options = set()
layfigure.register()
out = os.environ["LAYFIGURE_TEST_OUT"]
state = {}


def view_override():
    for area in bpy.context.window.screen.areas:
        if area.type == "VIEW_3D":
            region = next(r for r in area.regions if r.type == "WINDOW")
            return {"area": area, "region": region}


def setup():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.scan()
    bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
    arm = figure_of(bpy.context.active_object)
    state["arm"] = arm
    bpy.ops.layfigure.marionette_build()
    ov = view_override()
    ov["area"].spaces.active.show_region_ui = True
    with bpy.context.temp_override(**ov):
        bpy.ops.layfigure.marionette_start()
        bpy.ops.view3d.view_axis(type="FRONT")
    idx = next(i for i, c in enumerate(arm.layfigure_marionette.controllers) if c.name == "Head")
    bpy.ops.layfigure.marionette_select(index=idx)
    head = bpy.context.active_object
    state["head"], state["p0"] = head, head.location.copy()
    with bpy.context.temp_override(**view_override()):
        bpy.ops.view3d.view_selected()
        r3d = view_override()["area"].spaces.active.region_3d
        r3d.view_distance = 1.4
    print("RUNNING", marionette.running(arm), "| frame", bpy.context.scene.frame_current, "| playing", bpy.context.screen.is_animation_playing,
          "| active", head.name, "| figure clickable", not arm.hide_select)
    return None


def gizmo_state():
    v = view_override()["area"].spaces.active
    print("GIZMO show", v.show_gizmo, "| context", v.show_gizmo_context, "| obj translate", v.show_gizmo_object_translate,
          "rotate", v.show_gizmo_object_rotate, "| tool", bpy.context.workspace.tools.from_space_view3d_mode("OBJECT").idname)


def nudge():
    gizmo_state()
    # what dragging the red arrow does: the transform operator on the selected controller
    with bpy.context.temp_override(**view_override()):
        r = bpy.ops.transform.translate(value=(0.08, 0.0, 0.0), orient_type="GLOBAL")
        r2 = bpy.ops.transform.rotate(value=0.5, orient_axis="Z", orient_type="GLOBAL")
    print("TRANSFORM", r, r2, "| handle at", [round(c, 3) for c in state["head"].location])
    return None


def shoot():
    arm = state["arm"]
    hb = bpy.data.objects[next(s.body for s in arm.layfigure_marionette.segments if s.name == "head")]
    print("FRAME now", bpy.context.scene.frame_current); print("HEAD BODY moved", round((hb.matrix_world.translation.x - state["p0"].x) * 100, 1), "cm in x (handle +8)")
    bpy.ops.screen.screenshot(filepath=os.path.join(out, "handling.png"))
    with bpy.context.temp_override(**view_override()):
        bpy.ops.layfigure.marionette_stop(keep=True)
    print("STOPPED", "| running", marionette.running(arm), "| figure clickable", not arm.hide_select,
          "| playing", bpy.context.screen.is_animation_playing)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(setup, first_interval=1.0)
bpy.app.timers.register(nudge, first_interval=4.0)
bpy.app.timers.register(shoot, first_interval=8.0)

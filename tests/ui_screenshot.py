"""Open Blender with the panel visible, exercise the draw code, save a screenshot, quit.

    LAYFIGURE_LIBRARY=... LAYFIGURE_TEST_OUT=dir blender --factory-startup --python tests/ui_screenshot.py

Windowed runs must not touch your own Blender profile (recent files, window layout): point
BLENDER_USER_CONFIG and BLENDER_USER_SCRIPTS at a throwaway folder, e.g.
    BLENDER_USER_CONFIG=<scratch>/config BLENDER_USER_SCRIPTS=<scratch>/scripts blender --factory-startup ...
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import ui  # noqa: E402

ui._Panel.bl_category = "Item"      # the tab that is open by default, so the panels draw
if os.environ.get("LAYFIGURE_TEST_SLIDERS"):
    ui.LAYFIGURE_PT_content.bl_options = {"DEFAULT_CLOSED"}
    ui.LAYFIGURE_PT_shaping.bl_options = set() if os.environ.get("LAYFIGURE_TEST_SEARCH") else {"DEFAULT_CLOSED"}
layfigure.register()
out = os.path.join(os.environ["LAYFIGURE_TEST_OUT"], os.environ.get("LAYFIGURE_TEST_TAG", "ui") + ".png")
os.makedirs(os.path.dirname(out), exist_ok=True)


def setup():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.scan()
    bpy.ops.layfigure.load(path=os.environ.get("LAYFIGURE_TEST_CHARACTER", "/People/Genesis 9/Genesis 9.duf"))
    wm = bpy.context.window_manager
    tab = os.environ.get("LAYFIGURE_TEST_TAB", "CHARACTER")
    wm.layfigure.content_kind = tab
    opened = []
    for i, it in enumerate(wm.layfigure.content):
        if it.tab == tab and it.depth == 0 and it.children and len(opened) < int(os.environ.get("LAYFIGURE_TEST_OPEN", "1")) \
                and os.environ.get("LAYFIGURE_TEST_OPEN_NAME", "") in it.name:
            opened.append(it.key)
            wm.layfigure.content_index = i
    wm.layfigure.expanded = "\n".join(opened)
    if os.environ.get("LAYFIGURE_TEST_SEARCH"):
        wm.layfigure.search = os.environ["LAYFIGURE_TEST_SEARCH"]
        wm.layfigure.sex_filter = os.environ.get("LAYFIGURE_TEST_SEX", "AUTO")
    if os.environ.get("LAYFIGURE_TEST_MARIONETTE"):
        bpy.ops.layfigure.marionette_build()
        for pt in (ui.LAYFIGURE_PT_marionette, ui.LAYFIGURE_PT_poses):
            pt.bl_options = set()
        bpy.utils.unregister_class(ui.LAYFIGURE_PT_marionette)
        bpy.utils.register_class(ui.LAYFIGURE_PT_marionette)
        bpy.utils.unregister_class(ui.LAYFIGURE_PT_poses)
        bpy.utils.register_class(ui.LAYFIGURE_PT_poses)
    for area in bpy.context.window.screen.areas:
        if area.type == "VIEW_3D":
            area.spaces.active.show_region_ui = True
            for region in area.regions:
                if region.type == "WINDOW":
                    with bpy.context.temp_override(area=area, region=region):
                        bpy.ops.view3d.view_all()
    return None


def scroll():
    for area in bpy.context.window.screen.areas:
        if area.type == "VIEW_3D":
            for region in area.regions:
                if region.type == "UI":
                    with bpy.context.temp_override(area=area, region=region):
                        bpy.ops.view2d.scroll_down(deltay=int(os.environ.get("LAYFIGURE_TEST_SCROLL", "0")))
    return None


def shoot():
    bpy.ops.screen.screenshot(filepath=out)
    print("UI SCREENSHOT", out)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(setup, first_interval=1.0)
if os.environ.get("LAYFIGURE_TEST_SCROLL"):
    bpy.app.timers.register(scroll, first_interval=4.0)
bpy.app.timers.register(shoot, first_interval=6.0)

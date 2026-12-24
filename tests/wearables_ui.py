"""Real window: the Wearables section with a simulated skirt, a top and converted hair; screenshot.

    BLENDER_USER_CONFIG=<scratch>/config BLENDER_USER_SCRIPTS=<scratch>/scripts LAYFIGURE_LIBRARY=... LAYFIGURE_TEST_OUT=dir \\
        blender --factory-startup <any .blend> --python tests/wearables_ui.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import hair, ui  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

ui._Panel.bl_category = "Item"
ui.LAYFIGURE_PT_content.bl_options = {"DEFAULT_CLOSED"}
ui.LAYFIGURE_PT_figure.bl_options = {"DEFAULT_CLOSED"}
layfigure.register()
out = os.path.join(os.environ["LAYFIGURE_TEST_OUT"], "wearables.png")


def setup():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.scan()
    bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
    arm = figure_of(bpy.context.active_object)
    for p in ("/People/Genesis 9/Clothing/Bardot Outfit/Bardot Skirt.duf", "/People/Genesis 9/Clothing/Bardot Outfit/Bardot Top.duf",
              "/People/Genesis 9/Hair/Toulouse Hair/Toulouse Hair.duf"):
        bpy.context.view_layer.objects.active = arm
        bpy.ops.layfigure.load(path=p)
    worn = ui._worn(arm)
    print("WORN", [(k, o.name) for k, o in worn])
    skirt = next(o for k, o in worn if "Skirt" in o.name)
    hair_mesh = next(o for k, o in worn if k == "HAIR")
    print("SIM", bpy.ops.layfigure.wearable_sim(name=skirt.name))
    print("HAIR", bpy.ops.layfigure.hair_convert(name=hair_mesh.name))
    bpy.context.window_manager.layfigure.wear_active = skirt.name
    bpy.context.window_manager.layfigure.content_kind = "CLOTHES"
    bpy.context.window_manager.layfigure.content_search = "bardot"
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    for area in bpy.context.window.screen.areas:
        if area.type == "VIEW_3D":
            area.spaces.active.show_region_ui = True
            for region in area.regions:
                if region.type == "WINDOW":
                    with bpy.context.temp_override(area=area, region=region):
                        bpy.ops.view3d.view_all()
    return None


def shoot():
    bpy.ops.screen.screenshot(filepath=out)
    print("UI SCREENSHOT", out)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(setup, first_interval=1.0)
bpy.app.timers.register(shoot, first_interval=12.0)

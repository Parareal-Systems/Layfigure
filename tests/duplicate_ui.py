"""Real window: the add-on completes a figure copied with Shift+D (also right after G, or with G pressed straight
after) and Alt+D, by itself, once the move is confirmed.

    BLENDER_USER_CONFIG=<scratch>/config BLENDER_USER_SCRIPTS=<scratch>/scripts LAYFIGURE_LIBRARY=... \\
        blender --factory-startup --enable-event-simulate --python tests/duplicate_ui.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl import common, hair  # noqa: E402

layfigure.register()
ctx = bpy.context
state = {"failed": []}


def view():
    win = ctx.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    return win, area, next(r for r in area.regions if r.type == "WINDOW")


def invoke(op, **kw):
    win, area, region = view()
    with ctx.temp_override(window=win, area=area, region=region):
        op("INVOKE_DEFAULT", **kw)
    x, y = area.x + area.width // 2, area.y + area.height // 2
    win.event_simulate("MOUSEMOVE", "NOTHING", x=x + 80, y=y)
    win.event_simulate("RET", "PRESS")
    win.event_simulate("RET", "RELEASE")


def select_figure(arm):
    for o in ctx.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    ctx.view_layer.objects.active = arm
    win, area, region = view()
    with ctx.temp_override(window=win, area=area, region=region):
        bpy.ops.object.select_grouped(type="CHILDREN_RECURSIVE", extend=True)


def setup():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.scan()
    ctx.window_manager.layfigure.auto_skin = False
    bpy.ops.layfigure.load(path="/People/Genesis 9/Genesis 9.duf")
    arm = common.figure_of(ctx.active_object)
    ctx.view_layer.objects.active = arm
    bpy.ops.layfigure.load(path="/People/Genesis 9/Hair/Daz Originals/Base Hair/G9 Base dForce Pixie Hair.duf")
    state["arm"] = arm


def check(tag):
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.layfigure.is_figure]
    ids = [a.get("layfigure_uid") for a in arms]
    owners = sorted(common.figure_of(hair.source_of(o)).name for o in bpy.data.objects if o.get("layfigure_strands_of"))
    ok = len(set(ids)) == len(ids) and owners == sorted(a.name for a in arms)
    print(f"{tag}: {len(arms)} figures, ids distinct {len(set(ids)) == len(ids)}, strand hair on {owners} -> "
          f"{'ok' if ok else 'FAILED'}", flush=True)
    if not ok:
        state["failed"].append(tag)


STEPS = [
    (1.0, setup),
    (5.0, lambda: (select_figure(state["arm"]), invoke(bpy.ops.transform.translate))),          # G first
    (6.0, lambda: (select_figure(state["arm"]), invoke(bpy.ops.object.duplicate_move))),        # then Shift+D
    (9.0, lambda: check("G then Shift+D")),
    (9.5, lambda: (select_figure(state["arm"]), invoke(bpy.ops.object.duplicate_move),          # Shift+D, at once G
                   invoke(bpy.ops.transform.translate))),
    (13.0, lambda: check("Shift+D then G straight away")),
    (13.5, lambda: (select_figure(state["arm"]), invoke(bpy.ops.object.duplicate_move_linked))),  # Alt+D
    (17.0, lambda: check("Alt+D")),
    (17.5, lambda: (print("DUPLICATE UI " + ("OK" if not state["failed"] else f"FAILED {state['failed']}"),
                          flush=True), bpy.ops.wm.quit_blender())),
]
for t, fn in STEPS:
    bpy.app.timers.register(lambda fn=fn: (fn(), None)[1], first_interval=t)

"""Capture one user-guide screenshot of the Layfigure sidebar (needs a real window).

    docs/scripts/capture_all.sh        (from the Layfigure folder; runs every shot)

Each run takes DOCS_SHOT (content, shaping, wearables, textures, poses, marionette, speech, drag-pose,
marionette-running). One shot per run: Blender remembers which panels are open. The runs use
a throwaway BLENDER_USER_CONFIG / BLENDER_USER_SCRIPTS so your own Blender profile (recent
files, layout) is not touched. Needs only Genesis 9 Starter Essentials: point LAYFIGURE_LIBRARY at a
library with nothing else in it, since the Content and Textures lists show what it holds.
"""
import json
import math
import os
import sys

import bpy
from mathutils import Euler, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
import layfigure  # noqa: E402
from layfigure.bl import cloth, drag, hair, marionette, ui  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402

OUT = os.path.abspath(os.environ.get("DOCS_SHOTS", "docs/public/shots"))
os.makedirs(OUT, exist_ok=True)
# Scripts cannot pick the sidebar tab directly; the capture runs with --enable-event-simulate
# and Ctrl-scrolls over the sidebar (Blender's own tab cycling) until the Layfigure panels draw.
SHOT = os.environ.get("DOCS_SHOT", "content")
OPEN = {"content": ("LAYFIGURE_PT_content",), "shaping": ("LAYFIGURE_PT_figure", "LAYFIGURE_PT_shaping"),
        "wearables": ("LAYFIGURE_PT_wearables",), "textures": ("LAYFIGURE_PT_textures",), "poses": ("LAYFIGURE_PT_poses", "LAYFIGURE_PT_pose_library"),
        "marionette": ("LAYFIGURE_PT_marionette",), "speech": ("LAYFIGURE_PT_speech",),
        "drag-pose": ("LAYFIGURE_PT_marionette",), "marionette-running": ("LAYFIGURE_PT_marionette",)}[SHOT]
PANELS = [c for c in ui.CLASSES if c.__name__.startswith("LAYFIGURE_PT")]
for c in PANELS:                     # a panel's open state is fixed the first time it is drawn
    c.bl_options = set() if c.__name__ in OPEN else {"DEFAULT_CLOSED"}
import time  # noqa: E402
DRAWN = [0.0]
for c in PANELS:
    def wrap(orig):
        def draw(self, context):
            DRAWN[0] = time.time()
            return orig(self, context)
        return draw
    c.draw = wrap(c.draw)
layfigure.register()
state = {}


def open_only(*names):
    """(Panels are opened at registration, see OPEN.)"""


def view(loc, dist, rot_deg, shading="SOLID"):
    for area in bpy.context.window.screen.areas:
        if area.type == "VIEW_3D":
            sp = area.spaces.active
            sp.show_region_ui = True
            sp.shading.type = shading
            if shading == "SOLID":
                sp.shading.color_type = "TEXTURE"         # shows at once (no shader compiling)
                sp.shading.light = "STUDIO"
            sp.overlay.show_floor = True
            sp.overlay.show_bones = SHOT == "drag-pose"     # the skeleton only where it is the point
            r3d = sp.region_3d
            r3d.view_perspective = "PERSP"
            r3d.view_location = Vector(loc)
            r3d.view_distance = dist
            r3d.view_rotation = Euler([math.radians(a) for a in rot_deg]).to_quaternion()


def ui_region():
    for area in bpy.context.window.screen.areas:
        if area.type == "VIEW_3D":
            for r in area.regions:
                if r.type == "UI":
                    return area, r
    return None, None


def show_layfigure_tab(tries=[0]):
    """Click down the sidebar's tab strip, a little further each time, until the Layfigure panels
    are the ones drawing. Returns True once they are."""
    area, r = ui_region()
    if r is None:
        return False
    if time.time() - DRAWN[0] < 0.6 and tries[0] > 0:
        return True
    step = 14
    x = r.x + r.width - 9                        # the tab strip, on the region's right edge
    y = r.y + r.height - 24 - step * tries[0]
    if y < r.y:
        return False
    win = bpy.context.window
    win.event_simulate("MOUSEMOVE", "NOTHING", x=x, y=y)
    win.event_simulate("LEFTMOUSE", "PRESS", x=x, y=y)
    win.event_simulate("LEFTMOUSE", "RELEASE", x=x, y=y)
    DRAWN[0] = 0.0
    tries[0] += 1
    return False


def sidebar_rect():
    win = bpy.context.window
    for area in win.screen.areas:
        if area.type == "VIEW_3D":
            for r in area.regions:
                if r.type == "UI":
                    return {"x": r.x, "y": r.y, "w": r.width, "h": r.height, "win_w": win.width, "win_h": win.height,
                            "area_x": area.x, "area_y": area.y, "area_w": area.width, "area_h": area.height}
    return {}


def redraw():
    for area in bpy.context.window.screen.areas:
        area.tag_redraw()
    bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)


def shoot(name, keep_viewport="all", deselect=True):
    if deselect and bpy.context.mode == "OBJECT":
        for o in bpy.context.view_layer.objects:      # the figure stays active, just not highlighted
            o.select_set(False)
    redraw()
    for area in bpy.context.window.screen.areas:
        if area.type == "VIEW_3D":
            r3d = area.spaces.active.region_3d
            print("VIEWDBG", name, tuple(round(x, 2) for x in r3d.view_location), round(r3d.view_distance, 2),
                  tuple(round(x, 2) for x in r3d.view_rotation), r3d.view_perspective,
                  [o.name for o in bpy.context.view_layer.objects if o.visible_get() and o.type == "MESH"][:6])
    path = os.path.join(OUT, f"{name}-full.png")
    bpy.ops.screen.screenshot(filepath=path)
    rect = sidebar_rect()
    rect["viewport"] = keep_viewport
    # where the figure is on screen, so the crop can centre on it
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    area, _r = ui_region()
    win_region = next(rg for rg in area.regions if rg.type == "WINDOW")
    arm = state.get("arm")
    if arm is not None:
        mid = arm.matrix_world @ arm.pose.bones["hip"].head
        p2 = location_3d_to_region_2d(win_region, area.spaces.active.region_3d, mid)
        if p2 is not None:
            rect["fig_x"] = win_region.x + p2.x
    with open(os.path.join(OUT, f"{name}.json"), "w") as f:
        json.dump(rect, f)
    print("SHOT", name)


def setup():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.scan()
    bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
    arm = figure_of(bpy.context.active_object)
    for p in ("/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Eyes.duf",
              "/People/Genesis 9/Anatomy/Daz Originals/Base Anatomy/Genesis 9 Mouth.duf",
              "/People/Genesis 9/Clothing/Daz Originals/Base Clothing/G9 Base Shirt.duf",
              "/People/Genesis 9/Clothing/Daz Originals/Base Clothing/G9 Base Shorts.duf",
              "/People/Genesis 9/Hair/Daz Originals/Base Hair/G9 Base dForce Pixie Hair.duf"):
        bpy.context.view_layer.objects.active = arm
        bpy.ops.layfigure.load(path=p)
    # the shirt simulated as cloth
    cloth.setup(bpy.context, next(o for o in arm.children if "Shirt" in o.name))
    bpy.context.view_layer.objects.active = arm
    # the character's own eye colour (a material preset, applied to the eyes)
    eyes = next((o for o in arm.children if o.type == "MESH" and "Eyes" in o.name), None)
    if eyes is not None:
        bpy.context.view_layer.objects.active = eyes
        bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Daz Originals/Kat G9/Materials/Kat G9 Eyes.duf")
        bpy.context.view_layer.objects.active = arm
        # screenshots only: the eyes' clear outer layer draws as a white shell in the viewport,
        # so it is split off and hidden (renders show the eyes properly)
        idx = [i for i, m in enumerate(eyes.data.materials) if m is not None and "moisture" in m.name.lower()]
        if idx:
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
            eyes.select_set(True)
            bpy.context.view_layer.objects.active = eyes
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="DESELECT")
            for i in idx:
                eyes.active_material_index = i
                bpy.ops.object.material_slot_select()
            bpy.ops.mesh.separate(type="SELECTED")
            bpy.ops.object.mode_set(mode="OBJECT")
            for o in bpy.context.selected_objects:
                if o != eyes:
                    o.hide_viewport = True
                    o.layfigure_mesh.role = ""            # not listed as something worn
            bpy.context.view_layer.objects.active = arm
    worn = ui._worn(arm)
    shirt = next(o for k, o in worn if "Shirt" in o.name)
    hair_mesh = next(o for k, o in worn if k == "HAIR")
    bpy.ops.layfigure.hair_convert(name=hair_mesh.name)
    state.update(arm=arm, shirt=shirt)
    bpy.context.view_layer.objects.active = arm
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    wm = bpy.context.window_manager.layfigure
    wm.content_kind = "CHARACTER"
    for i, it in enumerate(wm.content):
        if it.tab == "CHARACTER" and it.depth == 0 and "Kat" in it.name:
            wm.content_index = i
            break
    open_only("LAYFIGURE_PT_content")
    view((0, 0, 0.9), 5.0, (84, 0, 20))
    return None


STEPS = []


def step(fn):
    STEPS.append(fn)
    return fn


@step
def s_content():
    shoot("content")


@step
def s_figure_shaping():
    wm = bpy.context.window_manager.layfigure
    wm.search = "nose"
    open_only("LAYFIGURE_PT_figure", "LAYFIGURE_PT_shaping")
    view((0, 0, 1.52), 1.3, (86, 0, 15))


@step
def s_shaping_shot():
    shoot("shaping")
    bpy.context.window_manager.layfigure.search = ""


@step
def s_wearables():
    wm = bpy.context.window_manager.layfigure
    wm.content_kind = "CLOTHES"
    wm.content_search = "base"
    wm.wear_active = state["shirt"].name
    open_only("LAYFIGURE_PT_wearables")
    view((0, 0, 0.95), 4.6, (84, 0, 20))


@step
def s_wearables_shot():
    shoot("wearables")


@step
def s_textures():
    from layfigure.bl import match
    wm = bpy.context.window_manager.layfigure
    bpy.context.view_layer.objects.active = state["arm"]
    _mesh, idx = match.textures(bpy.context)
    if idx:
        wm.texture_index = idx[0]
    open_only("LAYFIGURE_PT_textures")
    view((0, 0, 0.95), 4.6, (84, 0, 20))


@step
def s_textures_shot():
    shoot("textures")


@step
def s_poses():
    from layfigure.bl import pose
    arm = state["arm"]
    pose.save(arm, "Standing")
    bpy.ops.layfigure.look_toggle()
    open_only("LAYFIGURE_PT_poses")
    view((0, 0, 0.9), 5.0, (84, 0, 20))


@step
def s_poses_shot():
    shoot("poses")


@step
def s_marionette():
    bpy.context.view_layer.objects.active = state["arm"]
    bpy.ops.layfigure.marionette_build()
    open_only("LAYFIGURE_PT_marionette")
    view((0, 0, 0.9), 5.0, (84, 0, 20))


@step
def s_marionette_shot():
    shoot("marionette")


@step
def s_speech():
    wm = bpy.context.window_manager.layfigure
    wm.speech_text = "I told you to stop! Get out of here!"
    wm.speech_emotion = "SHOUT"
    open_only("LAYFIGURE_PT_speech")
    view((0, 0, 1.52), 1.3, (86, 0, 15))


@step
def s_speech_shot():
    shoot("speech")


@step
def s_drag():
    arm = state["arm"]
    bpy.context.view_layer.objects.active = arm
    bpy.ops.layfigure.drag_pose()
    d = drag.Drag(bpy.context, arm, "r_hand")
    d.move(bpy.context, d.start + Vector((0.05, -0.2, 0.35)))
    d.finish(bpy.context)
    for pb in arm.pose.bones:
        pb.select = pb.name == "r_hand"
    arm.data.bones.active = arm.data.bones["r_hand"]
    open_only("LAYFIGURE_PT_marionette")
    view((-0.25, 0, 1.15), 3.4, (84, 0, 12))


@step
def s_drag_shot():
    shoot("drag-pose")
    bpy.ops.layfigure.drag_pose()                      # back to Object Mode
    from layfigure.bl import pose
    pose.rest(state["arm"])


@step
def s_running():
    arm = state["arm"]
    bpy.context.view_layer.objects.active = arm
    bpy.ops.layfigure.marionette_start()
    head = next(c for c in arm.layfigure_marionette.controllers if c.name == "Right Hand")
    h = bpy.data.objects[head.handle]
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    h.select_set(True)
    bpy.context.view_layer.objects.active = h
    open_only("LAYFIGURE_PT_marionette")
    view((0, 0, 0.95), 4.4, (82, 0, 22))


@step
def s_running_shot():
    shoot("marionette-running", deselect=False)


SHOT_STEPS = {
    "content": ["s_content"],
    "shaping": ["s_figure_shaping", "s_shaping_shot"],
    "wearables": ["s_wearables", "s_wearables_shot"],
    "textures": ["s_textures", "s_textures_shot"],
    "poses": ["s_poses", "s_poses_shot"],
    "marionette": ["s_marionette", "s_marionette_shot"],
    "speech": ["s_speech", "s_speech_shot"],
    "drag-pose": ["s_drag", "s_drag_shot"],
    "marionette-running": ["s_marionette", "s_running", "s_running_shot"],
}
BY_NAME = {f.__name__: f for f in STEPS}
QUEUE = [BY_NAME[n] for n in SHOT_STEPS[SHOT]]


def run():
    if not state.get("ready"):
        setup()
        state["ready"] = True
        state["tab_tries"] = 0
        return 1.0
    if not state.get("tab"):
        redraw()
        if show_layfigure_tab() or state["tab_tries"] > 60:
            state["tab"] = True
            return 2.0
        state["tab_tries"] += 1
        return 0.35
    if QUEUE and QUEUE[0].__name__.endswith("_shot"):
        # Material Preview compiles shaders in the background: give it time, then wait it out
        if state.setdefault("waited", 0) < (6 if SHOT in ("shaping", "speech") else 0) \
                or bpy.app.is_job_running("SHADER_COMPILATION"):
            state["waited"] += 1
            redraw()
            return 1.0
    if QUEUE:
        try:
            QUEUE.pop(0)()
        except Exception as e:                      # never leave the window open
            print("SHOT FAILED", e)
            bpy.ops.wm.quit_blender()
            return None
        redraw()
        return 2.5
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(run, first_interval=1.5)

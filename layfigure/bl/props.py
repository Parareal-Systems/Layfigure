"""Property groups and add-on preferences."""
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       IntProperty, StringProperty)

from . import runtime
from .common import ROOT_PKG

_group_items = [("ALL", "All Groups", "")]   # kept alive for the dynamic enum


def _get_value(self):
    return self.raw


def _set_value(self, value):
    arm = self.id_data
    if arm.layfigure.use_limits:
        value = max(self.vmin, min(self.vmax, value))
    self.raw = value
    if not runtime.SUSPEND:
        runtime.apply(arm)


class LayfigureMorph(bpy.types.PropertyGroup):
    # ``name`` holds the morph id.
    label: StringProperty()
    group: StringProperty()
    kind: StringProperty()
    vmin: FloatProperty()
    vmax: FloatProperty(default=1.0)
    hidden: BoolProperty()
    sex: StringProperty()        # "F", "M" or "" for everyone
    raw: FloatProperty()
    # Two views of ``raw`` so 0..1 and -1..1 morphs each get a sensible slider range.
    value: FloatProperty(name="Value", soft_min=0.0, soft_max=1.0, precision=3,
                         get=_get_value, set=_set_value, options=set())
    value_signed: FloatProperty(name="Value", soft_min=-1.0, soft_max=1.0, precision=3,
                                get=_get_value, set=_set_value, options=set())


class LayfigurePose(bpy.types.PropertyGroup):
    # ``name`` is the pose name
    data: StringProperty()      # JSON {bone: [qw, qx, qy, qz, lx, ly, lz]}


def _contact_changed(self, context):
    from . import contact
    contact.apply_settings(self.id_data)


def _look_lead_changed(self, context):
    from . import look
    arm = self.id_data
    if not self.look_enabled:
        return
    if self.look_lead and self.look_head > 0:
        look.bake_head_lead(context, arm)
    else:
        look.set_head_follow(arm, self.look_head)


def _look_head_changed(self, context):
    from . import look
    if self.look_enabled:
        look.set_head_follow(self.id_data, self.look_head)


class LayfigureFigure(bpy.types.PropertyGroup):
    blend_edits: BoolProperty(name="Blend Edits", default=True,
                              description="When you change the pose on a frame of an animation (a walk, a posture "
                                          "change), fade the change in and out over the frames around it instead of "
                                          "making that one frame jump")
    blend_frames: IntProperty(name="Frames", default=10, min=2, soft_max=48,
                              description="How many frames either side the change fades over")
    life_blink: BoolProperty(name="Blinking", default=True, description="Natural blinks, more often while talking")
    life_breathe: BoolProperty(name="Breathing", default=True,
                               description="The chest and shoulders rise and fall; a breath in before each phrase")
    life_blink_rate: FloatProperty(name="Blinks a Minute", default=15.0, min=2.0, soft_max=40.0,
                                   description="How often she blinks at rest (talking: about 60 % more)")
    life_breath_rate: FloatProperty(name="Breaths a Minute", default=14.0, min=4.0, soft_max=40.0,
                                    description="Breathing speed at rest (raise it after running)")
    life_breath_depth: FloatProperty(name="Depth", default=1.0, min=0.0, soft_max=3.0,
                                     description="How big the breaths are")
    life_seed: IntProperty(name="Variation", default=0, min=0,
                           description="Change it for a different but equally natural pattern of blinks")
    look_enabled: BoolProperty()
    look_lead: BoolProperty(name="Eyes Lead the Head", default=True, update=_look_lead_changed,
                            description="The eyes move to what they look at first and the head follows a moment "
                                        "later, the way people turn to look (needs Head Follow above 0)")
    look_lag: FloatProperty(name="Head Delay", default=0.3, min=0.05, soft_max=1.0,
                            description="How long (seconds) the head takes to catch up with the eyes")
    look_head: FloatProperty(name="Head Follow", default=0.4, min=0.0, max=1.0, update=_look_head_changed,
                             description="How far the head and neck turn towards the target as well "
                                         "(0 = only the eyes move)")
    is_figure: BoolProperty()
    figure_path: StringProperty()
    source: StringProperty()
    morphs: CollectionProperty(type=LayfigureMorph)
    morph_index: IntProperty()
    sex: StringProperty()        # "F", "M" or "" from the dials in use; kept by runtime.apply
    use_limits: BoolProperty(name="Respect Limits", default=True,
                             description="Clamp sliders to the range the morph author set")
    poses: CollectionProperty(type=LayfigurePose)
    pose_index: IntProperty()
    contact: BoolProperty()
    contact_strength: FloatProperty(name="Press Depth", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
                                    update=lambda s, c: _contact_changed(s, c),
                                    description="How far other figures' hands and bodies push into this skin")
    contact_softness: IntProperty(name="Softness", default=6, min=0, max=40,
                                  update=lambda s, c: _contact_changed(s, c),
                                  description="How widely the skin around a dent sinks with it")
    contact_depth: FloatProperty(name="Max Dent", default=0.03, min=0.0, soft_max=0.1, subtype="DISTANCE",
                                 update=lambda s, c: _contact_changed(s, c),
                                 description="Overlaps deeper than this are left alone (figures passing "
                                             "through each other rather than touching)")
    rig_pending: StringProperty()
    rig_applied: StringProperty()


class LayfigureMesh(bpy.types.PropertyGroup):
    figure_path: StringProperty()
    role: StringProperty()      # BASE or FOLLOWER
    geometry_id: StringProperty()
    source: StringProperty()    # the .duf this mesh was loaded from
    label: StringProperty()
    node_id: StringProperty()   # its node in figure_path (the dForce modifier's parent)
    node_inst: StringProperty()  # its node instance in source


SIM_QUIET = [False]       # set while code fills in several controls at once


def _sim_changed(self, context):
    if SIM_QUIET[0]:
        return
    obj = self.id_data
    if obj.type == "MESH" and obj.get("layfigure_cloth"):
        from . import cloth
        cloth.apply_settings(obj)
    elif obj.type == "CURVES":
        from . import hair
        hair.apply_settings(obj)


def _pins_changed(self, context):
    if SIM_QUIET[0]:
        return
    obj = self.id_data
    if obj.type == "MESH" and obj.get("layfigure_cloth"):
        from . import cloth
        context.scene.frame_set(context.scene.frame_start)
        cloth.repin(context, obj)


def _layers_changed(self, context):
    if SIM_QUIET[0]:
        return
    obj = self.id_data
    if obj.type == "MESH" and obj.get("layfigure_cloth"):
        from . import cloth
        from .common import figure_of
        arm = figure_of(obj)
        if arm is not None:
            cloth.update_collisions(context, arm)


class LayfigureSim(bpy.types.PropertyGroup):
    """Simulation controls of one wearable (cloth or hair), applied live to its simulation."""
    stiffness: FloatProperty(name="Stiffness", default=0.8, min=0.0, max=1.0, update=_sim_changed,
                             description="How much the fabric resists stretching (hair: how straight strands stay)")
    bend: FloatProperty(name="Bend Stiffness", default=0.3, min=0.0, max=1.0, update=_sim_changed,
                        description="How much the fabric resists folding (hair: how stiff the roots are)")
    weight: FloatProperty(name="Weight", default=1.0, min=0.05, soft_max=5.0, update=_sim_changed,
                          description="Mass, as a multiple of the item's own (1 = as made)")
    drag: FloatProperty(name="Drag", default=0.1, min=0.0, max=1.0, update=_sim_changed,
                        description="Air resistance: higher settles faster and floats more")
    gravity: FloatProperty(name="Gravity", default=1.0, min=0.0, soft_max=2.0, update=_sim_changed,
                           description="Gravity, as a multiple of normal")
    friction: FloatProperty(name="Friction", default=0.3, min=0.0, max=1.0, update=_sim_changed,
                            description="How much it grips the body instead of sliding over it")
    distance: FloatProperty(name="Collision Distance", default=0.004, min=0.001, soft_max=0.03, unit="LENGTH",
                            update=_sim_changed, description="How far it keeps from the skin")
    self_collision: BoolProperty(name="Self Collision", default=True, update=_sim_changed,
                                 description="Folds bump into each other instead of passing through")
    collide: BoolProperty(name="Collide with Body", default=True, update=_sim_changed,
                          description="Stays outside the skin instead of passing into the body")
    pin: FloatProperty(name="Pin Strength", default=0.5, min=0.0, max=1.0, update=_sim_changed,
                       description="How firmly the pinned parts (near the skin) hold to the body")
    density: FloatProperty(name="Density", default=1.0, min=0.0, soft_max=4.0, update=_sim_changed,
                           description="Hair: rendered strands as a multiple of the default")
    item_pins: BoolProperty(name="Painted Pins", default=True, update=_pins_changed,
                            description="Hold the parts the item's maker painted to follow the body (its dForce "
                                        "influence map); off: hold what sits close to the skin")
    collide_clothes: BoolProperty(name="Collide with Clothes", default=True, update=_layers_changed,
                                  description="Stay outside the clothes worn under it (a shirt over a skirt): "
                                              "slower to simulate; a shirt tucked into a skirt is pulled out of it")


class LayfigureContentItem(bpy.types.PropertyGroup):
    path: StringProperty()      # library-relative .duf
    kind: StringProperty()      # CHARACTER, ENVIRONMENT, GROUP, WEARABLE, SHAPE, MATERIAL, POSE
    thumb: StringProperty()
    folder: StringProperty()
    targets: StringProperty()   # material presets: "geometry|surface" per line
    tab: StringProperty()       # browser tab this row is shown in
    depth: IntProperty()        # 0 = top-level row, 1 = sub-item of the row above it
    key: StringProperty()       # groups a parent row with its sub-items
    children: IntProperty()     # number of sub-items (parent rows)


def _groups(self, context):
    from .common import figure_of
    arm = figure_of(context.active_object) if context.active_object else None
    items = [("ALL", "All Groups", "")]
    if arm:
        ui = context.window_manager.layfigure
        from .ui import sex_shown
        hide = sex_shown(ui, arm)
        seen = set()
        for m in arm.layfigure.morphs:
            if (m.hidden and not ui.show_hidden) or (ui.kind != "ALL" and m.kind != ui.kind):
                continue
            if hide and m.sex == hide and not m.raw:
                continue
            g = "/".join(m.group.split("/")[:3])
            if g and g not in seen:
                seen.add(g)
        items += [(g, g.strip("/").replace("/", " / "), "") for g in sorted(seen)]
    _group_items[:] = items
    return _group_items


_voice_items = [("", "Default voice", "The server's default voice")]
_emotion_items = []          # kept alive here: Blender needs the menu's strings to stay referenced


def _emotions(self, context):
    from . import speech
    from .common import figure_of
    arm = figure_of(context.active_object) if context and context.active_object else None
    _emotion_items[:] = speech.emotion_items(arm)
    return _emotion_items


def _voiceover_file_changed(self, context):
    """Read the chosen WAV's metadata (a WAV from Parley has its source and spoken text) and fill in the words."""
    import json
    from . import speech
    old = json.loads(self.voiceover_meta or "{}")
    meta = speech.wav_metadata(bpy.path.abspath(self.voiceover_file)) if self.voiceover_file else {}
    self.voiceover_meta = json.dumps(meta)
    typed = self.voiceover_text.strip()
    if meta.get("source_text") or meta.get("spoken_text"):
        if not typed or typed in (old.get("source_text", ""), old.get("spoken_text", "")):
            self.voiceover_text = meta.get("source_text") or meta.get("spoken_text")
    elif typed and typed in (old.get("source_text", ""), old.get("spoken_text", "")):
        self.voiceover_text = ""                 # words from the previous file do not belong to this one


def _voices(self, context):
    # Defined before LayfigureUI: Python 3.13 (Blender's own builds) evaluates class annotations at once.
    return _voice_items


class LayfigureUI(bpy.types.PropertyGroup):
    search: StringProperty(name="", description="Filter sliders by name or group",
                           options={"TEXTEDIT_UPDATE"})
    kind: EnumProperty(name="Kind", default="SHAPE", items=[
        ("SHAPE", "Shapes", "Body and face shaping"),
        ("POSE", "Pose", "Expression and pose controls (vertex part only)"),
        ("CORRECTIVE", "Hidden", "Correctives and internal morphs"),
        ("ALL", "All", "")])
    group: EnumProperty(name="Group", items=_groups)
    only_used: BoolProperty(name="Used", description="Only sliders that are not at zero")
    sex_filter: EnumProperty(name="Sliders for", default="AUTO", items=[
        ("AUTO", "Auto", "Hide the other sex's sliders, judged from the dials the figure uses "
                         "(a neutral figure shows everything)"),
        ("F", "Feminine", "Feminine and unisex sliders"),
        ("M", "Masculine", "Masculine and unisex sliders"),
        ("ALL", "All", "Every slider")])
    show_hidden: BoolProperty(name="Hidden", description="Include sliders the author hid")
    content: CollectionProperty(type=LayfigureContentItem)
    content_index: IntProperty()
    content_kind: EnumProperty(name="Show", default="CHARACTER", items=[
        ("CHARACTER", "Characters", "Figures and creatures"),
        ("CLOTHES", "Clothes", "Clothing, shoes and accessories, fitted to the selected figure"),
        ("HAIR", "Hair", "Hairstyles, beards and brows made of hair, fitted to the selected figure"),
        ("PROPS", "Props", "Things a figure holds or carries (weapons, equipment) and add-on pieces such as eyes, "
                           "mouth, tear, lashes and brows"),
        ("ENVIRONMENT", "Environments", "Sets, architecture, furniture and whole scenes"),
        ("ALL", "All", "Characters, clothes, hair, props and environments")])
    content_search: StringProperty(name="", options={"TEXTEDIT_UPDATE"})
    texture_index: IntProperty()
    shape_index: IntProperty()
    shape_search: StringProperty(name="", options={"TEXTEDIT_UPDATE"})
    pose_lib_index: IntProperty()
    pose_search: StringProperty(name="", options={"TEXTEDIT_UPDATE"})
    texture_search: StringProperty(name="", options={"TEXTEDIT_UPDATE"})
    texture_all: BoolProperty(name="Every Texture",
                              description="List every material preset in the libraries, not only the ones made "
                                          "for the selected piece")
    wear_active: StringProperty()      # the worn item whose settings are shown
    speech_text: StringProperty(name="Line", description="What the figure says")
    speech_voice: EnumProperty(name="Voice", items=_voices,
                               description="Voices from Parley, the speech server (Refresh to load them)")
    speech_language: StringProperty(name="Language", default="en")
    speech_model: EnumProperty(name="Model", default="", items=[
        ("", "Server Default", ""), ("xtts", "XTTS-v2", "Best quality; clones and trained voices"),
        ("vits", "VITS", "Fast, 109 English speakers"), ("vits-ljspeech", "VITS LJSpeech", "Fast, one voice"),
        ("fastspeech2", "FastSpeech2", "Fast and steady, one voice")])
    speech_emotion: EnumProperty(name="Emotion", items=_emotions,
                                 description="How the line is said: the face (and with Match Voice, the voice) "
                                             "shows the emotion while speaking")
    speech_emotion_strength: FloatProperty(name="Strength", default=0.8, min=0.0, max=1.5,
                                           description="How strongly the emotion shows")
    speech_emotion_voice: BoolProperty(name="Match Voice", default=True,
                                       description="Say the line with the emotion too: louder and faster when "
                                                   "angry or shouting, slower and lower when sad")
    speech_voice_size: BoolProperty(name="Voice Fits Size", default=True,
                                    description="A giant sounds bigger and deeper, a small figure smaller (only when "
                                                "the figure is clearly bigger or smaller than a person)")
    speech_mouth: FloatProperty(name="Mouth", default=1.0, min=0.0, soft_max=1.5,
                                description="How strongly the mouth shapes the visemes")
    speech_jaw: FloatProperty(name="Jaw", default=1.0, min=0.0, soft_max=2.0,
                              description="How far the jaw opens with the visemes")
    voiceover_file: StringProperty(name="Audio", subtype="FILE_PATH", update=_voiceover_file_changed,
                                   description="A WAV to lip sync (a recording, or speech made elsewhere). "
                                               "Words stored in the file (WAVs from Parley) are read automatically")
    voiceover_meta: StringProperty(default="{}", options={"HIDDEN", "SKIP_SAVE"})
    voiceover_text: StringProperty(name="Words", description="What is said in the audio (optional: "
                                   "without it the mouth follows the loudness only)")
    expanded: StringProperty()  # keys of opened parent rows, one per line
    match_selection: BoolProperty(
        name="For Selection", default=True,
        description="Only list clothes, hair and props made for the selected figure's kind of body")
    auto_skin: BoolProperty(
        name="Default Skin", default=True,
        description="When a character file carries no textures (the plain Genesis 9 figure, "
                    "developer loads), apply a skin from the library so it is not grey")
    add_lights: BoolProperty(
        name="Lights", default=True,
        description="Add a Blender light to environment objects named like a light or lamp")


class LayfigureRoot(bpy.types.PropertyGroup):
    path: StringProperty(name="Library", subtype="DIR_PATH")


class LayfigurePreferences(bpy.types.AddonPreferences):
    bl_idname = ROOT_PKG

    roots: CollectionProperty(type=LayfigureRoot)
    tts_url: StringProperty(name="Speech Server", default="http://localhost:8765",
                            description="Address of Parley's voice service, which makes the voices (port 8765 unless you changed it)")

    def draw(self, context):
        col = self.layout.column()
        col.label(text="Content libraries (unpacked DAZ content folders):")
        for i, r in enumerate(self.roots):
            row = col.row(align=True)
            row.prop(r, "path", text="")
            row.operator("layfigure.remove_root", text="", icon="X").index = i
        col.operator("layfigure.add_root", icon="ADD")
        self.layout.prop(self, "tts_url")


def _marionette_changed(self, context):
    from . import marionette
    arm = self.id_data
    if marionette.is_built(arm):
        marionette.apply_settings(arm)


def _controller_changed(self, context):
    from . import marionette
    arm = self.id_data
    if (self.position or self.rotation) and marionette.running(arm):
        marionette.sync_handle(self)     # switching on holds the part where it is now
    marionette.apply_settings(arm)


class MarionetteSegment(bpy.types.PropertyGroup):
    body: StringProperty()
    bone: StringProperty()
    pivot: StringProperty()
    parent: StringProperty()
    cap_a: bpy.props.FloatVectorProperty(size=3)   # capsule axis ends, in the body's local space
    cap_b: bpy.props.FloatVectorProperty(size=3)
    radius: FloatProperty()


class MarionetteJoint(bpy.types.PropertyGroup):
    empty: StringProperty()
    carried: FloatProperty()


class MarionetteController(bpy.types.PropertyGroup):
    segment: StringProperty()
    handle: StringProperty()
    spring: StringProperty()
    offset: bpy.props.FloatVectorProperty(size=16)
    position: BoolProperty(name="Position", default=True, update=_controller_changed,
                           description="Pull this body part to the controller")
    rotation: BoolProperty(name="Rotation", default=True, update=_controller_changed,
                           description="Turn this body part with the controller")


def _walk_style_items():
    """Captured walk styles (motion/styles/), then the planner's own procedural gait."""
    from ..motion import styles
    items = [(sid, name, descr or name) for sid, name, descr in styles.available()]
    items.append(("PROCEDURAL", "Procedural", "The planner's own gait, played through the marionette's physics "
                                              "(Speed and Step set the stride)"))
    return items


WALK_STYLE_ITEMS = _walk_style_items()       # built once: Blender needs the strings to stay alive


class LayfigureMarionette(bpy.types.PropertyGroup):
    collection: StringProperty()
    floor: StringProperty()
    running: BoolProperty()
    saved_frames: bpy.props.IntVectorProperty(size=3)
    segments: CollectionProperty(type=MarionetteSegment)
    joints: CollectionProperty(type=MarionetteJoint)
    controllers: CollectionProperty(type=MarionetteController)
    controller_index: IntProperty()
    joint_hold: FloatProperty(name="Joint Hold", default=0.25, min=0.0, soft_max=1.0, update=_marionette_changed,
                              description="How strongly joints keep the pose physics started from. "
                                          "0 = limp ragdoll")
    strength: FloatProperty(name="Controller Strength", default=1.0, min=0.05, soft_max=3.0,
                            update=_marionette_changed,
                            description="How hard controllers that are on pull their body part")
    use_floor: BoolProperty(name="Floor", default=True, update=_marionette_changed,
                            description="A floor at the figure's feet for parts to land on")
    self_collision: BoolProperty(name="Self Collision", default=False, update=_marionette_changed,
                                 description="Body parts bump into each other instead of passing through. "
                                             "Parts that already touch when physics starts are left out")
    excluded: StringProperty()   # names of the "MX" exclusion constraints made at the last start
    collider_shape: StringProperty(default="CAPSULE")
    frozen: StringProperty()     # actions taken off while physics holds the scene at one frame
    auto_key: BoolProperty(name="Auto Key", default=True,
                           description="Keep Pose also keyframes the pose on the frame physics started "
                                       "on, so poses made at different frames blend into each other")
    saved_ui: StringProperty()   # viewport gizmo and selectability state to restore after physics
    walk_speed: FloatProperty(name="Speed", default=0.8, min=0.2, soft_max=1.8, unit="VELOCITY",
                              description="Walking speed once under way (an easy walk is 0.8 m/s)")
    walk_step: FloatProperty(name="Step", default=0.5, min=0.2, soft_max=0.9, unit="LENGTH",
                             description="Length of one step, for a figure of about 1.7 m (scaled to the figure)")
    hand_shape: EnumProperty(name="Hands", default="RELAXED", items=[
        ("RELAXED", "Relaxed", "Fingers softly curled"), ("KEEP", "Keep", "Keep the fingers as they are posed"),
        ("OPEN", "Open", "Fingers straight"), ("GRASP", "Grasp", "Half closed"), ("FIST", "Fist", "Closed"),
        ("NONE", "Leave Alone", "Do not key the fingers at all")],
        description="How the hands are held during walks and posture changes")
    auto_grip: BoolProperty(name="Grip on Contact", default=True,
                            description="Fingers wrap round what they touch during motions: the floor, the "
                                        "figure's own body, other meshes")
    walk_style: EnumProperty(name="Style", items=WALK_STYLE_ITEMS, default=WALK_STYLE_ITEMS[0][0],
                             description="How the figure walks: a style captured from a real person's walk, "
                                         "or the procedural gait")
    walk_pace: FloatProperty(name="Pace", default=1.0, min=0.5, max=1.6, soft_min=0.7, soft_max=1.3,
                             description="Faster or slower than the style's own walking speed (the stride "
                                         "stays the same, the steps come quicker or slower)")
    walk_look_ahead: BoolProperty(name="Look Where Going", default=True,
                                  description="The eyes, then the head, turn toward where the path goes, so "
                                              "turns are led by the gaze. Off while a Look At target is on "
                                              "(the target wins)")
    walk_face_cursor: BoolProperty(name="End Facing the Cursor's Direction", default=False,
                                   description="Turn at the end to face where the 3D cursor points (its local "
                                               "-Y, like the figure's front); off: keep facing the way it walked")


CLASSES = (LayfigureMorph, LayfigurePose, LayfigureFigure, MarionetteSegment, MarionetteJoint,
           MarionetteController, LayfigureMarionette, LayfigureMesh, LayfigureSim, LayfigureContentItem, LayfigureUI, LayfigureRoot,
           LayfigurePreferences)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.layfigure = bpy.props.PointerProperty(type=LayfigureFigure)
    bpy.types.Object.layfigure_mesh = bpy.props.PointerProperty(type=LayfigureMesh)
    bpy.types.Object.layfigure_sim = bpy.props.PointerProperty(type=LayfigureSim)
    bpy.types.Object.layfigure_marionette = bpy.props.PointerProperty(type=LayfigureMarionette)
    bpy.types.WindowManager.layfigure = bpy.props.PointerProperty(type=LayfigureUI)


def unregister():
    del bpy.types.WindowManager.layfigure
    del bpy.types.Object.layfigure_marionette
    del bpy.types.Object.layfigure_sim
    del bpy.types.Object.layfigure_mesh
    del bpy.types.Object.layfigure
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)

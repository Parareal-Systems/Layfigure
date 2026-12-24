"""Operators."""
import bpy
from bpy.props import BoolProperty, IntProperty, StringProperty

from . import content, runtime
from .common import figure_of, get_library, meshes_of, prefs


class LAYFIGURE_OT_add_root(bpy.types.Operator):
    bl_idname = "layfigure.add_root"
    bl_label = "Add Content Library"
    bl_description = "Add a folder of unpacked DAZ content (the one containing data/, People/, Runtime/)"

    directory: StringProperty(subtype="DIR_PATH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        p = prefs()
        if p is None:
            self.report({"ERROR"}, "Add-on preferences unavailable")
            return {"CANCELLED"}
        p.roots.add().path = self.directory
        bpy.ops.layfigure.scan()
        return {"FINISHED"}


class LAYFIGURE_OT_remove_root(bpy.types.Operator):
    bl_idname = "layfigure.remove_root"
    bl_label = "Remove Content Library"
    index: IntProperty()

    def execute(self, context):
        p = prefs()
        if p and 0 <= self.index < len(p.roots):
            p.roots.remove(self.index)
        return {"FINISHED"}


class LAYFIGURE_OT_scan(bpy.types.Operator):
    bl_idname = "layfigure.scan"
    bl_label = "Rescan Libraries"
    bl_description = "Look for characters, shaping presets and wearables in the content libraries"

    def execute(self, context):
        lib = get_library(refresh=True)
        runtime.clear_caches()
        ui = context.window_manager.layfigure
        ui.content.clear()
        if not lib.roots:
            self.report({"WARNING"}, "No content library set (add one in the add-on preferences)")
            return {"CANCELLED"}
        for e in content.build_rows(lib, content.scan(lib)):
            it = ui.content.add()
            it.name, it.path, it.kind, it.thumb, it.folder = e["name"], e["path"], e["kind"], e["thumb"], e["folder"]
            it.targets, it.tab, it.depth, it.key, it.children = e["targets"], e["tab"], e["depth"], e["key"], e["children"]
        from . import match
        match.clear()
        files = len({i.path for i in ui.content if i.path})
        self.report({"INFO"}, f"{files} loadable files in {len(lib.roots)} libraries")
        return {"FINISHED"}


class LAYFIGURE_OT_load(bpy.types.Operator):
    bl_idname = "layfigure.load"
    bl_label = "Load"
    bl_description = "Load the selected item, or apply it to the selected figure"
    bl_options = {"REGISTER", "UNDO"}

    # SKIP_SAVE: Blender would otherwise remember the last choice, and a later Load of a pose
    # or wearable would silently reuse "Merge" from an earlier character load.
    path: StringProperty(description="Library-relative .duf; empty uses the selected list item",
                         options={"SKIP_SAVE"})
    mode: bpy.props.EnumProperty(
        options={"SKIP_SAVE"},
        name="When a figure is selected",
        items=[("ASK", "Ask", "Ask whether to merge or load a new figure (same as Load New when scripted)"),
               ("NEW", "Load New", "Add the character as another figure in the scene"),
               ("MERGE", "Merge", "Apply the character's shape, skin and fitted items to the selected figure")],
        default="ASK")

    def _rel(self, context):
        if self.path:
            return self.path
        ui = context.window_manager.layfigure
        if 0 <= ui.content_index < len(ui.content):
            return ui.content[ui.content_index].path
        return ""

    def invoke(self, context, event):
        rel = self._rel(context)
        target = figure_of(context.active_object) if context.active_object else None
        if self.mode == "ASK" and rel and target is not None and content.is_character(get_library(), rel):
            name = rel.rsplit("/", 1)[-1][:-4]

            def draw(menu, _context):
                col = menu.layout.column()
                col.operator_context = "EXEC_DEFAULT"
                op = col.operator("layfigure.load", text=f"Merge into '{target.name}'", icon="AUTOMERGE_ON")
                op.path, op.mode = rel, "MERGE"
                op = col.operator("layfigure.load", text="Load New", icon="ADD")
                op.path, op.mode = rel, "NEW"

            context.window_manager.popup_menu(draw, title=f"Load '{name}'", icon="QUESTION")
            return {"CANCELLED"}
        return self.execute(context)

    def execute(self, context):
        rel = self._rel(context)
        if not rel:
            return {"CANCELLED"}
        posing = context.mode == "POSE" and context.active_object     # (a pose applied from Pose Mode: back to it)
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        merge = self.mode == "MERGE" and content.is_character(get_library(), rel)
        try:
            arms, msgs = content.load(context, rel, merge=merge)
        except content.CannotMerge as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        except FileNotFoundError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        for m in msgs[:6]:
            self.report({"INFO"}, m)
        if posing and context.active_object == posing and posing.type == "ARMATURE":
            bpy.ops.object.mode_set(mode="POSE")
        return {"FINISHED"}


class LAYFIGURE_OT_toggle_group(bpy.types.Operator):
    bl_idname = "layfigure.toggle_group"
    bl_label = "Show or Hide Sub-items"
    bl_description = "Show or hide what belongs to this item"
    bl_options = {"INTERNAL"}

    key: StringProperty()

    def execute(self, context):
        ui = context.window_manager.layfigure
        keys = set(filter(None, ui.expanded.split("\n")))
        keys.symmetric_difference_update({self.key})
        ui.expanded = "\n".join(sorted(keys))
        return {"FINISHED"}


class _FigureOp:
    @classmethod
    def poll(cls, context):
        return context.active_object is not None and figure_of(context.active_object) is not None


class LAYFIGURE_OT_reset(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.reset_morphs"
    bl_label = "Zero All"
    bl_description = "Set sliders back to zero: all of them, or only those the Shaping filters show"
    bl_options = {"REGISTER", "UNDO"}

    shown_only: BoolProperty(name="Only Shown", default=False,
                             description="Only the sliders the current search, kind and group filters show")

    def execute(self, context):
        arm = figure_of(context.active_object)
        if not self.shown_only:
            runtime.set_values(arm, {}, replace=True)
            return {"FINISHED"}
        from .ui import slider_shown
        ui = context.window_manager.layfigure
        keep = {it.name: it.raw for it in arm.layfigure.morphs if it.raw and not slider_shown(ui, it)}
        zeroed = sum(1 for it in arm.layfigure.morphs if it.raw and slider_shown(ui, it))
        runtime.set_values(arm, keep, replace=True)
        self.report({"INFO"}, f"{zeroed} shown sliders set to zero")
        return {"FINISHED"}


class LAYFIGURE_OT_fit_rig(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.fit_rig"
    bl_label = "Fit Skeleton to Shape"
    bl_description = "Move the joints to match the current shape, so posing bends in the right places"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        moved = runtime.fit_rig(context, figure_of(context.active_object))
        self.report({"INFO"}, f"{moved} joints adjusted")
        return {"FINISHED"}


class LAYFIGURE_OT_clean(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.clean_keys"
    bl_label = "Remove Unused Shape Keys"
    bl_description = "Delete shape keys whose slider is back at zero"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        self.report({"INFO"}, f"{runtime.clean_keys(figure_of(context.active_object))} shape keys removed")
        return {"FINISHED"}


class LAYFIGURE_OT_refresh(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.refresh_morphs"
    bl_label = "Reload Slider List"
    bl_description = "Re-read the morphs available for this figure, keeping current values"

    def execute(self, context):
        arm = figure_of(context.active_object)
        keep = {m.name: m.raw for m in arm.layfigure.morphs if m.raw}
        runtime.clear_caches()
        get_library(refresh=True)
        runtime.populate_morphs(arm, keep)
        runtime.apply(arm)
        return {"FINISHED"}


class LAYFIGURE_OT_apply_own_offsets(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.apply_own_offsets"
    bl_label = "Update Old Pieces"
    bl_description = ("For pieces built by an older Layfigure, as an import now builds them: what each piece's "
                      "file does to its own mesh (its own dials, Mesh Grabber edits) added to the mesh and its shape "
                      "keys, and its weights put on the figure's bones (a Genesis 8 garment's lThighBend rode a bone "
                      "of its own); strand hair weighted to the scalp, so it follows the head. Pieces already done "
                      "are left alone")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        lib = get_library()
        changed, failed = content.apply_own_offsets(lib, list(context.scene.objects))
        for o, notes, cm in changed:
            print(f"Layfigure: {o.name}: " + ", ".join(notes) + f" (up to {cm:.1f} cm)")
        arms = {figure_of(o) for o in context.scene.objects} - {None}
        regrouped = [x for a in arms for x in content.conform_groups(lib, a)]
        for o, n in regrouped:
            print(f"Layfigure: {o.name}: {n} vertex groups on the figure's bones")
        from . import hair
        for a in arms:                      # strand hair loaded unweighted: it now follows the head
            for o in meshes_of(a):
                if o.layfigure_mesh.role == "FOLLOWER" and hair.weight_strands(o, runtime.base_mesh(a)):
                    regrouped.append((o, len(o.vertex_groups)))
                    print(f"Layfigure: {o.name}: strands weighted to the skin under their roots")
        done = [o.name for o, _n, _c in changed] + [o.name for o, _n in regrouped if o.name not in
                                                   {x.name for x, _n2, _c2 in changed}]
        msg = (f"updated {', '.join(done)}" if done else "nothing to update")
        if failed:
            msg += "; not read: " + "; ".join(f"{o.name}: {e}" for o, e in failed)
        self.report({"WARNING" if failed else "INFO"}, msg)
        return {"FINISHED"}


class LAYFIGURE_OT_marionette_build(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.marionette_build"
    bl_label = "Build Marionette"
    bl_description = "Add physics bodies, joints and controllers to this figure"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import marionette
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        segs, ctrls = marionette.build(context, figure_of(context.active_object))
        self.report({"INFO"}, f"marionette: {segs} body parts, {ctrls} controllers")
        return {"FINISHED"}


class LAYFIGURE_OT_marionette_remove(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.marionette_remove"
    bl_label = "Remove Marionette"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import marionette
        marionette.remove(context, figure_of(context.active_object))
        return {"FINISHED"}


def _arm_of(context):
    """The figure the panel is showing, also when a controller handle is selected."""
    obj = context.active_object
    arm = figure_of(obj) if obj else None
    if arm is None and obj is not None:
        for o in context.scene.objects:
            if o.type == "ARMATURE" and any(c.handle == obj.name for c in o.layfigure_marionette.controllers):
                return o
    return arm


class LAYFIGURE_OT_marionette_start(bpy.types.Operator):
    bl_idname = "layfigure.marionette_start"
    bl_label = "Start Physics"
    bl_description = "Simulate from the current pose. Drag the controller spheres while it runs"

    @classmethod
    def poll(cls, context):
        from . import marionette
        arm = _arm_of(context)
        return arm is not None and marionette.is_built(arm) and not marionette.running(arm)

    def execute(self, context):
        from . import marionette
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        arm = _arm_of(context)
        marionette.start(context, arm)
        marionette.enter_handling(context, arm)
        screen = context.screen
        if screen is not None and screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        marionette.run_live()
        return {"FINISHED"}


class LAYFIGURE_OT_marionette_stop(bpy.types.Operator):
    bl_idname = "layfigure.marionette_stop"
    bl_label = "Stop Physics"
    bl_options = {"REGISTER", "UNDO"}

    keep: BoolProperty(default=True, name="Keep Pose")

    @classmethod
    def poll(cls, context):
        from . import marionette
        arm = _arm_of(context)
        return arm is not None and marionette.running(arm)

    def execute(self, context):
        from . import marionette
        screen = context.screen
        if screen is not None and screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        arm = _arm_of(context)
        marionette.leave_handling(context, arm)
        n = marionette.stop(context, arm, keep=self.keep)
        if self.keep:
            self.report({"INFO"}, f"pose kept ({n} bones)")
        return {"FINISHED"}


class LAYFIGURE_OT_marionette_all(bpy.types.Operator):
    bl_idname = "layfigure.marionette_all"
    bl_label = "All Controllers"
    bl_description = "Switch every controller on, or off to let the figure drop"

    on: BoolProperty()

    def execute(self, context):
        from . import marionette
        arm = _arm_of(context)
        if arm is None:
            return {"CANCELLED"}
        for c in arm.layfigure_marionette.controllers:
            c["position"] = c["rotation"] = self.on
            if self.on and marionette.running(arm):
                marionette.sync_handle(c)
        marionette.apply_settings(arm)
        return {"FINISHED"}


class LAYFIGURE_OT_marionette_select(bpy.types.Operator):
    bl_idname = "layfigure.marionette_select"
    bl_label = "Select Controller"
    bl_description = "Select this controller so you can drag it (G) while physics runs"

    index: IntProperty()

    def execute(self, context):
        arm = _arm_of(context)
        if arm is None:
            return {"CANCELLED"}
        item = arm.layfigure_marionette.controllers[self.index]
        handle = bpy.data.objects.get(item.handle)
        if handle is None:
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in context.view_layer.objects:
            o.select_set(False)
        handle.hide_set(False)
        handle.select_set(True)
        context.view_layer.objects.active = handle
        arm.layfigure_marionette.controller_index = self.index
        return {"FINISHED"}


class LAYFIGURE_OT_drag_pose(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.drag_pose"
    bl_label = "Drag Pose"
    bl_description = ("Pose by dragging: enters Pose Mode; select a bone and press G, and the joints behind "
                      "it bend to follow (a hand moves the arm, a foot the leg). Run again to leave")

    def execute(self, context):
        from . import drag
        arm = figure_of(context.active_object)
        if context.mode == "POSE" and context.active_object == arm:
            arm["layfigure_drag"] = False
            drag.cleanup(arm)
            bpy.ops.object.mode_set(mode="OBJECT")
            return {"FINISHED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in context.view_layer.objects:
            o.select_set(False)
        arm.select_set(True)
        context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="POSE")
        arm.pose.use_auto_ik = False          # Blender's Auto IK skips DAZ bones (none are connected)
        arm["layfigure_drag"] = True
        drag.cleanup(arm)
        arm.data.show_bone_custom_shapes = True
        return {"FINISHED"}


class LAYFIGURE_OT_pose_save(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.pose_save"
    bl_label = "Save Pose"
    bl_description = "Store the current pose with this figure"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="Name", default="Pose")

    def invoke(self, context, event):
        arm = figure_of(context.active_object)
        self.name = f"Pose {len(arm.layfigure.poses) + 1}"
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        from . import pose
        pose.save(figure_of(context.active_object), self.name)
        return {"FINISHED"}


class LAYFIGURE_OT_pose_apply(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.pose_apply"
    bl_label = "Apply Pose"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        import json
        from . import pose
        arm = figure_of(context.active_object)
        if not (0 <= arm.layfigure.pose_index < len(arm.layfigure.poses)):
            return {"CANCELLED"}
        data = json.loads(arm.layfigure.poses[arm.layfigure.pose_index].data or "{}")
        pose.restore(arm, data)
        if "__look__" in data:
            from . import look
            look.restore(context, arm, data["__look__"])
        return {"FINISHED"}


class LAYFIGURE_OT_pose_delete(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.pose_delete"
    bl_label = "Delete Pose"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        arm = figure_of(context.active_object)
        if 0 <= arm.layfigure.pose_index < len(arm.layfigure.poses):
            arm.layfigure.poses.remove(arm.layfigure.pose_index)
            arm.layfigure.pose_index = max(0, arm.layfigure.pose_index - 1)
        return {"FINISHED"}


class LAYFIGURE_OT_pose_mirror(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.pose_mirror"
    bl_label = "Mirror Pose"
    bl_description = "Swap the left and right sides of the current pose"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import pose
        pose.mirror(figure_of(context.active_object), context)
        return {"FINISHED"}


class LAYFIGURE_OT_pose_rest(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.pose_rest"
    bl_label = "Rest Pose"
    bl_description = "Clear the pose back to the figure's default stance"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import pose
        pose.rest(figure_of(context.active_object))
        return {"FINISHED"}


class LAYFIGURE_OT_pose_key(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.pose_key"
    bl_label = "Key Pose"
    bl_description = "Insert keyframes for the whole pose at the current frame"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import pose
        n = pose.key_pose(figure_of(context.active_object), context.scene.frame_current)
        self.report({"INFO"}, f"keyed {n} bones at frame {context.scene.frame_current}")
        return {"FINISHED"}


class LAYFIGURE_OT_adjust_colliders(bpy.types.Operator):
    bl_idname = "layfigure.adjust_colliders"
    bl_label = "Adjust Colliders"
    bl_description = ("Refit the physics bodies and the pressing shapes to the figure's skin as it is "
                      "now, after morphs. Surface hugs the skin; Capsule is simpler and steadier")
    bl_options = {"REGISTER", "UNDO"}

    mode: bpy.props.EnumProperty(items=[("SURFACE", "Surface", "Shapes that hug the skin"),
                                        ("CAPSULE", "Capsule", "Rounded capsules")], default="SURFACE")

    @classmethod
    def poll(cls, context):
        from . import marionette
        arm = _arm_of(context)
        return arm is not None and not marionette.running(arm)

    def execute(self, context):
        from . import contact, marionette
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        arm = _arm_of(context)
        if marionette.is_built(arm):
            n = contact.adjust_colliders(context, arm, self.mode)
            self.report({"INFO"}, f"{n} physics bodies refitted ({self.mode.lower()}), pressers rebuilt")
        else:
            n = contact.build_pressers(context, arm)
            contact.refresh(context)
            self.report({"INFO"}, f"{n} pressers fitted to the skin")
        return {"FINISHED"}


class LAYFIGURE_OT_contact(bpy.types.Operator):
    bl_idname = "layfigure.contact"
    bl_label = "Contact Deform"
    bl_description = "Let other figures' hands and bodies press dents into this figure's skin"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _arm_of(context) is not None

    def execute(self, context):
        from . import contact
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        arm = _arm_of(context)
        contact.enable(context, arm, on=not arm.layfigure.contact)
        others = [o for o in contact.figures(context.scene) if o != arm]
        if arm.layfigure.contact and not others:
            self.report({"INFO"}, "contact deform is on; it reacts to other figures, and there are none yet")
        return {"FINISHED"}


class LAYFIGURE_OT_contact_refresh(bpy.types.Operator):
    bl_idname = "layfigure.contact_refresh"
    bl_label = "Refresh Contacts"
    bl_description = "Pick up figures added since Contact Deform was switched on"

    def execute(self, context):
        from . import contact
        contact.refresh(context)
        return {"FINISHED"}


def _refresh_life(context, arm):
    """Blinking and breathing, once added, follow new speech (blinks in its pauses, breaths before phrases)."""
    if arm is not None and arm.get("layfigure_life"):
        from . import life
        scene = context.scene
        clips = __import__("json").loads(arm.get("layfigure_speech", "[]"))
        end = max([c["start"] + c["frames"] for c in clips] + [scene.frame_end])
        scene.frame_end = max(scene.frame_end, end)
        life.apply(context, arm, arm.layfigure.life_blink, arm.layfigure.life_breathe)


class LAYFIGURE_OT_speech_voices(bpy.types.Operator):
    bl_idname = "layfigure.speech_voices"
    bl_label = "Refresh Voices"
    bl_description = "Ask Parley, the speech server, which voices it has"

    def execute(self, context):
        from . import props, speech
        try:
            voices = speech.list_voices()
        except Exception as e:  # server down, wrong address
            self.report({"ERROR"}, f"Parley's voice server is not reachable at {speech.server_url()}: {e}")
            return {"CANCELLED"}
        props._voice_items[:] = [("", "Default voice", "")] + [(v, v, "") for v in voices]
        self.report({"INFO"}, f"{len(voices)} voices")
        return {"FINISHED"}


class LAYFIGURE_OT_speak(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.speak"
    bl_label = "Speak"
    bl_description = ("Have the figure say the line: the speech server makes the voice, the audio is placed on "
                      "the timeline at the current frame, and the lips and jaw are keyed to it")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import speech
        ui = context.window_manager.layfigure
        text = ui.speech_text.strip()
        if not text:
            self.report({"ERROR"}, "type a line first")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.window.cursor_set("WAIT") if context.window else None
        try:
            arm = figure_of(context.active_object)
            _face, voice, *_rest = speech.emotion_settings(arm, ui.speech_emotion, ui.speech_emotion_strength)
            delivery = {}
            if ui.speech_emotion_voice and voice:
                k = ui.speech_emotion_strength
                delivery = {"rate": round(voice["rate"] * k), "pitch": voice["pitch"] * k,
                            "volume": int(100 + (voice["volume"] - 100) * min(1.0, k))}
            if ui.speech_voice_size:
                from . import size
                delivery["fx"] = size.voice_effect(arm)
            data = speech.synthesize(text, ui.speech_voice, ui.speech_language, ui.speech_model, **delivery)
            if ui.speech_emotion_voice and _rest[2]:          # a shout: louder than the server goes
                data = speech.louder(data)
        except Exception as e:
            self.report({"ERROR"}, f"Parley's voice server: {e}")
            return {"CANCELLED"}
        path = speech.save_speech(text, ui.speech_voice, data, f"{ui.speech_emotion}{ui.speech_emotion_strength:.2f}"
                                  f"{ui.speech_emotion_voice}{delivery.get('fx', '')}")
        try:
            rep = speech.bake(context, figure_of(context.active_object), path, text,
                              mouth=ui.speech_mouth, jaw=ui.speech_jaw,
                              emotion=ui.speech_emotion, emotion_strength=ui.speech_emotion_strength)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        _refresh_life(context, figure_of(context.active_object))
        self.report({"INFO"}, f"{rep['seconds']} s of speech from frame {rep['start']}: {rep['visemes']} mouth shapes, "
                              f"jaw keyed ({', '.join(rep['jaw_bones']) or 'no jaw bone'})")
        return {"FINISHED"}


class LAYFIGURE_OT_voice_over(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.voice_over"
    bl_label = "Lip Sync Audio"
    bl_description = "Lip sync the figure to a WAV file from the current frame (words optional)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        import os
        from . import speech
        ui = context.window_manager.layfigure
        path = bpy.path.abspath(ui.voiceover_file)
        if not path or not os.path.isfile(path):
            self.report({"ERROR"}, "choose a WAV file")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            rep = speech.bake(context, figure_of(context.active_object), path, ui.voiceover_text,
                              mouth=ui.speech_mouth, jaw=ui.speech_jaw,
                              emotion=ui.speech_emotion, emotion_strength=ui.speech_emotion_strength)
        except (RuntimeError, OSError, EOFError) as e:
            self.report({"ERROR"}, f"could not use that audio: {e}")
            return {"CANCELLED"}
        _refresh_life(context, figure_of(context.active_object))
        self.report({"INFO"}, f"{rep['seconds']} s lip synced from frame {rep['start']} ({rep['mode']})")
        return {"FINISHED"}


class LAYFIGURE_OT_speech_clear(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.speech_clear"
    bl_label = "Clear Lip Sync"
    bl_description = "Remove this figure's lip sync keys and the speech sounds added for them"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import speech
        n = speech.clear(context, figure_of(context.active_object))
        self.report({"INFO"}, f"{n} lip sync curves removed")
        return {"FINISHED"}


class LAYFIGURE_OT_walk_to(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.walk_to"
    bl_label = "Walk to 3D Cursor"
    bl_description = ("Walk the figure to the 3D cursor, starting at the current frame from whatever pose it is "
                      "in: it lands if the pose is in the air, stands up if it is sitting, kneeling or lying "
                      "(through the marionette, built if need be), steps into its stance, then turns, walks with "
                      "planted feet and stops on the spot, in the chosen style. The walk is keyed; the playhead "
                      "moves to where it arrives, so the next walk carries on from there")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        import math
        from . import marionette, walk
        from ..motion import locomotion as L
        arm = figure_of(context.active_object)
        m = arm.layfigure_marionette
        procedural = m.walk_style == walk.PROCEDURAL
        if procedural and not marionette.is_built(arm):
            self.report({"ERROR"}, "build the marionette first (the procedural walk plays through it)")
            return {"CANCELLED"}
        if marionette.running(arm):
            self.report({"ERROR"}, "physics is running: Keep Pose or Revert first")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        cur = context.scene.cursor
        yaw = None
        if m.walk_face_cursor:
            front = cur.matrix.to_3x3() @ __import__("mathutils").Vector((0, -1, 0))
            yaw = L.yaw_of(front.x, front.y)
        try:
            info = walk.walk_to(context, arm, cur.location.copy(), yaw,
                                L.WalkSettings(speed=m.walk_speed, step_length=m.walk_step),
                                style=m.walk_style, pace=m.walk_pace, look_ahead=m.walk_look_ahead)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        context.scene.frame_set(info["frame_end"])
        first = []
        if info.get("landed_cm"):
            first.append(f"landed ({info['landed_cm']:g} cm)")
        if info.get("route"):
            first.append(("built the marionette, " if info.get("built_marionette") else "")
                         + f"stood up ({' -> '.join(r.title() for r in info['route'])})")
        if info.get("lead_steps"):
            first.append(f"stepped into the stance ({info['lead_steps']} step{'s' if info['lead_steps'] > 1 else ''})")
        self.report({"INFO"}, (", ".join(first) + ", then " if first else "")
                    + f"walked {info['distance']} m in {info['seconds']} s "
                      f"(frames {info['frame_start']}-{info['frame_end']})")
        return {"FINISHED"}


def _motion_ready(op, context):
    from . import marionette
    arm = figure_of(context.active_object)
    if not marionette.is_built(arm):
        op.report({"ERROR"}, "build the marionette first (Marionette panel)")
        return None
    if marionette.running(arm):
        op.report({"ERROR"}, "physics is running: Keep Pose or Revert first")
        return None
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    return arm


class LAYFIGURE_OT_change_posture(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.change_posture"
    bl_label = "Change Posture"
    bl_description = ("Stand up, sit down, kneel or lie down from the current frame, through the postures in "
                      "between (lying down from standing sits first). Played through the marionette and keyed")
    bl_options = {"REGISTER", "UNDO"}

    kind: bpy.props.EnumProperty(items=[("STAND", "Stand", ""), ("SIT", "Sit", ""), ("KNEEL", "Kneel", ""),
                                        ("LAY", "Lie Down", "")])

    def execute(self, context):
        from . import transition
        arm = _motion_ready(self, context)
        if arm is None:
            return {"CANCELLED"}
        info = transition.change_posture(context, arm, self.kind)
        if not info.get("frames"):
            self.report({"INFO"}, f"already {self.kind.lower()}ing")
            return {"CANCELLED"}
        self.report({"INFO"}, f"{' -> '.join(r.title() for r in info['route'])}: frames "
                              f"{info['frame_start']}-{info['frame_end']}")
        return {"FINISHED"}


class LAYFIGURE_OT_move_to_pose(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.move_to_pose"
    bl_label = "Move to Pose"
    bl_description = ("Animate from the current frame into the selected pose, through the postures in between "
                      "(standing up first, sitting before lying...). Needs the marionette")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        import json
        from . import transition
        arm = _motion_ready(self, context)
        if arm is None:
            return {"CANCELLED"}
        if not (0 <= arm.layfigure.pose_index < len(arm.layfigure.poses)):
            self.report({"ERROR"}, "select a saved pose")
            return {"CANCELLED"}
        data = json.loads(arm.layfigure.poses[arm.layfigure.pose_index].data or "{}")
        from . import look
        tgt = look.target_of(arm)
        if "__look__" in data and tgt is not None and arm.layfigure.look_enabled:
            look.stop_following(arm)
            tgt.keyframe_insert("location", frame=context.scene.frame_current)
        info = transition.move_to_pose(context, arm, data)
        if "__look__" in data and info.get("frame_end"):
            look.restore(context, arm, data["__look__"])     # the eyes arrive at the pose's target
            look.target_of(arm).keyframe_insert("location", frame=info["frame_end"])
        self.report({"INFO"}, f"{' -> '.join(r.title() for r in info['route'])}: frames "
                              f"{info.get('frame_start')}-{info.get('frame_end')}")
        return {"FINISHED"}


class LAYFIGURE_OT_hand_shape(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.hand_shape"
    bl_label = "Hand Shape"
    bl_description = "Shape both hands with Genesis 9's hand controls on the current frame (keyed when auto-keying is on)"
    bl_options = {"REGISTER", "UNDO"}

    shape: bpy.props.EnumProperty(items=[(k, k.title(), "") for k in ("RELAXED", "OPEN", "GRASP", "FIST", "SPREAD", "FLAT")])
    side: bpy.props.EnumProperty(items=[("BOTH", "Both", ""), ("l", "Left", ""), ("r", "Right", "")], default="BOTH")

    def execute(self, context):
        from . import hands
        arm = figure_of(context.active_object)
        key = context.scene.tool_settings.use_keyframe_insert_auto
        n = 0
        for s in ("l", "r") if self.side == "BOTH" else (self.side,):
            for b, q in hands.shape_rotations(arm, s, hands._dials(arm, s, hands.SHAPES[self.shape])).items():
                pb = arm.pose.bones[b]
                pb.rotation_mode = "QUATERNION"
                pb.rotation_quaternion = q
                if key:
                    pb.keyframe_insert("rotation_quaternion", group=b)
                n += 1
        if not n:
            self.report({"ERROR"}, "this figure has no Genesis 9 finger bones")
            return {"CANCELLED"}
        return {"FINISHED"}


class LAYFIGURE_OT_grip(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.grip"
    bl_label = "Grip What the Hands Touch"
    bl_description = ("Wrap the fingers round whatever they touch right now: the floor, the figure's body (with the "
                      "marionette built), other meshes. Keyed when auto-keying is on")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import hands
        arm = figure_of(context.active_object)
        f = context.scene.frame_current
        n = hands.pose_hands(context, arm, [f], shape="KEEP", grip=True,
                             key=context.scene.tool_settings.use_keyframe_insert_auto)
        self.report({"INFO"}, f"{n} finger contacts" if n else "the fingers touch nothing")
        return {"FINISHED"}


class _WearableOp:
    name: StringProperty(options={"SKIP_SAVE", "HIDDEN"})

    def item(self):
        return bpy.data.objects.get(self.name)


class LAYFIGURE_OT_wearable_pick(_WearableOp, bpy.types.Operator):
    bl_idname = "layfigure.wearable_pick"
    bl_label = "Show Settings"
    bl_description = "Show this item's simulation settings"

    def execute(self, context):
        context.window_manager.layfigure.wear_active = self.name
        return {"FINISHED"}


class LAYFIGURE_OT_texture_target(bpy.types.Operator):
    bl_idname = "layfigure.texture_target"
    bl_label = "Retexture This"
    bl_description = "List the textures made for this piece (selects it)"
    bl_options = {"INTERNAL"}

    name: StringProperty()

    def execute(self, context):
        from . import hair
        o = bpy.data.objects.get(self.name)
        if o is None:
            return {"CANCELLED"}
        context.window_manager.layfigure.texture_search = ""     # (a search typed for another piece would hide its list)
        for x in context.view_layer.objects:
            x.select_set(False)
        # the piece itself is made active (the Textures list is for it, also when it was renamed); hair drawn by its
        # strands or curves is hidden, so what draws it is the one selected and highlighted
        shown = o if not o.hide_viewport else next(
            (x for x in (hair.curves_of(o), hair.strands_draw_of(o)) if x is not None and not x.hide_viewport), None)
        if shown is not None:
            try:
                shown.select_set(True)
            except RuntimeError:          # (not in this view layer)
                pass
        context.view_layer.objects.active = o
        return {"FINISHED"}


class LAYFIGURE_OT_wearable_visible(_WearableOp, bpy.types.Operator):
    bl_idname = "layfigure.wearable_visible"
    bl_label = "Show / Hide"
    bl_description = "Show or hide this item (in the viewport and the render)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import hair
        o = self.item()
        if o is None:
            return {"CANCELLED"}
        target = hair.curves_of(o) or hair.strands_draw_of(o) or o     # (strand hair shows as its strands object)
        hide = not target.hide_viewport
        target.hide_viewport = target.hide_render = hide
        arm = figure_of(o)
        if target is o and arm is not None and any(x.get("layfigure_cloth") for x in arm.children):
            from . import cloth                                       # (hidden: nothing collides with it)
            cloth.update_collisions(context, arm)
        return {"FINISHED"}


class LAYFIGURE_OT_wearable_remove(_WearableOp, bpy.types.Operator):
    bl_idname = "layfigure.wearable_remove"
    bl_label = "Remove Wearable"
    bl_description = "Take this item off the figure (deletes it from the scene, with its hair curves)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import cloth, hair
        o = self.item()
        if o is None:
            return {"CANCELLED"}
        arm = figure_of(o)
        if o.get("layfigure_cloth"):
            cloth.remove(o)
        for c in (hair.curves_of(o), hair.strands_draw_of(o)):     # its hair curves, the object drawing its strands
            if c is not None:
                bpy.data.objects.remove(c)
        # pieces riding its vertices (a buckle on a coat's belt tail: content.follow_vertices) go with it, a rigged
        # one with its own meshes (they are children of its armature)
        for f in [x for x in o.children if x.parent_type in ("VERTEX", "VERTEX_3")]:
            for d in list(f.children_recursive) + [f]:
                bpy.data.objects.remove(d)
        bpy.data.objects.remove(o)
        if arm is not None and any(x.get("layfigure_cloth") for x in arm.children):
            cloth.update_collisions(context, arm)            # (it may have been under a simulated garment)
        return {"FINISHED"}


class LAYFIGURE_OT_wearable_sim(_WearableOp, bpy.types.Operator):
    bl_idname = "layfigure.wearable_sim"
    bl_label = "Simulate"
    bl_description = ("Switch simulation on or off: cloth drapes and swings on the figure and collides with the "
                      "body; hair curves move with Hair Dynamics")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import cloth, hair
        o = self.item()
        if o is None:
            return {"CANCELLED"}
        context.window_manager.layfigure.wear_active = o.name
        c = hair.curves_of(o)
        if c is not None:
            hair.set_simulation(c, not bool(c.get("layfigure_hair_sim")))
            return {"FINISHED"}
        if o.get("layfigure_cloth"):
            cloth.remove(o, context)
            self.report({"INFO"}, "cloth simulation off")
            return {"FINISHED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.scene.frame_set(context.scene.frame_start)
        try:
            rep = cloth.setup(context, o)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        src = "its own simulation settings" if rep["from_item"] else "a medium fabric"
        pins = "its painted pins" if rep["painted_pins"] else "where it touches the skin"
        over = f"; stays outside {', '.join(rep['over'])}" if rep["over"] else ""
        unsure = [b if a == o.name else a for a, b, _s in rep["unsure"]]
        self.report({"WARNING"} if unsure else {"INFO"},
                    f"cloth on, from {src}, held by {pins}: {rep['pinned']} vertices held, {rep['free']} free"
                    f"{over}; play the timeline from the start to simulate" +
                    (f" ({', '.join(unsure)} already overlaps it where they were fitted: no collision between them)"
                     if unsure else ""))
        return {"FINISHED"}


class LAYFIGURE_OT_cloth_repin(_WearableOp, bpy.types.Operator):
    bl_idname = "layfigure.cloth_repin"
    bl_label = "Re-pin"
    bl_description = "Work out again which parts are held to the body, from where the garment sits now"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import cloth
        o = self.item()
        if o is None or not o.get("layfigure_cloth"):
            return {"CANCELLED"}
        context.scene.frame_set(context.scene.frame_start)
        n = cloth.repin(context, o)
        self.report({"INFO"}, f"{n} vertices held")
        return {"FINISHED"}


class LAYFIGURE_OT_sim_reset(bpy.types.Operator):
    bl_idname = "layfigure.sim_reset"
    bl_label = "Back to Start"
    bl_description = "Go to the first frame, where the simulation starts again from the figure's pose"

    def execute(self, context):
        context.scene.frame_set(context.scene.frame_start)
        return {"FINISHED"}


class LAYFIGURE_OT_hair_convert(_WearableOp, bpy.types.Operator):
    bl_idname = "layfigure.hair_convert"
    bl_label = "To Hair Curves"
    bl_description = ("Turn this mesh hair into real hair curves: guides traced along its cards, attached to "
                      "the head, filled in with strands and moved with Hair Dynamics. The mesh is hidden, not deleted")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import hair
        o = self.item()
        if o is None:
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.window.cursor_set("WAIT") if context.window else None
        try:
            rep = hair.convert(context, o)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        context.window_manager.layfigure.wear_active = o.name
        self.report({"INFO"}, f"{rep['guides']} guides ({'styled, stiff' if rep['styled'] else 'hanging, soft'}), "
                              f"about {rep['length_cm']} cm long")
        return {"FINISHED"}


class LAYFIGURE_OT_hair_revert(_WearableOp, bpy.types.Operator):
    bl_idname = "layfigure.hair_revert"
    bl_label = "Back to Mesh Hair"
    bl_description = "Remove the hair curves made from this item and show its mesh again"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import hair
        o = self.item()
        if o is None:
            return {"CANCELLED"}
        hair.revert(o)
        return {"FINISHED"}


class LAYFIGURE_OT_look_toggle(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.look_toggle"
    bl_label = "Look At"
    bl_description = ("The eyes follow a target you can move (G) and key (I); with Head Follow the head turns "
                      "partway too. Click again to switch it off")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import look
        arm = figure_of(context.active_object)
        if arm.layfigure.look_enabled:
            look.disable(arm)
            return {"FINISHED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        look.enable(context, arm)
        self.report({"INFO"}, "the eyes follow the look target: select it and press G to move it")
        return {"FINISHED"}


class LAYFIGURE_OT_look_select(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.look_select"
    bl_label = "Select Target"
    bl_description = "Select the look target so you can move it (G) or key it (I)"

    def execute(self, context):
        from . import look
        arm = figure_of(context.active_object)
        tgt = look.target_of(arm)
        if tgt is None:
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in context.view_layer.objects:
            o.select_set(False)
        tgt.hide_set(False)
        tgt.select_set(True)
        context.view_layer.objects.active = tgt
        return {"FINISHED"}


class LAYFIGURE_OT_look_at_selected(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.look_at_selected"
    bl_label = "Look at Selected"
    bl_description = ("Keep looking at the other selected object as it moves; for another character, at their "
                      "face. Select this character, then Shift-click the one to look at, and press this")

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and figure_of(context.active_object) is not None

    def execute(self, context):
        from . import look
        arm = figure_of(context.active_object)
        if not arm.layfigure.look_enabled:
            look.enable(context, arm)
        mine = {arm.name, *(c.name for c in arm.children_recursive), arm.get("layfigure_look_target", "")}
        other = next((o for o in context.selected_objects if o.name not in mine), None)
        if other is None:
            self.report({"ERROR"}, "select something else as well (Shift-click it)")
            return {"CANCELLED"}
        if other.type == "MESH" and other.parent is not None and other.parent.type == "ARMATURE":
            other = other.parent               # a character's body or clothes: look at the character
        look.follow(arm, other)
        lead = arm.layfigure.look_lead and arm.layfigure.look_head > 0
        if lead:
            look.bake_head_lead(context, arm)       # the head turns after the eyes
        self.report({"INFO"}, f"looking at {other.name}" + (", the head following the eyes" if lead else ""))
        return {"FINISHED"}


class LAYFIGURE_OT_look_free(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.look_free"
    bl_label = "Stop Following"
    bl_description = "Let go of the object the eyes were following; the target stays where it is"

    def execute(self, context):
        from . import look
        look.stop_following(figure_of(context.active_object))
        return {"FINISHED"}


class LAYFIGURE_OT_blend_edit(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.blend_edit"
    bl_label = "Blend Into Animation"
    bl_description = ("Fade the pose change you made on this frame into the frames around it, so the animation "
                      "bends towards it smoothly (for changes made with Blender's own G / R tools). In Pose Mode "
                      "only the selected bones; otherwise every bone that changed")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import blend
        arm = figure_of(context.active_object)
        frame = context.scene.frame_current
        if context.mode == "POSE" and context.selected_pose_bones:
            bones = [pb.name for pb in context.selected_pose_bones if pb.id_data == arm]
        else:
            bones = [pb.name for pb in arm.pose.bones]
        before = {b: blend.before_from_neighbours(arm, b, frame) for b in bones}
        n = blend.blend(arm, frame, before, arm.layfigure.blend_frames)
        self.report({"INFO"}, f"{n} bones blended over {arm.layfigure.blend_frames} frames either side" if n
                    else "nothing changed on this frame")
        return {"FINISHED"}


class LAYFIGURE_OT_look_update_head(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.look_update_head"
    bl_label = "Update Head Follow"
    bl_description = ("Work out again how the head follows the eyes over the whole animation (after moving or "
                      "keying the target, or changing what is looked at)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import look
        arm = figure_of(context.active_object)
        if not arm.layfigure.look_enabled:
            return {"CANCELLED"}
        n = look.bake_head_lead(context, arm)
        self.report({"INFO"}, f"head follow worked out over {n} frames" if n else
                    "the target does not move over time: the head follows it directly")
        return {"FINISHED"}


class LAYFIGURE_OT_life_apply(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.life_apply"
    bl_label = "Add Blinking & Breathing"
    bl_description = ("Natural blinking and breathing over the whole frame range, on their own layer on top of the "
                      "animation (walks, poses and speech keep working underneath). Blinks come faster while she "
                      "talks and she breathes in before each phrase. Run again to redo it")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import life
        arm = figure_of(context.active_object)
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        rep = life.apply(context, arm, arm.layfigure.life_blink, arm.layfigure.life_breathe)
        self.report({"INFO"}, f"{rep['blinks']} blinks and breathing over {rep['frames']} frames"
                              + (f" ({rep['talking']} spoken lines)" if rep["talking"] else ""))
        return {"FINISHED"}


class LAYFIGURE_OT_life_remove(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.life_remove"
    bl_label = "Remove Blinking & Breathing"
    bl_description = "Take the blinking and breathing layer off (the rest of the animation stays)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import life
        life.remove(figure_of(context.active_object))
        return {"FINISHED"}


class LAYFIGURE_OT_set_height(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.set_height"
    bl_label = "Set Height"
    bl_description = ("Make the figure this tall (it is scaled evenly, clothes and hair with it). Walks, posture "
                      "changes, breathing and the marionette adapt to the new size")
    bl_options = {"REGISTER", "UNDO"}

    height: bpy.props.FloatProperty(name="Height", default=1.7, min=0.05, soft_max=20.0, unit="LENGTH")

    def invoke(self, context, event):
        from . import size
        self.height = round(size.standing_height(figure_of(context.active_object)), 3)
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        from . import size
        arm = figure_of(context.active_object)
        size.set_height(arm, self.height)
        self.report({"INFO"}, f"now {self.height:.2f} m tall ({size.factor(arm):.2f} x a 1.70 m person)")
        return {"FINISHED"}


class LAYFIGURE_OT_wearables_bake(_FigureOp, bpy.types.Operator):
    bl_idname = "layfigure.wearables_bake"
    bl_label = "Bake Simulations"
    bl_description = ("Record the cloth and hair simulations over the whole animation, so you can jump to any frame "
                      "and see them right (and renders are always the same). Bake again after changing the "
                      "animation or the settings")
    bl_options = {"REGISTER"}

    free: bpy.props.BoolProperty(name="Free", default=False, options={"SKIP_SAVE"})

    def execute(self, context):
        from . import cloth
        arm = figure_of(context.active_object)
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        done = cloth.bake(context, arm, free=self.free)
        if not done:
            self.report({"WARNING"}, "nothing is simulating: switch Sim on for a garment or hair first")
            return {"CANCELLED"}
        self.report({"INFO"}, ("forgot the recording of " if self.free else "recorded ") + ", ".join(done))
        return {"FINISHED"}


CLASSES = (LAYFIGURE_OT_wearables_bake, LAYFIGURE_OT_set_height, LAYFIGURE_OT_life_apply, LAYFIGURE_OT_life_remove, LAYFIGURE_OT_look_update_head, LAYFIGURE_OT_blend_edit, LAYFIGURE_OT_look_toggle, LAYFIGURE_OT_look_select, LAYFIGURE_OT_look_at_selected, LAYFIGURE_OT_look_free,
           LAYFIGURE_OT_hair_convert, LAYFIGURE_OT_hair_revert, LAYFIGURE_OT_wearable_pick, LAYFIGURE_OT_wearable_visible, LAYFIGURE_OT_wearable_remove, LAYFIGURE_OT_wearable_sim,
           LAYFIGURE_OT_cloth_repin, LAYFIGURE_OT_sim_reset, LAYFIGURE_OT_hand_shape, LAYFIGURE_OT_grip, LAYFIGURE_OT_change_posture, LAYFIGURE_OT_move_to_pose, LAYFIGURE_OT_walk_to, LAYFIGURE_OT_speech_voices, LAYFIGURE_OT_speak, LAYFIGURE_OT_voice_over, LAYFIGURE_OT_speech_clear,
           LAYFIGURE_OT_adjust_colliders, LAYFIGURE_OT_contact, LAYFIGURE_OT_contact_refresh, LAYFIGURE_OT_toggle_group, LAYFIGURE_OT_texture_target, LAYFIGURE_OT_marionette_build, LAYFIGURE_OT_marionette_remove,
           LAYFIGURE_OT_marionette_start, LAYFIGURE_OT_marionette_stop, LAYFIGURE_OT_marionette_all,
           LAYFIGURE_OT_marionette_select, LAYFIGURE_OT_drag_pose, LAYFIGURE_OT_pose_save, LAYFIGURE_OT_pose_apply,
           LAYFIGURE_OT_pose_delete, LAYFIGURE_OT_pose_mirror, LAYFIGURE_OT_pose_rest, LAYFIGURE_OT_pose_key, LAYFIGURE_OT_add_root, LAYFIGURE_OT_remove_root, LAYFIGURE_OT_scan, LAYFIGURE_OT_load,
           LAYFIGURE_OT_reset, LAYFIGURE_OT_fit_rig, LAYFIGURE_OT_clean, LAYFIGURE_OT_refresh, LAYFIGURE_OT_apply_own_offsets)

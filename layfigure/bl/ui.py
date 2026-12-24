"""Sidebar panels (View3D > N > Layfigure)."""
import os

import bpy
import bpy.utils.previews

from . import match
from .common import figure_of, get_roots, meshes_of

_previews = None


def _icon(path):
    if not path or _previews is None:
        return 0
    if path not in _previews:
        if not os.path.isfile(path):
            return 0
        try:
            _previews.load(path, path, "IMAGE")
        except (RuntimeError, KeyError):
            return 0
    return _previews[path].icon_id


KIND_ICONS = {"CHARACTER": "OUTLINER_OB_ARMATURE", "ENVIRONMENT": "HOME", "GROUP": "FILE_FOLDER", "POSE": "POSE_HLT",
              "WEARABLE": "MOD_CLOTH", "SHAPE": "SHAPEKEY_DATA", "MATERIAL": "MATERIAL"}
CONTENT_TABS = ("CHARACTER", "CLOTHES", "HAIR", "PROPS", "ENVIRONMENT")     # (shapes, poses, textures: lists of their own)


class LAYFIGURE_UL_content(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        ui = context.window_manager.layfigure
        row = layout.row(align=True)
        if item.depth:
            row.separator(factor=2.5)
            row.label(text=item.name, icon=KIND_ICONS.get(item.kind, "FILE"))
            return
        if item.children:
            opened = item.key in ui.expanded.split("\n")
            op = row.operator("layfigure.toggle_group", text="", emboss=False,
                              icon="DOWNARROW_HLT" if opened else "RIGHTARROW")
            op.key = item.key
        elif not self.list_id and ui.content_kind in ("ENVIRONMENT", "ALL"):
            row.label(text="", icon="BLANK1")       # (in line with the sets that open)
        ic = _icon(item.thumb)
        text = f"{item.name}  ({item.children})" if item.children else item.name
        if ic:
            row.label(text=text, icon_value=ic)
        else:
            row.label(text=text, icon=KIND_ICONS.get(item.kind, "FILE"))

    def filter_items(self, context, data, propname):
        ui = context.window_manager.layfigure
        items = getattr(data, propname)
        if self.list_id == "textures":                       # the Textures panel: presets for the selected piece
            return ordered_filter(items, texture_rows(context)[1], self.bitflag_filter_item)
        if self.list_id in ("shapes", "poses"):              # Shape Presets, Library Poses
            return ordered_filter(items, preset_rows(context, self.list_id), self.bitflag_filter_item)
        s, tab = ui.content_search.lower(), ui.content_kind
        allowed, _label = match.allowed(context)
        opened = set(ui.expanded.split("\n"))
        flags = []
        for i, it in enumerate(items):
            if tab == "ALL":                         # every tab's rows; a set's pieces when it is opened or searched
                ok = it.tab in CONTENT_TABS and (it.depth == 0 or it.key in opened or bool(s))
            else:
                # Sub-items show when their parent is opened, or when a search finds them.
                ok = it.tab == tab and (it.depth == 0 or it.key in opened or bool(s))
            ok = ok and (allowed is None or i in allowed) and \
                (not s or s in it.name.lower() or s in it.folder.lower())
            flags.append(self.bitflag_filter_item if ok else 0)
        return flags, []


def texture_rows(context):
    """``(mesh painted or None, [content indices shown in the Textures list, in order])``."""
    ui = context.window_manager.layfigure
    s = ui.texture_search.lower()
    mesh, mine = match.textures(context)
    if ui.texture_all:
        mine = mine + sorted((i for i, it in enumerate(ui.content) if it.tab == "MATERIAL" and i not in set(mine)),
                             key=lambda i: (ui.content[i].folder.lower(), ui.content[i].name.lower()))
    if s:
        mine = [i for i in mine if s in ui.content[i].name.lower() or s in ui.content[i].folder.lower()]
    return mesh, mine


def preset_rows(context, which):
    """[content indices shown in the Shape Presets ("shapes") or Library Poses ("poses") list, in order]."""
    ui = context.window_manager.layfigure
    s = (ui.shape_search if which == "shapes" else ui.pose_search).lower()
    _arm, rows = match.presets(context, "SHAPE" if which == "shapes" else "POSE")
    if s:
        rows = [i for i in rows if s in ui.content[i].name.lower() or s in ui.content[i].folder.lower()]
    return rows


def ordered_filter(items, shown, shown_flag):
    """A UIList filter showing the rows ``shown`` (content indices), in that order."""
    flags = [0] * len(items)
    order = [0] * len(items)
    for pos, i in enumerate(shown):
        flags[i] = shown_flag
        order[i] = pos
    rest = len(shown)
    for i in range(len(items)):
        if not flags[i]:
            order[i] = rest
            rest += 1
    return flags, order


class LAYFIGURE_UL_morphs(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        badge = {"F": "\u2640 ", "M": "\u2642 "}.get(item.sex, "")
        layout.prop(item, "value" if item.vmin >= 0.0 else "value_signed", text=badge + item.label, slider=True)

    def filter_items(self, context, data, propname):
        ui = context.window_manager.layfigure
        hide = sex_shown(ui, data.id_data)
        flags = [self.bitflag_filter_item if slider_shown(ui, it, hide) else 0 for it in getattr(data, propname)]
        return flags, []


def sex_shown(ui, arm):
    """Which sex's sliders to hide: "F", "M" or "" (none hidden)."""
    want = ui.sex_filter
    if want == "AUTO":
        want = arm.layfigure.sex if arm is not None else ""
    return {"F": "M", "M": "F"}.get(want, "")


def slider_shown(ui, it, hide_sex=None):
    """Is this slider visible with the Shaping panel's current filters?"""
    s = ui.search.lower()
    group = ui.group
    if hide_sex is None:
        hide_sex = sex_shown(ui, it.id_data)
    return (not hide_sex or it.sex != hide_sex or it.raw != 0.0) \
        and (ui.kind == "ALL" or it.kind == ui.kind) \
        and (ui.show_hidden or not it.hidden or ui.kind == "CORRECTIVE") \
        and (not ui.only_used or it.raw != 0.0) \
        and (group in ("ALL", "") or it.group.startswith(group)) \
        and (not s or s in it.label.lower() or s in it.group.lower())


class _Panel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Layfigure"


class LAYFIGURE_PT_content(_Panel, bpy.types.Panel):
    bl_label = "Content"
    bl_idname = "LAYFIGURE_PT_content"

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.layfigure
        roots = get_roots()
        row = layout.row(align=True)
        row.label(text=f"{len(roots)} librar{'y' if len(roots) == 1 else 'ies'}", icon="FILE_FOLDER")
        row.operator("layfigure.add_root", text="", icon="ADD")
        row.operator("layfigure.scan", text="", icon="FILE_REFRESH")
        if not roots:
            layout.label(text="Add an unpacked DAZ content folder", icon="INFO")
            layout.label(text="Needs Genesis 9 Starter Essentials", icon="BLANK1")
            return
        if not ui.content:
            layout.operator("layfigure.scan", text="Scan Libraries", icon="VIEWZOOM")
            return
        grid = layout.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
        for kind in CONTENT_TABS + ("ALL",):
            grid.prop_enum(ui, "content_kind", kind)
        layout.prop(ui, "content_search", icon="VIEWZOOM")
        allowed, label = match.allowed(context)
        row = layout.row(align=True)
        row.prop(ui, "match_selection", toggle=True, icon="RESTRICT_SELECT_OFF")
        if ui.content_kind in ("CLOTHES", "HAIR", "PROPS", "ALL"):
            if allowed is not None:
                tabs = ("CLOTHES", "HAIR", "PROPS") if ui.content_kind == "ALL" else (ui.content_kind,)
                shown = sum(1 for i in allowed if ui.content[i].tab in tabs and ui.content[i].depth == 0)
                row.label(text=f"{shown} for {label}")
            elif ui.match_selection:
                row.label(text="nothing selected")
        row = layout.row(align=True)
        row.prop(ui, "auto_skin", toggle=True, icon="TEXTURE")
        row.prop(ui, "add_lights", toggle=True, icon="LIGHT")
        layout.template_list("LAYFIGURE_UL_content", "", ui, "content", ui, "content_index", rows=6)
        if 0 <= ui.content_index < len(ui.content) and ui.content[ui.content_index].tab in CONTENT_TABS:
            item = ui.content[ui.content_index]
            ic = _icon(item.thumb)
            if ic:
                layout.template_icon(icon_value=ic, scale=7.0)
            col = layout.column(align=True)
            col.label(text=item.folder, icon="FILE_FOLDER")
            if not item.path:
                col.label(text="Open it to pick a piece", icon="INFO")
                return
            text = {"CHARACTER": "Load Character", "ENVIRONMENT": "Load into Scene", "GROUP": "Load into Scene",
                    "WEARABLE": "Fit to Figure"}.get(item.kind, "Load")
            needs_figure = item.kind == "WEARABLE"
            row = col.row()
            row.scale_y = 1.4
            row.enabled = not needs_figure or (context.active_object is not None
                                               and figure_of(context.active_object) is not None)
            row.operator("layfigure.load", text=text, icon="IMPORT").path = item.path
            if needs_figure and not row.enabled:
                col.label(text="Select a figure first", icon="INFO")
            elif item.kind in ("CHARACTER", "WEARABLE"):
                col.label(text="Change its look in Textures", icon="INFO")


def _pieces(arm):
    """``(label, mesh)`` for the parts of a figure that can be retextured: the body, then what it wears."""
    from .runtime import base_mesh
    body = base_mesh(arm)
    out = [("Body", body)] if body is not None else []
    return out + [(o.layfigure_mesh.label or o.name, o) for _k, o in _worn(arm)]


class LAYFIGURE_PT_textures(_Panel, bpy.types.Panel):
    bl_label = "Textures"
    bl_idname = "LAYFIGURE_PT_textures"

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.layfigure
        if not ui.content:
            layout.label(text="Scan the libraries in Content first", icon="INFO")
            return
        arm = figure_of(context.active_object) if context.active_object else None
        mesh, shown = texture_rows(context)
        if arm is not None:
            pieces = _pieces(arm)
            grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for label, o in pieces:
                grid.operator("layfigure.texture_target", text=label, depress=o == mesh,
                              icon="OUTLINER_OB_ARMATURE" if label == "Body" else "MOD_CLOTH").name = o.name
        if mesh is None and not ui.texture_all:
            layout.label(text="Select a character or something they wear", icon="INFO")
            layout.prop(ui, "texture_all", toggle=True, icon="MATERIAL")
            return
        name = (mesh.layfigure_mesh.label or mesh.name) if mesh is not None else "nothing selected"
        row = layout.row(align=True)
        row.label(text=f"{len(shown)} for {name}", icon="MATERIAL")
        row.prop(ui, "texture_all", text="All", toggle=True)
        layout.prop(ui, "texture_search", icon="VIEWZOOM")
        layout.template_list("LAYFIGURE_UL_content", "textures", ui, "content", ui, "texture_index", rows=6)
        if not (0 <= ui.texture_index < len(ui.content)) or ui.content[ui.texture_index].tab != "MATERIAL":
            return
        item = ui.content[ui.texture_index]
        ic = _icon(item.thumb)
        if ic:
            layout.template_icon(icon_value=ic, scale=5.0)
        col = layout.column(align=True)
        col.label(text=item.folder, icon="FILE_FOLDER")
        row = col.row()
        row.scale_y = 1.3
        row.enabled = arm is not None
        row.operator("layfigure.load", text=f"Apply to {name}" if mesh is not None else "Apply",
                     icon="BRUSH_DATA").path = item.path
        if arm is None:
            col.label(text="Select a figure first", icon="INFO")


class LAYFIGURE_PT_figure(_Panel, bpy.types.Panel):
    bl_label = "Figure"
    bl_idname = "LAYFIGURE_PT_figure"

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and figure_of(context.active_object) is not None

    def draw(self, context):
        layout = self.layout
        arm = figure_of(context.active_object)
        fig = arm.layfigure
        used = sum(1 for m in fig.morphs if m.raw)
        col = layout.column(align=True)
        col.label(text=arm.name, icon="ARMATURE_DATA")
        col.label(text=f"{len(fig.morphs)} sliders, {used} in use")
        row = col.row(align=True)
        measured = arm.get("layfigure_size")
        row.label(text=(f"Height {measured['height']:.2f} m ({measured['factor']:.2f} x normal)" if measured
                        else "Height: not measured yet"), icon="EMPTY_SINGLE_ARROW")
        row.operator("layfigure.set_height", text="Set Height", icon="FULLSCREEN_ENTER")
        for m in meshes_of(arm):
            sub = next((x for x in m.modifiers if x.type == "SUBSURF"), None)
            row = col.row(align=True)
            row.label(text=m.name, icon="MESH_DATA")
            if sub:
                row.prop(sub, "levels", text="Subdiv")
        row = layout.row()
        row.alert = fig.rig_pending != fig.rig_applied and bool(fig.rig_pending)
        row.operator("layfigure.fit_rig", icon="BONE_DATA")
        row = layout.row(align=True)
        row.operator("layfigure.clean_keys", text="Clean Keys", icon="TRASH")
        row.operator("layfigure.refresh_morphs", text="Reload", icon="FILE_REFRESH")
        row.operator("layfigure.apply_own_offsets", text="Update Old", icon="MOD_MESHDEFORM")


class LAYFIGURE_PT_shaping(_Panel, bpy.types.Panel):
    bl_label = "Shaping"
    bl_idname = "LAYFIGURE_PT_shaping"

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and figure_of(context.active_object) is not None

    def draw(self, context):
        layout = self.layout
        arm = figure_of(context.active_object)
        ui = context.window_manager.layfigure
        layout.prop(ui, "kind", expand=True)
        row = layout.row(align=True)
        row.prop(ui, "sex_filter", expand=True)
        if ui.sex_filter == "AUTO":
            row = layout.row()
            row.label(text={"F": "Figure reads as feminine: masculine sliders hidden",
                            "M": "Figure reads as masculine: feminine sliders hidden"}.get(
                arm.layfigure.sex, "Neutral figure: all sliders shown"), icon="INFO")
        layout.prop(ui, "group", text="")
        row = layout.row(align=True)
        row.prop(ui, "search", icon="VIEWZOOM")
        row.prop(ui, "only_used", toggle=True)
        row.prop(ui, "show_hidden", toggle=True)
        layout.template_list("LAYFIGURE_UL_morphs", "", arm.layfigure, "morphs", arm.layfigure, "morph_index", rows=14)
        row = layout.row(align=True)
        row.prop(arm.layfigure, "use_limits")
        shown = sum(1 for it in arm.layfigure.morphs if it.raw and slider_shown(ui, it))
        row = layout.row(align=True)
        row.operator("layfigure.reset_morphs", text=f"Zero Shown ({shown})", icon="FILTER").shown_only = True
        row.operator("layfigure.reset_morphs", text="Zero All", icon="LOOP_BACK").shown_only = False


def _draw_presets(layout, context, which):
    """The Shape Presets / Library Poses list: presets from the libraries for the selected figure, and Apply."""
    ui = context.window_manager.layfigure
    if not ui.content:
        layout.label(text="Scan the libraries in Content first", icon="INFO")
        return
    shapes = which == "shapes"
    kind, index = ("SHAPE", "shape_index") if shapes else ("POSE", "pose_lib_index")
    arm, _all = match.presets(context, kind)
    rows = preset_rows(context, which)
    row = layout.row(align=True)
    row.label(text=f"{len(rows)} for {arm.name}" if arm else "Select a figure",
              icon="SHAPEKEY_DATA" if shapes else "POSE_HLT")
    layout.prop(ui, "shape_search" if shapes else "pose_search", icon="VIEWZOOM")
    layout.template_list("LAYFIGURE_UL_content", which, ui, "content", ui, index, rows=5)
    i = getattr(ui, index)
    if i not in rows:                        # (picked for another figure, or hidden by the search)
        return
    item = ui.content[i]
    ic = _icon(item.thumb)
    if ic:
        layout.template_icon(icon_value=ic, scale=5.0)
    col = layout.column(align=True)
    col.label(text=item.name, icon="SHAPEKEY_DATA" if shapes else "POSE_HLT")
    col.label(text=item.folder, icon="FILE_FOLDER")
    row = col.row()
    row.scale_y = 1.3
    row.operator("layfigure.load", text="Apply Shape" if shapes else "Apply Pose",
                 icon="SHAPEKEY_DATA" if shapes else "POSE_HLT").path = item.path


class LAYFIGURE_PT_shape_presets(_Panel, bpy.types.Panel):
    bl_label = "Shape Presets"
    bl_idname = "LAYFIGURE_PT_shape_presets"
    bl_parent_id = "LAYFIGURE_PT_shaping"

    def draw(self, context):
        _draw_presets(self.layout, context, "shapes")


class LAYFIGURE_PT_pose_library(_Panel, bpy.types.Panel):
    bl_label = "Library Poses"
    bl_idname = "LAYFIGURE_PT_pose_library"
    bl_parent_id = "LAYFIGURE_PT_poses"

    def draw(self, context):
        _draw_presets(self.layout, context, "poses")


class LAYFIGURE_UL_controllers(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.operator("layfigure.marionette_select", text="", icon="RESTRICT_SELECT_OFF", emboss=False).index = index
        row.label(text=item.name)
        row.prop(item, "position", text="", toggle=True, icon="ORIENTATION_GLOBAL")
        row.prop(item, "rotation", text="", toggle=True, icon="ORIENTATION_GIMBAL")


class LAYFIGURE_UL_poses(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        layout.prop(item, "name", text="", emboss=False, icon="POSE_HLT")


def _draw_walk(layout, m, built):
    box = layout.box()
    box.label(text="Walk", icon="MOD_DYNAMICPAINT")
    procedural = m.walk_style == "PROCEDURAL"
    box.prop(m, "walk_style")
    row = box.row()
    row.scale_y = 1.2
    row.enabled = built or not procedural
    row.operator("layfigure.walk_to", icon="PIVOT_CURSOR")
    if procedural:
        row = box.row(align=True)
        row.prop(m, "walk_speed")
        row.prop(m, "walk_step")
        if not built:
            box.label(text="The procedural walk needs the marionette", icon="INFO")
    else:
        box.prop(m, "walk_pace", slider=True)
    box.prop(m, "walk_look_ahead")
    box.prop(m, "walk_face_cursor")
    row = box.row(align=True)
    row.prop(m, "hand_shape", text="Hands")
    row.prop(m, "auto_grip", toggle=True, icon="VIEW_PAN")
    box.label(text="Keys the walk from the current frame; walk again to go on", icon="INFO")


def _panel_figure(context):
    from .ops import _arm_of
    return _arm_of(context)


class LAYFIGURE_PT_marionette(_Panel, bpy.types.Panel):
    bl_label = "Marionette"
    bl_idname = "LAYFIGURE_PT_marionette"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return _panel_figure(context) is not None

    def draw(self, context):
        from . import marionette
        layout = self.layout
        arm = _panel_figure(context)
        m = arm.layfigure_marionette
        row = layout.row(align=True)
        row.operator("layfigure.drag_pose", icon="CON_KINEMATIC",
                     depress=context.mode == "POSE" and context.active_object == arm)
        box = layout.box()
        row = box.row(align=True)
        row.operator("layfigure.contact", text="Contact Deform", icon="MOD_SOFT", depress=arm.layfigure.contact)
        row.operator("layfigure.contact_refresh", text="", icon="FILE_REFRESH")
        if arm.layfigure.contact:
            col = box.column(align=True)
            col.prop(arm.layfigure, "contact_strength", slider=True)
            col.prop(arm.layfigure, "contact_softness")
            col.prop(arm.layfigure, "contact_depth")
        row = box.row(align=True)
        row.operator("layfigure.adjust_colliders", text="Adjust Colliders: Surface", icon="MOD_SHRINKWRAP").mode = "SURFACE"
        row.operator("layfigure.adjust_colliders", text="Capsule").mode = "CAPSULE"
        if not marionette.is_built(arm):
            layout.operator("layfigure.marionette_build", icon="PHYSICS")
            col = layout.column(align=True)
            col.label(text="1. Build Marionette", icon="INFO")
            col.label(text="2. Start Physics")
            col.label(text="3. Click a sphere on the body, drag its arrows")
            _draw_walk(layout, m, built=False)        # captured walk styles need no marionette
            return
        col = layout.column(align=True)
        if marionette.running(arm):
            row = col.row(align=True)
            row.scale_y = 1.3
            row.operator("layfigure.marionette_stop", text="Keep Pose", icon="CHECKMARK").keep = True
            row.operator("layfigure.marionette_stop", text="Revert", icon="LOOP_BACK").keep = False
            row = col.row(align=True)
            row.prop(m, "auto_key", toggle=True, icon="KEY_HLT")
            start_frame = m.saved_frames[2]
            row.label(text=f"time held at frame {start_frame}", icon="TIME")
            picked = marionette.selected_controller(context, arm)
            if picked is not None:
                box = col.box()
                row = box.row(align=True)
                row.label(text=picked.name, icon="RESTRICT_SELECT_OFF")
                row.prop(picked, "position", toggle=True)
                row.prop(picked, "rotation", toggle=True)
                box.label(text="Drag the arrows to move, the rings to turn", icon="ORIENTATION_GIMBAL")
            else:
                col.label(text="Click a controller sphere to move or turn it", icon="HAND")
        else:
            row = col.row()
            row.scale_y = 1.3
            row.operator("layfigure.marionette_start", icon="PLAY")
            col.label(text="Start, then click a sphere to grab it", icon="INFO")
            col.prop(m, "auto_key", text="Auto Key the kept pose", icon="KEY_HLT")
            _draw_walk(layout, m, built=True)
            box = layout.box()
            from . import posture as _posture
            box.label(text=f"Posture: {_posture.classify(context, arm).kind.title()}", icon="POSE_HLT")
            row = box.row(align=True)
            for kind, label, icon in (("STAND", "Stand", "ARMATURE_DATA"), ("SIT", "Sit", "EVENT_S"),
                                      ("KNEEL", "Kneel", "EVENT_K"), ("LAY", "Lie Down", "EVENT_L")):
                row.operator("layfigure.change_posture", text=label).kind = kind
        row = layout.row(align=True)
        row.operator("layfigure.marionette_all", text="All On", icon="LINKED").on = True
        row.operator("layfigure.marionette_all", text="All Off (Drop)", icon="UNLINKED").on = False
        layout.template_list("LAYFIGURE_UL_controllers", "", m, "controllers", m, "controller_index", rows=6)
        col = layout.column(align=True)
        col.prop(m, "joint_hold", slider=True)
        col.prop(m, "strength", slider=True)
        row = col.row(align=True)
        row.prop(m, "use_floor", toggle=True)
        row.prop(m, "self_collision", toggle=True)
        layout.operator("layfigure.marionette_remove", icon="TRASH")


class LAYFIGURE_PT_poses(_Panel, bpy.types.Panel):
    bl_label = "Poses"
    bl_idname = "LAYFIGURE_PT_poses"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and figure_of(context.active_object) is not None

    def draw(self, context):
        layout = self.layout
        arm = figure_of(context.active_object)
        row = layout.row(align=True)
        row.operator("layfigure.pose_rest", icon="ARMATURE_DATA")
        row.operator("layfigure.pose_mirror", icon="MOD_MIRROR")
        row.operator("layfigure.pose_key", icon="KEY_HLT")
        layout.template_list("LAYFIGURE_UL_poses", "", arm.layfigure, "poses", arm.layfigure, "pose_index", rows=4)
        row = layout.row(align=True)
        row.operator("layfigure.pose_save", icon="ADD")
        row.operator("layfigure.pose_apply", icon="CHECKMARK")
        row.operator("layfigure.pose_delete", text="", icon="X")
        row = layout.row()
        row.operator("layfigure.move_to_pose", icon="ANIM")
        box = layout.box()
        box.label(text="Editing animation", icon="IPO_SINE")
        row = box.row(align=True)
        row.prop(arm.layfigure, "blend_edits", toggle=True, icon="SMOOTHCURVE")
        row.prop(arm.layfigure, "blend_frames")
        box.operator("layfigure.blend_edit", icon="ANIM_DATA")
        box = layout.box()
        box.label(text="Hands", icon="VIEW_PAN")
        row = box.row(align=True)
        for shape, label in (("RELAXED", "Relax"), ("OPEN", "Open"), ("GRASP", "Grasp"), ("FIST", "Fist"), ("SPREAD", "Spread")):
            row.operator("layfigure.hand_shape", text=label).shape = shape
        box.operator("layfigure.grip", icon="HAND")
        box = layout.box()
        box.label(text="Eyes", icon="HIDE_OFF")
        box.operator("layfigure.look_toggle", icon="LIGHT_SPOT", depress=arm.layfigure.look_enabled)
        if arm.layfigure.look_enabled:
            from . import look as _look
            tgt = _look.target_of(arm)
            row = box.row(align=True)
            row.operator("layfigure.look_select", icon="RESTRICT_SELECT_OFF")
            row.operator("layfigure.look_at_selected", icon="EYEDROPPER")
            if tgt is not None and tgt.constraints.get(_look.CON):
                c = tgt.constraints[_look.CON]
                row = box.row(align=True)
                row.label(text=f"Following {c.target.name if c.target else '?'}", icon="LINKED")
                row.operator("layfigure.look_free", text="", icon="UNLINKED")
            box.prop(arm.layfigure, "look_head", slider=True)
            if arm.layfigure.look_head > 0:
                row = box.row(align=True)
                row.prop(arm.layfigure, "look_lead", toggle=True, icon="TRACKING_FORWARDS")
                if arm.layfigure.look_lead:
                    row.prop(arm.layfigure, "look_lag", text="Delay")
                    box.operator("layfigure.look_update_head", icon="FILE_REFRESH")
            box.label(text="Move the target with G, key it with I", icon="INFO")


class LAYFIGURE_PT_speech(_Panel, bpy.types.Panel):
    bl_label = "Speech"
    bl_idname = "LAYFIGURE_PT_speech"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and figure_of(context.active_object) is not None

    def draw(self, context):
        import json
        layout = self.layout
        ui = context.window_manager.layfigure
        arm = figure_of(context.active_object)
        box = layout.box()
        box.label(text="Say a line", icon="OUTLINER_OB_SPEAKER")
        box.prop(ui, "speech_text", text="")
        row = box.row(align=True)
        row.prop(ui, "speech_voice", text="")
        row.operator("layfigure.speech_voices", text="", icon="FILE_REFRESH")
        row = box.row(align=True)
        row.prop(ui, "speech_model", text="")
        row.prop(ui, "speech_language", text="")
        row = box.row(align=True)
        row.prop(ui, "speech_emotion", text="")
        row.prop(ui, "speech_emotion_strength", text="Strength", slider=True)
        row = box.row(align=True)
        row.prop(ui, "speech_emotion_voice")
        row.prop(ui, "speech_voice_size")
        row = box.row()
        row.scale_y = 1.3
        row.operator("layfigure.speak", icon="PLAY_SOUND")
        box = layout.box()
        box.label(text="Voice-over from a file", icon="SOUND")
        box.prop(ui, "voiceover_file", text="")
        meta = json.loads(ui.voiceover_meta or "{}")
        if ui.voiceover_file:
            info = box.column(align=True)
            info.scale_y = 0.8
            if meta.get("spoken_text") or meta.get("source_text"):
                extra = " · ".join(x for x in (meta.get("voice"), meta.get("model"), meta.get("language")) if x)
                info.label(text=f"Words from the file{': ' + extra if extra else ''}", icon="INFO")
                said = meta.get("spoken_text", "")
                words = ui.voiceover_text.strip()
                if said and words in ("", meta.get("source_text", "").strip()):
                    import textwrap
                    for i, line in enumerate(textwrap.wrap(said, 42)[:4]):
                        info.label(text=("Spoken: " if i == 0 else "            ") + line)
                elif words and said and words != said:
                    info.label(text="Using your words instead of the file's", icon="GREASEPENCIL")
            else:
                info.label(text="No words in this file: type them, or the mouth follows loudness",
                           icon="QUESTION")
        box.prop(ui, "voiceover_text", text="Words")
        box.operator("layfigure.voice_over", icon="SPEAKER")
        col = layout.column(align=True)
        col.prop(ui, "speech_mouth", slider=True)
        col.prop(ui, "speech_jaw", slider=True)
        clips = json.loads(arm.get("layfigure_speech", "[]"))
        if clips:
            layout.label(text=f"{len(clips)} line(s) on the timeline, from frame {clips[0]['start']}", icon="TIME")
        layout.operator("layfigure.speech_clear", icon="TRASH")
        box = layout.box()
        box.label(text="Blinking & Breathing", icon="HIDE_OFF")
        row = box.row(align=True)
        row.prop(arm.layfigure, "life_blink", toggle=True)
        row.prop(arm.layfigure, "life_breathe", toggle=True)
        col = box.column(align=True)
        if arm.layfigure.life_blink:
            col.prop(arm.layfigure, "life_blink_rate")
        if arm.layfigure.life_breathe:
            row = col.row(align=True)
            row.prop(arm.layfigure, "life_breath_rate", text="Breaths/min")
            row.prop(arm.layfigure, "life_breath_depth")
        col.prop(arm.layfigure, "life_seed")
        row = box.row(align=True)
        row.scale_y = 1.2
        on = bool(arm.get("layfigure_life"))
        row.operator("layfigure.life_apply", text="Update" if on else "Add Blinking & Breathing", icon="FILE_REFRESH" if on else "ADD")
        if on:
            row.operator("layfigure.life_remove", text="", icon="X")
            box.label(text="Updates by itself after Speak", icon="INFO")


def _worn(arm):
    """(kind, object) for everything the figure wears: CLOTH, HAIR, OTHER; hair curves made from a
    hair mesh are listed with it."""
    from . import hair
    out = []
    for o in sorted(arm.children_recursive, key=lambda o: o.name):
        if o.type == "MESH" and o.layfigure_mesh.role == "FOLLOWER":
            out.append(("HAIR" if hair.is_hair(o) else "CLOTH" if hair.looks_like_garment(o) else "OTHER", o))
    return out


class LAYFIGURE_PT_wearables(_Panel, bpy.types.Panel):
    bl_label = "Wearables"
    bl_idname = "LAYFIGURE_PT_wearables"

    def draw(self, context):
        from . import hair
        layout = self.layout
        ui = context.window_manager.layfigure
        arm = figure_of(context.active_object) if context.active_object else None
        if arm is None:
            layout.label(text="Select a figure to see what it wears", icon="INFO")
            return
        # -- what the figure wears
        worn = _worn(arm)
        box = layout.box()
        box.label(text=f"Worn by {arm.name} ({len(worn)})", icon="MOD_CLOTH")
        if not worn:
            box.label(text="Nothing yet: fit one from Content (Clothes, Hair, Props)")
        icons = {"CLOTH": "MOD_CLOTH", "HAIR": "CURVES", "OTHER": "OBJECT_DATA"}
        for kind, o in worn:
            curves = hair.curves_of(o)
            row = box.row(align=True)
            shown = curves or hair.strands_draw_of(o) or o
            row.operator("layfigure.wearable_visible", text="", emboss=False,
                         icon="HIDE_OFF" if not shown.hide_viewport else "HIDE_ON").name = o.name
            pick = row.operator("layfigure.wearable_pick", text=o.layfigure_mesh.label or o.name, icon=icons[kind],
                                depress=ui.wear_active == o.name)
            pick.name = o.name
            if kind == "HAIR":
                if curves is None:
                    row.operator("layfigure.hair_convert", text="To Hair", icon="CURVES").name = o.name
                else:
                    on = bool(curves.get("layfigure_hair_sim"))
                    row.operator("layfigure.wearable_sim", text="Sim", depress=on, icon="PHYSICS").name = o.name
            elif kind == "CLOTH":
                row.operator("layfigure.wearable_sim", text="Sim", depress=bool(o.get("layfigure_cloth")),
                             icon="PHYSICS").name = o.name
            row.operator("layfigure.wearable_remove", text="", icon="X").name = o.name
        from . import cloth
        if any(o.get("layfigure_cloth") or (hair.curves_of(o) and hair.curves_of(o).get("layfigure_hair_sim"))
               for _k, o in worn):
            row = box.row(align=True)
            baked = cloth.is_baked(arm)
            row.operator("layfigure.wearables_bake", text="Bake Again" if baked else "Bake Simulations", icon="REC")
            if baked:
                row.operator("layfigure.wearables_bake", text="", icon="TRASH").free = True
        active = next((o for _k, o in worn if o.name == ui.wear_active), None)
        if active is None:
            return
        target = hair.curves_of(active) or active
        sim = target.layfigure_sim
        if active.get("layfigure_cloth"):
            box = layout.box()
            box.label(text=f"Cloth: {active.layfigure_mesh.label or active.name}", icon="MOD_CLOTH")
            col = box.column(align=True)
            for p in ("stiffness", "bend", "weight", "drag", "gravity", "friction", "pin"):
                col.prop(sim, p, slider=p not in ("weight", "gravity"))
            col.prop(sim, "distance")
            row = box.row(align=True)
            row.prop(sim, "collide", toggle=True)
            row.prop(sim, "self_collision", toggle=True)
            row = box.row(align=True)
            row.prop(sim, "collide_clothes", toggle=True)
            if active.get("layfigure_painted_map"):
                row.prop(sim, "item_pins", toggle=True)
            unsure = [x for x in str(active.get("layfigure_layers_unsure", "")).split("\n") if x]
            if unsure:
                box.label(text=f"Overlaps {', '.join(unsure)} as fitted: they do not collide", icon="ERROR")
            row = box.row(align=True)
            row.operator("layfigure.cloth_repin", icon="PINNED").name = active.name
            row.operator("layfigure.sim_reset", icon="FILE_REFRESH")
            box.label(text="Pins: weight-paint the 'layfigure_pin' group (1 = held)", icon="BRUSH_DATA")
        elif target.type == "CURVES" and target.get("layfigure_hair_sim") is not None:
            box = layout.box()
            box.label(text=f"Hair: {active.layfigure_mesh.label or active.name}", icon="CURVES")
            col = box.column(align=True)
            for p, label in (("stiffness", "Stiffness"), ("bend", "Root Stiffness"), ("weight", "Weight"),
                             ("drag", "Drag"), ("gravity", "Gravity"), ("friction", "Friction"), ("density", "Density")):
                col.prop(sim, p, text=label, slider=p not in ("weight", "gravity", "density"))
            box.prop(sim, "collide", toggle=True)
            row = box.row(align=True)
            row.operator("layfigure.sim_reset", icon="FILE_REFRESH")
            row.operator("layfigure.hair_revert", icon="MESH_DATA").name = active.name
        elif not active.get("layfigure_cloth"):
            layout.label(text="Simulation off: press Sim to drape it" if hair.looks_like_garment(active) or hair.is_hair(active)
                         else "This item does not simulate", icon="INFO")


CLASSES = (LAYFIGURE_UL_content, LAYFIGURE_UL_morphs, LAYFIGURE_UL_controllers, LAYFIGURE_UL_poses, LAYFIGURE_PT_content, LAYFIGURE_PT_textures, LAYFIGURE_PT_figure, LAYFIGURE_PT_wearables, LAYFIGURE_PT_shaping,
           LAYFIGURE_PT_shape_presets, LAYFIGURE_PT_poses, LAYFIGURE_PT_pose_library, LAYFIGURE_PT_marionette, LAYFIGURE_PT_speech)


def register():
    global _previews
    _previews = bpy.utils.previews.new()
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    global _previews
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None

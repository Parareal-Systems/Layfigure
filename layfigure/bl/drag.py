"""Drag Pose: grab a bone (G) and the joints behind it bend to follow, like posing in DAZ Studio.

Blender's own Auto IK does nothing on a DAZ rig: it skips bones that are not connected to
their parent, and no DAZ bone is (the joints sit a few millimetres apart). G then simply
slides the bone out of its socket. So while Drag Pose is on, G in Pose Mode runs this
instead. It puts a temporary IK constraint on the grabbed bone's chain, aims it at a hidden
target that follows the mouse, and on confirm bakes the result into the pose and removes
the constraint again:

* hand / foot: the whole arm / leg bends (elbows and knees only bend the way they should)
* head: the neck bends
* any other bone: its parent turns to follow it
* the hip, or a bone without a parent: Blender's normal move
"""
import math

import bpy
from mathutils import Matrix, Quaternion, Vector
from bpy_extras import view3d_utils

CONSTRAINT = "Layfigure Drag IK"
TARGET = "Layfigure Drag Target"
FRONT = Vector((0.0, -1.0, 0.0))

# grabbed bone -> (bone that gets the IK constraint, chain length)
CHAINS = {"head": ("neck2", 2)}
# hinge joints: (bone, which way its child end swings when it bends: +1 to the front, -1 back)
HINGES = {}
for _s in "lr":
    CHAINS[f"{_s}_hand"] = (f"{_s}_forearm", 2)
    CHAINS[f"{_s}_foot"] = (f"{_s}_shin", 2)
    HINGES[f"{_s}_forearm"] = +1
    HINGES[f"{_s}_shin"] = -1
_IK_PROPS = ("lock_ik_x", "lock_ik_y", "lock_ik_z", "use_ik_limit_x", "use_ik_limit_z",
             "ik_min_x", "ik_max_x", "ik_min_z", "ik_max_z", "ik_stretch")


def is_on(arm):
    return bool(arm.get("layfigure_drag"))


def chain_for(arm, bone):
    """(IK bone, chain length) for grabbing ``bone``, or None to fall back to a plain move."""
    pb = arm.pose.bones.get(bone)
    if pb is None or pb.parent is None or bone in ("hip", "pelvis"):
        return None
    owner, n = CHAINS.get(bone, (pb.parent.name, 1))
    if owner not in arm.pose.bones:
        owner, n = pb.parent.name, 1
    # never let the chain reach the root: dragging a hand must not swing the hips
    b, depth = arm.pose.bones[owner], 0
    while b is not None and depth < n:
        if b.parent is None:
            n = max(1, depth)
            break
        b, depth = b.parent, depth + 1
    return owner, n


def _chain_bones(arm, owner, n):
    out, b = [], arm.pose.bones[owner]
    while b is not None and len(out) < n:
        out.append(b)
        b = b.parent
    return out


def hinge_axis(arm, pb, way):
    """(axis, sign): the local axis a knee / elbow bends about, and the sign of a proper bend.

    Read in the rest pose (limbs hanging straight): in the current pose a raised thigh turns
    the knee's "back" into "down"."""
    base = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    best = None
    for axis in "xz":
        rot = Matrix.Rotation(math.radians(20), 3, axis.upper())
        tip0 = base @ Vector((0, pb.length, 0))
        tip1 = base @ rot @ Vector((0, pb.length, 0))
        swing = (tip1 - tip0).dot(FRONT)
        if best is None or abs(swing) > abs(best[1]):
            best = (axis, swing)
    axis, swing = best
    return axis, (1 if swing * way > 0 else -1)


HINGE_MAX = math.radians(155)      # the fullest a knee or elbow bends


def straighten(arm, pb, way, basis=None, track=None):
    """A knee / elbow bent the wrong way (physics can push it through) is set straight; one folded
    past what the joint can (physics can collapse it) is held at its fullest bend.
    Works on ``basis`` (returned) or the bone's own basis. Returns the fixed basis or None.
    ``track``: a dict kept over the frames of one motion, in order (perform): the bend is followed
    from frame to frame, so which way a joint went past its range is known."""
    axis, sign = hinge_axis(arm, pb, way)
    m = (basis if basis is not None else pb.matrix_basis)
    loc, rot, scale = m.decompose()
    # The bend is the rotation's twist about the hinge axis (swing-twist), an angle on a circle: folded
    # flat (180 deg) it is as much "wrong way" as "right way". Judged frame by frame (by its sign, or by
    # the nearer end of 0..HINGE_MAX) it flipped where physics wound an arm round through there, snapping
    # it open and shut (a hand at 12 m/s for a frame, standing up from a chair). Unwrapped from the frame
    # before, an arm wound round the back stays held on the side it went past.
    a = Vector(tuple(1.0 if c == axis else 0.0 for c in "xyz"))
    along = Vector((rot.x, rot.y, rot.z)).dot(a)
    bend = 2.0 * math.atan2(along, rot.w)
    tau = 2.0 * math.pi
    proper = ((bend * sign) + math.pi) % tau - math.pi
    prev = track.get(pb.name) if track is not None else None
    if prev is None:                    # alone: the nearer end of the range round the circle
        u = proper + tau if proper < 0.0 and proper + tau - HINGE_MAX < -proper else proper
    else:
        u = proper + tau * round((prev - proper) / tau)
    if track is not None:
        track[pb.name] = u
    if 0.0 <= u <= HINGE_MAX:
        return None
    want = min(max(u, 0.0), HINGE_MAX)
    fixed = Matrix.LocRotScale(loc, rot @ Quaternion(a, sign * want - bend), scale)    # (twists about a commute)
    if basis is None:
        pb.matrix_basis = fixed
    return fixed


def _hinge(arm, pb, way):
    """Let a knee or elbow bend one way only, about the axis that swings it front/back."""
    axis, sign = hinge_axis(arm, pb, way)
    e = pb.matrix_basis.to_quaternion().to_euler("XYZ")
    now = getattr(e, axis)
    if now * sign < math.radians(3):
        # bent the wrong way or dead straight: start from a slight proper bend, or the IK
        # cannot find its way round through straight
        loc, _r, scale = pb.matrix_basis.decompose()
        setattr(e, axis, sign * math.radians(3))
        pb.matrix_basis = Matrix.LocRotScale(loc, e.to_quaternion(), scale)
    for a in "xyz":
        setattr(pb, f"lock_ik_{a}", a != axis)
    setattr(pb, f"use_ik_limit_{axis}", True)
    lo, hi = sorted((0.0, sign * HINGE_MAX))
    setattr(pb, f"ik_min_{axis}", lo)
    setattr(pb, f"ik_max_{axis}", hi)


class Drag:
    """One drag in progress: begin, move the target, then finish or cancel."""

    def __init__(self, context, arm, bone):
        self.arm, self.bone = arm, bone
        self.owner, self.n = chain_for(arm, bone)
        self.chain = _chain_bones(arm, self.owner, self.n)
        self.saved = {pb.name: (pb.matrix_basis.copy(), {p: getattr(pb, p) for p in _IK_PROPS})
                      for pb in self.chain + [arm.pose.bones[bone]]}
        grabbed = arm.pose.bones[bone]
        self.keep = (arm.matrix_world @ grabbed.matrix).to_quaternion() if bone in CHAINS else None
        own = arm.pose.bones[self.owner]
        self.start = arm.matrix_world @ own.tail
        from . import blend
        self.frame = context.scene.frame_current       # the animation here, before the edit
        self.before = blend.capture(arm, [pb.name for pb in self.chain] + [bone], self.frame)
        for pb in self.chain:
            pb.ik_stretch = 0.0
            if pb.name in HINGES:
                _hinge(arm, pb, HINGES[pb.name])
        tgt = bpy.data.objects.get(TARGET) or bpy.data.objects.new(TARGET, None)
        if tgt.name not in context.scene.collection.objects:
            context.scene.collection.objects.link(tgt)
        tgt.empty_display_type, tgt.empty_display_size = "SPHERE", 0.02
        tgt.hide_select = True
        tgt.location = self.start
        self.target = tgt
        con = own.constraints.new("IK")
        con.name, con.target, con.chain_count = CONSTRAINT, tgt, self.n
        con.use_tail, con.use_stretch, con.iterations = True, False, 500
        self.con = con
        context.view_layer.update()

    def move(self, context, location):
        self.target.location = location
        context.view_layer.update()
        if self.keep is not None:                  # a hand / foot / head keeps its world turn
            self._hold_turn(context)

    def _hold_turn(self, context):
        arm, pb = self.arm, self.arm.pose.bones[self.bone]
        world = arm.matrix_world.to_quaternion()
        loc, _rot, scale = pb.matrix.decompose()      # keep the bone's scale (shape morphs set it)
        pb.matrix = Matrix.LocRotScale(loc, world.inverted() @ self.keep, scale)
        context.view_layer.update()

    def finish(self, context, key=False):
        arm = self.arm
        context.view_layer.update()
        baked = [(pb, pb.matrix.copy()) for pb in reversed(self.chain)]    # root to tip
        grabbed = arm.pose.bones[self.bone]
        end = grabbed.matrix.copy()
        self._drop(context)
        for pb, m in baked:
            pb.matrix = m
            context.view_layer.update()
        grabbed.matrix = end
        context.view_layer.update()
        if key:
            frame = context.scene.frame_current
            if arm.layfigure.blend_edits:                 # fade into the animation around this frame
                from . import blend
                blend.blend(arm, frame, self.before, arm.layfigure.blend_frames)
                return
            for pb in self.chain + [grabbed]:
                path = "rotation_quaternion" if pb.rotation_mode == "QUATERNION" else \
                    "rotation_axis_angle" if pb.rotation_mode == "AXIS_ANGLE" else "rotation_euler"
                pb.keyframe_insert(path, frame=frame, group=pb.name)

    def cancel(self, context):
        self._drop(context)
        for name, (basis, _props) in self.saved.items():
            self.arm.pose.bones[name].matrix_basis = basis
        context.view_layer.update()

    def _drop(self, context):
        own = self.arm.pose.bones[self.owner]
        con = own.constraints.get(CONSTRAINT)
        if con is not None:
            own.constraints.remove(con)
        for name, (_basis, props) in self.saved.items():
            pb = self.arm.pose.bones[name]
            for p, v in props.items():
                setattr(pb, p, v)
        if self.target and self.target.name in bpy.data.objects:
            bpy.data.objects.remove(self.target)
        self.target = None
        context.view_layer.update()


def cleanup(arm):
    """Leftovers from an interrupted drag (Blender closed mid-drag, an error)."""
    for pb in arm.pose.bones:
        con = pb.constraints.get(CONSTRAINT)
        if con is not None:
            pb.constraints.remove(con)
    t = bpy.data.objects.get(TARGET)
    if t is not None:
        bpy.data.objects.remove(t)


class LAYFIGURE_OT_drag_grab(bpy.types.Operator):
    bl_idname = "layfigure.drag_grab"
    bl_label = "Drag Bone"
    bl_description = "Move the selected bone and bend the joints behind it (Drag Pose)"
    bl_options = {"REGISTER", "UNDO", "BLOCKING", "GRAB_CURSOR"}

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return context.mode == "POSE" and ob is not None and ob.type == "ARMATURE"

    def invoke(self, context, event):
        arm = context.active_object
        pb = context.active_pose_bone
        selected = pb is not None and (pb.select if hasattr(pb, "select") else pb.bone.select)   # (5.x: on the pose bone)
        if not is_on(arm) or not selected or chain_for(arm, pb.name) is None \
                or context.area is None or context.area.type != "VIEW_3D":
            return {"PASS_THROUGH"}               # Blender's own G
        self.drag = Drag(context, arm, pb.name)
        self.region, self.rv3d = context.region, context.region_data
        self.mouse0 = (event.mouse_region_x, event.mouse_region_y)
        self.plane0 = self._on_plane(self.mouse0)
        context.window_manager.modal_handler_add(self)
        self._header(context, Vector())
        return {"RUNNING_MODAL"}

    def _on_plane(self, xy):
        return view3d_utils.region_2d_to_location_3d(self.region, self.rv3d, xy, self.drag.start)

    def _header(self, context, d):
        context.area.header_text_set(
            f"Drag {self.drag.bone}: {d.length * 100:.1f} cm   ·   click / Enter to keep, right-click / Esc to cancel")

    def modal(self, context, event):
        if event.type == "MOUSEMOVE":
            d = self._on_plane((event.mouse_region_x, event.mouse_region_y)) - self.plane0
            self.drag.move(context, self.drag.start + d)
            self._header(context, d)
            return {"RUNNING_MODAL"}
        if event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            self.drag.finish(context, key=context.scene.tool_settings.use_keyframe_insert_auto)
            context.area.header_text_set(None)
            return {"FINISHED"}
        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            self.drag.cancel(context)
            context.area.header_text_set(None)
            return {"CANCELLED"}
        if event.type in {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            return {"PASS_THROUGH"}
        return {"RUNNING_MODAL"}


_keymaps = []


def register():
    bpy.utils.register_class(LAYFIGURE_OT_drag_grab)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="Pose", space_type="EMPTY")
        _keymaps.append((km, km.keymap_items.new(LAYFIGURE_OT_drag_grab.bl_idname, "G", "PRESS")))


def unregister():
    for km, kmi in _keymaps:
        km.keymap_items.remove(kmi)
    _keymaps.clear()
    bpy.utils.unregister_class(LAYFIGURE_OT_drag_grab)

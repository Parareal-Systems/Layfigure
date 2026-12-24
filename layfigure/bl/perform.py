"""Play motion through the marionette and key the result onto the figure.

Walks and pose transitions are planned as a *track*: for every frame, where each marionette
controller should be (a world matrix), and which controllers are off (the body part is left
to the joints and gravity). `perform` runs the physics frame by frame with the controller
handles following the track, records the body, and keys it onto the bones on the real
frames. Afterwards, planted contacts (a standing foot) are locked exactly onto their spot
with IK, so physics lag can never make a foot slide.
"""
import bpy
from mathutils import Matrix

from . import marionette

# Controllers that only place their joint: a knee or elbow is a point; turning it would fight
# the thigh / upper arm the joint hangs from.
POSITION_ONLY = {"Left Knee", "Right Knee", "Left Elbow", "Right Elbow"}
PREROLL = 12        # frames physics settles on the first targets before recording starts
BLEND_IN = 0.3      # s: from the exact pose the motion starts in into what physics made of it


def controller_matrices(context, arm):
    """World matrix of every controller for the figure's current pose (no physics needed)."""
    context.view_layer.update()
    store = arm.layfigure_marionette
    mw = arm.matrix_world
    seg = {s.name: s for s in store.segments}
    out = {}
    for item in store.controllers:
        s = seg.get(item.segment)
        pivot = bpy.data.objects.get(s.pivot) if s else None
        if pivot is None:
            continue
        body = (mw @ arm.pose.bones[s.bone].matrix) @ pivot.matrix_basis.inverted()
        off = Matrix([item.offset[i * 4:(i + 1) * 4] for i in range(4)])
        out[item.name] = body @ off
    return out


def _pose_basis(arm, targets):
    """Armature-space bone matrices -> {bone: matrix_basis}, without viewport updates."""
    out, pose = {}, {}
    for pb in sorted(arm.pose.bones, key=lambda p: len(p.parent_recursive)):
        b = pb.bone
        if b.parent is None:
            local = b.matrix_local
        else:
            local = pose[b.parent.name] @ (b.parent.matrix_local.inverted() @ b.matrix_local)
        m = targets.get(pb.name)
        if m is None:
            pose[pb.name] = local @ pb.matrix_basis
            continue
        basis = local.inverted() @ m
        _l, _r, scale = pb.matrix_basis.decompose()        # keep the shape's bone scale
        loc, rot, _s = basis.decompose()
        basis = Matrix.LocRotScale(loc, rot, scale)
        out[pb.name] = basis
        pose[pb.name] = local @ basis
    return out


def _smooth(u):
    return u * u * (3.0 - 2.0 * u)


def _mix(a, b, w):
    """Between two bone matrices: location lerped, rotation slerped; b's scale."""
    la, ra, _sa = a.decompose()
    lb, rb, sb = b.decompose()
    return Matrix.LocRotScale(la.lerp(lb, w), ra.slerp(rb, w), sb)


def refresh_simulations(objects):
    """Make the cloth and hair of ``objects`` simulate again from the start frame, after their figure was keyed
    while they were hidden (or a posture change stepped them through keys that were still changing): played back,
    they held the frames simulated before (a skirt behind the walking hips, the hair where she stood, a skirt flung
    metres away after Change Posture). Unbaked cloth caches are dropped by switching the modifier off and on; hair
    simulations are reset by a change made on the start frame. Bakes are not touched (deleting the caches instead
    also deleted bakes made with Blender's own Bake button, files and all)."""
    if not objects:
        return
    scene = bpy.context.scene
    keep = scene.frame_current
    # cloth first, on the frame it is on (switched back on and evaluated here before going to the start frame;
    # switched on at the start frame instead, the jump back filled its cache with frames that flung the skirt away)
    cloths = [m for o in objects if o.type == "MESH" for m in o.modifiers
              if m.type == "CLOTH" and m.show_viewport and not m.point_cache.is_baked]
    if cloths:
        for m in cloths:
            m.show_viewport = False
        bpy.context.view_layer.update()
        for m in cloths:
            m.show_viewport = True
        bpy.context.view_layer.update()
    if keep != scene.frame_start:
        scene.frame_set(scene.frame_start)
    for o in objects:
        o.update_tag()
        if o.type == "CURVES":
            o.data.update_tag()
    bpy.context.view_layer.update()
    if cloths and keep > scene.frame_start + 1:
        scene.frame_set(scene.frame_start + 1)   # (one step from the start before jumping away: else the cloth flew)
    if scene.frame_current != keep:
        scene.frame_set(keep)


class meshes_hidden:
    """Hide the figure's meshes while stepping through frames: their skinning, hair dynamics and
    cloth would otherwise be evaluated (and their simulation caches filled) on every frame change."""

    def __init__(self, arm):
        self.arm = arm
        # everything under the figure: hair curves hang on the body, and the object drawing strand hair on the hair
        # mesh (left out, To Hair's simulated hair stepped on every frame the walk passed over: minutes per walk)
        self.hidden = [o for o in arm.children_recursive if o.type in ("MESH", "CURVES") and not o.hide_viewport]

    def __enter__(self):
        for o in self.hidden:
            o.hide_viewport = True
        return self

    def __exit__(self, *exc):
        for o in self.hidden:
            o.hide_viewport = False
        refresh_simulations(self.hidden)
        return False


def perform(context, arm, track, frame_start, locks=None, report=None, hand_end=None, ease_out=0):
    """Run ``track`` (a list of {controller: world Matrix}; a controller missing from a frame
    is off) through the marionette and key the figure on frame_start, frame_start + 1, ...

    locks: optional {bone: [world Matrix or None per frame]}: where an end bone (a foot) must
    be exactly on that frame, fixed afterwards with IK (ease_out: frames to let go, lock_feet).
    """
    store = arm.layfigure_marionette
    if store.running:
        raise RuntimeError("physics is running: Keep Pose or Revert first")
    from . import size
    built = float(arm.get("layfigure_marionette_size", 0.0))
    if built and abs(size.factor(arm) / built - 1.0) > 0.03:
        marionette.build(context, arm)          # the figure was resized: fit the marionette again
        if report is not None:
            report["rebuilt"] = True
    scene = context.scene
    scene.frame_set(frame_start)
    # the pose the motion starts from: physics settles a little away from it during the preroll, so the
    # first frames blend from it into the recording (no jump where the motion begins)
    begin = {pb.name: pb.matrix_basis.copy() for pb in arm.pose.bones}
    saved = {c.name: (c.position, c.rotation) for c in store.controllers}
    records = []
    rbw = scene.rigidbody_world
    solver = (rbw.substeps_per_frame, rbw.solver_iterations) if rbw else None
    with meshes_hidden(arm):                          # skinning every sim step is the slow part
        try:
            if rbw is not None:                            # offline: afford a stiffer, more exact solve
                rbw.substeps_per_frame, rbw.solver_iterations = max(solver[0], 40), max(solver[1], 100)
            marionette.start(context, arm)
            lane = scene.frame_current
            handles = {c.name: bpy.data.objects.get(c.handle) for c in store.controllers}
            state = dict(saved)
            for i in range(-PREROLL, len(track)):
                targets = track[max(0, i)]
                changed = False
                for c in store.controllers:
                    on = c.name in targets
                    want = (on, on and c.name not in POSITION_ONLY)
                    if state[c.name] != want:
                        c.position, c.rotation = want      # property updates re-tune the springs
                        state[c.name] = want
                        changed = True
                    h = handles[c.name]
                    if on and h is not None:
                        loc, rot, _s = targets[c.name].decompose()
                        h.rotation_mode = "QUATERNION"
                        h.location, h.rotation_quaternion = loc, rot
                if changed:
                    marionette.apply_settings(arm)
                lane += 1
                scene.frame_set(lane)
                if i >= 0:
                    mw_inv = arm.matrix_world.inverted()
                    records.append({s.bone: mw_inv @ bpy.data.objects[s.pivot].matrix_world
                                    for s in store.segments if bpy.data.objects.get(s.pivot)})
        finally:
            marionette.stop(context, arm, keep=False)
            if rbw is not None and solver:
                rbw.substeps_per_frame, rbw.solver_iterations = solver
            for c in store.controllers:
                c.position, c.rotation = saved.get(c.name, (True, True))
            marionette.apply_settings(arm)

    # Keyed with the meshes hidden too: their cloth and hair would otherwise simulate on every frame the keying,
    # foot locking and hand posing step through (a posture change took over a minute and flung a skirt away),
    # on keys that are still changing.
    with meshes_hidden(arm):
        # The root bone above the pelvis rides along with it (it carries the figure's position).
        root = next((pb for pb in arm.pose.bones if pb.parent is None), None)
        pel = next((n for n in (records[0] if records else {}) if root and arm.pose.bones[n].parent == root), None)
        if root is not None and pel is not None and root.name not in records[0]:
            pb = arm.pose.bones[pel]
            rel = root.bone.matrix_local.inverted() @ pb.bone.matrix_local @ pb.matrix_basis
            for rec in records:
                rec[root.name] = rec[pel] @ rel.inverted()
        # Key the recorded body on the real frames.
        bones = sorted({b for r in records for b in r}, key=lambda n: len(arm.pose.bones[n].parent_recursive))
        for pb in (arm.pose.bones[b] for b in bones):
            pb.rotation_mode = "QUATERNION"
        from .drag import HINGES, straighten
        fps = scene.render.fps / scene.render.fps_base
        n_in = min(len(records) - 1, int(round(BLEND_IN * fps)))
        bends = {}                                    # each hinge's bend, followed frame to frame
        for i, rec in enumerate(records):
            basis = _pose_basis(arm, rec)
            for name, way in HINGES.items():          # physics can push a knee or elbow backwards
                if name in basis:
                    fixed = straighten(arm, arm.pose.bones[name], way, basis[name], bends)
                    if fixed is not None:
                        basis[name] = fixed
            w = 1.0 if i >= n_in else _smooth(i / n_in)
            for name in bones:
                pb = arm.pose.bones[name]
                pb.matrix_basis = basis[name] if w >= 1.0 else _mix(begin[name], basis[name], w)
                pb.keyframe_insert("rotation_quaternion", frame=frame_start + i, group=name)
                pb.keyframe_insert("location", frame=frame_start + i, group=name)
        if locks:
            lock_feet(context, arm, locks, frame_start, len(records), ease_out)
        contacts = 0
        if records and store.hand_shape != "NONE":
            from . import hands
            contacts = hands.pose_hands(context, arm, list(range(frame_start, frame_start + len(records))),
                                        shape=store.hand_shape, grip=store.auto_grip, end_rotations=hand_end)
        scene.frame_set(frame_start)
    if report is not None:
        report.update(frames=len(records), keyed_bones=len(bones), finger_contacts=contacts)
    return len(records)


def _reached(arm, bone, m, tol=5e-4):
    """Is the bone already on its lock ``m`` as the frame stands (the motion's first frame starts in the
    figure's own pose)? Solving the leg again there would only move the knee."""
    here = arm.matrix_world @ arm.pose.bones[bone].matrix
    return ((here.translation - m.translation).length < tol
            and here.to_quaternion().rotation_difference(m.to_quaternion()).angle < 0.01)


def _lower_hips_to_reach(context, arm, locks, frame_start, n, margin=0.985):
    """Where physics carried the hips so high that a planted foot is out of the leg's reach,
    lower the hips just enough (smoothed over neighbouring frames) before the feet are locked."""
    import math
    from . import walk
    scene = context.scene
    reach = walk.leg_reach(arm)
    mw = arm.matrix_world
    root = next((pb for pb in arm.pose.bones if pb.parent is None), None)
    if root is None:
        return 0
    need = [0.0] * n
    exact = set()                                            # frames whose feet are on their locks as posed
    for i in range(n):
        todo = [(b, m[i]) for b, m in locks.items() if i < len(m) and m[i] is not None]
        if not todo:
            continue
        scene.frame_set(frame_start + i)
        if all(_reached(arm, bone, m) for bone, m in todo):
            exact.add(i)                                     # (the first frame: the figure's own pose)
            continue
        for bone, m in todo:
            if _reached(arm, bone, m):
                continue                                     # the leg reaches it as it is
            side = bone[0]
            thigh = mw @ arm.pose.bones[f"{side}_thigh"].head
            ankle = m.translation
            L = margin * reach.get(side, 1.0)
            horiz = math.hypot(ankle.x - thigh.x, ankle.y - thigh.y)
            if horiz >= L:
                continue
            allowed = math.sqrt(L * L - horiz * horiz)       # how far above the ankle the hip may be
            need[i] = max(need[i], (thigh.z - ankle.z) - allowed)
    if max(need) <= 0:
        return 0
    w = 2                                                    # max then mean: never less than needed
    mx = [max(need[max(0, i - w):i + w + 1]) for i in range(n)]
    drop = [sum(mx[max(0, i - w):i + w + 1]) / len(mx[max(0, i - w):i + w + 1]) for i in range(n)]
    # a frame that is exactly the pose stays so, and the drop eases in from it: with the legs straight, a
    # few millimetres lower at once would throw the knees centimetres forward in one frame
    for i in exact:
        for j in range(max(0, i - 2 * w - 1), min(n, i + 2 * w + 2)):
            drop[j] *= _smooth(min(1.0, abs(j - i) / (2 * w + 1)))
    lowered = 0
    for i, d in enumerate(drop):
        if d <= 1e-5:
            continue
        scene.frame_set(frame_start + i)
        world = mw @ root.matrix
        world.translation.z -= d
        root.matrix = mw.inverted() @ world
        root.keyframe_insert("location", frame=frame_start + i, group=root.name)
        lowered += 1
    return lowered


# Frames a lock takes to take hold: a foot locked the moment its target stops was snapped onto it from
# wherever physics had it. Letting go is eased only where asked (posture changes: physics drifts away
# from a target held still); in a walk the swing leaves from the spot, and a foot held back on it after
# lift-off would only whip forward to catch the swing up.
LOCK_EASE = 3


def _eased(mats, i, here, ease_out=0):
    """The lock of frame i, or in the LOCK_EASE frames before one (the ``ease_out`` frames after one) a
    blend of the motion's own foot ``here`` and that lock, so the foot eases onto its spot (and off).
    None elsewhere."""
    m = mats[i] if i < len(mats) else None
    if m is not None:
        return m
    for d in range(1, max(LOCK_EASE, ease_out) + 1):
        for j, span in ((i + d, LOCK_EASE), (i - d, ease_out)):
            if d <= span and 0 <= j < len(mats) and mats[j] is not None:
                return _mix(here, mats[j], _smooth(1.0 - d / (span + 1)))
    return None


def lock_feet(context, arm, locks, frame_start, n, ease_out=0):
    """IK each locked end bone exactly onto its planted spot, frame by frame, and re-key; the frames
    before a lock ease into it, the ``ease_out`` frames after one out of it."""
    from . import drag
    scene = context.scene
    _lower_hips_to_reach(context, arm, locks, frame_start, n)
    near = {i for v in locks.values() for j, m in enumerate(v) if m is not None
            for i in range(max(0, j - LOCK_EASE), min(n, j + ease_out + 1))}
    for i in range(n):
        if i not in near:
            continue
        scene.frame_set(frame_start + i)
        for bone, mats in locks.items():
            m = _eased(mats, i, arm.matrix_world @ arm.pose.bones[bone].matrix, ease_out)
            if m is None or _reached(arm, bone, m):
                continue
            d = drag.Drag(context, arm, bone)
            pb = arm.pose.bones[bone]
            # the IK chain ends at the parent's tail: aim it where that lands for the planted bone
            here = arm.matrix_world @ pb.matrix
            tail_now = arm.matrix_world @ arm.pose.bones[d.owner].tail
            d.keep = (m.to_quaternion())
            d.move(context, m @ (here.inverted() @ tail_now))
            d.finish(context, key=False)
            for p in d.chain + [pb]:
                p.keyframe_insert("rotation_quaternion", frame=frame_start + i, group=p.name)

"""A figure copied with Blender's own Duplicate (Shift+D or Alt+D), or pasted or appended a second time in one file.

Blender copies only what is selected, and the pieces a figure keeps hidden (a hair mesh drawn by its hair curves or
strands) cannot be selected: the copy's hair curves stayed on the original's hair and body. Every figure and each of
its pieces carry an id ("layfigure_uid"). A figure whose id another figure also has is a copy - the one with fewer of
the figure's pieces (the one that lacks hidden pieces), else the one just made (selected), else the later name. Once
objects have been added and no interactive operator is running any more (Shift+D's move confirmed), each copy is
completed: it gets the hidden pieces it lacks (when it has a body: a rig duplicated alone stays bare), copied from
the original, and everything of it that pointed at the original (parents, modifiers, constraints, hair-curve
surfaces, geometry-node trees, the hair materials, the add-on's name links, the look target) is pointed at its own;
its pieces sit and show as the original's do; its marionette is not shared (built again when needed). Completing is
an undo step of its own; an incomplete copy (one undo back) is completed the next time objects are added.

Left alone: linked and overridden library figures, and pieces without an id (they get one as they are added). A
figure pasted into another file has no original there: its hidden pieces were not copied.
"""
import time
import uuid

import bpy

UID = "layfigure_uid"
NAME_LINKS = ("layfigure_hair_curves", "layfigure_hair_source", "layfigure_strands_draw", "layfigure_strands_of")
LOOK_LINKS = ("layfigure_look_target", "layfigure_look_head_target")
_state = {"count": -1, "pending": False, "until": 0.0}
WATCH = 600.0          # s: how long to wait for interactive operators (Shift+D's move) to finish


def _local(o):
    """Can this add-on change ``o``: not linked from another file, not a library override."""
    return o.library is None and o.override_library is None


def _figures():
    return [o for o in bpy.data.objects if o.type == "ARMATURE" and o.layfigure.is_figure and _local(o)]


def _depth(o):
    n = 0
    while o.parent is not None and n < 64:
        o, n = o.parent, n + 1
    return n


def _ref(v):
    return v.__class__.__name__ in ("Object", "Material")


def _tree_uses(tree, remap, seen=None):
    """Does a node tree (or a group inside it) point at anything in ``remap``?"""
    seen = seen if seen is not None else set()
    if tree is None or tree.name in seen:
        return False
    seen.add(tree.name)
    for node in tree.nodes:
        if getattr(node, "node_tree", None) is not None and _tree_uses(node.node_tree, remap, seen):
            return True
        for s in node.inputs:
            v = getattr(s, "default_value", None)
            if _ref(v) and v in remap:
                return True
    return False


def _tree_copy(tree, remap, done):
    """A copy of ``tree`` pointing at the copies in ``remap`` (groups inside it too), or the tree itself when it
    points at none of them."""
    if tree is None or not _tree_uses(tree, remap):
        return tree
    if tree.name in done:
        return done[tree.name]
    new = done[tree.name] = tree.copy()
    for node in new.nodes:
        if getattr(node, "node_tree", None) is not None:
            node.node_tree = _tree_copy(node.node_tree, remap, done)
        for s in node.inputs:
            v = getattr(s, "default_value", None)
            if _ref(v) and v in remap:
                s.default_value = remap[v]
    return new


def _own_data(q):
    """``q``'s data, made its own first when it is shared (with the original: changing it would change both)."""
    if q.data is not None and q.data.users > 1:
        q.data = q.data.copy()
    return q.data


def _point_at_copies(q, remap, trees):
    """Make the copy's piece ``q`` use the copies in ``remap`` instead of the original's objects and materials."""
    for m in q.modifiers:
        for attr in ("object", "target", "offset_object", "mirror_object", "start_cap", "end_cap"):
            v = getattr(m, attr, None)
            if v is not None and v in remap:
                setattr(m, attr, remap[v])
        if m.type == "CLOTH":
            col = m.collision_settings.collection
            if col is not None and col.get("layfigure_colliders"):
                # (what the original's cloth collides with: its body and the clothes under it - the copy's own)
                mine = col.copy()
                for o in list(mine.objects):
                    if o in remap:
                        mine.objects.unlink(o)
                        mine.objects.link(remap[o])
                mine.name = f"Layfigure Colliders {q.name}"
                mine.use_fake_user = True
                m.collision_settings.collection = mine
        if m.type == "NODES":
            m.node_group = _tree_copy(m.node_group, remap, trees)
            try:                                           # (inputs kept as custom properties: older Blenders)
                keys = list(m.keys())
            except TypeError:
                keys = []
            for k in keys:
                if _ref(m[k]) and m[k] in remap:
                    m[k] = remap[m[k]]
    for c in q.constraints:
        if getattr(c, "target", None) is not None and c.target in remap:
            c.target = remap[c.target]
    if q.type == "CURVES" and q.data.surface is not None and q.data.surface in remap:
        _own_data(q).surface = remap[q.data.surface]
    if q.data is not None and hasattr(q.data, "materials") and any(m in remap for m in q.data.materials if m):
        mats = _own_data(q).materials
        for i, mat in enumerate(mats):
            if mat is not None and mat in remap:
                mats[i] = remap[mat]
    for k in NAME_LINKS:
        o = bpy.data.objects.get(q[k]) if isinstance(q.get(k), str) else None
        if o is not None and o in remap:
            q[k] = remap[o].name
    if isinstance(q.get("layfigure_hair_material"), str):
        mat = bpy.data.materials.get(q["layfigure_hair_material"])
        if mat is not None and mat in remap:
            q["layfigure_hair_material"] = remap[mat].name


def _out_of_reach(p, figure):
    """Is ``p`` hidden, or under a hidden piece of ``figure``?"""
    while p is not None and p is not figure:
        if p.hide_viewport:
            return True
        p = p.parent
    return False


def complete(orig, copy):
    """Give the figure ``copy`` (a duplicate of ``orig``) the hidden pieces it lacks and point everything of it at
    its own. -> names of the pieces copied"""
    from . import hair
    view = bpy.context.view_layer.objects
    have = {p[UID]: p for p in copy.children_recursive if p.get(UID)}
    # A strand-hair drawing object duplicated without its hidden parent stays a child of the ORIGINAL hair mesh: the
    # original's tree then holds two pieces with one id - the one its hair mesh names is the original's.
    by_uid, orig_pieces, strays = {}, [], {}
    for p in orig.children_recursive:
        if p.get(UID) and _local(p):
            by_uid.setdefault(p[UID], []).append(p)
    for u, objs in by_uid.items():
        keep = _keep(objs)
        strays.update({u: o for o in objs if o is not keep})
        orig_pieces.append(keep)
    orig_pieces.sort(key=_depth)
    ids = set(by_uid)
    strays.update({o[UID]: o for o in bpy.data.objects
                   if o.get(UID) in ids and o[UID] not in strays and _local(o) and o.select_get()
                   and o not in orig_pieces and o not in have.values()})
    # a rig duplicated alone (no body) stays bare: its hidden hair would float on nothing
    has_body = any(o.type == "MESH" and o.layfigure_mesh.role == "BASE" for o in copy.children)
    remap, added = {orig: copy}, []
    for p in orig_pieces:
        u = p[UID]
        if u in have:
            remap[p] = have[u]
        elif u in strays:
            remap[p] = strays.pop(u)
        elif has_body and p.name in view and _out_of_reach(p, orig):
            # hidden by the add-on (a hair mesh drawn by curves or strands) or with the Wearables eye, or under such a
            # piece (the object drawing the strands): Select Hierarchy could not reach it, Duplicate could not take it
            q = p.copy()
            if p.data is not None:
                q.data = p.data.copy()
            for col in (copy.users_collection or p.users_collection):
                col.objects.link(q)
            remap[p] = q
            added.append(q.name)
    # the hair's material: the copy's own (the one Blender already copied with the curves, else a new copy)
    for p in orig_pieces:
        name = p.get("layfigure_hair_material")
        mat = bpy.data.materials.get(name) if isinstance(name, str) else None
        if mat is None or mat in remap or p not in remap:
            continue
        oc = hair.curves_of(p)
        c = remap.get(oc) if oc is not None else None
        used = c.data.materials[0] if c is not None and c.data.materials else None
        remap[mat] = used if used is not None and used is not mat else mat.copy()
    # the look target: the one Blender duplicated with the figure, else a copy of the original's
    targets = {c.target for pb in copy.pose.bones for c in pb.constraints if getattr(c, "target", None) is not None}
    for k in LOOK_LINKS:
        t = bpy.data.objects.get(orig[k]) if isinstance(orig.get(k), str) else None
        if t is None or t in remap:
            continue
        dup = next((x for x in targets if x is not t and x.name.startswith(t.name)), None)
        if dup is None:
            dup = t.copy()
            for col in (t.users_collection or copy.users_collection):
                col.objects.link(dup)
        remap[t] = dup
        copy[k] = dup.name
    trees = {}
    for p, q in remap.items():
        if not isinstance(p, bpy.types.Object) or q is copy:
            continue
        if p.parent is not None and p.parent in remap and q.parent is not remap[p.parent]:
            # placed on its new parent as the original's is on its own (a duplicate left under the original's mesh
            # had Shift+D's move in its own location too: its origin sat at twice the offset)
            q.parent = remap[p.parent]
            q.parent_type, q.parent_bone = p.parent_type, p.parent_bone
            q.matrix_parent_inverse = p.matrix_parent_inverse.copy()
            q.matrix_basis = p.matrix_basis.copy()
        if q.hide_viewport != p.hide_viewport:      # (paste and append show what they bring in)
            q.hide_viewport = p.hide_viewport
        _point_at_copies(q, remap, trees)
    for pb in copy.pose.bones:
        for c in list(pb.constraints):
            if c.name.startswith("Marionette"):          # driven by the original's physics bodies
                pb.constraints.remove(c)
            elif getattr(c, "target", None) is not None and c.target in remap:
                c.target = remap[c.target]
    store = copy.layfigure_marionette
    store.collection = store.floor = store.excluded = store.frozen = store.saved_ui = ""
    store.running = False
    store.segments.clear()
    store.joints.clear()
    store.controllers.clear()
    # ids of its own
    copy[UID] = uuid.uuid4().hex[:12]
    for q in remap.values():
        if isinstance(q, bpy.types.Object) and q is not copy and _local(q):
            q[UID] = uuid.uuid4().hex[:12]
    return added


def _copies_waiting():
    """Is a figure's id also another figure's (a copy not completed yet: its pieces must keep the ids they share with
    the original's until it is)?"""
    seen = set()
    for arm in _figures():
        u = arm.get(UID)
        if u in seen:
            return True
        if u:
            seen.add(u)
    return False


def _keep(objs):
    """Of pieces sharing one id in one figure, the original: the one its hair mesh names, else the one not just made
    (not selected), else the first name."""
    named = [o for o in objs if o.parent is not None and o.parent.get("layfigure_strands_draw") == o.name]
    unselected = [o for o in objs if not o.select_get()]
    return named[0] if len(named) == 1 else unselected[0] if len(unselected) == 1 else \
        sorted(objs, key=lambda o: o.name)[0]


def give_ids():
    """An id for every figure and piece that has none (as they are added), and a new one for a piece duplicated
    inside its own figure (a second skirt: not to be taken later for a piece of a copied figure)."""
    for arm in _figures():
        if not arm.get(UID):
            arm[UID] = uuid.uuid4().hex[:12]
        seen = {}
        for p in arm.children_recursive:
            if not _local(p):
                continue
            if not p.get(UID):
                p[UID] = uuid.uuid4().hex[:12]
            else:
                seen.setdefault(p[UID], []).append(p)
        for objs in seen.values():
            if len(objs) > 1:
                keep = _keep(objs)
                for o in objs:
                    if o is not keep:
                        o[UID] = uuid.uuid4().hex[:12]


def _pieces(arm):
    return {p[UID] for p in arm.children_recursive if p.get(UID) and _local(p)}


def repair(context=None):
    """Complete every figure whose id another figure has (see the module), then give ids.
    -> [(copy, original, pieces added)]"""
    groups = {}
    for arm in _figures():
        if arm.get(UID):
            groups.setdefault(arm[UID], []).append(arm)
    done = []
    for arms in groups.values():
        if len(arms) < 2:
            continue
        # the original: the most of the figure's pieces (a copy lacks the hidden ones), else not just made (not
        # selected), else the first name
        orig = max(arms, key=lambda a: (len(_pieces(a)), not a.select_get(), [-ord(ch) for ch in a.name]))
        for c in [a for a in arms if a is not orig]:
            try:
                done.append((c, orig, complete(orig, c)))
            except Exception as e:                       # noqa: BLE001 - one figure's trouble stops no other
                print(f"Layfigure: could not complete the copy '{c.name}' of '{orig.name}': {type(e).__name__}: {e}")
                c[UID] = uuid.uuid4().hex[:12]           # (not tried again on every change)
    give_ids()
    return done


def _modal_running():
    """Is an interactive operator (Shift+D's move, a transform, a modal tool) running in any window?"""
    wm = getattr(bpy.context, "window_manager", None)
    return bool(wm) and any(len(w.modal_operators) for w in wm.windows)


def _undo_step(message):
    """The repair as an undo step of its own (else undoing the next action brought back the unrepaired copy)."""
    wm = bpy.context.window_manager
    win = wm.windows[0] if wm.windows else None
    try:
        if win is not None:
            with bpy.context.temp_override(window=win):
                bpy.ops.ed.undo_push(message=message)
        else:
            bpy.ops.ed.undo_push(message=message)
    except RuntimeError:
        pass


def _run():
    """(timer) Objects were added: once no interactive operator runs any more (Shift+D's move confirmed or cancelled),
    complete the copies (see the module) and give ids."""
    if _modal_running() and time.monotonic() < _state["until"]:
        if not _copies_waiting():
            give_ids()                                   # (new figures and pieces: ids straight away)
        return 0.25
    _state["pending"] = False
    try:
        done = repair()
        for copy, orig, added in done:
            print(f"Layfigure: '{copy.name}' is a copy of '{orig.name}': " +
                  (f"copied what Duplicate left out ({', '.join(added)}) and " if added else "") +
                  "pointed its pieces at its own")
        if done and not _state.get("loading"):
            _undo_step("Complete Figure Copy")
    finally:
        _state["loading"] = False
        _state["count"] = len(bpy.data.objects)
    return None


def _changed(scene, depsgraph=None):
    """(depsgraph_update_post) Objects added: look once the operator is done."""
    n = len(bpy.data.objects)
    if n == _state["count"]:
        return
    _state["count"] = n
    _state["until"] = time.monotonic() + WATCH
    if not _state["pending"]:
        _state["pending"] = True
        bpy.app.timers.register(_run, first_interval=0.0)


def _loaded(*_args):
    """(load_post) A file opened: ids for its figures (so a later Shift+D can be told apart), and copies left
    incomplete completed (no undo step: the file just opened)."""
    _state["count"] = -1
    _state["pending"] = True
    _state["loading"] = True
    _state["until"] = 0.0
    bpy.app.timers.register(_run, first_interval=0.0)


def _undone(*_args):
    """(undo_post, redo_post) A state already seen: left as it is (an incomplete copy, one undo back from its
    completion, is completed the next time objects are added)."""
    _state["count"] = len(bpy.data.objects)


HANDLERS = (("depsgraph_update_post", _changed), ("load_post", _loaded), ("undo_post", _undone),
            ("redo_post", _undone))


def register():
    from bpy.app.handlers import persistent
    for name, fn in HANDLERS:
        fn = persistent(fn)
        lst = getattr(bpy.app.handlers, name)
        if fn not in lst:
            lst.append(fn)


def unregister():
    if bpy.app.timers.is_registered(_run):
        bpy.app.timers.unregister(_run)
    _state["pending"] = False
    for name, fn in HANDLERS:
        lst = getattr(bpy.app.handlers, name)
        for h in list(lst):
            if getattr(h, "__name__", "") == fn.__name__ and getattr(h, "__module__", "") == fn.__module__:
                lst.remove(h)

"""Browser tree: parents and their sub-items, per tab.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/tree_check.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402

layfigure.register()
bpy.ops.layfigure.scan()
ui = bpy.context.window_manager.layfigure
rows = list(ui.content)
TABS = ("CHARACTER", "CLOTHES", "HAIR", "PROPS", "ENVIRONMENT", "SHAPE", "POSE", "MATERIAL")
print("ROWS", len(rows), {t: sum(1 for r in rows if r.tab == t) for t in TABS})
assert all(r.tab in TABS for r in rows), {r.tab for r in rows} - set(TABS)
# shapes, poses and textures are lists of their own: never in a Content tab, never under a model
for kind in ("SHAPE", "POSE", "MATERIAL"):
    assert all(r.tab == kind for r in rows if r.kind == kind), f"{kind} rows in a Content tab"
assert not any(r.children or r.depth for r in rows if r.tab in ("CHARACTER", "CLOTHES", "HAIR", "PROPS")), \
    "characters and wearables carry no sub-items"
assert all(r.kind == "WEARABLE" for r in rows if r.tab in ("CLOTHES", "HAIR", "PROPS"))
by_name = {r.name: r.tab for r in rows}
for name, tab in (("Genesis 9 Eyes", "PROPS"), ("Genesis 9 Mouth", "PROPS"), ("Genesis 9 Tear", "PROPS"),
                  ("G9 Base Shorts", "CLOTHES"), ("G9 Base dForce Pixie Hair", "HAIR")):
    if name in by_name:
        assert by_name[name] == tab, (name, by_name[name], tab)
        print(f"   {name}: {tab}")
paths = [r.path.lower() for r in rows if r.path and r.depth == 0 and r.kind != "GROUP"]
assert len(paths) == len(set(paths)), "a library path listed twice"
for tab in ("ENVIRONMENT",):
    tops = [r for r in rows if r.tab == tab and r.depth == 0]
    print(f"== {tab}: {len(tops)} parent rows, {sum(1 for r in rows if r.tab == tab and r.depth)} sub-items")
    shown = 0
    for i, r in enumerate(rows):
        if r.tab != tab or r.depth or not r.children or shown >= 9:
            continue
        kids = [k for k in rows if k.tab == tab and k.depth and k.key == r.key]
        assert len(kids) == r.children, (r.name, len(kids), r.children)
        kinds = {}
        for k in kids:
            kinds[k.kind] = kinds.get(k.kind, 0) + 1
        print(f"   {r.name}  [{r.kind}{'' if r.path else ', no full-set file'}] -> {kinds}: {[k.name for k in kids[:4]]}")
        shown += 1
    lone = [r.name for r in tops if not r.children]
    print(f"   without sub-items: {len(lone)} e.g. {lone[:5]}")
# sub-items must follow their parent directly
for i, r in enumerate(rows):
    if r.depth:
        j = i
        while rows[j].depth:
            j -= 1
        assert rows[j].key == r.key and rows[j].tab == r.tab, (r.name, rows[j].name)
assert bpy.ops.layfigure.toggle_group(key=rows[0].key) == {"FINISHED"} and rows[0].key in ui.expanded
assert bpy.ops.layfigure.toggle_group(key=rows[0].key) == {"FINISHED"} and rows[0].key not in ui.expanded.split("\n")
print("TREE OK")

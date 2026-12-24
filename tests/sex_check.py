"""Shaping: sliders are tagged by sex and the other sex's are hidden automatically.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/sex_check.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402
from layfigure.bl.ui import sex_shown, slider_shown  # noqa: E402

layfigure.register()
bpy.ops.layfigure.scan()
ui = bpy.context.window_manager.layfigure
ui.kind = "SHAPE"
results = {}
for label, path in (("Genesis 9", "/People/Genesis 9/Genesis 9.duf"),
                    ("Kat", "/People/Genesis 9/Characters/Kat for Genesis 9.duf"),
                    ("Matt", "/People/Genesis 9/Characters/Matt for Genesis 9.duf")):
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.layfigure.load(path=path)
    arm = figure_of(bpy.context.active_object)
    tags = {"F": 0, "M": 0, "": 0}
    for m in arm.layfigure.morphs:
        if m.kind == "SHAPE" and not m.hidden:
            tags[m.sex] += 1
    ui.sex_filter = "AUTO"
    shown = [m for m in arm.layfigure.morphs if slider_shown(ui, m)]
    hidden_sex = sex_shown(ui, arm)
    other = sum(1 for m in shown if hidden_sex and m.sex == hidden_sex)
    ui.sex_filter = "ALL"
    every = sum(1 for m in arm.layfigure.morphs if slider_shown(ui, m))
    ui.sex_filter = "AUTO"
    results[label] = arm.layfigure.sex
    print(f"{label:10s} reads as {arm.layfigure.sex or 'neutral':8s} | visible shape sliders tagged F {tags['F']}, M {tags['M']}, unisex {tags['']} "
          f"| Auto shows {len(shown)} (All {every}), other-sex sliders left in view: {other}")
    assert other == 0 or not hidden_sex
assert results == {"Genesis 9": "", "Kat": "F", "Matt": "M"}, results
print("SEX OK")

"""Shaping: Zero Shown resets only the filtered sliders; Zero All resets everything.

    LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/zero_check.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layfigure  # noqa: E402
from layfigure.bl.common import figure_of  # noqa: E402
from layfigure.bl.ui import slider_shown  # noqa: E402

layfigure.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
bpy.ops.layfigure.scan()
bpy.ops.layfigure.load(path="/People/Genesis 9/Characters/Kat for Genesis 9.duf")
arm = figure_of(bpy.context.active_object)
ui = bpy.context.window_manager.layfigure
for label in ("Proportion Height", "Asymmetry Ears 03 Left", "Asymmetry Ears 03 Right"):
    next(m for m in arm.layfigure.morphs if m.label == label).value_signed = 0.5
used = {m.label for m in arm.layfigure.morphs if m.raw}
ui.kind, ui.search = "ALL", "ears"
shown = {m.label for m in arm.layfigure.morphs if m.raw and slider_shown(ui, m)}
print("IN USE", len(used), "| shown with search 'ears':", sorted(shown))
assert bpy.ops.layfigure.reset_morphs(shown_only=True) == {"FINISHED"}
after = {m.label for m in arm.layfigure.morphs if m.raw}
print("AFTER ZERO SHOWN", len(after), "| ears gone:", not (after & shown), "| others kept:", (used - shown) <= after)
assert not (after & shown) and (used - shown) <= after
ui.search = ""
assert bpy.ops.layfigure.reset_morphs(shown_only=False) == {"FINISHED"}
assert not any(m.raw for m in arm.layfigure.morphs)
print("ZERO OK")

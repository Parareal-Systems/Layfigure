"""Layfigure: a DAZ-Studio-style character loader and morph slider panel.

Reads unpacked DAZ content (.duf / .dsf) directly; no other add-on is required.
"""
from .bl import drag, duplicate, marionette, ops, props, ui


def register():
    import bpy
    props.register()
    for c in ops.CLASSES:
        bpy.utils.register_class(c)
    ui.register()
    marionette.register()
    drag.register()
    duplicate.register()


def unregister():
    import bpy
    duplicate.unregister()
    drag.unregister()
    marionette.unregister()
    ui.unregister()
    for c in reversed(ops.CLASSES):
        bpy.utils.unregister_class(c)
    props.unregister()

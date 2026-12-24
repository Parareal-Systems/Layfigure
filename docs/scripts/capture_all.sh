#!/usr/bin/env bash
# Capture every sidebar screenshot for the guide, one Blender run each, with a throwaway
# Blender profile (your own settings and recent files are not touched).
#   docs/scripts/capture_all.sh            (from the Layfigure folder)
#   SHOTS="wearables poses" docs/scripts/capture_all.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"
cd "$ROOT"
TMP="${TMPDIR:-/tmp}/lf-docs-profile"
mkdir -p "$TMP/config" "$TMP/scripts" "$ROOT/docs/public/shots"
[ -f "$TMP/empty.blend" ] || blender -b --factory-startup --python-expr "import bpy; bpy.ops.wm.save_as_mainfile(filepath='$TMP/empty.blend')" >/dev/null
# saved preferences in the throwaway profile, so Blender does not show its first-run screen
[ -f "$TMP/config/userpref.blend" ] || BLENDER_USER_CONFIG="$TMP/config" BLENDER_USER_SCRIPTS="$TMP/scripts" \
  blender -b --factory-startup --python-expr "import bpy; bpy.context.preferences.view.show_splash = False; bpy.ops.wm.save_userpref()" >/dev/null
for shot in ${SHOTS:-content shaping wearables textures poses marionette speech drag-pose marionette-running}; do
  echo "== $shot"
  BLENDER_USER_CONFIG="$TMP/config" BLENDER_USER_SCRIPTS="$TMP/scripts" \
  LAYFIGURE_LIBRARY="${LAYFIGURE_LIBRARY:-$HOME/LayfigureLibrary}" DOCS_SHOTS="$ROOT/docs/public/shots" DOCS_SHOT="$shot" \
    timeout 300 blender --factory-startup --enable-event-simulate "$TMP/empty.blend" --python "$ROOT/docs/scripts/capture_ui.py" 2>&1 \
    | grep -E "^SHOT|EYEDBG|Traceback|Error" || true
done
python3 "$ROOT/docs/scripts/crop.py" "$ROOT/docs/public/shots"

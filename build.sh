#!/usr/bin/env bash
# Build the installable Blender extension: dist/layfigure-<version>.zip
#
#   ./build.sh              build, validate, then open Blender with it in a throwaway profile
#   ./build.sh --no-launch  build and validate only
#   BLENDER=/path/to/blender ./build.sh
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
BLENDER="${BLENDER:-blender}"
LAUNCH=1
[ "${1:-}" = "--no-launch" ] && LAUNCH=0
command -v "$BLENDER" >/dev/null || { echo "Blender not found (set BLENDER=/path/to/blender)" >&2; exit 1; }

cd "$HERE"
find layfigure -name __pycache__ -prune -exec rm -rf {} +
mkdir -p dist
rm -f dist/layfigure-*.zip

# --factory-startup keeps your own Blender preferences and add-ons out of the build.
"$BLENDER" --factory-startup --command extension build --source-dir layfigure --output-dir dist
zip="$(ls dist/layfigure-*.zip)"
"$BLENDER" --factory-startup --command extension validate "$zip"
find layfigure -name __pycache__ -prune -exec rm -rf {} +

echo
echo "Built $HERE/$zip"
echo "Install: Blender > Preferences > Get Extensions > Install from Disk"

[ "$LAUNCH" = 1 ] && BLENDER="$BLENDER" tools/try_in_blender.sh "$zip"
exit 0

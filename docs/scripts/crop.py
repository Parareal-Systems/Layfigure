"""Cut the captured window screenshots down to the 3D view with its sidebar.

    python3 docs/scripts/crop.py docs/public/shots
"""
import glob
import json
import os
import sys

from PIL import Image


folder = sys.argv[1] if len(sys.argv) > 1 else "docs/public/shots"
for full in sorted(glob.glob(os.path.join(folder, "*-full.png"))):
    name = os.path.basename(full)[:-9]
    with open(os.path.join(folder, f"{name}.json")) as f:
        r = json.load(f)
    img = Image.open(full)
    s = img.width / r["win_w"]                     # screenshot pixels per window pixel
    # the whole 3D view, sidebar and its tabs included
    top, bottom = img.height - (r["area_y"] + r["area_h"]) * s, img.height - r["area_y"] * s
    right = r["area_x"] + r["area_w"]                     # the sidebar and its tabs
    h = r["area_h"]
    # keep the figure (if known) and the sidebar, about 3:2
    left = right - 1.5 * h
    if "fig_x" in r:
        left = min(left, r["fig_x"] - 0.45 * h)
    left = max(r["area_x"], left)
    box = (int(left * s), int(top), int(right * s), int(bottom))
    out = img.crop(box)
    if out.width > 1400:
        out = out.resize((1400, int(out.height * 1400 / out.width)), Image.LANCZOS)
    out.save(os.path.join(folder, f"{name}.png"), optimize=True)
    os.remove(full)
    os.remove(os.path.join(folder, f"{name}.json"))
    print("cropped", name, out.size)

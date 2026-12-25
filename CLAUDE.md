# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Layfigure is a Blender extension (developed against Blender 5.3; its manifest minimum is 4.2) that reads unpacked DAZ content (`.duf` / `.dsf`) directly and gives Blender a DAZ-Studio-style
workflow: load Genesis figures, shape, dress, pose, animate, simulate cloth/hair, and lip-sync. `README.md` is the
technical design doc. Its "How things work, briefly" section explains each subsystem's algorithm and "Known limits"
lists what is deliberately missing. Read the matching bullet before changing a subsystem. `docs/` is the user guide
for artists (VitePress).

## Commands

```sh
./build.sh                      # build + validate dist/layfigure-<ver>.zip, then open Blender with it in a throwaway profile
./build.sh --no-launch          # build + validate only
tools/try_in_blender.sh dist/*.zip   # throwaway-profile Blender session for existing zips
BLENDER=/path/to/blender ./build.sh  # non-default Blender
```

Tests are standalone scripts. There is no runner, no pytest and no lint config. They all need a real DAZ library,
which is not in the repo: the project's library is `~/LayfigureLibrary` plus `~/LayfigureLibrary/dependencies`.
`LAYFIGURE_LIBRARY` takes several roots separated by `:`.

```sh
L=~/LayfigureLibrary:~/LayfigureLibrary/dependencies
# Pure Python (no Blender): the dson layer
LAYFIGURE_LIBRARY=$L python3 -I tests/test_dson.py
LAYFIGURE_LIBRARY=$L python3 -I tests/layered_check.py
python3 -I tests/cache_check.py
# Headless Blender: one check
LAYFIGURE_LIBRARY=$L blender -b --factory-startup --python-exit-code 1 --python tests/walk_check.py
```

- Each `*_check.py` ends by printing `<NAME> OK`. Without `--python-exit-code 1`, a failed assert in `blender -b`
  still exits 0, so check for the OK line or pass that flag.
- When a check's library product is missing, it prints `SKIP` instead of failing.
- Optional env vars:
  - `LAYFIGURE_TEST_CHARACTER`: library-relative `.duf`. Most checks default to `/People/Genesis 9/Characters/Kat for Genesis 9.duf`.
  - `LAYFIGURE_TEST_OUTFIT`, `LAYFIGURE_TEST_GLOVES`, `LAYFIGURE_TEST_GEOMETRY`: library paths of products with special
    features, for `test_dson.py` and `follow_check.py`, which skip those parts without them. Do not write product paths
    from a private library into the repository.
  - `LAYFIGURE_TEST_OUT=dir`: write renders and `.blend` files.
  - `LAYFIGURE_CACHE`: morph-index and layered-image cache. Point it at a temp dir for a clean run.
- `speech_check`, `emotion_check` and `life_check` need a Parley voice server (`LAYFIGURE_TTS_URL`, default
  `http://localhost:8765`); `LAYFIGURE_TEST_VOICE` picks the voice `speech_check` uses.
- `duplicate_ui.py`, `handling_ui.py`, `ui_screenshot.py` and `wearables_ui.py` need a real
  window. Run them without `-b`, with `BLENDER_USER_CONFIG` / `BLENDER_USER_SCRIPTS` pointed at a throwaway folder so
  the user's Blender profile is untouched. Never run Blender against the user's own profile.
- Tests import the add-on from the source tree: `sys.path.insert(repo root)`, `import layfigure`,
  `layfigure.register()`, then drive it through `bpy.ops.layfigure.*`. New checks should follow
  `tests/walk_check.py`.

Other entry points:

```sh
cd docs && npm install && npm run docs:dev      # user guide; npm run docs:build
docs/scripts/capture_all.sh                     # regenerate docs/public/shots/*.png (SHOTS="wearables poses" for a subset)
LAYFIGURE_LIBRARY=$L DOCS_SHOTS=docs/public/shots blender -b --factory-startup --python docs/scripts/render_examples.py   # guide renders
```

## Architecture

**Three layers, and the boundary matters.**
- `layfigure/dson/` (DSON parsing, library lookup, morph index and formula graph) and
  `layfigure/motion/` (walk planner, walk styles) never import `bpy` or `mathutils`. Keep them that way.
- Pure-Python tests load `dson` through an `importlib` spec as `lf_dson`, which skips the top-level `__init__.py`
  (that file imports `bpy`). So `dson` modules may only use relative imports within `dson`.
- `layfigure/bl/` is everything that touches Blender.

**Registration** is explicit in `layfigure/__init__.py`:
- `props.register()`, then every class in `ops.CLASSES`, then `ui`, `marionette`, `drag` and `duplicate`.
- A new operator must be added to the `ops.CLASSES` tuple or it will not exist.
- Handlers:
  - `marionette`: `frame_change_post` and a timer for live physics.
  - `duplicate`: `depsgraph_update_post`, `load_post` and `undo_post`. It completes Shift+D copies of figures after
    the modal move finishes.
  - `drag`: an add-on keymap on G in Pose mode.
- The UI is one sidebar tab, `Layfigure`, in the 3D View (`bl/ui.py`).

**Where state lives:**
- `PointerProperty` groups from `bl/props.py`:
  - `Object.layfigure`: figure data, morph sliders, saved poses and `figure_path`.
  - `Object.layfigure_mesh`, `Object.layfigure_sim` and `Object.layfigure_marionette`.
  - `WindowManager.layfigure`: the Content list and UI state.
- Plain ID custom properties prefixed `layfigure_`. Examples: `layfigure_uid` (figure and piece identity for copies),
  `layfigure_cloth`, `layfigure_own_offsets` and `layfigure_soles_above`.
- Module-level caches, for example `runtime._states`, keyed by figure path, which holds the loaded DSON figure,
  morph index and `MorphGraph`.
- Navigate figure ↔ pieces with `bl/common.py` (`figure_of`, `meshes_of`). Do not walk parents by hand.

**Units and frames:** DAZ is Y-up centimetres and Blender is Z-up metres. Convert with `common.d2b` / `common.SCALE`.
DAZ bone rotations are applied in each bone's DAZ frame and converted into the Blender bone's rest frame (`bl/pose.py`).

**Library and cache:**
- Roots come from the add-on preferences plus `LAYFIGURE_LIBRARY` (`common.get_roots`, `common.get_library`).
- `dson/library.py` resolves library paths case-insensitively across roots, and home-folder roots win on duplicates.
- The cache root is set in one place, `dson/library.py` `cache_root()`. Write JSON into it with `write_cache()`: several
  Blenders may fill it at once.
- No machine-specific paths go in code. For example, Blender's bundled node assets are found through `bpy.utils`
  (or `LAYFIGURE_BLENDER_ASSETS`), never `/usr/share/blender/...`.
- To handle a library edge case, write the general fix and test it with a constructed case, such as two temp roots.
  Do not search the user's disk for the real content.

**Morph pipeline:**
1. A slider set calls `runtime.apply(arm)`. Set `runtime.SUSPEND` while changing many sliders at once.
2. Dial values are evaluated through `dson.morphs.MorphGraph` (DAZ's formula graph).
3. The results are vertex deltas, which become shape keys (created only for dials in use), plus bone channels and
   bone scale.
4. Fitted clothing uses its own morph of the same name, or the figure's morph projected onto it.
5. Pose controls, visemes, expressions and hand shapes are all dials. Evaluating the graph yields bone rotations,
   so speech, emotion, blinking and hands reuse this path.

**Motion pipeline** (walk, posture change, Move to Pose):
1. `motion/locomotion.py` or `bl/transition.py` plans a controller track: a world matrix per controller per frame.
2. `bl/perform.py` `perform()` plays the track through the rigid-body marionette (`bl/marionette.py`) with a stiff
   offline solve.
3. The result is keyed on the bones, then cleaned up and foot-locked (`lock_feet`, which lowers the hips for reach).
4. `perform.refresh_simulations` re-triggers unbaked cloth and hair. Keying happens with meshes hidden
   (`perform.meshes_hidden`) for speed.

Two details:
- Captured walk styles (`bl/style_walk.py`, with data in `motion/styles/*.json` built by
  `tools/extract_walk_styles.py` from 100STYLE) are keyed directly, without physics.
- Every motion scales with `bl/size.py` `size.factor` (standing height / 1.70 m): lengths by k, speeds by √k.

**Companion repositories**, kept beside this one: LayfigureTutorials (the tutorials add-on) uses the modules in `bl/`
by name through its `core.mod`, LayfigureImport uses `dson/`, and LayfigureASTDMod uses `bl.common`, `bl.runtime`,
`bl.match`, `bl.pose`, `bl.speech` and `dson.scene` by name through its `link.part`. None is imported here; renaming or
changing what they use breaks them, so change them together.

## Conventions

- Open work is in `TODO.md`: tick or remove an item in the commit that settles it.
- A change in behaviour ships with its docs in the same commit:
  - the matching README bullet in "How things work" or "Known limits";
  - the relevant `docs/guide/*.md` page;
  - new screenshots via `docs/scripts/capture_all.sh` when a panel changed.
- A new feature also gets a `tests/<feature>_check.py`, added to the list in the README's Tests section.
- Third-party-derived work (100STYLE walk styles) is credited in
  `layfigure/ATTRIBUTIONS.md`, which ships in the zip. Credit it there, not in code comments.
- Commit subjects are plain descriptions of user-visible behaviour, with several changes joined by commas or
  semicolons. Example: "Cloth: fabric density sets mass, painted dForce pins, clothes collide with clothes". Do not
  use conventional-commit prefixes.

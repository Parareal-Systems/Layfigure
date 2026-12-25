# To do in Layfigure

## Bugs

- [ ] `stability_check` fails by a hair: with only Head and Hip held, the left foot still moves 0.051 m/s (limit 0.05).
- [ ] `env_check` stops with "max() iterable argument is empty" when the environment it picks, the largest file in the
      first library, builds no meshes. Pick one that does, or print SKIP.

## Not checked yet

- [ ] `speech_check`, `emotion_check` and `life_check` against a running Parley server (so far only a stand-in).
- [ ] The checks that need a window since the project was split up: `duplicate_ui`, `handling_ui`, `ui_screenshot`,
      `wearables_ui`.

## Release

- [ ] Publish what changed since 0.1.0: metal only where its map says so, the pores of skin, and a cache that two
      Blenders can fill at once. Raise `version` in `layfigure/blender_manifest.toml`; the pipeline does the rest.

## Guide

- [ ] `docs/public/shots/hair.png` shows a store hairstyle and outfit; the other images need only Starter Essentials
      (`render_examples.py` with `DOCS_HAIR`).

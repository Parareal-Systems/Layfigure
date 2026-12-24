# Layfigure: attributions

Layfigure's own code is GPL-3.0-or-later (`blender_manifest.toml`). This file credits the
third-party work it uses; it ships in the extension zip, beside the code. The DAZ content it
loads (figures, morphs, clothing, environments) is read from your own content libraries and is
not shipped.

Each entry is a `### <source>` heading (a dataset, or a `Creator.Package`) with
`- **Field:** text` lines.

## Shipped in the zip

### 100STYLE

- **Author:** Ian Mason (The 100STYLE Dataset - Ian Mason; dataset
  <https://ianxmason.github.io/100style/>, download <https://doi.org/10.5281/zenodo.8127870>).
  Paper: Ian Mason, Sebastian Starke, Taku Komura. *Real-Time Style Modelling of Human Locomotion
  via Feature-Wise Transformations and Local Motion Phases.* Proceedings of the ACM on Computer
  Graphics and Interactive Techniques, 2022.
- **Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (Creative Commons
  Attribution 4.0 International)
- **Used:** the forward-walking (`<Style>_FW.bvh`) and standing (`<Style>_ID.bvh`) captures of 12
  styles (Neutral, Proud, Strutting, Depressed, Old, Tiptoe, HandsInPockets, ArmsBehindBack,
  Akimbo, Rushed, Elated, Stiff), their frame ranges (Frame_Cuts.csv) and style descriptions
  (Dataset_List.csv)
- **Changed:** from each style's forward-walking and standing captures, the straightest gait cycles
  were averaged into one looping cycle, the standing pose was averaged, and joint rotations were
  re-expressed relative to the walker's heading (`tools/extract_walk_styles.py`). Layfigure
  fits these onto Genesis 9 figures when walking.
- **Where:** `motion/styles/*.json` (read by `motion/styles.py`, fitted by `bl/style_walk.py`);
  made by `tools/extract_walk_styles.py` (in the source tree, not the zip)

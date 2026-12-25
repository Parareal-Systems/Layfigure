# Layfigure

A Blender 5.3 extension that gives Blender a DAZ-Studio-style character workflow: browse an
unpacked DAZ content library, load Genesis 9 characters, shape them with morph sliders,
dress them, pose and animate them (physics marionette, walks, posture changes, hands),
simulate cloth and hair, and lip-sync speech. It reads DAZ's `.duf` / `.dsf` files
directly and needs no other add-on.

> [!IMPORTANT]
> **You need DAZ's [Genesis 9 Starter Essentials](https://www.daz3d.com/genesis-9-starter-essentials)** (free from
> DAZ, product 86958, all three parts) in your content library. It holds the Genesis 9 base figure, eyes, mouth and the
> face and hand controls that other Genesis 9 content, speech, emotions, hand shapes and the captured walks build on.
>
> No DAZ content is included here, in the repository or in the zip: get it from DAZ, under DAZ's own licence. Layfigure is
> an independent project, not made or endorsed by Daz Productions, Inc.

**User guide:** the [`docs/`](docs/) folder is a VitePress site written for artists and
animators (how to use every panel, with screenshots and keyboard shortcuts). Run it with
`cd docs && npm install && npm run docs:dev`, or build it with `npm run docs:build`. This
README covers the technical side. Its images are regenerated with
`docs/scripts/capture_all.sh` (sidebar screenshots, a real Blender window with a throwaway
profile) and `docs/scripts/render_examples.py` (walk, posture and hair renders).

Archives and non-standard bundles are not this add-on's job: unpack and convert them into a
library first, for example with [Layfigure Import](https://github.com/Parareal-Systems/LayfigureImport).

## Build and install

```
./build.sh            # validates and writes dist/layfigure-<version>.zip
```

After building, the script opens Blender with the new zip installed and enabled in a throwaway
profile, with `LAYFIGURE_LIBRARY` set to `~/LayfigureLibrary/` (and
`~/LayfigureLibrary/dependencies/` if present). Your own Blender profile is not touched, and the
throwaway one is deleted when Blender closes. `--no-launch` only builds;
`tools/try_in_blender.sh <zip>...` opens a session for zips you already have.

The repository's [Releases](https://github.com/Parareal-Systems/Layfigure/releases/latest) have the zip ready-built. To publish a new one, raise `version` in
`layfigure/blender_manifest.toml`: the pipeline releases it when that reaches `main`.

Install the zip from Blender: Preferences > Get Extensions > Install from Disk. The manifest
allows Blender 4.2 and up; it is developed against 5.3.
Add one or more library folders (each containing `data/`, `People/`, `Runtime/`) in the add-on
preferences. The project's library is `~/LayfigureLibrary/` in your home folder, with the
content other content needs in `~/LayfigureLibrary/dependencies/` (a second library: add both); it
is not part of this repository.

Speech is optional. Its voices come from [Parley](docs/guide/speech.md#before-you-start), a self-hosted voice server:
Layfigure calls its voice service (`GET /api/voices` and `GET /tts`; default `http://localhost:8765`, set in the
add-on preferences). Lip-syncing a recording needs no server.

Genesis 9 Starter Essentials is all the content the guide's screenshots use, except `hair.png` (a store hairstyle and
outfit).

Two companion projects have repositories of their own: [LayfigureTutorials](https://github.com/Parareal-Systems/LayfigureTutorials) (step-by-step tutorials and a sample
scene, as a second add-on) and [LayfigureImport](https://github.com/Parareal-Systems/LayfigureImport) (unpacks and converts content into a library). Their scripts expect
the repositories side by side in one folder; nothing here needs either.

## Layout

```
layfigure/
  dson/        DSON reading, no Blender needed: library lookup, figures, morph index and
               the formula graph (ERC), scene files
  motion/      motion planning, no Blender needed: the walk planner (locomotion.py), walk
               styles (styles.py and styles/*.json, from the 100STYLE dataset; see Attributions)
  bl/          everything that touches Blender
    content.py, build.py   loading characters, wearables, environments, materials
    runtime.py             live morphs: dials -> formula graph -> shape keys, bone scale
    pose.py                DAZ bone channels -> Blender pose, pose presets, saved poses
    drag.py                Drag Pose: temporary IK on DAZ's unconnected bones (G in Pose Mode)
    marionette.py          rigid-body ragdoll: capsules, limited spring joints, controllers
    perform.py             plays a controller track through the marionette and keys the result
    walk.py, posture.py, transition.py
                           walk to a point (and look where going); stand / sit / kneel / lay
                           detection and routed, anchored posture changes
    style_walk.py          captured walk styles fitted onto the figure, keyed directly
    hands.py               hand shapes from Genesis 9 hand controls, contact grip
    cloth.py, hair.py      cloth simulation set-up; mesh hair -> hair curves
    contact.py             contact deformation (dents from other figures)
    speech.py              Parley voice client, text -> visemes, loudness timing, jaw keys
    props.py, ops.py, ui.py
tools/extract_walk_styles.py   makes motion/styles/*.json from the 100STYLE BVH files
tests/         headless Blender checks (and two windowed screenshot checks)
docs/          the user guide (VitePress)
```

## How things work, briefly

- **Browsing.** Library roots in the home folder come first (`dson/library.py`): a file two
  libraries hold (same library path, any case) is listed once by `content.scan` and resolved
  from the home one (home detected on resolved paths; `~` expanded). Content tabs: characters;
  clothes, hair and props (`content.wearable_tab`: equipment words in the file name unless it
  also names clothes or hair, then the People/<figure>/Hair, Clothing, Anatomy folder, then name
  words - accessories go with clothes, eyes/mouth/braces with props); environments. Shape and
  pose presets are listed in Shaping and Poses (`match.presets`), material presets in Textures
  (`match.textures`). What fits a figure (`match.fits`): its families are the folder it was
  loaded from and every folder whose characters load its base figure; otherwise the generation
  and sex a name gives ("Genesis 8 Female", "Gen8Male") decide; items that say neither are kept,
  listed last.
- **Simulations after keying.** Walks, posture changes and Move to Pose key the figure with its
  meshes and hair curves hidden (`perform.meshes_hidden`), then `perform.refresh_simulations`
  makes unbaked cloth (modifier switched off and on, on the current frame) and hair (a change on
  the start frame) simulate again; bakes are not touched.
- **Copies of a figure.** Every figure and piece carries an id (`layfigure_uid`, `bl/duplicate.py`,
  given as objects are added; a piece duplicated inside its own figure gets a new one). A figure
  whose id another has is a copy - the one with fewer of the figure's pieces, else the one just
  made (selected). When objects have been added and no modal operator runs any more
  (`Window.modal_operators`: Shift+D's move confirmed), each copy is completed: the pieces
  Duplicate could not reach (hidden ones, and what is under them) are copied when it has a body,
  Blender's own copies are reused (a strands object left under the original's mesh: the one that
  mesh does not name), and parents, modifiers, constraints, hair-curve surfaces, geometry-node
  trees, hair materials, look targets and the add-on's name links are pointed at the copy's own
  (shared data made single-user first), placed and shown as the original's; its marionette is
  cleared. An undo step of its own; a copy left incomplete is completed at the next addition.
  Linked and overridden library objects are left alone. Hair links check the back-reference
  (`hair.curves_of`, `source_of`), so a name reused by another figure's hair never links.
- **Bone scale.** Dial-driven bone scale is applied live: uniform, and along the bone's own DAZ
  axes turned into the Blender bone's (`runtime.bone_scale`, as rotations are). Bones keep their
  own scale as DAZ's `inherits_scale` says (nearly all do: Blender's "None" inheritance, the
  position following the scaled parent, the size not compounding); rigs built before get it the
  next time their shape is applied.
- **Tints.** A DAZ diffuse colour given by the preset itself (its own material or a
  `diffuse/value` key, not a library default) multiplies its texture (a "Layfigure Tint" mix node,
  in linear colour), so colour presets that share a texture and differ by tint differ here too;
  hair colours read it (display values). The Solid view still shows the plain texture.
- **Figures parented to figures.** In a wearable's file only: a node whose few bones (fewer than
  half, all the figure's) are parented straight to another figure's root (DAZ's dForce Mohawk
  sample) is fitted to that figure; with a selected figure of the same generation and sex, the
  file's own copy of the figure is not loaded again. Scenes keep their figures as they are.
- **Loading.** Each figure of a `.duf` reads its own geometry, skin binding and skeleton, also when one file holds
  several garments with their geometry (a full outfit); the later ones' bone ids carry DAZ's `-n` suffix and
  go by their name. A worn item's bones and weights are the figure's ids (`dson/figure.py` conform_to): items name
  their bones, and Genesis 3 / 8 ids differ from the names (lThigh is named lThighBend; lCarpal4's id is lCarpal2):
  by its own names a garment's thigh was a bone of its own the figure never moved. Pieces pinned to a bone are parented to it; pieces on a DAZ Rigid Follow Node (a buckle on a
  coat's belt tail, holsters on a gun belt) are parented to the followed garment's mesh with Vertex (Triangle) on the
  node's reference vertices, so they ride the garment through posing and cloth sim. What the file does to a piece's
  own geometry is applied (dson/applied.py): a garment's own dials (a boots file that moves them into place
  with "boots_00") and Mesh Grabber edits go into its mesh; a morph a character file carries for its figure (the
  character's whole shape) becomes a slider, found again from the file in a later session. Update Old Pieces (figure
  panel, beside Reload) does the same to a scene built before this, once per piece (`layfigure_own_offsets`), and puts
  an older import's garment weights on the figure's bones.
- **Morphs.** A morph index of the figure's `.dsf` files is cached (`LAYFIGURE_CACHE`,
  else `$XDG_CACHE_HOME/layfigure` or `~/.cache/layfigure`:
  `dson/library.py` cache_root). Several Blenders can fill the cache at once. Dials evaluate through the formula graph; shape keys
  exist only for dials in use. Fitted items use their own morph of the same name or the
  figure's projected onto them.
- **Poses.** DAZ rotation channels are applied in each bone's DAZ frame and converted into
  the Blender bone's rest frame. Pose controls (visemes, hands, expressions) are dials whose
  formulas drive bone channels, so evaluating the graph gives bone rotations.
- **Drag Pose.** Blender's Auto IK skips unconnected bones (all DAZ bones are), so G in
  Pose Mode runs a modal operator that adds a temporary IK chain with one-way knee and
  elbow hinges, holds the end bone's turn and scale, and bakes the result.
- **Marionette.** 19 capsules with masses chosen for solver stability, generic-spring joints
  with anatomical limits (the solver measures angles parent-against-child, so the limits are
  mirrored when written), critically damped controller springs. Live physics runs on frames
  far past the animation with the scene's actions held.
- **Motion.** Walks and posture changes are planned as controller tracks (a world matrix per
  controller per frame), played through the marionette with a stiffer offline solve, keyed
  on the bones (root follows the pelvis), cleaned (wrong-way hinges straightened, joints folded
  past 155 deg held there; the bend is followed frame to frame, so an arm physics winds round
  through 180 deg is not snapped open and shut) and IK-locked where feet are planted. The first
  0.3 s blend from the exact starting pose into what physics made of it; a lock eases in over
  3 frames (posture changes also ease out), and the hips are lowered for reach only from the
  first frame on, never on it. Posture changes route through neighbouring postures
  with waypoints and an anchor per step; key poses are built from the figure's own leg,
  torso and arm lengths; the first move's waypoints never dip below (getting up) or rise
  above (getting down) where the hips start, so standing up from a chair or a crouch does not
  first drop toward a seat on the floor. Every perform also keys the fingers.
- **Postures.** Judged from the pose (bl/posture.py): hip height against standing, torso tilt,
  and what rests on the floor. Feet by their lowest point (a pose for high heels stands on its
  toes with the ankles high), lying only with the neck low as well as the torso tipped (a
  crouch or a bow is not lying), and nothing resting means in the air. `walk.floor_height` is
  the ground the soles stand on: the marionette's physics floor lies about 4 cm lower, under
  the capsules round the feet, and keeps how far (`layfigure_soles_above`).
- **From a pose to a walk.** Walk to 3D Cursor starts from whatever pose the figure has
  (walk.get_ready): a pose in the air falls onto the floor (the time a body takes to fall that
  far), a sitting, kneeling or lying figure stands up through the marionette (built for it if
  need be). A captured style then steps out of a standing pose of its own: each foot further
  than 3 cm (or turned more than 15 deg) from where the style stands steps there, one at a time
  (a raised foot first, then the furthest; 0.4 s each, lifted), while the body eases into the
  style's standing pose, and the walk sets off once it stands; the procedural walk plans its
  first steps from where the feet are.
- **Walk styles.** Each style (tools/extract_walk_styles.py) is one gait cycle, the average of
  the straightest cycles in a 100STYLE forward walk (time-normalised from the left heel strike,
  joint rotations relative to the heading, hips relative to a straight root line, per-foot
  contact), plus the mean standing pose. The planner steps one actor stride (scaled by leg
  length) per cycle, with shorter steps while starting and stopping; the pose at each frame
  is the cycle at the gait phase, slerped toward standing by the gait amplitude. Fitting
  (bl/style_walk.py): a bone takes its joint's heading-relative rotation after its rest
  direction is swung onto the actor's T-pose bone; the neck, head, ankles and toes instead
  take the actor's standing pose as their rest (the suit's zero pose pitches the head ~20 deg
  down and its toe end sites are not anatomical). Hip height above the ankles scales by leg
  length. Keyed directly (no physics); planted feet are pinned per frame at the heel, then
  the ball once the heel rises, on the floor, keeping the captured rotation (heel-to-toe roll),
  and eased onto the standing stance after arrival; a last pass tilts any foot or toes that
  would go under the floor.
- **Look where going.** A point 1.8 m (times size) ahead along the planned path; its lead over
  the body's heading (smoothed both ways, eased in, clamped to 70 deg) is shared neck2 0.3,
  head 0.45 and the eyes the rest (up to 30 deg), as turns about world up added to the walk's
  own pose and keyed on every frame. Skipped while a Look At target is on.
- **Look At.** An empty target; Damped Track constraints on the eye bones (forward axis read
  from the rest pose) with Limit Rotation (35/25 deg), and on neck2 / head with partial
  influence for Head Follow. Look at Selected adds a Copy Location (to the other figure's
  head bone). Saved poses store the target in the figure's space ("__look__"). Eyes Lead
  the Head: when the target moves over time, a second, hidden head target trails it
  (exponential lag, Delay seconds) and is keyed over the scene range; the neck and head aim
  at that, the eyes at the real target. A target that does not move is followed live.
- **Blending edits.** An edit on densely keyed frames is applied as a delta (bone-local
  rotation and location from the animation's value at that frame) faded with a raised
  cosine over the neighbouring keys; sparse keys are simply keyed. Drag Pose and Keep Pose
  capture the animation before the edit; the Blend Into Animation operator estimates it from
  the neighbouring keys when the edit is already keyed.
- **Hands.** Hand shapes come from Genesis 9's hand pose controls. Grip closes a finger joint by
  joint (`hands.close_finger`): the knuckle turns until any part of the finger meets a surface (the
  floor, the marionette's capsules, scene meshes), then the middle joint until what is beyond it
  does, then the last. Turning axes come from the figure's own bend controls, finger thickness was
  measured on its mesh. A fingertip already inside a surface presses the knuckle back instead, and a
  finger that meets nothing follows its nearest gripping neighbour part of the way.
- **Cloth.** Pin weights from the item's painted dForce influence map when it has one
  (`dson/dforce.py`: the "dForce Simulation" modifier in the garment's .dsf, or its instance
  in the .duf; sparse, unlisted vertices 0; no map or a map of 1 everywhere counts as none),
  else from distance to the skin (pinned within 1 cm, free from 3 cm, smoothed); either way
  head/hand/foot-bound parts held and every piece keeps some pins; then pin = 1 - dynamics
  strength x influence. dForce surface settings (by channel id) map onto Blender cloth; the
  mass is the medium fabric's 0.5 g a vertex scaled by the item's density (g/m2). The body
  gets a Collision modifier, and a Shrinkwrap in "outside" mode after the cloth puts back
  anything a fast limb pushed through.
- **Cloth layers.** `cloth.update_collisions` (on Sim, Remove, Show/Hide, loading onto a
  figure with cloth, the Collide with Clothes switch): for each pair of the figure's shown
  garments with a simulated one in it, which lies over which along the skin's normals (ray
  casts from the nearest skin point; at least 20 vertices within 3 cm of each other, 70% one
  way; DAZ's Collision Layer breaks a tie; a cycle is broken at its weakest vote). A garment
  under a simulated one gets a Collision modifier after its own deformation (Armature, or
  Cloth and its Keep Outside fixes; one-sided, offset from DAZ's Collision Offset); the outer
  one gets a Shrinkwrap per inner garment for its vertices within 2 cm over it, and a 3 mm
  collision distance (each layer adds its own). Collision is strict inner to outer (mutual
  is a dependency cycle). With any garment collider in the scene, every simulated garment has
  a collection (fake user: a Cloth modifier's collection is no user) of its body, the
  garments under it and the scene's other collision objects that are not garments; with
  none, no collection (everything, as before). Bake goes inner first.
- **Hair.** Card hair is split into UV islands; guides are traced along each card's UV
  direction (one per stacked layer, continuity-checked), rooted on the scalp, and stored on
  the unmorphed body (moved and turned back by the skin under each root), because Hair
  Dynamics carries strands from the unmorphed body to the evaluated one. The node tree is
  Hair Dynamics (Animation or Physics mode) -> Duplicate Hair Curves -> Set Hair Curve
  Profile -> material, all from Blender's bundled assets.
- **Emotion.** Built-in emotions (angry, shouting, happy, sad, surprised, scared, disgusted)
  are sets of Genesis 9 FACS pose controls plus a voice delivery (rate, pitch, volume for
  the TTS server; shouting is also soft-clipped louder locally). They are added to the viseme
  dials per frame on an ease-in/out curve (shouting follows loudness) and evaluated through
  the same formula graph. Expression dials from installed packs (groups named
  "Expressions") are listed too.
- **Blinking and breathing.** Baked over the scene range into separate actions on an NLA
  track ("Layfigure Life", strip blend Combine) on the armature and on each mesh's shape keys;
  the figure's own actions are switched to Combine on top, so the layer adds to walks,
  speech and keys. Blinks: the Eye Blink control through the formula graph (eyelid shapes
  and bones), irregular intervals (15/min at rest, x1.6 while talking, snapping to phrase
  pauses, 10 % doubles), 0.07 s close / 0.03 s hold / 0.15 s open. Breathing: small
  rotations on spine3/4, the shoulders and a counter-turn on neck1; a quick inhale before each
  phrase while talking. Unkeyed bone poses are held with a key first. Refreshed after Speak.
- **Strand hair.** DSON `polyline_list` geometry becomes mesh edges drawn as tapered hair
  curves by a per-object geometry-nodes modifier. dForce strand hair has an empty skin binding
  (DAZ moves it with its own follow modifier), so each strand takes the figure's weights at its
  root (`hair.weight_strands`: it turns with the head and scales with a scaled head bone);
  morphs reach it point by point like any fitted item. Clicking the strands or converted
  curves targets the hair mesh (`hair.source_of`) for presets and the Textures list. To Hair
  uses the strands themselves (resampled to 8 points) as Hair Dynamics guides. Value-coloured
  hair maps to Principled Hair melanin and redness.
- **Walk arms (procedural).** Held-out (A-pose) hands are eased to hang at the sides over the first 0.6 s;
  each hand then swings as a lagging pendulum opposite its own foot, rising along the arc
  with extra lift on the forward swing and the wrist tilting with the arm.
- **Baking.** `cloth.bake` bakes each garment's cloth point cache and each hair object's
  simulation-zone cache over the scene range.
- **Size.** `size.factor` = standing height (rest pose, shape and bone scale, object scale)
  over 1.70 m. Walks scale lengths by k and speeds, turning and settling by sqrt(k) with
  constant acceleration (dynamic similarity); posture moves and breathing slow by sqrt(k);
  the look target, finger contact reach and marionette joint stiffness scale with k; the
  marionette is rebuilt when the size changed since it was built; Voice Fits Size picks a
  speech-server effect (giant / bigger / smaller / tiny). The foot-lock pass lowers the hips
  (smoothed) on frames where physics left a planted foot out of reach.
- **Speech.** No phoneme aligner: text is mapped to Genesis 9 viseme dials by spelling
  rules and spread over the spoken stretches found in the audio's loudness; each frame is
  evaluated through the formula graph so the visemes drive face shapes and the jaw. Parley's
  WAVs carry the source and spoken text as RIFF INFO metadata, which is read back.

## Tests

```
LAYFIGURE_LIBRARY=/path/to/library python3 -I tests/test_dson.py
LAYFIGURE_LIBRARY=/path/to/library python3 -I tests/layered_check.py
python3 -I tests/cache_check.py          # needs no library
LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/blender_smoke.py
LAYFIGURE_LIBRARY=... blender -b --factory-startup --python tests/<name>_check.py
```

Checks: `blender_smoke`, `match_check`, `tree_check`, `library_check`, `duplicate_check`, `hair_links_check`,
`bone_scale_check`, `duplicate_ui` (a real window, like those below), `merge_check`, `zero_check`,
`sex_check`, `env_check`, `marionette_check`, `stability_check`, `selfcollision_check`,
`contact_check`, `timeline_check`, `drag_check`, `walk_check`, `walk_style_check`, `posture_check`,
`pose_walk_check` (walking off from DAZ base poses: standing, mid-stride, crouching, kneeling,
seated, flying), `follow_check` (skipped without `LAYFIGURE_TEST_OUTFIT`),
`eyes_check`, `maps_check` (needs no library), `hands_check`, `cloth_check`, `cloth_layers_check`, `hair_check`, `look_check`, `blend_check`, `speech_check`,
`emotion_check` and `life_check` (the last three need a Parley voice server), `size_check`.
`test_dson` skips what needs a special product unless `LAYFIGURE_TEST_OUTFIT`, `LAYFIGURE_TEST_GLOVES` and
`LAYFIGURE_TEST_GEOMETRY` name one (see its first lines).
`LAYFIGURE_TEST_OUT=dir` makes several of them render images. `handling_ui.py`, `ui_screenshot.py` and
`wearables_ui.py` need a real window; run those with
`BLENDER_USER_CONFIG` / `BLENDER_USER_SCRIPTS` pointed at a throwaway folder so your own
Blender profile is not touched. `LAYFIGURE_LIBRARY` may hold several folders separated by `:`.

## Known limits

- Hand-moved pose-control and expression dials only apply their vertex part; the bone
  rotations they drive are applied by pose presets, speech and hand shapes.
  Joint-corrective morphs driven by bone rotation stay off.
- Bone scale from dials is applied along the Blender bone's own axes: the part of a DAZ axis
  scale that falls off them (a bone rolled against its DAZ axes) is dropped.
- HD morph detail, geografts and the full Iray/PBRSkin shader are not reproduced; materials are a Principled BSDF with base colour, roughness,
  metallic, normal, detail normal (the pores of a skin) and opacity maps. Bump maps, the strength of a normal map, and
  the tiling of the maps other than the detail are not read.
- Layered images (one DAZ map made of several, as Genesis 9 eyes are: the sclera with the
  iris over it; makeup and lipstick over a face) are composited into the cache's `layered/`
  folder, read and written with OpenImageIO, which official Blender bundles, else Pillow; with
  neither, only the first layer is used and a warning is printed. Image and colour layers,
  masks, opacity, the over, add and multiply modes, offsets (a decal placed at its own size)
  and mirroring are applied. A picture of another shape than the map covers a part of it, from the
  top left at its own size: Genesis 9 irises are the upper half of their map. The Genesis 9 iris and
  sclera presets bring only their own layer on a plain colour, and swap it by its label
  (`keep_layers`; a material keeps its layers in `layfigure_layers`); the DAZ script that comes with
  them isn't run. Rotation, scale and invert (unused in the library) are not applied, and other
  blend modes are laid over.
- Legacy TriAx weight maps (Genesis 1/2 figures loaded directly) are not read; items
  converted to Genesis 9 beforehand are fine.
- Marionette: fingers, toes and face are not simulated (fingers are keyed by the hands
  pass); with self collision on, parts touching at start never collide.
- Walks: one heel-strike frame can sit about 1 cm off its spot when physics carries the
  hips high (procedural style). Captured styles are fitted onto Genesis 9 only; they have no
  finger motion of their own (the Hands shape is used), and Pace changes the cadence, not the
  stride. Postures happen on the floor (no chairs or beds as seats yet); lying down
  ends with the knees raised. From a pose, the walk always gets the figure standing first: a
  mid-stride pose steps into the stance rather than carrying its stride on, a figure in the air
  falls straight down (no landing crouch), and standing up from a pose lying face down goes
  through the moves made for lying on the back. Lying and sitting bodies rest on the physics
  floor, a couple of centimetres under the ground the feet stand on.
- Cloth: garments collide inner to outer only (the garment under one does not react to it,
  as dForce's joint simulation would); clothes of different figures do not collide. A shirt
  tucked into a skirt is pulled out of it (switch Collide with Clothes off for the shirt).
  A prop given collision after a garment is simulated is not collided with until the layers
  are worked out again (Sim, Remove, Show/Hide or that switch). dForce's saved simulation
  results and Static Surface type are not read.
- Hair: card and strand hair convert (To Hair); converted hair follows the shape the figure had when converted, so
  convert again after reshaping. Eevee shows hair with a plain shader, Cycles with the
  Principled Hair BSDF.
- Speech timing is good to about a syllable, not phoneme-exact.
- The Solid viewport's Texture colour shows a tinted preset's plain texture (Blender draws the
  image itself there); the tint shows in Material Preview and renders.
- A character pasted into another .blend file arrives without its hidden pieces (hair drawn by
  curves or strands): they were never on the clipboard. Undoing a Shift+D takes two steps: the
  completion of the copy, then the copy.
- Scene placement uses translation, rotation and scale; per-node orientation and bone poses
  inside rigged set pieces are ignored. Skins painted for another figure generation are not
  remapped onto Genesis 9.

## Attributions

Third-party work (the 100STYLE walk styles) is credited, with its licence
and what was changed, in [`layfigure/ATTRIBUTIONS.md`](layfigure/ATTRIBUTIONS.md),
which ships in the zip.

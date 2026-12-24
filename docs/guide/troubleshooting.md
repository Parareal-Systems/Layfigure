# Tips and troubleshooting

## The Content list is empty

Click the circular-arrow **Scan** button at the top of the Content section. If it is still
empty, check that a library folder is added in **Edit › Preferences › Add-ons ›
Layfigure**, and that it is the folder with `People`, `Runtime` and `data` inside.

## A character loads grey

Turn on **Default Skin** in the Content section and load them again, or apply a skin from
**Textures** with the character selected.

## Clothes poke through the body

- Click **Sim** on the garment: simulated clothes stay outside the body.
- For clothes you don't simulate, reshaping after fitting can cause it: fit the item again.

## The cloth jumps or starts over

Cloth is worked out frame by frame from the start. Go to the first frame (**Shift + ←**) and
play forwards (**Space**). Changing a cloth setting starts it over.

## The skirt is too stiff / too floppy

Open the garment's settings in **Wearables** and change **Stiffness**, **Bend Stiffness** and
**Weight**. Lower values drape more. For parts that should stay put but don't, raise **Pin
Strength** or click **Re-pin**.

## Hair floats away from the head after reshaping

Converted hair remembers the head shape from when it was made. Click **Back to Mesh Hair**,
then **To Hair** again.

## The hair sags into flat strands

Raise **Stiffness** and **Root Stiffness** in the hair's settings, or lower **Gravity**.

## Drag Pose does nothing when I press G

Make sure you clicked **Drag Pose** first (the button stays highlighted) and that a bone is
selected (it shows highlighted on the skeleton). Pressing **G** on the hip moves the whole
body: that is expected.

## Walk to 3D Cursor says the character is still sitting (or kneeling, or lying down)

The walk stands the character up by itself first (see
[Walking off from a pose](./walking#walking-off-from-a-pose)). This message means standing up
didn't get them on their feet, usually because the pose is tangled up (legs crossed through
each other, or the body pushed into the floor). Click **Stand** in the Marionette section,
look at where the move ends, fix the pose there if needed, then walk from that frame.

## The marionette buttons are greyed out or missing

Click **Build Marionette** first. While physics is running, finish with **Keep Pose** or
**Revert** before walking or changing posture.

## Speak says the server can't be reached

Parley isn't running, or its address is wrong. Start it (`./ParleyServer.sh` in its folder;
the voices take a moment to load), then open `http://localhost:8765/voices` in a browser: it
lists the voices when Parley is ready. If it runs somewhere else, set the address in **Edit ›
Preferences › Add-ons › Layfigure › Speech Server** (see
[Speech and lip sync](./speech#before-you-start)).

## Blender feels slow

- Lower **Subdivision** in the Figure section while you work.
- Lower hair **Density** while you work, raise it before rendering.
- Hide items you aren't looking at with the 👁 button in Wearables.

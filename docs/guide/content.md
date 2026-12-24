# Load characters and scenes

The **Content** section shows what is in your libraries, with pictures. The buttons along
the top switch between kinds of content:

- **Characters**: people ready to use.
- **Clothes**: outfits, shoes and accessories (jewellery, glasses, bags, hats) to fit on the
  selected character.
- **Hair**: hairstyles, and beards and brows made of hair.
- **Props**: things a character holds or carries (weapons, a shield, a surfboard), and add-on
  pieces such as eyes, mouth, tear, lashes, brows and braces.
- **Environments**: rooms, sets and furniture. Click **›** to see the pieces of a set;
  loading the set itself brings in all of them, in place.
- **All**: all of the above at once.

Clothes, hair and props are fitted the same way: see [Clothes, hair and more](./wearables).

Some things are not in this list, so it stays easy to look through:

- skins, colours and other looks are in [Textures](./textures), which shows only the ones
  for what you have selected;
- body and face shapes are in **Shaping › Shape Presets** (see [Shape the body](./shaping));
- ready-made poses are in **Poses › Library Poses** (see [Poses and hands](./poses)).

So the usual order is: load a character, dress them from **Clothes**, **Hair** and
**Props**, then change their looks in **Textures** if you want to.

When the same file is in more than one of your libraries, it is listed once, and the copy in
your home folder is the one used.

![The Content section](/shots/content.png)

## Loading a character

1. Pick a character in the list (type in **Search** to find one quickly).
2. Click **Load Character**.

If a character is already selected, Layfigure asks what you want:

- **Load New** adds another character to the scene.
- **Merge** gives the selected character the new one's face, body and skin, keeping their
  pose and clothes. This only works when both are the same kind of figure (for example
  both Genesis 9).

## Copying a character

Select the character (with **Select Hierarchy**, or everything they wear) and press
**Shift + D** (or **Alt + D**), as with anything in Blender; copy and paste, or appending the
same character again, works the same way within one file. The copy gets everything they wear, also the
pieces Layfigure keeps hidden (hair drawn as strands or made into real hair): its hair
moves with its own head, and colouring it leaves the original's alone. The copy's marionette
is built again when you need it. Completing the copy is a step of its own in the undo
history, so undoing a Shift + D takes two steps. Duplicating only the rig gives a bare rig.

A character pasted into another file has no hidden pieces there to copy from.

## Handy switches

- **For Selection**: when on, **Clothes**, **Hair** and **Props** only show things made for
  the selected character's kind of body (Genesis 9 clothes for a Genesis 9 character).
  Switch it off to see everything.
- **Default Skin**: gives a skin to characters that come without one, so they don't load
  plain grey.
- **Lights**: when loading a scene, lamps and light fittings in it really light up.

## Eyes, mouth and lashes

Genesis 9 characters keep their eyes, mouth (teeth and tongue) and lashes as separate
pieces. If a character loads without them, fit them from **Props** (search "Genesis 9
Eyes", "Mouth" or "Eyelashes").

To give the eyes the character's own colour, see [Textures](./textures#eyes-and-lashes).

## Shapes and poses

Ready-made shapes are in **Shaping › Shape Presets** and ready-made poses in
**Poses › Library Poses**; skins and colours are applied from [Textures](./textures).

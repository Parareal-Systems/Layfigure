# Clothes, hair and more

Clothes, hair and props are found in the **Content** section, under **Clothes**, **Hair** and
**Props**. The **Wearables** section shows what the selected character has on, and is where
clothes and hair come to life.

![The Wearables section with a shirt simulating](/shots/wearables.png)

## Putting something on

1. Select the character.
2. In the **Content** section, click **Clothes**, **Hair** or **Props** and find the item
   (type in the search box, for example "skirt").
3. Click **Fit to Figure**. The item is fitted to the character's shape and moves with
   them.

With **For Selection** on, the list only shows items made for your character's figure.
To change an item's colour or fabric, use [Textures](./textures).

## What the character is wearing

Under the list, **Worn by …** shows everything the character has on. Each row has:

| Button | What it does |
| --- | --- |
| 👁 (eye) | Show or hide the item |
| Item name | Show that item's settings below |
| **Sim** | Switch its simulation on or off (clothes and converted hair) |
| **To Hair** | Turn mesh hair into real hair strands (hair only) |
| **✕** | Take the item off |

Eyes, mouth and lashes are listed too. They are part of the body, so they have no **Sim**
button.

## Clothes that move

Click **Sim** on a garment (a skirt, a dress, a loose top) and it becomes real cloth:

- The parts that sit close to the body (waistband, straps, cuffs) stay where they are.
- The loose parts (a hem, a frill, a long skirt) drape and swing as the character moves.
- The cloth stays outside the body instead of sinking into it, and outside the clothes
  under it: a shirt over a skirt, a skirt over shorts.

Hats, gloves and shoes keep their shape.

To see it, go to the first frame (**Shift + ←**) and play (**Space**). The cloth works itself
out frame by frame, so always play from the start; jumping around the timeline can make it
start over.

::: tip
Items made for DAZ's dForce cloth already know how stretchy and heavy they are, and
Layfigure uses that. Some also come with their maker's own map of which parts move (a
cloak free, its belt and buttons held); Layfigure holds them the same way. Everything
else starts as a medium cotton.
:::

### Cloth settings

Click the garment's name to show its settings:

| Setting | Turn it up for… |
| --- | --- |
| **Stiffness** | firmer fabric that stretches less (denim, leather) |
| **Bend Stiffness** | fabric that folds less (thick wool), lower for silk |
| **Weight** | heavier fabric that swings less and hangs straighter |
| **Drag** | fabric that floats and settles slowly (chiffon) |
| **Gravity** | more pull downwards (0 = floating, as if underwater) |
| **Friction** | fabric that clings to the body instead of sliding |
| **Pin Strength** | parts near the body hold on more firmly |
| **Collision Distance** | a small gap kept between cloth and skin |

- **Collide with Body** keeps the cloth outside the body (leave it on).
- **Self Collision** stops folds from passing through each other.
- **Collide with Clothes** keeps it outside the clothes under it. It makes the simulation
  slower (about half as long again), and it pulls a shirt that is tucked into a skirt out of
  it: switch it off for a tucked-in shirt. Two items that already cut into each other where
  they were fitted don't collide; the settings say so.
- **Painted Pins** shows on items whose maker painted which parts move: on, those parts hold
  on as painted; off, the parts sitting close to the body hold on instead.
- **Re-pin** works out again which parts hold onto the body. Use it after changing the
  shape or fit.
- **Back to Start** jumps to the first frame so the cloth starts fresh.
- **Bake Simulations** (under the list of what she wears) records the cloth and hair over the
  whole animation. After baking you can jump to any frame and see them right, and renders
  match what you see. Bake again after changing the animation or the settings; the bin icon
  forgets the recording. (Cloth and hair that are not baked start over by themselves after
  **Walk to 3D Cursor**, a posture change or **Move to Pose**, so they follow the new motion;
  a bake, whether made here or with Blender's own Bake button, is left as it is until you bake
  again.)

You can also paint exactly which parts hold on: select the garment, switch to **Weight
Paint** (the mode menu at the top left of the 3D view, or **Ctrl + Tab**),
and paint the **layfigure_pin** group. Red holds on, blue moves freely. (**Re-pin** and
**Painted Pins** overwrite what you painted.)

Bake clothes worn over each other together (**Bake Simulations** does them from the inside
out); the outer one meets the inner one as it moves.

## Hair that sways

Most DAZ hair is made of flat cards. **To Hair** turns them into real hair strands that
follow the head and move. Strand hair (made for dForce, like the Pixie Cut in Genesis 9
Starter Essentials) already shows as real strands when you fit it; **To Hair** lets those
strands move.

1. Fit the hair to the character as usual.
2. Click **To Hair** on its row. It takes a few seconds.
3. Play the animation: the hair sways as the head turns and settles back.

![Mesh hair (left) and the same hair as strands](/shots/hair.png)

The hair keeps its colour and style, and colour presets for the hair still apply (click the
hair, then pick a colour in [Textures](./textures)). Styles
that stand up (buns, spikes) and short cuts are made stiffer automatically; hanging hair is
softer.

### Hair settings

| Setting | What it does |
| --- | --- |
| **Stiffness** | How well the strands keep their style |
| **Root Stiffness** | How firmly the hair stands away from the scalp |
| **Weight** | Heavier hair swings more slowly |
| **Drag** | Higher settles faster |
| **Gravity** | Pull downwards |
| **Friction** | How much hair slides over the head and shoulders |
| **Density** | How many strands are drawn (lower is faster to work with) |

- **Sim** off: the hair still follows the head, it just doesn't sway.
- **Back to Mesh Hair** removes the strands and brings the original hair back.

::: tip Strand hair in scenes from older versions
Strand hair loaded by an older Layfigure did not turn with the head, and sat inside a head
bigger than the plain figure's (Kat's). Select the character and click **Update Old** in the
**Figure** section to fix it.
:::

::: warning Reshaping the character
Converted hair follows the head shape the character had when you converted it. After big
changes in **Shaping**, click **Back to Mesh Hair** and **To Hair** again.
:::

::: tip Renders
Hair looks best in **Cycles** renders. In the viewport and in Eevee it is shown with a
simpler shading.
:::

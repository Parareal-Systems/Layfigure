# Walking

Make the character walk to any spot on the floor: they turn towards it, set off, brake and
stop, with their feet planted on the ground at every step.

![A walk, a few frames apart](/shots/walk.png)

## Walk to a spot

1. Pick a **Style** in the **Marionette** section, under **Walk** (see [Walk styles](#walk-styles)).
   The **Procedural** style needs the marionette built first (see [The marionette](./marionette));
   the others don't.
2. Put the **3D cursor** where the character should walk to:
   **Shift + right-click** on the floor.
3. Move the playhead to the frame where the walk should start.
4. In the **Marionette** section, under **Walk**, click **Walk to 3D Cursor**.
5. Press **Shift + ←** then **Space** to watch it.

The playhead moves to the end of the walk. Put the cursor somewhere else and click **Walk
to 3D Cursor** again to keep walking: the walks join up into one path.

## Walk styles

Every style except **Procedural** is a real person's walk, captured with motion capture: the
heel lands first and the foot rolls off the toes, the arms swing loosely, the hips and shoulders
move the way people's do. The character still walks where you send them: they turn, set off,
slow down and stop on the spot, with their feet planted where they land.

| Style | Walk |
| --- | --- |
| **Neutral** | An everyday walk (the default) |
| **Akimbo** | Hands on hips |
| **Arms Behind Back** | Hands clasped behind the back |
| **Depressed** | Head bowed, arms hanging |
| **Elated** | Springy, swinging arms |
| **Hands In Pockets** | Hands in the pockets |
| **Old** | Hunched, very slow |
| **Proud** | Straight back, long strides |
| **Rushed** | Hurrying, arms pumping |
| **Stiff** | Stiff limbs, straight arms |
| **Strutting** | Swagger, leaning back a little |
| **Tiptoe** | On the toes, heels up |
| **Procedural** | A simpler, generated walk played through the marionette's physics; Speed and Step set it |

Each style walks at its own natural speed; **Pace** makes it quicker or slower (the steps come
faster or slower, the stride stays the same). The fingers take the **Hands** shape on top of the
style (choose **Leave Alone** to keep the fingers as they are).

## Look where you're going

With **Look Where Going** on (the default), the eyes lead every turn, the head follows partway
and the neck a little, the way people look where they are about to go. Walking straight, the
head simply does what the walk does. If the character has a **Look At** target (see
[Eyes: looking at things](./poses#eyes-looking-at-things)), the target wins and Look Where Going stays out of the way.

## Walk settings

| Setting | What it does |
| --- | --- |
| **Style** | How they walk (see [Walk styles](#walk-styles)) |
| **Pace** | Captured styles: quicker or slower than the style's own speed |
| **Speed** | Procedural style: how fast they walk (0.8 is an easy stroll, 1.4 brisk), for a person of normal size |
| **Step** | Procedural style: how long each stride is, for a person of normal size |
| **Look Where Going** | The eyes and head lead the turns |
| **End Facing the Cursor's Direction** | Turn at the end to face the way the cursor points |
| **Hands** | How the hands are held: Relaxed, Keep (as posed), Open, Grasp, Fist |
| **Grip on Contact** | Fingers curl around what they touch |

To aim where the character faces at the end: with the cursor placed, press **Shift + S**
for the cursor menu, or rotate the cursor in the sidebar's **View** tab (*3D Cursor ›
Rotation*). The character faces the cursor's "front".

Bigger and smaller characters adapt by themselves: a giant three times taller takes strides
three times longer, but only walks about 1.7 times as fast, so their steps look heavy and
slow. Set the size in the **Figure** section (see [Giants and little people](./shaping#giants-and-little-people)).

## Walking off from a pose

The character can be in any pose when you click **Walk to 3D Cursor**: a pose from your
library, one of your own, or the end of an earlier move. They get going the way a person would:

- **Sitting, kneeling or lying down:** they stand up first (see [Sit, kneel, lie down](./postures)),
  then walk. Standing up uses the marionette; if you haven't built it yet, it is built for you.
- **Standing in a pose of their own** (feet apart, mid-stride, up on their toes, a foot raised):
  they step into their stance one foot at a time while the body settles into the walk, then set
  off. A character already standing normally sets off at once.
- **In the air** (a jump or flying pose, or a pose made for a taller character, so the feet hover):
  they drop onto the floor first.

The first frame of the walk is exactly your pose, so nothing jumps where the walk begins. The
message at the bottom of the window says what they did first, for example
*"built the marionette, stood up (Sit -> Stand), then walked 2.1 m in 4.3 s"*.

## Credits

The captured walk styles are made from a published motion capture dataset. Who made it, its
licence and what Layfigure changed are in `ATTRIBUTIONS.md`, which ships inside the add-on
(the `layfigure` folder).

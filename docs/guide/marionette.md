# The marionette

The **marionette** turns your character into a puppet with gentle physics. You hold the
character by a few handles (hips, chest, head, hands, feet) and the rest of the body hangs
naturally between them, with the weight and limits of a real body. Walking, sitting and
lying down (see [Walking](./walking) and [Sit, kneel, lie down](./postures)) are all played
through the marionette.

![The Marionette section](/shots/marionette.png)

## Setting it up

Select the character and click **Build Marionette** in the **Marionette** section. You only
do this once per character. If you change the character's shape later, click **Adjust
Colliders › Surface** so the physics fits the new body.

## Posing with physics

1. Click **Start Physics**. The character relaxes into the pose physics finds.
2. Colored spheres appear on the body: these are the **controllers**. Green ones are
   holding their body part; red ones are letting it go.
3. **Click a sphere** to select it. Drag its **arrows** to move it, or its **rings** to
   turn it. The body follows.
4. When you like the pose, click **Keep Pose**. To throw it away, click **Revert**.

![Physics running, with the right-hand controller selected](/shots/marionette-running.png)

While physics is running you can't click the character itself, only the spheres. Time is
paused on the frame you started from, so the rest of your scene doesn't move.

### Letting parts go

Each controller in the list has **Position** and **Rotation** switches. Switch a controller
off and that part is left to gravity: switch off a hand and the arm drops to the side.

- **All On** holds every part again.
- **All Off (Drop)** lets go of everything, and the character crumples to the floor.

### Settings

| Setting | What it does |
| --- | --- |
| **Joint Hold** | How stiffly joints keep their pose (0 = completely floppy) |
| **Controller Strength** | How hard the controllers pull |
| **Floor** | A floor under the feet that the body rests on |
| **Self Collision** | Body parts bump into each other instead of passing through |
| **Auto Key** | Keep Pose also keyframes the pose on that frame |

Your place in the animation is kept: while physics runs, the timeline shows a very high
frame number (physics uses spare frames far after your animation), and **Keep Pose** or
**Revert** brings the playhead back to the frame you started on. On a frame of a walk or
other baked animation, the kept pose is blended into the frames around it (see
[Changing an animation](./poses#changing-an-animation)).

::: tip Animating with physics poses
With **Auto Key** on: pose at frame 1 and Keep Pose, move to frame 30, pose again and Keep
Pose. Press **Space** and Blender animates between the two.
:::

## Contact (soft skin)

**Contact Deform** lets other characters press into this one's skin: a hand on an arm
leaves a soft dent under each finger. **Press Depth**, **Softness** and **Max Dent** set how
much.

## Removing it

**Remove Marionette** deletes the physics puppet. Your animation stays.

# Poses and hands

The **Poses** section handles whole-body poses and the shape of the hands.

![The Poses section](/shots/poses.png)

## Quick buttons

| Button | What it does |
| --- | --- |
| **Rest Pose** | Puts the character back in their neutral standing pose |
| **Mirror** | Swaps left and right (a wave with the right hand becomes the left) |
| **Key Pose** | Saves the whole pose as a keyframe at the current frame |

## Library poses

Ready-made poses from your library are in **Library Poses**, inside the Poses section. It
lists the poses made for the selected character's kind of body; type in its search box to
find one. Pick a pose and click **Apply Pose**; if you were in Pose Mode, you stay in it.

## Your own poses

Pose the character (see [Drag Pose](./drag-pose)), then:

- **Save Pose** (**+**) stores it with the character under a name you choose.
- **Apply** puts the selected saved pose back on, instantly.
- **Move to Pose** *animates* into the selected pose from the current frame, the way a
  person would get there: standing up first, sitting before lying down, and so on. This
  needs the marionette (see [The marionette](./marionette)).
- **✕** deletes the selected saved pose.

## Hands

Click a shape to set both hands at once:

**Relax** · **Open** · **Grasp** · **Fist** · **Spread**

**Grip What the Hands Touch** curls the fingers around whatever the hands are resting on:
a railing, a cup, the character's own knee. Fingers that touch near their base wrap all the
way around; fingertips that touch a surface press flat against it.

If **auto-keying** is on (the round record button in the timeline), hand shapes are keyed
at the current frame.

## Eyes: looking at things

Click **Look At** in the **Eyes** box and a small target sphere appears in front of the
face. Both eyes follow it.

![Looking left, right and up](/shots/look.png)

- **Select Target**, then press **G** to move it. The eyes follow as you move it, and turn
  only as far as real eyes do.
- Press **I** with the target selected to keyframe where they look. Move the playhead,
  move the target, key again: the eyes animate from one spot to the next.
- **Head Follow** turns the head and neck part of the way too, the way people turn their
  head to look far to the side. At 0 only the eyes move.
- **Eyes Lead the Head** (on by default, shown when Head Follow is above 0): when what she
  looks at moves, the eyes get there first and the head turns after them a moment later,
  the way people look. **Delay** sets how long the head takes (0.3 seconds is natural; more
  is lazier). If you change the animation of what she looks at, or key the target
  differently, click **Update Head Follow**. When nothing moves the target over time, the
  head simply follows it as you move it.
- **Look at Selected** keeps the eyes on something that moves: select the character, then
  **Shift + click** the object or the other character to look at, and click the button. For
  a character, the eyes stay on their face. **Stop Following** (the unlink button) lets go.
- The target works while the marionette is running too: click it and drag it like a
  controller sphere.
- **Saved poses remember where the eyes were looking**, and **Apply** or **Move to Pose**
  bring the target back.

## Changing an animation

Walks, posture changes and speech put a key on every frame. If you change the pose on one
of those frames, that single frame would jump. With **Blend Edits** on (the default), your
change is faded in and out over the frames around it instead: the full change on the frame
you edited, half of it five frames away, none at all ten frames away. The rest of the
animation is left alone.

- **Frames** sets how far either side the change fades (10 is about half a second).
- This happens by itself with **Drag Pose** and with the marionette's **Keep Pose**.
- If you change a bone with Blender's own tools (**R**, **G** in Pose Mode), click **Blend
  Into Animation** afterwards. In Pose Mode it blends only the selected bones. It works even
  if auto-keying already keyed your change.
- Where the animation only has a key here and there, Blender already eases between keys,
  so your change is simply keyed.

::: tip
During walks and posture changes the hands are taken care of for you: they stay relaxed
and grip what they touch, for example resting flat on the floor while sitting. You can
change this in the Marionette section (**Hands** and **Grip on Contact**).
:::

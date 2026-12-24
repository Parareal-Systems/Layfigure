# Drag Pose

**Drag Pose** is the quickest way to pose a character: grab a hand and drag it, and the
whole arm follows like a real arm would.

![Dragging the right hand up](/shots/drag-pose.png)

## How to use it

1. Select the character.
2. In the **Marionette** section, click **Drag Pose**. Blender switches to Pose Mode and
   shows the character's skeleton.
3. **Click** a bone to select it: a hand, a foot, the head…
4. Press **G** and move the mouse. The joints behind it bend to follow.
5. **Click** (or press **Enter**) to keep the pose. **Right-click** (or **Esc**) to cancel.
6. Click **Drag Pose** again when you are done, to go back to Object Mode.

| Grab… | …and this bends |
| --- | --- |
| A hand | The whole arm (shoulder and elbow) |
| A foot | The whole leg (hip and knee) |
| The head | The neck |
| The hip | Nothing: the whole body moves |
| Any other bone | Its parent joint turns towards it |

Elbows and knees only bend the way real ones do, the hand or foot keeps its angle while
you drag, and nothing pulls out of place.

## Other ways to pose a bone

While in Pose Mode you can also use Blender's own tools on the selected bone:

| Key | Does |
| --- | --- |
| **R** | Rotate the bone (press **R** twice to rotate freely) |
| **X**, **Y**, **Z** after **G** or **R** | Lock the move to one direction |
| **Alt + R** | Clear the bone's rotation |
| **Alt + G** | Clear the bone's position |
| **I** | Insert a keyframe for the selected bones |

## Keyframing

With **auto-keying** on (the round record button in the timeline at the bottom), every
drag is keyframed at the current frame. Pose at frame 1, move the playhead, pose again, and
Blender animates between the two.

Dragging on a frame of a walk or another baked animation blends the change into the frames
around it instead of making one frame jump (see [Changing an animation](./poses#changing-an-animation)).

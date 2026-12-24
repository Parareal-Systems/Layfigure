# Sit, kneel, lie down

Layfigure knows whether your character is **standing**, **sitting**, **kneeling** or
**lying down**, and how a person gets from one to another. The **Marionette** section shows
the current posture and has a button for each:

**Stand** · **Sit** · **Kneel** · **Lie Down**

![Sitting down, lying down, sitting up and standing again](/shots/postures.png)

## How to use it

1. Build the marionette first (see [The marionette](./marionette)).
2. Move the playhead to where the move should start.
3. Click the posture you want. The move is animated and keyed from that frame, and the
   playhead jumps to its end.
4. Press **Shift + ←** then **Space** to watch.

Each move looks like a person doing it:

- **Sit** leans forward over the feet and lowers the hips back down to the floor.
- **Lie Down** sits first, leans back onto the hands, then lies flat.
- **Kneel** steps down onto the knees and tucks the toes.
- **Stand** from sitting leans forward and pushes up; from lying down it sits up first.

The feet stay put while the character sits down or stands up, and hands rest flat on the
floor when they lean on it.

The posture is judged the way you would judge it by eye, so poses from your library are
recognised too: standing up on the toes (a pose made for high heels) is standing, a crouch
or a bow over the knees is not lying down, and sitting at chair height stands up by leaning
forward and pushing up, without dropping towards the floor first. You don't have to stand a
character up before a walk: **Walk to 3D Cursor** does it for you (see
[Walking off from a pose](./walking#walking-off-from-a-pose)).

## Moving into your own pose

Saved a pose of your own, like sitting with one knee up? Select it in **Poses** and click
**Move to Pose**. Layfigure works out whether it is a standing, sitting, kneeling or
lying pose and takes the natural route to it, ending exactly in your pose.

::: info Floor only, for now
Sitting and lying down happen on the floor. Chairs, sofas and beds are coming later.
:::

# Speech and lip sync

Type a line and your character says it, with lips and jaw moving to the words. You can also
lip-sync any recording.

![The Speech section](/shots/speech.png)

## Before you start

The voices come from [Parley](https://github.com/Parareal-Systems/Parley), a separate program: a voice server you run on your own
computer. It is optional. Without it you can still lip-sync a recording
([below](#lip-sync-a-recording)).

1. Install Parley and start it with `./ParleyServer.sh` in its folder (its README says what
   it needs). Layfigure only uses its voices, not its chat model, so
   `./ParleyServer.sh --no-llm` is enough; add `--cpu` if you have no NVIDIA card (slower).
2. That's all if both run on the same computer. If not, set Parley's address in **Edit ›
   Preferences › Add-ons › Layfigure › Speech Server** (normally
   `http://localhost:8765`: the voice service, not the studio page on port 8770).

## Say a line

1. Select the character and open the **Speech** section.
2. Type the line in the box under **Say a line**.
3. Pick a voice from the list. Click the **⟳** button next to it to load
   Parley's voices, including any you recorded or trained in its Voice Studio.
4. Optionally pick a **Model** (quality or speed) and a **Language**.
5. Move the playhead to where the line should start, then click **Speak**.

The voice is made (this takes a few seconds), placed on the timeline at the playhead, and
the mouth and jaw are animated to it. Press **Shift + ←** then **Space** to hear it.

::: tip Writing lines
Write naturally: numbers, times, money and abbreviations are read out properly ("9:30"
becomes "nine thirty", "Dr." becomes "doctor"). Use punctuation for pauses and tone: a
comma for a short breath, a full stop or question mark to end a sentence.
:::

## Say it with feeling

Pick an **Emotion** before you click **Speak**, and the character says the line with it:

| Emotion | The face | The voice (with **Match Voice** on) |
| --- | --- | --- |
| **Neutral** | Just the words | As written |
| **Angry** | Brows down and drawn together, nose sneer, tight mouth | A little faster, a touch lower |
| **Shouting** | Fierce brows, wide eyes, flared nose, mouth and jaw open wide | Loud and fast |
| **Happy** | Smile, raised cheeks, smiling eyes | Brighter and a little quicker |
| **Sad** | Inner brows up, mouth turned down, eyes lowered | Slower, lower and softer |
| **Surprised** | Brows up, eyes wide, jaw dropping | Quicker and higher |
| **Scared** | Brows up and pinched, eyes wide, lips stretched | Fast and higher |
| **Disgusted** | Nose wrinkled, upper lip raised | Slower, a touch lower |

![The same line said neutrally (left) and shouted (right)](/shots/emotion.png)

- **Strength** sets how strongly the emotion shows (0.8 is a good start; above 1 is
  over the top).
- **Match Voice** changes how the voice says the line as well. Switch it off to keep the
  voice neutral and only change the face.
- The emotion eases in as the line starts and eases out after it. A shout swells with the
  loudest words.
- The mouth still shapes the words: the emotion and the lip sync work together.

If your library has expression packs installed (for example DAZ expression sets), their
expressions appear at the end of the **Emotion** list too.

::: tip Writing angry lines
Punctuation helps the voice: an exclamation mark ends a line with force, and short
sentences sound sharper. "Stop! Get out!" sounds angrier than "stop, get out".
:::

## Lip sync a recording

1. Under **Voice-over from a file**, choose a `.wav` file.
2. Type the words that are said in **Words**. If the file was made by Parley, the
   words fill in by themselves.
3. Optionally pick an **Emotion** for the face (the recording's voice is not changed).
4. Click **Lip Sync Audio**.

Without words, the mouth simply opens and closes with the loudness of the voice.

## Blinking and breathing

A character who talks without blinking looks like a doll. Under **Blinking & Breathing**,
click **Add Blinking & Breathing**:

![Eyes open and mid-blink](/shots/blink.png)

- **Blinking**: natural blinks at irregular moments, now and then a double blink. She
  blinks more often while talking, and likes to blink in the pauses between phrases.
  **Blinks a Minute** sets how often at rest (15 is typical).
- **Breathing**: the chest and shoulders gently rise and fall. While talking she takes a
  quick breath in before each phrase and breathes out as she speaks. **Breaths/min** and
  **Depth** set the rhythm and size.
- **Variation** gives a different, equally natural pattern of blinks.

It covers the whole animation (the frame range in the timeline) and sits on its own layer:
walks, poses, speech and your keyframes keep working underneath, untouched. Once it is on,
it updates by itself every time you click **Speak** or **Lip Sync Audio**, so the blinks
and breaths fit the new lines. **Update** redoes it after other changes; the **✕** takes it
off.

## Adjusting

- **Mouth**: how strongly the lips shape the words.
- **Jaw**: how far the jaw opens.
- **Clear Lip Sync** removes all the lip sync animation and the sounds it added.

Run a line again after changing these.

::: info
Lip sync is accurate to about a syllable. For very fast speech or long silences, add
punctuation to the words so the pauses line up.
:::

# Nikki Embodiment Plan: one body for voice, emotion and movement

Goal: the avatar is where Nikki *is*. What she says, what she feels and how
she moves come from one moment, with one intent, so she reads as a someone,
not a model playing clips. The physics sandbox (`../nikki-sim`) becomes the
factory for her movements.

Written 2026-11-18. Builds on what exists, does not replace it:
`ai/emotion_engine.py` (one owner of feeling, with intensity),
`avatar/director.py` (one owner of the body: modes, beats, spacing),
`avatar/performance.py` (one owner of timing: voice + text + emotion matrix),
`avatar/avatar_3d.py` (gaze, eye-contact breaks, talk bob, listening nods,
`MOOD_POSTURE`), `ai/character_brain.py` (decisions).

## Where the body falls short today

| Gap | Evidence |
|---|---|
| Few real movements | Michelle has 13 clips for ~45 actions the app asks for; `bow`, `thank_you`, `talk`, `jump`, `bounce` all play `happy`; `stretch` plays `cheer`; `shrug`/`tilt_head`/`tease` play `shy` (`avatar_3d._ACTIONS`) |
| Silent hands while talking | `director.CONVERSING` has no flourishes; while speaking she only bobs her head per syllable (`TALK_BOB`) |
| Emotion reaches only the head | `MOOD_POSTURE` = head pitch, head tilt, clip tempo. Spine, shoulders, arms, stance don't change; a faint and a strong feeling look the same |
| No face on Michelle | No morph targets in her model (`expressions.EXPRESSION_MODELS = {"robot"}`), so no smile, no frown, no mouth shapes |
| Movement is clip-switching | Actions swap whole clips; no transitions in or out of walking, no reaction to being dropped or bumped |
| Nothing measures "alive" | No number says how varied, timely or in-sync her body is, so changes can't be judged |

## Phases

Each phase ends with a measurable check, tests, and one commit per task.

### E0. Measure liveliness (baseline first)
A script over a recorded session (journal + avatar action log) reporting:
distinct body actions per hour, share of time in plain idle, how often an
action fell back to an aliased clip, how many spoken lines had any body
movement, and the delay between a line's emotion and the body's change.
**Check:** numbers for one real session, kept as the baseline for E1-E6.

### E1. Emotion in the whole body (continuous, not a switch)
Extend `MOOD_POSTURE` into a posture layer on Michelle's spine, shoulders,
arms and stance, blended by the emotion engine's *intensity*: proud = chest
up, shoulders back; sad = spine curls, shoulders drop, arms close in;
nervous = arms in, small weight shifts; excited = bouncier tempo. Layered on
top of whatever clip is playing (idle, walk, talking), easing in and out
as the emotion rises and decays.
**Check:** render each mood at low and high intensity; E0's "emotion ->
body delay" falls to under 0.3 s.

### E2. A talking body (speech-driven gestures)
While she speaks, upper-body gestures land on the words: a beat at stressed
words / phrase starts (from `performance`'s word timing and the speech
envelope), open palms when explaining, a hand to her chest for "I", a
count on lists, a shrug on uncertainty. Arms only, blended over idle so the
legs stay planted. Emotion sets energy (bigger, faster when excited; small
when shy). She stops gesturing and turns to listen the moment you barge in.
**Check:** E0's "lines with body movement" goes from ~0% to >80%, with no
gesture within 1.5 s of the previous one (no flailing).

### E3. A full movement vocabulary from the sandbox
Every action the app asks for gets its own clip. Pipeline (all exists now):
source motion -> `nikki-sim` retarget -> physics check (imitation policy)
-> `export_motion.py` -> `import_sim_clip.py` -> real action in
`_ACTIONS`. Sources, in order of preference:
1. Clips already on disk (Clonex: jump, turns, walk-back, strafes)
2. Your own movements, recorded from the webcam (the recorder designed
   earlier: MediaPipe full-body pose -> clip)
3. Hand-built from her skeleton, like the sit clips
Also emotion *styles* of the same motion (a bouncy happy walk, a slow tired
walk) via a style term in the imitation reward.
**Check:** zero aliased actions for Michelle; E0's distinct actions per hour up.

### E4. Physical presence
Train reactions in the sandbox and bake them as clips: a landing that
absorbs the drop when you let go of her mid-air, a stumble-and-recover when
she is bumped by a window, start-walking and stop-walking transitions so
she doesn't snap between idle and walk. The app picks by impact speed.
(The app never runs physics itself; it plays the baked result.)
**Check:** drop / bump / start / stop each play a transition, not a cut.

### E5. A face for Michelle (decision needed)
Options: (a) add a small set of face shapes to her model in Blender (smile,
frown, surprise, blink, 5 mouth shapes for speech), the most expressive and
most work; (b) make the robot, which already has a face, the default;
(c) keep Michelle faceless and lean on E1/E2 body language, eyes via head
gaze only.
**Check:** depends on the choice; for (a), lip shapes follow the voice.

### E6. Her own will in her movement
The director already decides *what* she does; this makes her movement
carry intent: walking somewhere with purpose (pace and path from the goal),
looking where she's about to go, glancing back at you, settling into a
spot with a small adjustment, idle that varies with how long she's been
still (weight shifts, a stretch after a long sit, looking around).
**Check:** E0 "plain idle" share down; no identical idle loop for > 60 s.

## Order

E0 -> E1 -> E2 -> E3 -> E4 -> E6, with E5 decided before E2 (lip shapes
change what E2 does with the mouth). E1 and E2 are the biggest "she's
alive" gains for the least asset work; E3/E4 use the sandbox.

## Rules

- The app never imports MuJoCo or training code; sandbox results arrive as
  baked clips through `import_sim_clip.py`.
- New behaviour goes through the existing owners (emotion engine, director,
  performance), never a new side channel.
- Mixamo-derived clips stay local until the licence decision is made.

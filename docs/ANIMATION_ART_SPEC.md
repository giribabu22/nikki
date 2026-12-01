# Animation art spec: the five remaining Phase 12 gaps

Companion doc to [nikki/avatar/animation_registry.py](../nikki/avatar/animation_registry.py) and
[CHARACTER.md](CHARACTER.md)'s "Animation registry / audit" section. `run` and
`look_at_window` were closed with existing material (no new art); this
originally covered the five that were blocked on new frames: **sad,
thank_you, tease, apology, stretch**.

**Update: the procedural half of this spec is now implemented.** The
parameter curves below were written directly into `make_avatar.py` (rows
12-16, plus the `_draw_eye`/`_draw_arms` additions for wink/clasped/tear),
with real trigger sites wired in `ui_reactions.py`/`ui_speech.py`/
`ui_wander.py` -- see CHARACTER.md's "Animation registry / audit" section,
"Gap-fill, round 2," for the trigger summary. **The built-in hand-drawn
sheet still needs an artist** -- that part of this doc is still exactly the
spec to hand off; the rest is now historical record of what the procedural
implementation followed.

## Two art pipelines, both need updating

Nikki has two independent sprite sources that must both eventually cover a new
pose, or `sprites.py`'s clip constant resolves empty on whichever skin is
missing it (every call site already has an empty-clip fallback, so nothing
crashes -- it just silently doesn't show the new pose on that skin):

1. **Built-in hand-drawn sheet** ([nikki/assets/sprites](../nikki/assets/sprites),
   loaded by `sprites.py`) -- real illustrated PNGs, needs an actual artist.
   Currently **8 rows** (0-7), 51 populated cells, frame counts per row are
   uneven (row 0 = 6, rows 1/2/5 = 8, row 3 = 4, row 4 = 5, rows 6/7 = 6) --
   whoever illustrates a new row should match that lower, hand-drawn frame
   budget (4-8 frames), not the richer procedural counts below.
2. **Procedural generated skins** ([nikki/avatar/make_avatar.py](../nikki/avatar/make_avatar.py),
   milo/coco/pip) -- code-drawn "kawaii blob" characters via `QPainter`
   primitives, governed by `ROW_LAYOUT` and `_render_frame`'s per-row
   parameter curves. **This one is not actually blocked on a human artist** --
   it's parametric code, same shape as the existing `elif row == 8: # dance`
   branches. A future coding pass could implement the procedural side of this
   spec directly; the hand-drawn built-in sheet is the part that genuinely
   needs a person.

Both share: `FRAME_SIZE = (96, 104)` (`FRAME_W, FRAME_H` in `make_avatar.py`),
full untrimmed canvas per frame (no per-frame cropping -- see `sprites.py`'s
module docstring on why: cropping would make the character jitter between
poses), and a `manifest.json` listing `{row, file}` per frame, loaded via
`sprites._load_rows`.

## Shared implementation checklist (once art exists, for either pipeline)

For each new pose `X`:
1. Add the clip constant in `sprites.py` (`X = _ROWS.get(N, [])`, both the
   module-level init block and inside `set_skin()`), assigning it the next
   free row number (**12** for the first new procedural row, since 0-11 are
   taken; **8** for the first new built-in row, since it only goes to 7).
2. If procedural: add `N: <frame_count>` to `make_avatar.py`'s `ROW_LAYOUT`
   and an `elif row == N:` branch in `_render_frame` (see per-pose parameter
   notes below -- most reuse existing `eyes`/`mouth`/`arms` enum values from
   `_draw_character`/`_draw_arms`; a few need a new one, called out
   explicitly).
3. Add an `_ACTION_FRAME_MS["x"]` entry in `ui_animation.py` (a one-shot pose
   plays once then calls back, same pattern as `bow`/`sit_down` -- pick
   something in the 120-180ms range like the other gesture poses, not the
   90ms walk cadence).
4. Wire a real call site (see "Trigger" per pose below) that calls
   `self._set_action("x", sprites.X if sprites.X else <fallback>, on_done=...)`,
   same guarded pattern as `sprites.DANCE if sprites.DANCE else self._walk_clip()`.
5. Flip the entry in `nikki/avatar/animation_registry.py` from `NOT_IMPLEMENTED` to
   `IMPLEMENTED`, mechanism `"sprites.X"`, note pointing at the trigger site --
   `test_animation_registry.py::test_every_sprites_clip_referenced_by_an_implemented_entry_exists`
   will then hold it to actually existing.

---

## 1. `sad` (emotion)

**Open design question, resolve before drawing:** `moods.py`'s `MOODS` list
has `grumpy`/`nervous` but no `sad` -- the registry's own gap note ("closest
is grumpy") already flags this mismatch. Two options:
- **(a)** Add `sad` as a 13th resting mood (touches `mood_weighting.py`'s
  need→mood tuning, `moods.py`'s `BASE_CLIP`/`SIT_CHANCE`/`WALK_SPEED_PX`
  tables, `voice_delivery.py`'s per-mood speed/gain) -- a real behavior-model
  change, not just art.
- **(b)** Keep it a **one-shot gesture** (like `jump`/`surprised`), not a
  resting mood -- triggered by a specific negative event rather than becoming
  part of the ambient mood-drift system. Recommended: lower risk, and
  `emotion_rules.py` already has a precedent for a one-shot dip (`"ignored"`'s
  `sulk` animation, reusing `bow`).

**Trigger candidates** (pick one, or more than one): the existing `"ignored"`
reaction (currently `bow`+`SULK_LINES`) could use `sad` instead of `bow` once
it exists -- it's already the closest emotional match in the codebase, or a
repeated `game_loss` streak, or (if voice input ever detects it) the user
directly saying something like "I'm sad."

**Pose**: a droop, softer/slower than `bow`'s sink -- less compression, more
"shoulders down, eyes down."

**Procedural params** (proposed row 12, 8 frames, `t = col / 7`):
```
dy = 3.0 * prog                # settles down and stays, not a bounce-back
h *= 1.0 - 0.12 * prog          # slight compression, less than bow's 0.30
eyes = "half"                  # existing
mouth = "frown"                # existing
arms = "sulk"                  # existing (hanging at sides)
ear_tilt = 0.35 * prog          # drooping, less extreme than bow's 0.45
```
One genuinely **new** visual element: a single teardrop (small elongated
blue-grey oval, `QColor(120,170,220,200)`-ish, under one eye, appearing from
~col 3 onward) -- nothing in `_draw_character` draws this today; it's the one
piece of real new code (~6 lines) needed even on the procedural side.

**Built-in sheet**: 4-6 frames, same shape -- lowered head/shoulders, a
downturned mouth, optionally a single tear. Reuse the existing color palette
(no outlines, flat shading, big eyes) -- see `sprites.py`'s docstring and the
existing `assets/sprites/` frames for reference.

---

## 2. `thank_you` (social)

**Trigger**: `emotion_rules.py`'s existing `"praise"` rule (currently
`mood_bias={"proud": 0.12, "happy": 0.06}`, no gesture) -- the cleanest hook,
already fires on the right event, just needs a gesture added alongside the
mood bias. `commands.py`'s praise-handling call site would need to also call
`self._set_action("thank_you", ...)` the same way `_execute_reaction` triggers
`"jump"`/`"dance"` today.

**Pose**: a small grateful nod/bow, hands drawn together at chest height --
distinct from the full `bow` (that's reserved for the farewell/menu-forced
pose) and from `wave` (that's specifically the greeting/farewell gesture).

**Procedural params** (proposed row 13, 6 frames, `t = col / 5`):
```
dy = 2.0 * sin(pi * t)          # a small dip-and-return nod, not a hold
eyes = "happy"                  # existing (closed happy arc)
mouth = "smile"                 # existing
arms = "clasped"                # NEW enum value -- both arms angled inward,
                                 # meeting low at the chest instead of "up"/
                                 # "down"/"sulk"/"wave"; add a case to
                                 # _draw_arms mirroring the existing angle-pair
                                 # pattern (e.g. angles -100/100 instead of
                                 # -140/140 for "down")
```
Optional flourish, reusing the existing `zzz`-particle pattern's shape (small
polyline shapes floating up): a tiny heart or sparkle above the head on the
peak frames, same "procedural, not new art" spirit as the confetti overlay in
`ui_animation.py`.

**Built-in sheet**: 4-6 frames -- small forward nod, hands together, warm
smile.

---

## 3. `tease` (social)

**Trigger**: this is Nikki teasing the user (playfully), not the "user teased
Nikki" `DRAG_ANNOYED_LINES` path (already speech-only and unrelated) --
natural fit is `signature_behaviors.py`'s mischievous-trait-weighted moments,
or a light dig after winning a game against the user. No existing event
publishes this cleanly today; would need a new one-shot call site, likely
personality-gated (`traits().get("mischievous", 0.0)`).

**Pose**: a playful wink + head tilt -- confident, not apologetic.

**Procedural params** (proposed row 14, 6 frames, `t = col / 5`):
```
lean = 3.0 * sin(pi * t)        # existing param, a playful head-tilt sweep
eyes = "wink"                   # NEW enum value -- one eye open ("open"
                                 # shape), the other closed ("blink" shape);
                                 # _draw_character's eye block currently
                                 # always draws both eyes identically, so
                                 # this needs an asymmetric branch
mouth = "smile"                 # existing (or a new "smirk" -- a shorter,
                                 # off-center arc -- if a full smile reads
                                 # too warm/sincere for "tease")
arms = "down"                   # existing; a new "hips" (hands-on-hips,
                                 # confident) is a nice-to-have, not required
```

**Built-in sheet**: 4-6 frames -- one eye closed, head tilted, a knowing
half-smile.

---

## 4. `apology` (social)

**This is a behavior gap, not just an art gap** -- `grep`ing the codebase for
"apolog" turns up nothing except the registry's own gap note. There is no
event, no trigger, no line pool for this today (unlike `thank_you`/`tease`,
which at least have a plausible existing event to hang off of). Before
drawing anything, decide *when* Nikki would apologize -- candidates: after a
`"teased"`-driven grumpy stretch resolves back to a calmer mood (an implicit
"sorry I was short with you" beat), after a long `muted`/focus-mode session
ends, or a new explicit line pool paired with an as-yet-nonexistent trigger.
This needs a small design decision alongside the art, not just frames.

**Pose**: closest existing analog is `bow` (the sink-and-compress motion)
combined with `sad`'s facial cues (from spec #1 above) -- softer and slower
than a bow, sadder-eyed.

**Procedural params** (proposed row 15, 8 frames, `t = col / 7`):
```
dy = 6.0 * prog                 # sink, less than bow's 8.0+10*prog
h *= 1.0 - 0.20 * prog          # compression, between sad's 0.12 and bow's 0.30
eyes = "half"                   # existing
mouth = "frown"                 # existing
arms = "sulk"                   # existing
ear_tilt = 0.35 * prog           # drooping
feet = "tucked" if prog > 0.6 else "auto"  # same rule bow uses
```
Essentially a parameter blend of `bow` (row 7) and the proposed `sad` (row
12) -- deliberately reuses only existing enum values, no new visual element
needed beyond what `sad` already introduces (the teardrop is optional here,
arguably overkill for an apology vs. a sadness beat).

**Built-in sheet**: 4-6 frames -- a soft bow, downturned face, hands together
low (not chest-height like `thank_you` -- lower, more contrite).

---

## 5. `stretch` (physical)

Lowest priority of the five -- currently text/audio-only
(`ui_speech.py`'s `_IDLE_ANTICS`, `"*stretches* Ahh, that's better."`), and
unlike the other four, a **code-only interim exists without any new art**: a
transient squash/stretch `painter.scale(sx, sy)` pulse layered on top of
whatever pose is already showing (same pattern as `_bounce_offset`'s damped
sine hop, or the tilt transform used for falling/playing-dead), timed to the
existing `_IDLE_ANTICS` line. That's a real option if a "stretch" pose is
wanted sooner than new art allows, and was flagged as such during the earlier
gap audit -- listed here for completeness of the full spec, not because it's
as blocked as the other four.

**Pose** (if/when done as real frames instead of a transform): reach up, back
arch, a satisfied stretch -- peak-and-release, not a hold.

**Procedural params** (proposed row 16, 8 frames, `t = col / 7`, peak at
`t=0.5`):
```
stretch = sin(pi * t)           # 0 -> 1 -> 0, one clean peak
w *= 1.0 - 0.15 * stretch        # narrows slightly as it reaches up
h *= 1.0 + 0.20 * stretch        # elongates at the peak
dy = -4.0 * stretch              # rises with the reach
arms = "up"                      # existing
eyes = "half"                    # existing (or "open" at the very peak)
mouth = "o"                      # existing -- reads as a yawn at the peak
```
This one is almost entirely existing enum values -- the cheapest of the five
to implement on the procedural side once someone decides it's worth a real
frame instead of the transform shortcut.

**Built-in sheet**: 4-6 frames -- arms up, back arched, eyes closed or
half-lidded, mouth open (yawn).

---

## Summary table

| pose | new mood/behavior needed? | new draw-param enum needed? | built-in frames | procedural frames/row |
|---|---|---|---|---|
| sad | trigger decision (event vs. mood) | teardrop element (new) | 4-6 | 8 / row 12 |
| thank_you | none -- hangs off existing `praise` | `arms="clasped"` (new) | 4-6 | 6 / row 13 |
| tease | new trigger (mischievous-gated) | `eyes="wink"` (new) | 4-6 | 6 / row 14 |
| apology | **new trigger + line pool** (behavior gap, not just art) | none beyond sad's teardrop (optional) | 4-6 | 8 / row 15 |
| stretch | none | none | 4-6 | 8 / row 16 |

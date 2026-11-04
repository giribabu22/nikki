# Nikki — Character Reference

Who Nikki is and how her behavior actually works, read directly from the
current code (not from README/ROADMAP, which lag behind it). Every section
names the file that owns that piece of behavior.

## Core identity

Nikki is a small, always-on-top desktop companion, not a chat window with a
mascot attached. She only opens her microphone when tapped — there is no
always-listening loop — and she communicates her internal state (listening,
thinking, reacting) through her own body language instead of generic UI
elements like a recording indicator or a spinner.

## Character identity — fixed, not rolled ([nikki/ai/character.py](../nikki/ai/character.py))

Character 2.0 Phase 1. Distinct from Personality below (which *is* rolled
per install): identity is the handful of things that stay the same for
every Nikki, everywhere -- name, core values, likes/dislikes, quirks,
signature-line pools for greeting/goodbye/thinking/surprise/curiosity,
favorite behaviors, social style, and boundaries. Not yet consumed by any
decision logic (that starts with the Character Brain, Phase 4) -- for now
it's the stable reference layer other phases build on, plus a read-only
entry in the debug panel (see below).

## Emotional cause and effect ([nikki/ai/emotion_rules.py](../nikki/ai/emotion_rules.py), [nikki/ai/emotional_events.py](../nikki/ai/emotional_events.py))

Character 2.0 Phase 2. needs.py and affection.py already give interaction
events (tap/praise/game_win/teased/ignored/...) a need_delta and/or
affection_delta, applied directly at their existing call sites -- untouched
here. What was missing was a direct event -> *mood* edge: mood otherwise
only drifted from a periodic weighted pick over hour + needs + a few ambient
sensor events (music/notification/battery_low). `emotion_rules.EMOTION_RULES`
declares a small mood_bias (plus a behavior_bias hint and an explain string,
for the future Character Brain and today's debug panel) for ~13 events
spanning positive (tap, praise, game_win, welcomed_back, music), negative
(teased, ignored, game_loss, battery_low), and neutral/contextual (app
focus, going idle, a meeting starting, weather changing). `emotional_events.
EmotionalEventTracker` subscribes to those events on the bus, cooldown-gates
repeats, and exposes a decaying `bias_weights()` that mood_weighting.
assemble_weights() folds in (its new, optional `extra_bias` parameter) --
so a genuinely recent cause can tilt the very next mood pick, and every
accepted event is logged (nikki/debug_log.py) so "why is she happy/grumpy
right now" is always traceable to a recent event or ordinary drift, never a
coin flip.

## The unified emotion pipeline ([nikki/ai/emotion_engine.py](../nikki/ai/emotion_engine.py), [nikki/ai/social_cues.py](../nikki/ai/social_cues.py), [nikki/ui/ui_emotion.py](../nikki/ui/ui_emotion.py))

The bias above only tilts the *next* drift pick, minutes later, so on its own
praise was spoken "proud" by a body still showing the previous mood. Mood also
had five writers (startup, drift, activity, the LLM's emotion tag, the menu),
each assigning `Bubble.mood` and `NikkiState.mood` by hand. Now every action
runs through one path:

```text
user action / system event
  -> recognition      bus event, or social_cues.classify(utterance) in commands.handle
  -> context          EmotionContext: hour, affection tier, last absence, traits, activity
  -> emotion update   EmotionEngine.feel() -- the one source of truth
  -> "emotion_update" on the bus (BrowserWorker._on_emotion_changed)
  -> behaviour        character_brain.decide_emotional_response (gesture + tier)
  -> avatar           ui_emotion._play_gesture; pose/glow/face/walk speed read Bubble.mood
  -> voice            replies voiced in state.mood (the LLM stream's fallback emotion)
```

**One source of truth.** `NikkiState.emotion` owns the mood. `NikkiState.mood`
and `Bubble.mood` are read-through properties, so nothing else stores a copy.
Drift and activity set the **baseline**; a caused **reaction** (`EmotionRule.
reaction/intensity/hold_s`) sits on top of it, decays over its hold, settles
through a softer mood (`SETTLE`: grumpy→content, shocked→curious, excited/
proud→happy), then returns to the baseline. A weaker reaction can't replace a
stronger live one (`_PREEMPT_RATIO`), and the same mood again refreshes it.
A cue too weak to change the feeling is still announced as `acknowledged`,
so she waves at a hello while staying excited about a win. The LLM's
reply-tone tag counts at 0.8×, so it never stomps what the user's own words
caused.

**Context, not fixed reactions** (`_contextualize`): a hello after an hour
away is excited; teasing from a friend is banter (playful) until it repeats
within five minutes; "good night" outside bedtime is a goodbye (content plus
a wave); affection tier scales warm reactions, `shy` dampens social ones, and
`competitive` amplifies wins. Everything is read from the existing stores
(affection, availability, personality, daily_life). There is no new memory.

**Social cues** (`social_cues.py`): greeting, thanks, praise, teasing, asking
for help, finishing something, good night and goodbye. They're classified
synchronously before dispatch, so the reply, face and body start from the
same feeling. The cue names are the `user_*` rules, distinct from the bus's
`praise`/`teased`, so needs/affection deltas are never applied twice.

**Behaviour** (`EMOTIONAL_BEHAVIOURS`, keyed by cause, optionally narrowed by
mood):

| Cause | Feeling | Gesture | Tier |
|---|---|---|---|
| hello | happy (excited after a long absence) | wave; friends also get a hop | conversation |
| praise | proud | celebrate or hop | conversation |
| thanks | grateful | thank-you clip | conversation |
| tease | playful / grumpy | wink / huff (turns her back) | conversation |
| asks for help, interrupts | curious | stop and face you | conversation |
| finished something, build passed | proud | celebrate (confetti) | conversation / ambient |
| good night at bedtime | sleepy | yawn, then sleep until you're back | conversation |
| waving the cursor around her (`cursor_play.py`) | playful | chase | attention |
| left alone a long while | low grumpy | look toward you (plus the sulk) | ambient |

Gestures never change `Bubble.status`, so one landing mid-reply can't end the
conversation tier. A decorative one isn't repeated within 45 s, and the tier
gate means a celebration in progress isn't interrupted.

**Signature behaviours**: she stretches on waking (from a nap, after good
night, or tapped awake), hops when you return, yawns before sleeping, and,
while you're idle, wakes now and then to look for you. That check backs off
from 15 to 30 to 60 minutes and stops after three unanswered checks
(`decide_check_on_user`).

**Interruption is turn-level** (`tts._interrupted`): a tap, or talking over
her, drops the rest of a streamed reply, not just the current sentence. A tap
while the next sentence is still synthesizing also counts (`tts.is_busy()`).
The worker publishes `user_interrupted` (she stops and faces you), queues a
listen for a voice interrupt, and clears the flag at each job boundary.

**Avatar sync fixes**: the OS-idle nap pose no longer gets replaced by the
mood pose on the next tick; she's never in the sleep pose while speaking; and
the mouth opens and closes with the words (`performance.mouth_open`, on the
same estimated word clock as the bubble text).

**Priority** maps the brief's seven levels onto the existing tiers in
[state_machine.py](../nikki/core/state_machine.py): safety/system alerts
bypass the gates (guard alert, quit, meeting quiet mode); active interaction
is ATTENTION; conversation is CONVERSATION; scripted flourishes are REACTING;
activity and routine are IDLE/AMBIENT. Feelings always update. Only the
*gesture* waits for the tier.

**Conversation and memory know why**: the AI's context says what she feels
*and why* (`Nikki's mood: proud (strongly) -- why: the user complimented
her`, from `llm._mood_cause`). Her own reply's tone is never reported as a
cause. Fresh reactions go in the session journal as `feeling` entries; the
day summary lists them, and the evening recap adds one line for the warmest
cause of the day ("I was really proud of you for getting things done") and
never recaps the bad bits.

**Debugging**: every transition logs to `debug_log`, and the HUD's `Feeling:`
line shows the live reaction: its strength, time left and why. `emotion` entries are
reaction, suppressed, baseline or decay, each with a reason; `behaviour`
entries record which gesture was chosen and why. The HUD's Decision/Reason
lines show the latest. Tests: `tests/test_emotion_engine.py` (units) and
`tests/test_unified_behaviour.py` (end-to-end flows).

## Character Brain — the decision pipeline ([nikki/ai/character_brain.py](../nikki/ai/character_brain.py))

Character 2.0 Phase 4. The central place "should Nikki react, to what, how
strongly, and should she speak" gets decided, instead of that logic being
scattered across ui_reactions.py's individual handlers as ad hoc `if`
chains. Strict split: the Brain returns a `BehaviorDecision` (intent only --
action/intensity/speech_required/target/priority/reason); it never touches
sprites, animation, or TTS. The caller still executes the decision through
the existing, already-tested systems (reactions.py's line pools,
_set_action, _say_ambient) -- "Brain decides, existing systems execute."

Two decisions go through it. `decide_next` (M2) decides everything Nikki
says unprompted beyond in-the-moment reactions -- see "The agenda" below.
The first was `decide_app_focus` (the
plan's smallest vertical slice -- a newly-focused app becomes a comment),
replacing `_on_app_focused`'s inline cooldown/gate logic with a 10-step
named pipeline (state priority -> user availability -> cooldown ->
emotional state -> relationship -> current goal [no-op until Phase 3] ->
select behavior -> speech appropriateness), each step traceable to exactly
one rejection reason instead of one combined condition. The other reactions
(proximity, music, drag, ...) deliberately stay on reactions.py's
declarative table for now -- migrating a dozen already-tested paths at once
is exactly the regression risk Phase 0 exists to catch; more `decide_*`
functions land as later phases identify the ad hoc logic they replace.

## Behavior Director — one engine for her body ([nikki/avatar/director.py](../nikki/avatar/director.py), [nikki/ui/ui_director.py](../nikki/ui/ui_director.py))

Her body used to be set from ~70 call sites (wander, the reaction table,
emotion gestures, idle quips, fidgets, hand play), each with its own dice
and its own copy of "is a gesture OK now?" -- none knew what the others had
just done, so her actions read as random and unconnected. The Director is
the one picture of what she's doing that all of them now answer to:

```text
pet state every tick (status, voice, held?, walking?, sitting?, focus, daily-life goal, mood)
  -> mode          talking with you > in your hands > in the middle of a moment > napping
                   > paying attention to you > quiet while you focus > playing > exploring
                   > resting > hanging out       (first that holds wins)
  -> profile       which flourishes fit, fidget pace + kinds, may wander?, may quip?, faces you?
  -> every flourish asks _admit_beat(beat, reactive=...) -- one shared memory of beats
```

- **Reactive** beats answer something that just happened (praise, a game
  ending, a reaction-table event, the gesture a spoken line carries) and
  always play; they're recorded so ambient ones give them room.
- **Ambient** beats (fidgets, the flourish after an idle remark, ambient-tier
  emotion gestures) must fit the mode, wait out a newly entered mode
  (`SETTLE_S`), keep `BEAT_GAP_S` from any other beat, and not repeat within
  `REPEAT_S`.
- **Fidgets** come from the mode (a resting Nikki glances now and then, a
  playful one hops), leaned by mood and personality, never the same twice
  running -- `_maybe_fidget` polls every second and the Director decides.
- **Human touches**: after you talk to her or put her down she stays
  *attentive* for `ATTENTIVE_S` -- facing you, not wandering off -- before
  going back to her day; arriving somewhere, she looks over at you first;
  "do a trick" picks the one she's done least lately.

The mode shows in the debug HUD (with her last few beats, `!` = reactive)
and the tray tooltip, and is published as `behavior_mode`. In 3D, actions
crossfade instead of snapping (`scripts/blend_3d_models.py`, BlendTrees) and
a glance turns her whole body.

**Body language (3D, [nikki/avatar/avatar_3d.py](../nikki/avatar/avatar_3d.py)).**
Each model has a look pivot at the head joint, so her head moves on top of
whatever clip plays. Each mode names where she looks (`ModeProfile.look`):
eye contact while you talk or hold her and for the attentive moment after --
with a brief glance aside every few seconds, since unbroken staring reads as
uncanny -- your pointer while playing, the pointer when it's near her while
resting or hanging out, the clip's own head while walking. Thinking, she
looks up and away, then back. Listening, she nods when you pause after
talking (mic level, `audio_level.py`). Speaking, her head lifts a little with
each syllable (`performance.mouth_open`). Her mood sets her posture and pace
(`MOOD_POSTURE`: sleepy droops and slows, excited lifts her chin and speeds
up, curious tilts her head) and tints her glow. She turns to you while a line
is still being generated, so she's looking at you before the first word.

**Sitting and standing happen once.** The 3D clips play once where they
should (`ENDINGS` in `scripts/blend_3d_models.py` -- the robot used to sit
down every 0.4 s and wave forever; the anime Nikki's SitDown stood her back
up). A sit lasts 1-2.5 minutes with one stand-up time (settling back in moves
it, never stacks timers), she doesn't casually sit again for 4 minutes after
getting up, and while seated a small gesture is a nod instead of standing up
for it (`_STANDING_BEATS`, ui_director.py) -- big moments still get her up.

**Manners.** Unprompted remarks (agenda lines, idle quips) wait for a lull
in your typing (`TYPING_PAUSE_S`; urgent ones like your reminders don't).
Routine notices like the full battery wait until she hasn't spoken for a
while instead of landing on the end of a reply. Talked to while muted, she
says once that she's on mute instead of seeming to ignore you. When her AI
brain can't be reached she says so, rather than "I'm still learning that
one". Stage directions ("*stretches*") are acted, not read aloud.

## Daily life / autonomous goals ([nikki/ai/goals.py](../nikki/ai/goals.py), [nikki/ai/daily_life.py](../nikki/ai/daily_life.py))

Character 2.0 Phase 3. A small registry of possible autonomous goals --
EXPLORE, OBSERVE, REST, NAP, PLAY, GET_ATTENTION, STAY_NEAR_USER,
PEEK_AT_WINDOW, DANCE, WANDER (the plan's own list) -- each with an
eligibility condition over signals that already exist (needs, mood, focus
mode/environment, affection/relationship, and needs.py's own idle-tick
counter as "time since any interaction"), a priority used as a selection
weight, a duration, and a cooldown. `DailyLifeScheduler` re-evaluates on the
*existing* 60s background tick (no new timer), and a goal holds for at
least its own picked duration before the next tick can replace it, so it
doesn't flip every minute.

Not a rewrite of the wander system: every goal gets its behavioral
consequence by reusing already-tested behavior, not new movement code,
under the same guard `_on_long_session` already uses. `current_goal` is
still exposed as `NikkiState.daily_life.current_goal` for the Character
Brain (`decide_app_focus` skips app commentary during REST/NAP) and the
debug panel to read. GET_ATTENTION and STAY_NEAR_USER walk toward/shadow
the cursor and PLAY chases it (all `WanderMixin._try_start_follow`, the
latter two pinning its usual weighted follow/chase/run_away roll instead
of leaving it to chance); SUPPORT_FOCUS (M2, the first goal about the
*user*) applies after 25 minutes of coding, wins outright (a "dominant"
goal, not one weighted option), sits her down like REST, and makes the
brain hold everything below reminder urgency; DANCE plays the same flourish the music
reaction does; REST sits in place and NAP plays the sleepy pose (the same
sit-down and OS-idle-nap animations the wander system and `_on_idle_state`
already use); EXPLORE and OBSERVE nudge the very next wander target
toward curiosity-flavored picks -- monitor jump/icon peek for EXPLORE,
window peek/sit for OBSERVE -- via a one-shot bias flag
(`WanderMixin._pending_goal_bias`) consumed by `_begin_walk_to_new_target`,
then kick off that wander immediately instead of waiting for the passive
timer; PEEK_AT_WINDOW (Phase 9) occasionally says a curiosity line. Only
WANDER stays signal-only -- it's the fallback goal the passive wander
cycle already runs by default, so there's nothing to add.

**Her day, and living an activity.** The one-shot kick alone left her
reading as random: "naps", then 20s later the wander loop's own dice sent
her chasing the cursor. Now each goal also has a `GoalStyle`
(`goals.STYLES`) that the wander loop reads on every decision for as long
as the goal holds: the mood it brings (NAP sleepy, PLAY playful, EXPLORE
curious, STAY_NEAR_USER happy...), whether she stays put (REST, NAP,
SUPPORT_FOCUS, DANCE -- sitting stays sitting), where walks head (explore/
observe targets, or near the cursor), how much she plays with the cursor
and how long she pauses. And `goals.RHYTHM` weights the pick by time of
day: mornings explore, midday plays (with a 2-4pm lull toward resting),
evenings stay near you, nights doze. Moods hold too:
`mood_weighting.drift_mood` keeps an ordinary mood 60% of drift ticks and
never picks grumpy/nervous/shocked/proud/grateful (`CAUSED_MOODS`) without
an event or need pushing it; an activity's own mood overrides drift while
it lasts.

## The agenda: one decision for everything unprompted ([nikki/ai/agenda.py](../nikki/ai/agenda.py), [nikki/ui/ui_agenda.py](../nikki/ui/ui_agenda.py))

M2 of [NIKKI_MASTER_PLAN.md](NIKKI_MASTER_PLAN.md). Proactive features no
longer speak the instant their timer fires. Reminders, the morning briefing
and evening recap, the break offer, the long-session nudge, habit and
routine lines, milestones, and the post-meeting check-in each *propose* a
line: its urgency, how long it stays worth saying, whether you need to be
there, and the question it should open when it's finally said.

At each beat (a new proposal, the 60s tick, a lock/unlock, going idle or
coming back, a conversation finishing) `character_brain.decide_next` says
at most one thing and gives each held line a named reason the debug HUD
shows:
`busy`, `away`, `idle`, `meeting`, `fullscreen`, `muted`, `user_focused`,
`spacing`, `question_pending`, `user_working`, `chatter_gap`, `scheduled`,
`waiting_for_return`, `next_beat`.

- **Defer, don't drop.** A locked screen holds everything. Input-idle holds
  all but reminders, since you may be reading at the desk. Meetings and
  fullscreen games hold everything. Low-value lines expire on their own.
- **Merge.** Reminders that fell due together become one sentence: "While
  you were away, you had reminders: stretch, and drink water." It says
  "Earlier" instead if they waited out a meeting rather than an absence.
- **One thing at a time.** Lines are at least 20 seconds apart, chatter
  keeps the ambient gap (scaled by the Quiet/Balanced/Playful/Very Social
  preset), and a second question waits until the first is answered.
- **Mute and focus mode** hold everything except your own reminders.

In-the-moment reactions (a drag, a nice song, the app you just focused)
stay on the immediate ambient path, which shares the gap with the agenda
and is silent during meetings.

**Meetings** now have an end: the worker tracks the scheduled meeting in
progress, its window closing publishes `meeting_ended`, the quiet mode it
switched on goes off again, and Nikki asks how it went (the answer goes to
episodic memory).

## Relationship milestones ([nikki/ai/relationship_memory.py](../nikki/ai/relationship_memory.py))

Character 2.0 Phase 5. Complements the relationship score/tier below with a
persisted, one-time-only record of the plan's own milestone list --
first_meeting, first_game, first_win, first_long_conversation,
first_compliment, first_nickname, first_shared_routine -- each fired at
most once, ever, wired to the events that already exist on the bus (tap,
game_win/game_loss, praise, habit_detected) plus two direct call sites
(the nickname actually being spoken; a conversation-cycle counter, since
nothing tracks a single conversation's *duration* -- first_long_
conversation is documented as counting the 5th conversation instead).
Reaching one publishes `milestone_reached`, which ui_reactions.py's
_on_milestone_reached speaks through the same idle-gated ambient-speech
path everything else uses. affection.py also gained a declarative
`RELATIONSHIP_STYLE`/`style_for()` reference table (formality, how often
she teases *you*, whether personal callbacks are in-bounds, celebration
intensity per tier) -- documented now, not yet consumed by any dialogue
logic, same seam nikki/character.py's identity used in Phase 1.

## Memory 2.0 — semantic + episodic ([nikki/ai/semantic_memory.py](../nikki/ai/semantic_memory.py), [nikki/ai/episodic_memory.py](../nikki/ai/episodic_memory.py), [nikki/ai/memory_record.py](../nikki/ai/memory_record.py))

Character 2.0 Phase 6. The plan's four memory categories: habit memory
(nikki/memory.py, already built) and relationship memory (nikki/
relationship_memory.py, Phase 5) already covered two of them in everything
but name; this phase adds the other two, sharing one safeguard dataclass
(`MemoryRecord`: source, confidence, importance, created_at, last_used_at)
so both stores enforce the plan's "avoid storing every event forever" rule
the same way.

**Semantic** -- facts explicitly told to Nikki ("remember that I like
pizza" -> predicate "likes", value "pizza"); an unrecognized verb still
gets stored as a generic "note" fact rather than silently dropped. Voice:
"remember that I ...", "what do you remember about me", "forget what you
know about me". Retention is usage-based (`prune_stale`): a fact goes
stale once nobody's asked about it in ~6 months *and* its importance is
below the keep floor.

Gap-fill: facts were explicit-only until now -- `extract_passive_facts`
widens this to ordinary conversation ("my name is Alex", "I work at
Google") via a small, deliberately narrow regex pattern set (name/job/
location/pet only, no open-ended "I'm X" pattern, since that shape is
dominated by transient mood statements like "I'm so tired" rather than
facts). A missed fact is harmless; a false positive is the failure mode
worth avoiding, so precision was chosen over recall. Runs on every
utterance in `commands.handle()` as a silent side effect -- never speaks,
never affects command dispatch -- and stores under `source="inferred"`
(vs. the explicit path's `source="voice"`) so the two stay distinguishable.
Off by default behind `NIKKI_PASSIVE_MEMORY` (same opt-in pattern as
`NIKKI_APP_AWARENESS`/`NIKKI_PRESENCE_SCAN`): silently learning facts the
user never explicitly asked to be remembered is more privacy-sensitive
than the explicit command, so it stays opt-in rather than on by default.

**Privacy (Section 21) gap-fill** -- "forget what you know about me" was
the only deletion control; the plan's other four are now wired to the
specific store each phrase actually names, not a single "everything"
switch: "forget this" (`SemanticMemoryStore.forget_last`, undoes just the
most recently added fact), "forget today's memories"
(`EpisodicMemoryStore.forget_today`, a calendar-day boundary, distinct
from `entries_since`'s rolling window), "clear relationship history"
(`RelationshipMemory.forget_all`, milestones only -- deliberately leaves
`affection.py`'s continuous score untouched, since that's a separate
concept this store only ever complements), "clear habit history"
(`MemoryStore.forget_all`, clears promoted habits AND truncates the raw
event log, since leaving the log intact would just let the next `analyze()`
re-promote the same habits), and "clear all Nikki memory" (all four at
once).

**Episodic** -- short, auto-captured specific events: game wins/losses
(named since M1 -- "played trivia and won"), Interview Buddy sessions with
their score, and relationship milestones (subscribed to the
game_win/game_loss/interview_ended/milestone_reached bus events).
`recent_summary()` keeps games as counts ("we played 3 games, you won 2")
so a busy day stays one sentence, and lists each interview. Voice: "what
have we done recently". Retention is age-based (`prune_old`, ~90 days)
with a higher importance floor for milestone episodes.

Both stores' pruning runs on the existing 60s tick (BrowserWorker's
`_background_tick`, alongside habit analysis) -- no new timer.

## Session journal and open questions ([nikki/ai/session_journal.py](../nikki/ai/session_journal.py), [nikki/ai/threads.py](../nikki/ai/threads.py))

M1 of [NIKKI_MASTER_PLAN.md](NIKKI_MASTER_PLAN.md): one session instead of
disconnected exchanges.

**Everything she says is recorded at the voice layer.** `tts.say` notifies
a said-listener for every line -- command replies, ambient remarks,
reminders, companion modules that speak for themselves -- and
`NikkiState.record_spoken` adds it to the conversation history (sentences
spoken back to back merge into one turn) and publishes `nikki_said`. So a
follow-up to an ambient remark has something to refer to.

**The journal** is the session's timeline: `user_said` / `nikki_said`, what
she did (`action_done`, tagged on lasting-effect actions such as reminders,
apps, music, modes and memory), and the context around it (app focus,
screen lock and idle, meetings, goals, gold alerts, reminders, questions).
Fed from the bus through one declarative table; short summaries only;
one JSONL file per day in `data/journal/`, kept 14 days, covered by
"forget today" and "clear all Nikki memory".

**Open questions (threads).** When she asks something, the next tap is the
answer: "Weather where?" (skipped when she knows where you live), the break
nudge's yes/no, the morning briefing's "What are we starting with?", and
every reminder's "done" or "later" / "in 20 minutes". An utterance that
isn't an answer closes the question and runs as a normal request; a bare
"never mind" drops it; a stale question expires on its own. While a
question is open, or within 90 seconds of the last exchange, a tap skips
the greeting -- she doesn't say hello again mid-conversation.

## Micro behaviors ([nikki/avatar/micro_behaviors.py](../nikki/avatar/micro_behaviors.py))

**Superseded by the Behavior Director** (below): `_maybe_fidget` now asks
`director.fidget_due`, which picks from the current mode's fidgets with the
same mood/trait leaning. The registry is kept (and tested) but no longer
called. What follows is how it worked.

Character 2.0 Phase 7. A small registry of brief idle flourishes -- GLANCE
(the existing "turn" clip), HOP (the same bounce flourish reactions.py's
click/petted entries already use), LOOK_AROUND (a slower double-glance,
still just the turn clip) -- each weighted by mood and personality trait
(the same boost/reduce shape personality.py's own knob multipliers use),
with an independent per-behavior cooldown. Wired into the existing fidget
timer (ui_speech.py's `_maybe_fidget`, a 12-30s tic between the much longer
quip/wander timers): instead of always playing the same glance, it now
picks among these, so idle Nikki reads as varied without becoming chaotic
-- zero new art, only the selection logic is new. blink and cursor-tracking
already exist as independent mechanisms and don't go through this picker;
most of the plan's other example names (stretch, yawn, scratch_head, peek,
hide, ...) would need new art or a riskier change to the wander/sit system
and are left for a later expansion of this same registry.

## Social awareness / interaction policy ([nikki/ai/social_awareness.py](../nikki/ai/social_awareness.py))

Character 2.0 Phase 8. Maps context.py's existing focus_mode (fullscreen/
music/video/coding/normal, unchanged) plus hour-of-day and OS-idle state
onto the plan's richer activity vocabulary (WORKING, GAMING, WATCHING,
MEETING, MUSIC, LATE_NIGHT, FOCUSED, AWAY, ...) -- honestly: several of the
plan's example categories (READING vs BROWSING vs WORKING, GAMING vs a
fullscreen video) aren't distinguishable with this app's actual sensors, so
those collapse onto the best available bucket rather than faking precision.
Each category maps to one of four interaction tiers -- QUIET (meeting/
fullscreen, no ambient chatter at all), SUPPRESSED (working/coding, rare
interruptions), SUBTLE (music/late-night/normal use), ENGAGED (idle/away,
"allow more interaction") -- replacing the old fixed `("fullscreen",
"coding")` tuples scattered across ui_speech.py's idle-quip/fidget timers
with one tested, documented policy. The idle-quip interval itself now
scales by tier too (shorter while ENGAGED, longer while SUPPRESSED) --
Nikki gets literally chattier when you're available and quieter when
you're not. Also backs off nikki/memory.py's habit-line and nikki/
routine.py's wake/sleep-quip reactions, both pure flavor. Deliberately
*not* wired into the once-a-day morning briefing/evening recap
(nikki/daily.py) -- those mark themselves "already announced today" the
instant they're due, so a stricter gate risks silently losing a whole day's
briefing.

## Signature behaviors ([nikki/avatar/signature_behaviors.py](../nikki/avatar/signature_behaviors.py))

Character 2.0 Phase 9. Draws from nikki/character.py's `signature_phrases`
(defined in Phase 1, unconsumed until now) to occasionally -- a
personality-weighted chance, talkative/curious/mischievous pets leaning in
more -- color four existing moments with one of Nikki's own signature
lines instead of their usual pool: the tap-flow greeting (ui.py, only when
there's no nickname to use), the farewell on quit (ui_menu.py), the
PEEK_AT_WINDOW autonomous goal (Phase 3, previously signal-only), and
guard mode's alert (`_on_guard_alert`, gap-fill: the one surprise-shaped
moment that didn't already have its own tested pool -- double_click/
window_moved/quick_draw_hit/fell all do, which is why "surprise" had no
call site until now). Guard alert's own text is a security-relevant
message, not idle flavor, so the signature line is always a *prefix*
("Whoa! Guard alert -- someone's here!"), never a replacement -- every
other call site keeps its original line pool as the fallback the same
way. `thinking` still has no call site, deliberately: the only place it
could plausibly go (before an LLM reply) is a synchronous `tts.say`, which
would add its own playback time in front of the real answer rather than
just visual flavor, and there's no way to know in advance whether a given
LLM call will be fast enough for that to feel natural -- the visual
thought-bubble/sparkles (ui_animation.py) own that state instead.

## Voice delivery ([nikki/interaction/voice_delivery.py](../nikki/interaction/voice_delivery.py))

Character 2.0 Phase 10. tts.py's one saved voice-clone identity never
changes -- this only shifts two per-call knobs: speech *speed* (OmniVoice's
own `speed` parameter) and playback *gain* (a post-generation amplitude
scale, since OmniVoice has no loudness parameter of its own). Every mood
maps to a (speed, gain) multiplier -- sleepy slower and quieter, happy/
excited faster and a touch louder, grumpy clipped, proud measured and
confident-sounding -- and Mischievous/Shy (personality traits, not moods)
apply a further speed/gain nudge on top. `tts.say()`'s new `mood`/`traits`
parameters default to `None`, an exact 1.0/1.0 no-op, so every pre-Phase-10
call site is unchanged; only the two call sites that already had `self.mood`
in scope -- ui_speech.py's `_say_ambient` (idle quips, most autonomous
reactions) and ui_reactions.py's direct game-win/game-loss speech -- were
wired to pass it through.

## Dialogue quality ([nikki/ai/dialogue_quality.py](../nikki/ai/dialogue_quality.py))

Character 2.0 Phase 11. `DialogueHistory` extends ui_speech.py's old
"exclude only the single last quip" rule to a rolling, session-scoped
~30-minute window across every idle-quip/activity/idle-antic pool (`_pick_
varied`) -- never goes silent, since `pick_fresh()` falls back to the full
pool if every option was said recently. `callback_line()` occasionally (a
small chance inside the antic branch) turns a known semantic-memory fact
(Phase 6) into a personal callback line ("Speaking of which, I remember
you like pizza.") instead of generic chatter, and only when there's
actually a fact to call back to -- never invents one. The plan's other two
dialogue rules ("shorter lines during focused work" / "more playful during
relaxed periods") are already covered by nikki/social_awareness.py's
interaction-policy tiers (Phase 8), which throttle *how often* Nikki
speaks during focused work rather than needing a second, separate
line-length categorization of every pool.

## Animation registry / audit ([nikki/avatar/animation_registry.py](../nikki/avatar/animation_registry.py))

Character 2.0 Phase 12. The plan gates this phase behind the others
("only after the behavior model is stable should the animation library be
expanded") and defines success as "animations correspond to character
decisions rather than being randomly selected decorations" -- already
substantially true after Phases 3/4/7/9 (goals, the Character Brain, micro
behaviors, and signature behaviors all reuse existing, decision-tied
clips). What was missing was a single catalog proving it: one declarative
table mapping the plan's own Emotion/Social/Physical/Environment example
names onto whichever existing mechanism realizes each one -- a real
sprites.py clip, a non-sprite mechanism (pupil tracking, a disappear/
reappear, a wander target), or, honestly, "not yet implemented."

Gap-fill, round 1: two of the seven original gaps turned out to be
composable from material that already exists, with no new art -- `run`
reuses the exact same WALK_RIGHT/WALK_LEFT frames chase mode already
plays, just cycled at a faster `_ACTION_FRAME_MS` entry (55ms vs. walk's
90ms) so the legs visibly keep pace with chase's own `_CHASE_SPEED_MULT`
ground-speed boost; `look_at_window` reuses `look_at_cursor`'s exact
clamped pupil-offset formula, pointed at the active window's center
instead of the cursor while `goals.OBSERVE` is the pursued goal --
flagged in the registry note as drawn-face-fallback only, since the real
sprite sheet has no independently-movable eyes to redirect.

Gap-fill, round 2: the remaining five (`sad`/`thank_you`/`tease`/
`apology`/`stretch`) turned out to only be blocked on the *hand-drawn*
built-in sheet -- `make_avatar.py`'s generated skins (milo/coco/pip) are
parametric `QPainter` code, not illustration, so new rows 12-16 (plus a
`_draw_eye`/`_draw_arms` refactor for two genuinely new element types --
an asymmetric wink, clasped arms, and a teardrop) were implementable
directly; see [ANIMATION_ART_SPEC.md](ANIMATION_ART_SPEC.md) for the full
parameter curves. Real trigger sites, not just art: `sad` replaces the
plain bow on the `"ignored"` reaction's sulk animation; `thank_you` is a
new `_on_praise` subscriber layered onto `emotion_rules.py`'s existing
praise mood bias; `tease` is a mischievous-trait-gated `_on_chase_caught`
subscriber layered onto the pounce; `stretch` replaces the generic
bow-after-quip flourish specifically for the stretch idle-antic line, not
every line; `apology` needed genuinely new state (`_on_teased` records a
timestamp, `_maybe_fire_apology` fires at most once when a grumpy mood
resolves within 5 minutes of it) -- confirming the earlier finding that
apology was a behavior gap, not just an art gap. All five stay empty on
the built-in hand-drawn sheet, which still needs an artist; every trigger
site already falls back to its pre-existing behavior (plain bow, no
gesture, etc.) when the clip is empty, same contract as
DANCE/CHEER/WAVE/GRUMPY.

A test asserts every clip an IMPLEMENTED entry names actually exists on
the sprites module right now, so the catalog can't silently drift from
reality; the gap list is also surfaced in the debug panel.

## User experience controls ([nikki/interaction/user_controls.py](../nikki/interaction/user_controls.py))

Character 2.0 Phase 13. A persisted preference store for the plan's three
continuous knobs -- speech frequency, interaction (fidget) frequency,
autonomous-behavior duration -- plus the four named presets (Quiet/
Balanced/Playful/Very Social Nikki, right-click menu -> Behavior). A preset
only ever sets these three multipliers; it never touches personality.py's
birth chart or character.py's identity, so a Quiet Nikki and a Very Social
Nikki with the same birth chart are still recognizably the same pet, just
paced differently -- the plan's own rule ("presets should modify behavior
weights rather than replace the core character"). Wired into the three
knobs that were already single, centralized call sites: ui_speech.py's
idle-quip interval and fidget chance, and daily_life.py's autonomous-goal
duration. Follow-cursor, camera features, notifications, presence, and
voice already have their own working toggles/env vars and aren't
duplicated here.

## Speech performance sync ([nikki/avatar/performance.py](../nikki/avatar/performance.py))

Text and voice are now one timeline instead of two independent signals.
Previously the speech bubble showed the *full* line the instant
`tts.say()` was called -- before audio generation even started -- and held
it for a word-count-based guess (`_speech_display_seconds`). Now: OmniVoice
gives no word/phoneme alignment (`generate()` returns raw audio only, no
timing metadata -- checked directly against the installed package, not
assumed), so `nikki/tts.py` computes the real audio duration right after
generation finishes and builds a `performance.NikkiPerformance` (estimated
per-word timings, proportional to word length) anchored to the moment
`sd.play()` actually starts (`tts.playback_started_at`). `ui_speech.py`'s
`_poll_speech` reveals text word-by-word against that real clock instead of
all at once, and the bubble's hold time now uses the *measured* duration
instead of the estimate.

`tts.is_speaking()`/`tts.stop_speaking()` (sd.stop(), which the worker's
existing `sd.wait()` already returns from cleanly) enable **tap-to-interrupt**:
[nikki/ui/ui_drag.py](../nikki/ui/ui_drag.py)'s `_on_tapped` now cuts off in-progress
audio on a tap, keyed off `is_speaking()` rather than `Bubble.status` --
the primary command-response path (`handle()` -> `say()`, synchronous)
never actually sets a "speaking" status, so status alone can't tell "is she
talking right now" the way this can.

Independent face-channel control (smile/eyebrow/eyes as separate parts --
the sprite skins are discrete clips, not a rig; needs new art, same kind
of gap `animation_registry.py` tracks honestly) stays out of scope: a
rendering-pipeline change, not a gap-fill.

**Voice-triggered interruption**, gap-filled in bounded form: the earlier
concern (an always-on mic conflicting with Nikki's "mic only opens on
tap" privacy design) is still valid for a true always-on mic, so this
isn't that. [nikki/interaction/voice_interrupt.py](../nikki/interaction/voice_interrupt.py)'s
`VoiceInterruptListener` is only ever hot during the window Nikki is
actually speaking -- started right before `sd.play()` and stopped right
after `sd.wait()` returns in `tts.py`'s worker, the same
`sd.InputStream`+RMS mechanism `audio_level.py`'s waveform meter already
uses, no new dependency. It never transcribes or stores audio, just
computes one RMS float per block. Detection tracks an adaptive rolling
baseline (which settles near Nikki's own steady playback-bleed level) and
fires only on a *sustained spike* above that baseline -- approximating
"someone started talking on top of what's already there" rather than
"any sound," since no VAD library actually solves the real risk here
(Nikki's own voice bleeding into the mic on a speaker+mic desktop setup
with no echo cancellation -- that needs AEC or a headset, not a better
classifier). On trigger, it calls the exact same `tts.stop_speaking()`
tap-to-interrupt already uses. Off by default behind
`NIKKI_VOICE_INTERRUPT` (same opt-in pattern as `NIKKI_APP_AWARENESS`/
`NIKKI_PRESENCE_SCAN`/`NIKKI_PASSIVE_MEMORY`), with the headset caveat
documented in `.env.example`; tap-to-interrupt keeps working regardless
of this setting either way.

## Developer debug HUD ([nikki/ui/ui_debug_hud.py](../nikki/ui/ui_debug_hud.py))

Character 2.0 Phase 14. The plan's own sketch was a live "NIKKI DEBUG"
panel (state/mood/needs/affection/relationship/context/goal/last
event/decision/reason); Phase 0 had only ever built a `QMessageBox`
snapshot off the right-click menu -- accurate, but static, so tuning meant
"close it, reopen it, hope you caught the state you wanted." `DebugHUD`
(modeled on `SpeechBubble`: a separate frameless/translucent/always-on-top
`QWidget`, pinned to a fixed screen corner instead of the pet) is now
refreshed every anim tick via `MenuMixin._poll_debug_hud` -- the same
"poll an always-available secondary widget on the existing tick" pattern
`_poll_speech` already uses, no new timer, and `DebugHUD.show_lines` skips
its own repaint when nothing actually changed. `MenuMixin._debug_hud_lines`
builds the plan's exact field list from state that already existed
(`needs.snapshot()`'s energy/curiosity/stress, `affection.score`/`.level`,
`daily_life.current_goal`, `social_awareness.classify_activity`) plus two
new `debug_log.py` reads -- `last_event_line()` (the ring buffer's newest
entry) and `last_decision()` (the most recent entry carrying an explicit
`reason`, which `character_brain.decide_app_focus` and
`daily_life.py`'s goal picks already log) -- so "Decision"/"Reason" are
real trace data, not new instrumentation. Gated behind the same
`NIKKI_DEBUG` flag Phase 0's menu entry used (`self._debug_hud` is `None`
on a normal run, so `_poll_debug_hud` is a no-op check-and-return); the
Phase 0 message box stays as-is for the full-detail one-shot dump
(identity, milestones, memory counts, personality traits, animation gaps)
the HUD deliberately doesn't try to cram into a live-refreshing panel.

## Personality — 10 fixed traits ([nikki/ai/personality.py](../nikki/ai/personality.py))

Rolled once per install (seeded RNG), persisted to `data/personality.json`,
effectively permanent afterward — a birth chart, not a mood. Deliberately
adds **no new animations and no new state machine**: each trait is a
read-only multiplier on an existing behavior knob.

| Trait | What it scales |
|---|---|
| Shy | cursor-follow frequency (down), drag-annoy tolerance (down) |
| Funny | idle-antic joke chance |
| Lazy | sit chance |
| Explorer | wander pause length / range |
| Curious | wander/reversal behavior |
| Talkative | idle-quip timer interval |
| Smart | app-focus reaction cooldown (reacts to a newly-focused app sooner) |
| Mischievous | reversal chance, playful reaction weighting |
| Helpful | break-nudge interval |
| Competitive | reaction-game time threshold |

`NIKKI_PERSONALITY_PRESET` (calm / curious / funny / lazy / active / helpful
/ mischievous) pins only the traits that define that preset on a **new**
install; everything else still rolls randomly, and an already-rolled pet's
chart never changes.

## Mood — 12 values ([nikki/ai/moods.py](../nikki/ai/moods.py))

```
happy, curious, sleepy, playful, excited, silly,
grumpy, nervous, content, proud, grateful, shocked
```

Each mood maps to a base sprite clip, a listening-glow tint, a drawn-face
expression, walk speed, sit chance, and an unprompted-line pool. Mood drifts
every few minutes, chosen by [nikki/ai/mood_weighting.py](../nikki/ai/mood_weighting.py)'s
`assemble_weights()`, which blends:
- hour of day (base weight table)
- the Needs vector (below)
- recent sensor events (music playing, a notification, low battery)

Not `random.choice()` — always a weighted pick (`random.choices(weights=...)`).

## Needs — 7-value internal state ([nikki/ai/needs.py](../nikki/ai/needs.py))

```
energy, curiosity, confidence, stress,
playfulness, sleepiness, excitement
```

Each drifts toward its own resting level (e.g. stress rests low, sleepiness
rests high) on the same 60s background tick everything else uses, and reacts
to real events: tap, drag, being ignored, teasing, game wins. Left alone long
enough, sleepiness's drift target rises further — a neglected pet genuinely
gets sleepier over time. Feeds mood selection and the "how do you feel"
answer.

## State + priority system ([nikki/core/state_machine.py](../nikki/core/state_machine.py))

Five tiers, low to high:

```
IDLE < AMBIENT < ATTENTION < CONVERSATION < REACTING
```

- **IDLE** — autonomous wandering, sitting, idle mood quips
- **AMBIENT** — low-priority auto reactions (proximity/presence greet, music
  dance, weather/habit/routine comments)
- **ATTENTION** — being actively handled: drag/pickup, petting, cursor chase
- **CONVERSATION** — listening, thinking, speaking (mic open or a reply in
  flight)
- **REACTING** — a scripted flourish that must finish uninterrupted: game-win
  celebration, Quick Draw death/revive, the "ignored" sulk

A lower tier can never interrupt a higher one already in progress (returning
to idle is the one universal exception) — e.g. a game-win celebration cannot
be cut short by a routine cursor movement, which used to be possible before
this was formalized.

## Relationship memory ([nikki/ai/affection.py](../nikki/ai/affection.py))

A persisted 0–100 score across 5 tiers:

```
stranger (0) < acquaintance (20) < friend (40) < close friend (60) < best friend (80)
```

Grows from taps, conversations, game wins; slowly decays if ignored for
days. Gates *flavor only* — never access control: Friend+ warms habit lines,
Best Friend earns a nickname. Separately, [nikki/ai/memory.py](../nikki/ai/memory.py)
learns routines from an append-only event log over a rolling window
(`NIKKI_HABIT_WINDOW_DAYS`, default 14 days) — e.g. noticing you open the
same app at the same hour daily — and comments when the pattern recurs.

## Body language

- **Listening** ([nikki/avatar/ui_animation.py](../nikki/avatar/ui_animation.py)) — leans
  toward you, a mood-tinted breathing glow, live sound-wave arcs driven by
  actual mic volume. No generic recording indicator.
- **Thinking** — a warm glow, a thought cloud with drifting sparkles, a
  gentle sway. No spinner.
- **Idle** ([nikki/ui/ui_wander.py](../nikki/ui/ui_wander.py)) — wanders between
  bottom screen corners, occasional vertical patrol or a brief cursor-shadow
  along the bottom edge, desktop-icon peeks, window-top peeks; pupils track
  your actual cursor while standing still ([nikki/avatar/ui_animation.py](../nikki/avatar/ui_animation.py)'s
  fallback drawn face); unprompted remarks roughly every 8–20 minutes,
  idle-only, output-only (never opens the mic on its own).

## Reactions ([nikki/avatar/reactions.py](../nikki/avatar/reactions.py))

One declarative table — new reactions are table rows, never new `if`
branches. Each row: line pool, cooldown, chance, a gating condition, an
optional animation, an optional action. Covers: cursor proximity, presence,
music, notifications, drag/pickup, click/double-click, meeting-started
(auto-quiet-mode), window-moved, being ignored (a sulk), being petted,
cursor chase/run-away/gotcha, weather comments, build success/failure,
Quick Draw hit/death, game win/loss celebration.

## Voice ([nikki/interaction/tts.py](../nikki/interaction/tts.py))

OmniVoice — a local, GPU-backed diffusion TTS model, replacing the earlier
pyttsx3 backend. A single consistent voice: the first ever `say()` call
bootstraps a voice via Voice Design (`"female, moderate pitch"`), clones a
reusable voice-prompt from that audio, and saves it to
`data/nikki_voice_prompt.pt` — every call after that, this run and every
future run, reuses the exact same saved voice instead of re-sampling a new
one each time.

## LLM fallback ([nikki/ai/llm.py](../nikki/ai/llm.py))

Only reached for unmatched voice input or the explicit "ask nikki ..."
intent — every matched command stays on its local, deterministic fast path.
Fully offline and behavior-unchanged unless there's a model to talk to: the
on-device brain (`NIKKI_LLM_BACKEND=local`, below) or a cloud key
(`NIKKI_LLM_API_KEY`). With both, the local brain answers and the cloud is
the fallback.
The reply asks the model for `{"emotion": "...", "speech":
"..."}` (emotion drawn from the same 12-mood vocabulary above); a reply's
emotion tag nudges Nikki's mood/animation via
[nikki/ui/ui_reactions.py](../nikki/ui/ui_reactions.py)'s `_on_llm_emotion`, but the
LLM never picks an animation directly — a deterministic handler always owns
that decision. A non-JSON reply degrades gracefully to plain speech with no
emotion, never silence.

### The conversational reply path

```text
utterance -> commands.handle
  -> mute check (_MUTE_RE: a command to her, not "my commute")
  -> social cue -> emotion engine
  -> open thread? (her own question with a parser: weather place, break offer...)
  -> chat intent, or a bare yes/no right after she asked something?  -> stream (no tools)
  -> registry command                                                -> canned fast path
  -> did-you-mean (with the AI: only near-certain typos, ratio >= 0.8)
  -> looks like a task (_ACTION_RE)?  -> tool planner, else -> stream
```

- **Streaming** (`_SpeechStream`): the model is asked for `{"emotion": ...,
  "speech": ...}`, *emotion first*. The parser decodes the speech string as it
  arrives (JSON escapes included) and releases each sentence as soon as it's
  complete. Sentences under 12 characters are joined to the next, and
  abbreviations and decimals don't split. It also accepts fenced JSON and plain
  prose. The emotion is yielded the moment it arrives.
- **Face and voice in step**: `_stream_ai_reply` publishes `llm_emotion`
  before the first sentence is voiced and speaks every sentence in that
  emotion, so the face no longer changes after she has finished talking.
- **Pipelined voice**: `tts.say(..., wait=False)` queues a line and returns
  an event. Synthesis (`_worker`) and playback (`_play_loop`) run on
  separate threads, so the next sentence is generated while this one plays.
  The reply stays at most one sentence ahead. A line reaches the
  conversation history and `last_said` when it starts playing, so a
  sentence an interruption dropped, or one that failed to synthesize, was
  never "said".
- **Memory relevance** (`build_context(state, query=...)`): each reply gets
  the newest 6 facts, 5 journal items and 2 topics, plus older ones that
  share words with what's being said now or was said just before. "What do
  you know about me" gets everything. History is capped at 8000 characters,
  keeping the newest turns.
- **One transport**: the tool planner calls `llm.chat_with_tools`, sharing
  `chat()`'s retry, timing log and null-content handling.
- **Key never in the clear**: `available()` is False for a plain `http://`
  endpoint off this machine unless `NIKKI_LLM_ALLOW_HTTP=true`.
- **No verbal tics**: when two of her last four replies opened with the
  same word ("Oh..."), the next request tells the model to start differently.

Tests: [tests/test_natural_conversation.py](../tests/test_natural_conversation.py),
[tests/test_pipeline_hardening.py](../tests/test_pipeline_hardening.py).

### The on-device brain ([nikki/ai/local_llm_server.py](../nikki/ai/local_llm_server.py), [nikki/ai/local_brain.py](../nikki/ai/local_brain.py))

Gemma 4 E2B on the GPU through LiteRT-LM, behind a small OpenAI-style
`/v1/chat/completions` server of Nikki's own, so `llm.py` reaches it exactly
as it reaches the cloud: the same chat, tool-calling and streaming shapes,
one transport.

- **Its own process**: `local_brain.start()` (first thing in `main()`)
  spawns the server, which loads the model in the background. A watcher
  thread polls its health, so `available()` stays a flag read and never
  blocks the UI. Until the model is ready, and after any transport failure,
  requests skip the local brain. The server exits by itself when Nikki
  does, even after a crash. A healthy server already on the port is reused.
- **Local first, cloud second**: `_endpoints()` lists the local brain while
  it's up, then the cloud while a key is set. Each gets the existing retry
  rule (one retry on a transport failure, none on an HTTP status).
- **Why not `litert-lm serve`**: measured, it added ~1.6 s before every reply
  (it enables constrained decoding per conversation), decoded greedily so a
  line always got the same answer (sampling needs `top_k` and a seed, which
  the cloud API rejects, so `llm.py` can't send them), and ignored
  `max_tokens`. Nikki's server fixes all three server-side.
- **Format reminder**: history holds Nikki's replies as the plain text she
  said, and the small model copied that, dropping the `{"emotion",
  "speech"}` envelope and with it the emotion (0/18 history replies in
  JSON). A one-line reminder after the user's turn, sent to the local brain
  only, restored it (30/30 in the comparison run).
- **Interruptions**: an abandoned stream closes its connection, and the
  server cancels the generation, so the next request isn't left waiting.
- **Measured** (RTX 4060 laptop, alongside OmniVoice): ~0.45 s to the first
  spoken sentence, ~0.6 s per tool round, 14/14 tool choices correct,
  ~1.4 GB of VRAM. Small-model habits that remain: most replies end in a
  question, and she sometimes fills in small details (a pet's gender).

Tests: [tests/test_local_llm_server.py](../tests/test_local_llm_server.py),
[tests/test_local_brain.py](../tests/test_local_brain.py).

## Appearance ([nikki/avatar/sprites.py](../nikki/avatar/sprites.py), [nikki/avatar/make_avatar.py](../nikki/avatar/make_avatar.py))

The original hand-drawn sheet plus 3 procedurally generated alternate skins
— **milo** (teal cat), **coco** (mint bunny), **pip** (orange chick) — all
sharing one 96×104 sprite-row layout (idle, walk both directions, turn,
sit, sleep, bow, dance, cheer, wave, grumpy), switchable live via
right-click → Appearance → Avatar.

## Games & abilities ([nikki/companion/games.py](../nikki/companion/games.py), [nikki/perception/vision_games.py](../nikki/perception/vision_games.py))

Ten voice mini-games: guess-the-number (1-10, 3 tries, hi/lo hints), trivia
(3 rounds from a 10-question bank), word-guess (Hangman, 6 misses),
rock-paper-scissors (spoken, or camera-based hand-shape reading), memory
cards (Simon-style growing sequence), hide-and-seek, reaction-time, and
**Quick Draw** (target-shoot — a 0.4–2.0s timing window where drawing too
early *or* too late both lose; watches for a finger-gun hand pose via
MediaPipe). Hide-and-seek, memory cards, reaction-time, and Quick Draw are
gated behind the Close Friend affection tier — they only unlock once she
knows you.

## Camera-based features (opt-in, off by default)

- **Hand-gesture mouse control** ([nikki/perception/gestures.py](../nikki/perception/gestures.py)) —
  toggled by voice, index-fingertip movement nudges the cursor,
  thumb+index pinch = left click/drag, thumb+middle pinch = right click,
  index+middle together moving vertically = scroll, open palm = pause.
  pyautogui's corner fail-safe stays active (yank the cursor into a corner
  to kill it instantly).
- **Frame cost** (measured on an i7-13650HX, per 640×480 frame): MediaPipe
  Hands is the expensive half (~17 ms), FaceMesh is cheap (~2.5 ms). Windows
  power-throttles a process it thinks is in the background onto efficiency
  cores, which made both 1.6-3.5× slower (Hands 24-34 ms, FaceMesh 7-11 ms)
  and pushed a tracked-hand frame past the camera's 33 ms budget. While
  gesture control or hand play runs, [nikki/core/power.py](../nikki/core/power.py)
  opts the process out of that throttling and hands it back when the last
  loop stops (`NIKKI_CAMERA_FULL_SPEED=false` keeps Windows' default). Not
  worth it, measured: the lite hand model (~23% faster, less precise pinches),
  a half-size frame (no faster), `max_num_faces=1` (no faster with one face).
- **Face gate + greet-by-name** ([nikki/interaction/face_auth.py](../nikki/interaction/face_auth.py))
  — LBPH (not `dlib`, for an easier Windows install), multiple people share
  one retrained model. Explicitly **not** strong security (a printed photo
  can pass) — a failed match always falls back to a spoken passphrase so
  a bad camera read can never permanently lock you out. Off by default
  (`NIKKI_AUTH_REQUIRED`).
- **Ambient presence scan** ([nikki/perception/presence.py](../nikki/perception/presence.py)) —
  opt-in (`NIKKI_PRESENCE_SCAN`), face-detection only, reads a few frames
  every 60s then releases the camera immediately; frames are never stored,
  saved, or uploaded. Yields to gesture control/games for the one shared
  webcam ([nikki/perception/camera.py](../nikki/perception/camera.py)).
- **Guard mode** ([nikki/core/guard.py](../nikki/core/guard.py)) — an EMO-style alert:
  built on the same presence scan, logs (timestamp only, no frames) when
  someone enters the room while guarding, up to 20 recent entries.

## Desktop & system awareness

- **Unified context** ([nikki/ai/context.py](../nikki/ai/context.py)) aggregates
  music/presence/notification/battery state plus opt-in foreground-app
  awareness (`NIKKI_APP_AWARENESS`) into one coarse activity bucket —
  fullscreen (goes silent) > music > video > coding > normal — that shapes
  how chatty she is.
- **Session watch** ([nikki/companion/session_watch.py](../nikki/companion/session_watch.py)) —
  polling-based lock/unlock, wake-from-sleep, and OS input-idle detection
  (`NIKKI_IDLE_MINUTES`, default 5) — she naps if you step away and greets
  you when you're back.
- **Window & desktop-icon awareness** ([nikki/perception/window_watch.py](../nikki/perception/window_watch.py),
  [nikki/perception/window_avoid.py](../nikki/perception/window_avoid.py), [nikki/perception/icon_targets.py](../nikki/perception/icon_targets.py))
  — a nearby window moving makes her lose her balance; wander targets
  avoid overlapping open windows and sometimes aim at the desktop-icon
  grid for a peek-and-hide moment.
- **Weather visuals** ([nikki/companion/weather_watch.py](../nikki/companion/weather_watch.py)) —
  polls wttr.in every 30 min (needs `HOME_LOCATION`), adds an
  umbrella/sunglasses accessory on rain/sunny conditions.
- **Dev-tool awareness** ([nikki/companion/dev_watch.py](../nikki/companion/dev_watch.py)) — opt-in
  reactions to a build-status file your own build script writes
  (`NIKKI_BUILD_STATUS_FILE`) and to newly-completed Downloads — she never
  runs a build herself, only reacts to it finishing.
- **OS notifications** ([nikki/companion/notifications.py](../nikki/companion/notifications.py)) —
  opt-in (`NIKKI_NOTIFICATIONS`), Windows-only, a real consent-gated
  system listener (not a screen-scrape); only sees modern toast
  notifications.

## Things she can actually do for you

- **System control** ([nikki/interaction/system_control.py](../nikki/interaction/system_control.py)) —
  time/date, battery/CPU/memory status, lock screen, screenshot, volume,
  media next/previous, clipboard read/copy. Deliberately excludes
  shutdown/restart/sign-out.
- **Open anything** ([nikki/automation/app_launcher.py](../nikki/automation/app_launcher.py)) —
  fuzzy-matches spoken app names against your indexed Start Menu shortcuts,
  plus a fixed set of common folders (Downloads/Documents/Desktop/...).
- **Web & media** ([nikki/automation/web_actions.py](../nikki/automation/web_actions.py),
  [nikki/automation/browser.py](../nikki/automation/browser.py)) — YouTube search/play (reuses one
  tracked tab, comments after a few songs), Google Meet auto-join, book
  search — via a persistent Playwright browser profile so logins survive
  restarts, same as staying signed into a normal browser.
- **Information** ([nikki/companion/info.py](../nikki/companion/info.py)) — weather, "who is X"
  (Wikipedia), time in a city, news headlines, translation, dictionary
  definitions, opening any website by name.
- **Safe calculator** ([nikki/automation/calc.py](../nikki/automation/calc.py)) — spoken arithmetic
  ("calculate 47 times 12 plus 3"), evaluated via a restricted AST walk,
  not a raw `eval()` — can't be tricked into running arbitrary code from
  an open mic.
- **Daily rhythm** ([nikki/companion/daily.py](../nikki/companion/daily.py),
  [nikki/companion/reminders.py](../nikki/companion/reminders.py),
  [nikki/companion/meetings.py](../nikki/companion/meetings.py)) — a morning briefing (meetings,
  reminders, battery, weather) and evening recap (what fired, what you did)
  once a day; one-shot, recurring, or app-triggered reminders ("remind me
  when I open VS Code to commit"); meeting auto-join from a local
  `data/meetings.json`.
- **Special days** ([nikki/companion/special_days.py](../nikki/companion/special_days.py)) —
  birthday (from `.env`) and a fixed holiday calendar, including Easter
  computed exactly and a hand-maintained lunar table for Diwali/Eid.
- **Interview practice** ([nikki/companion/interview.py](../nikki/companion/interview.py)) — "Interview
  Buddy": parses topic/level/type/duration from one spoken request, runs
  fully offline via a built-in question bank when no LLM key is set, or
  LLM-backed dynamic questions/feedback when there is one. Remembers your
  weakest topic across sessions and can offer a targeted 5-minute revision.

## How she's handled

[nikki/ui/ui_drag.py](../nikki/ui/ui_drag.py) tells a held-still touch (≥650ms, no
real movement) apart from an actual drag — the former reads as **petting**,
the latter cancels her current walk and drops her wherever you let go. Being
repeatedly picked up in a short window reads as being **teased** and dents
the relationship score. A quick tap fires click/double-click reactions
instead. The right-click/tray menu
([nikki/ui/ui_menu.py](../nikki/ui/ui_menu.py)) additionally offers a typed-text
fallback, mute, follow-cursor and sit-on-windows toggles, a "Hold a pose"
override (Sit/Dance/Sleep/Bow for 5-10 min, cancelable by picking her up),
a live feature-status readout (which opt-in features are on/off and their
env var), and a farewell wave/bow with a spoken line on Quit.

## Voice command surface ([nikki/automation/commands.py](../nikki/automation/commands.py))

One large intent dispatcher (~60+ matched phrase branches) grouped into the
categories the in-app Help lists: Interview Buddy, Games, Music & Media,
Info & Web, System, Apps & Files, Reminders & Routine, Daily Help, Mood &
Privacy, Just Talking. A near-miss phrase gets a "did you mean...?"
suggestion before anything reaches the LLM fallback, and an explicit "ask
nikki ..." phrasing forces an AI answer even for a phrase a canned command
would otherwise catch.

## Explicit non-goals

No pathfinding around windows (target selection only, no mid-walk
avoidance), no hiding behind windows (z-order juggling reads as glitchy),
no full mini-game state machine, no cloud LLM by default.

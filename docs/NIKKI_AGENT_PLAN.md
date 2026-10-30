# Nikki Agent Plan: One Mind, One Timeline

**Goal:** make Nikki feel like one living agent that carries a session, not a
set of separate features that each answer and forget. Every action should
lead from something that happened before and feed into what happens next.

- Review date: 2026-10-30
- Scope: every runtime subsystem (core, perception, ai, automation, companion,
  interaction, avatar, ui). The phase plan in §8 is ordered so each phase
  ships on its own and keeps the existing tests green.
- Follows on from [NIKKI_AUDIT.md](NIKKI_AUDIT.md) §8 Phase 2 ("broaden the
  decision layer"), which was deliberately deferred until a real need
  appeared. This plan is that need.

---

## 1. Summary

Nikki already has the parts a humanoid agent needs: needs, mood, personality,
affection, four memory stores, autonomous goals, desktop context, a decision
brain, and a synchronized voice-and-body performance system. The problem is
how they are wired, not what is missing.

Today the parts sit **side by side, and each one talks to TTS directly.** A
voice command is a one-way trip: request → keyword match → speak → forget.
Proactive features (reminders, briefings, break nudges, habit lines) each
fire on their own timer, say their line, and are gone. Nothing records what
just happened in a way the next action can use.

The fix is three small shared pieces that everything plugs into:

1. **Session Journal.** One timeline of what was said, done, and noticed.
2. **Open Threads.** What Nikki is waiting on: questions she asked, reminders
   she gave, tasks still in progress.
3. **One Brain loop.** A single place that decides what Nikki does next, using
   the journal, the threads, her goals, and what the user is doing.

Existing features stay as they are. They get re-connected through these
three pieces.

> **Humanoid mostly means continuity and restraint, not more talking.** A
> person remembers what you just said, doesn't greet you again 30 seconds
> later, holds news until you're free, follows up later, and connects things
> ("you said you had an interview, want to practice?"). This plan should
> *reduce* how often Nikki speaks while making each line count for more.

---

## 2. Review: what each part does today, and what it's cut off from

### 2.1 Core spine

| Part | What it does | Connected to | Cut off from |
|---|---|---|---|
| Event bus ([core/bus.py](../nikki/core/bus.py)) | Qt-signal publish/subscribe, thread-safe | ~60 named events | 4 events have **no listener at all**: `goal_changed`, `gold_alert`, `presence_state`, `fullscreen_state`. Payloads are untyped. |
| NikkiState ([core/state.py](../nikki/core/state.py)) | Holds ~25 long-lived stores | Everything | There is no "session" object. Nothing answers "what is happening right now, and what just happened?" |
| State machine ([core/state_machine.py](../nikki/core/state_machine.py)) | Priority tiers IDLE < AMBIENT < ATTENTION < CONVERSATION < REACTING | Ambient gates, status | A blocked request is "skipped by the caller, never queued" (line 30). Important lines get **dropped** instead of **deferred**. |
| BrowserWorker ([ui/bubble.py:116](../nikki/ui/bubble.py#L116)) | One serialized job queue: tap / tick / command / quit | commands, tick | It's a good home for an agent loop, but the tick does ~15 unrelated things in a row, and each one speaks on its own. |

### 2.2 Perception (input)

| Part | What it does | Connected to | Cut off from |
|---|---|---|---|
| STT, tap-to-talk ([interaction/stt.py](../nikki/interaction/stt.py)) | Opens the mic only after a tap | `commands.handle` | No way to hear the answer to a question Nikki asked herself. |
| Gestures / hand play ([perception/gestures.py](../nikki/perception/gestures.py), [hand_play.py](../nikki/perception/hand_play.py)) | Cursor control, pinch, shapes, `hand_frame` | Reactions table, cursor | Not connected to intent. A gesture can't answer Nikki or confirm an action. |
| Head nod/shake ([perception/head_gestures/](../nikki/perception/head_gestures/coordinator.py)) | Built and tested (13 tests) | **Nothing.** Not wired into the live loop. | It's a natural yes/no for Nikki's questions. |
| DesktopContext ([ai/context.py](../nikki/ai/context.py)) | Focused app, focus mode, music, battery, notifications, presence | Reactions, mood weighting, the brain's app-focus decision | Changes trigger one-off reactions but never build a picture of what the user is doing over time. Only `app_focused` reaches habit memory. |
| Session watch ([companion/session_watch.py](../nikki/companion/session_watch.py)) | Lock/unlock, wake from sleep, input idle | `welcomed_back` greeting, nap | Doesn't mark session boundaries. A return from lock doesn't know what you were doing before. |

### 2.3 Mind (ai/)

| Part | What it does | Connected to | Cut off from |
|---|---|---|---|
| Needs, Mood, Emotion rules, Personality, Affection | Internal state that drifts and reacts to events | Each other via the bus; ambient behavior | Most command replies use plain `tts.say`, so Nikki answers a weather question the same way whether she's excited or sleepy. |
| Goals / DailyLife ([ai/goals.py](../nikki/ai/goals.py), [ai/daily_life.py](../nikki/ai/daily_life.py)) | Picks EXPLORE / REST / NAP / PLAY / ... every 60s | Wander target, one brain check, sit/nap pose | `goal_changed` has no listener. Idle quips ignore the goal (she can say "let's play!" while napping). **Every goal is about Nikki; none are about helping the user.** |
| Character brain ([ai/character_brain.py](../nikki/ai/character_brain.py)) | `BrainSignals → BehaviorDecision`, a clean decide/execute split | App-focus comments only | Decides just **one** thing. Every other proactive line decides for itself. |
| Conversation ([ai/conversation.py](../nikki/ai/conversation.py)) | Rolling window of turns, pending clarification | LLM history | Only 6 turns, in memory only (line 35). Sees command speech only; never sees proactive lines. Cleared on "bye". |
| Habit memory ([ai/memory.py](../nikki/ai/memory.py)) | Learns recurring app/time patterns | Records only `app_focused`, `tap`, `game_win` (line 31) | Habit lines are observations ("Looks like Figma time!"), never offers ("want me to open it?"). |
| Semantic memory ([ai/semantic_memory.py](../nikki/ai/semantic_memory.py)) | Facts told or overheard (name, job, `lives_in`, ...) | Idle callback quips, "what do you know about me" | Commands don't use it. Nikki can know you live in Hyderabad and still ask "Weather where?" ([commands.py:730-737](../nikki/automation/commands.py#L730-L737)). |
| Episodic memory ([ai/episodic_memory.py](../nikki/ai/episodic_memory.py)) | Specific events, spoken summary | **Only** `game_win`, `game_loss`, `milestone_reached` (lines 114-117) | Interviews, meetings, tasks, reminders, coding sessions are never recorded. "What have we done today?" only knows about games, and not even which games. |
| Relationship memory ([ai/relationship_memory.py](../nikki/ai/relationship_memory.py)) | One-time milestones | Bus, a celebratory line | Fine as is. |
| LLM ([ai/llm.py](../nikki/ai/llm.py)) | Fallback for unmatched speech plus "ask nikki" | Mood, needs, last 5 habit events, affection, hour, recent app | **Talk only, no tools.** Doesn't see remembered facts, episodes, reminders, current goal, today's agenda, or Nikki's own identity ([ai/character.py](../nikki/ai/character.py) is unused by the prompt). |
| Social awareness, Dialogue quality | Chatter policy; avoids repeats; fact callbacks | Quips, habit/routine lines | Good seeds. They should feed the one brain loop rather than be checked by hand at each call site. |

### 2.4 Action (automation/, companion/, interaction/)

| Part | What it does | Connected to | Cut off from |
|---|---|---|---|
| `commands.handle` ([automation/commands.py:606](../nikki/automation/commands.py#L606)) | ~90-branch keyword `if/elif` | Every action | Each branch speaks and returns `None`. **85 direct `tts.say`/`perform` calls vs. 1 call** that records to the conversation. Publishes almost nothing (only games, praise, hide-and-seek). |
| `_resolve_clarification` ([commands.py:526](../nikki/automation/commands.py#L526)) | Treats the next utterance as an answer | Weather only | Branches for `open_app`, `search`, `time_in`, `reminder_what` exist, but **no code ever sets them**, so they're dead. |
| info / system_control / web_actions / app_launcher | Lookups and OS actions | Speak directly | Results aren't kept, so they can't feed a next step ("weather" → "then remind me to take an umbrella"). |
| Reminders ([companion/reminders.py](../nikki/companion/reminders.py)) | One-shot, recurring, app-triggered, persisted | 60s tick → `tts.say("Reminder: X.")` ([bubble.py:386-387](../nikki/ui/bubble.py#L386-L387)) | Fires whatever the context: locked screen, user away, mid-meeting. **`due()` removes the reminder and then says it to an empty room.** There's no "done/snooze" reply right after, and reminders aren't in the LLM's context. |
| Daily briefing / recap ([companion/daily.py](../nikki/companion/daily.py)) | Combines meetings, reminders, weather, battery into one line | Once-a-day trigger | The briefing ends with "What are we starting with?" (line 130), but nobody hears the answer. The recap ignores interviews, games, coding time, and conversations. Line 125 reports *Nikki's* stress as if it were the user's. |
| Interview Buddy ([companion/interview.py](../nikki/companion/interview.py)) | Full mock-interview loop with history | Dashboard window only (`interview_ended`, line 672) | Results never reach episodic memory, mood, the recap, tomorrow's briefing, or the next greeting. |
| Games ([companion/games.py](../nikki/companion/games.py)) | 9 voice and camera games | `game_win`/`game_loss` | The events don't say which game, so memory can't either. |
| Meetings ([companion/meetings.py](../nikki/companion/meetings.py)) | Auto-join → quiet mode | `meeting_started` | There's no "meeting ended", so no check-in after it. |
| Gold, weather watch, dev watch, music sense, notifications, special days, battery | Ambient sensors | Each has its own single reaction | Islands. `gold_alert` has no listener. Weather never meets the calendar ("rain + you have a 5pm meetup"). |

### 2.5 Output (avatar/, ui/)

| Part | What it does | Connected to | Cut off from |
|---|---|---|---|
| Performance controller ([avatar/performance.py](../nikki/avatar/performance.py)) | Voice, emotion, body, and timing in one object | `tts.perform`, speech bubble, animation | **The best-designed piece.** Most command replies skip it by calling `tts.say`. |
| Reactions table ([avatar/reactions.py](../nikki/avatar/reactions.py)) | Declarative event → line/animation | 34 event types | Good model. The intent registry in §6 copies its shape. |
| `_say_ambient` ([ui/ui_speech.py:365](../nikki/ui/ui_speech.py#L365)) | Global gap between ambient lines | Quips, reactions | Proactive speech never reaches the conversation, so the next tap can't refer to it. Lines that miss the gap are dropped, not deferred. |
| Idle quips ([ui/ui_speech.py:117](../nikki/ui/ui_speech.py#L117)) | Random line by mood, plus jokes, activities, and fact callbacks | Mood, personality | Unaware of the session, the goal, or what the user is doing. |
| Ten independent timers ([bubble.py:712-758](../nikki/ui/bubble.py#L712-L758)) | anim, gesture, wander, blink, mood, quip, fidget, context, window, tick | Each owns its own behavior | Nobody coordinates them. That's fine for blinking, but wrong for anything that speaks. |

---

## 3. Why Nikki feels like a task-doer, not an agent

Six root causes, in order of impact:

1. **Every action is a dead end.** `handle()` speaks and returns nothing. No
   result object, no `action_done` event, and almost nothing recorded. The
   next action starts from zero.
2. **There's no session thread.**
   - The conversation window is 6 turns, in memory only, and command-path only.
   - Every tap greets again ([bubble.py:316-332](../nikki/ui/bubble.py#L316-L332)), even 20 seconds after the last exchange.
   - Proactive questions ("Want a break?", "What are we starting with?") are asked with no way to hear the answer. When you tap afterwards, Nikki doesn't know she asked.
3. **Memory is write-mostly and narrow.** Episodic memory knows only games.
   Habit memory sees three event types. Interview results stay in the
   dashboard. The LLM gets almost none of it.
4. **Decisions are scattered.** Ten timers and ~25 handlers each have their
   own gate and their own `tts.say`. The brain decides one thing. Goals only
   nudge where she walks. Several things can come due on the same tick and
   speak one after another, while others get dropped.
5. **Signals are left hanging.** Some events have no listener, nod/shake is
   built but unwired, character identity is unused, and some clarification
   branches can never run.
6. **The LLM can talk but can't act.** "AI Nikki" and "doing Nikki" are two
   separate personalities that never share a plan.

---

## 4. Target flow

```text
           ┌───────────────────────────── SENSE ─────────────────────────────┐
           │ voice (tap)  gestures  nod/shake  app focus  lock/idle  meetings │
           │ reminders due  weather  build status  music  notifications  time │
           └──────────────────────────────┬──────────────────────────────────┘
                                          │ bus events (existing)
                                          ▼
   ┌──────────────────────── SESSION JOURNAL (new) ─────────────────────────┐
   │ one timeline: user_said · nikki_said · action_done · context changes   │
   │ session segments (start / away / back) · today's focus · episodes      │
   └───────┬───────────────────────────┬────────────────────────────┬───────┘
           │                           │                            │
           ▼                           ▼                            ▼
   ┌─────────────── MIND ─────────────────────────────────────────────────────┐
   │ OPEN THREADS (new)     GOALS (pet + user-serving)     needs/mood/affection│
   │ questions asked,       SUPPORT_FOCUS, CHECK_IN,       personality, social │
   │ reminders awaiting     FOLLOW_UP, WIND_DOWN, ...      awareness           │
   │ ack, tasks in progress                                                    │
   │                                                                           │
   │   proposals from every proactive source ──► BRAIN.decide_next() ──►       │
   │   (reminder, briefing, habit offer, check-in, quip, gold, weather...)     │
   │   score = urgency × relevance × availability × personality − fatigue      │
   │   one decision per beat · defer, don't drop · merge related lines         │
   └──────────────────────────────────┬────────────────────────────────────────┘
                                      ▼
   ┌─────────────── ACT (existing systems execute) ───────────────────────────┐
   │ respond(): tts.perform with mood → speech bubble + body                   │
   │ intent handlers → ActionResult(ok, speech, data, follow_up)               │
   │ every result → journal + action_done event + optional new thread          │
   └───────────────────────────────────────────────────────────────────────────┘
```

The loop closes: what Nikki does gets written to the journal, and that
changes what she senses next.

---

## 5. New pieces (small, plain modules)

Each follows the codebase's existing shape: pure logic, `subscribe_to(bus)`
for wiring, JSONL persistence through `core/save.py`, and testable without Qt.

### 5.1 `nikki/ai/session_journal.py` — the timeline

```python
@dataclass(frozen=True)
class JournalEntry:
    ts: float
    kind: str        # user_said | nikki_said | action_done | context | episode | segment
    summary: str     # short, human-readable ("opened VS Code", "asked about a break")
    data: dict       # small structured payload (intent, app, ok, topic, score...)

class SessionJournal:
    def record(self, kind, summary, **data) -> None
    def recent(self, n=20, kinds=None) -> list[JournalEntry]
    def since(self, seconds) -> list[JournalEntry]
    def last_interaction_age(self) -> float | None   # replaces llm.py's ad hoc scan
    def current_segment(self) -> Segment            # started_at, away_at, focus ("auth bug"), apps
    def today_summary(self) -> dict                 # coding minutes, meetings, interviews, games, reminders
    def subscribe_to(self, bus) -> None             # listens to existing + new events
```

- **Writes** come from the bus: `user_said`, `nikki_said`, `action_done`,
  `app_focused`, focus-mode changes, `session_locked`/`session_woke`/
  `idle_state`, `meeting_started`/`meeting_ended`, `interview_ended`,
  `game_win`/`game_loss` (with game name), `reminder_fired`/`reminder_ack`,
  `goal_changed`, `gold_alert`, `build_*`.
- **Segments:** a lock or a long idle closes the current segment; a return
  opens a new one, linked to the previous one. That's what lets
  welcome-back say "you were in the middle of X".
- **Storage:** per-day JSONL with the same retention style as episodic
  memory. Included in "forget today" and "clear all Nikki memory". Stores
  summaries only, never keystrokes or screen content.
- `ConversationContext` keeps its public API (tests depend on it) but builds
  history from the journal's `user_said`/`nikki_said` entries, so the LLM
  sees proactive lines too.

### 5.2 `nikki/ai/threads.py` — what Nikki is waiting on

```python
@dataclass
class OpenThread:
    kind: str              # break_offer | plan_today | reminder_ack | habit_offer | clarify_place | check_in ...
    question: str          # what Nikki actually said
    expects: str           # yes_no | place | duration | app | free
    on_answer: str         # intent name to run with the parsed answer
    context: dict          # e.g. {"reminder": "stretch"}
    expires_at: float      # stale threads quietly close

class ThreadStore:
    def open(self, thread) -> None
    def active(self) -> OpenThread | None     # newest unexpired
    def resolve(self, utterance=None, gesture=None) -> ActionResult | None
    def expire(self, now) -> list[OpenThread] # brain may follow up on expired ones
```

- Generalizes `_resolve_clarification`. Its dead branches either come alive
  (because something opens those threads) or get removed.
- Yes/no parsing accepts voice ("yeah", "sure", "not now") and, when the
  camera is already running for gestures or hand play, nod/shake.

### 5.3 `respond()` and `ActionResult` — one way out

```python
@dataclass(frozen=True)
class ActionResult:
    intent: str
    ok: bool
    speech: str | None
    emotion: str | None = None
    data: dict = field(default_factory=dict)
    follow_up: OpenThread | None = None

def respond(state, result: ActionResult) -> None:
    # 1. speak through tts.perform with result.emotion or the current mood
    # 2. publish nikki_said + action_done (journal + memory + mood pick these up)
    # 3. open result.follow_up if present
```

Every command branch, every proactive line, and the LLM path go out through
this one function. That is what makes every action part of the same session.

### 5.4 Broaden the brain: `character_brain.decide_next()`

Today's `decide_app_focus` stays as is. Next to it:

```python
@dataclass(frozen=True)
class Proposal:
    source: str             # reminder | briefing | recap | break | habit | check_in | quip | gold | weather ...
    result: ActionResult    # what would be said/done
    urgency: float          # 0..1 (a user-set reminder is high; a quip is low)
    requires_presence: bool # hold while locked/away
    interruptible: bool     # may wait for focus/meeting to end
    expires_at: float
    merge_key: str | None   # e.g. "morning": weather + meeting + reminder merge into one line

def decide_next(signals: AgentSignals, proposals: list[Proposal]) -> BehaviorDecision | None
```

- Proactive sources stop calling `tts.say` and call `brain.propose(...)`
  instead: reminders, briefing, recap, break nudge, habit line, routine
  quip, milestone, weather, gold, notifications, idle quip, and follow-ups
  on expired threads.
- Runs on the 60s tick **and** right after the events that change what's
  appropriate: `welcomed_back`, focus-mode change, `meeting_ended`, the end
  of a conversation.
- **Defer, don't drop.** A held reminder waits for the user to come back. A
  low-value quip just expires.
- **Merge.** At unlock, "rain later" + "standup at 9:30" + "1 reminder"
  become one sentence, not three.
- The existing `user_controls` presets (Quiet / Balanced / Playful / Very
  Social) set the score threshold. No new settings needed.
- It keeps the "brain decides, existing systems execute" rule. Execution is
  still `respond()`, `_say_ambient`, and `_set_action`.

### 5.5 User-serving goals (extend [ai/goals.py](../nikki/ai/goals.py))

| Goal | Eligible when | What changes |
|---|---|---|
| `SUPPORT_FOCUS` | coding/writing focus mode for 25+ min | Hold non-urgent proposals, no quips, sit near the active window, cheer silently on build success |
| `CHECK_IN` | meeting ended, interview ended, back after a long away | Offer one follow-up question (opens a thread) |
| `FOLLOW_UP` | an open thread expired unanswered, or a promised task is due | Gently ask once more, then let it go |
| `WIND_DOWN` | evening bucket and a long session | Recap, then suggest stopping, then sleepy idle |
| `CELEBRATE` | build success after a long stretch, interview score improved, streak | Cheer animation plus a short line |

`goal_changed` gets listeners for quip pools by goal, wander bias (already
there), and proposal weighting.

---

## 6. Connection map: which functions to connect

Each row uses functions that already exist. "Today" is current behavior.

| # | When this happens | Today | Connect to | What it feels like |
|---|---|---|---|---|
| 1 | User taps | Always greets ([bubble.py:316](../nikki/ui/bubble.py#L316)) | `journal.last_interaction_age()` + `threads.active()` | Talked under 90s ago → no greeting, just the listening pose. Open thread → the answer goes straight to it. |
| 2 | Break nudge ([ui_reactions.py:589](../nikki/ui/ui_reactions.py#L589)) | Asks, can't hear the reply | Open `break_offer` thread. Yes → `needs.apply_event("took_break")` + `session.reset()` + 5-min "back yet?" thread. No → snooze 30 min. | She asked, you answered, she remembers. |
| 3 | Morning briefing ends "What are we starting with?" | Nobody hears the answer | Open `plan_today` thread. The answer becomes the journal's "today's focus" and opens the app if it names one. | Evening recap: "This morning you said the auth bug. How did it go?" |
| 4 | `interview_ended` | Dashboard only | `episodic.record("interview", topic, score)` + emotion rule (proud / supportive) + recap + next briefing suggests the weak topic | Interview practice becomes part of her life with you. |
| 5 | `game_win`/`game_loss` | No game name | Pass `game=` from `_play_game` / `_play_gated_game` ([commands.py:261](../nikki/automation/commands.py#L261)) | "Yesterday you finally beat me at trivia." |
| 6 | Reminder due ([bubble.py:386](../nikki/ui/bubble.py#L386)) | Popped and spoken even to an empty room | `Proposal(urgency=high, requires_presence=True, interruptible=True)` + `reminder_ack` thread | Held through a lock or meeting and delivered on return. "Done" or "later" works without remembering the snooze phrase. |
| 7 | App-trigger reminder ([ui_reactions.py:379](../nikki/ui/ui_reactions.py#L379)) | Raw thread → `tts.say` | Same reminder proposal path | Consistent behavior. |
| 8 | Meeting joined | Quiet mode, then nothing | New `meeting_ended` (Meet tab or app focus leaves) → `CHECK_IN` goal | Held reminders delivered, then "How was standup?" |
| 9 | Long coding stretch | Separate app-focus quips | Journal coding minutes + `SUPPORT_FOCUS` goal; `build_success` → `CELEBRATE` | Quiet while you work, happy when it compiles, and the recap knows "4 hours on the backend". |
| 10 | Lock / idle → unlock | Generic `welcomed_back` line | Journal segments: welcome-back reads the previous segment and held proposals | "Welcome back. You had a reminder while you were away: call mom." |
| 11 | `habit_detected` | Observation line | Proposal offering an action, plus `habit_offer` thread → `app_launcher.open_app` | "It's about 2. You usually open Figma. Want it?" |
| 12 | `goal_changed` | No listener | Quip pools by goal, wander, proposal weights | No "let's play!" while napping. |
| 13 | `gold_alert` | No listener | Proposal (respects focus/meeting) + journal | Gold news arrives when you're free. |
| 14 | `weather_state` rain + meeting later today | Two unrelated reactions | Brain merge rule (weather + agenda) | "Rain at 5, and you have that meetup. Umbrella?" |
| 15 | "Weather" with no city ([commands.py:730](../nikki/automation/commands.py#L730)) | Asks "Weather where?" | Check `semantic_memory.facts_for("lives_in")` first | She uses what she already knows about you. |
| 16 | Every command reply | `tts.say`, not recorded | `respond()` → mood performance + journal + `action_done` | Replies carry her mood, and everything is remembered. |
| 17 | Every proactive line | Not in conversation | `nikki_said` → journal → conversation history | Tap after "Nice song!" and say "who sings it?" — she knows what "it" is. |
| 18 | LLM context ([llm.py:110](../nikki/ai/llm.py#L110)) | Mood, needs, 5 habit events | + identity, facts, journal tail, open threads, goal, reminders, agenda | The AI reply sounds like the same Nikki who was there all day. |
| 19 | Nod/shake coordinator | Unwired | Publish `head_nod`/`head_shake` while the camera is already open → `threads.resolve(gesture=...)` | Nikki asks, you nod, done. |
| 20 | Notifications during focus | Ignored or reacted to one by one | Journal; brain batches them for after focus | "You got 3 messages while you were heads-down." |

---

## 7. What a connected day looks like

The same features as today, connected:

- **09:02 — unlock.** Brain merges three proposals: "Morning! Rain later,
  and standup's at 9:30. What are we starting with?" A `plan_today` thread
  opens.
- **09:03 — tap.** No re-greeting, because the thread is open. "The auth
  bug." → "Got it, the auth bug. Opening VS Code." The journal records
  today's focus.
- **09:30–10:00 — meeting.** Quiet mode. The 9:40 stretch reminder is held,
  not spoken into the meeting.
- **10:01 — meeting ends.** `CHECK_IN`: "While you were in standup: stretch
  reminder." A `reminder_ack` thread opens. Tap: "done."
- **10:05–12:10 — coding.** `SUPPORT_FOCUS`: no quips, she sits by the
  editor. A build succeeds, and she cheers silently.
- **12:15–13:00 — away (idle).** Segment closed. She naps.
- **13:00 — return.** "Welcome back. Still on the auth bug?"
- **18:00 — recap.** "About 4 hours on the auth bug, standup, and one DSA
  interview round at 6 out of 10. Want to practice arrays tomorrow at 9:15?"
  You nod. The reminder is set.
- **Next morning** the briefing opens with it.

Every line came from something earlier in the same session, and fed
something later.

---

## 8. Phased roadmap

Each phase is independently shippable, keeps the keyword fast path and
offline mode, and keeps the existing suite green. Sizes: **S** ≈ one focused
session, **M** ≈ 2–3, **L** ≈ 4+.

### Phase A — One voice, one record (foundation) · M

1. Add `respond()` / `ActionResult`. Mechanically route `handle()`'s 85
   `tts.say`/`perform` calls through it. Keep the text the same; only the
   path changes. Command replies now carry mood via `tts.perform`.
2. Publish `user_said` (in `handle()`) and `nikki_said` (in `respond()`,
   `_say_ambient`, and the direct `tts.say` calls in [bubble.py](../nikki/ui/bubble.py)
   and [ui_reactions.py](../nikki/ui/ui_reactions.py): reminders, briefing,
   recap, break, long session, guard).
3. Add `SessionJournal` and subscribe it. Point `ConversationContext`
   history at it.
4. Tag every `handle()` branch with an intent name and publish
   `action_done(intent, ok)`.
5. Fill payload gaps: game name on `game_win`/`game_loss`; record
   `interview_ended` → episodic; listeners for `goal_changed` and
   `gold_alert`.

**Tests:** journal unit tests; e2e: one command and one ambient line both
land in the journal and the conversation history.

### Phase B — Open threads: she remembers what she asked · M

1. Add `ThreadStore`. Replace `_resolve_clarification` with thread
   resolution. Delete or revive its dead branches.
2. Tap flow: skip the greeting when the last interaction was under ~90s ago
   or a thread is open, then route to `threads.resolve`.
3. Convert the question-asking lines to threads: break offer, briefing
   close, "weather where" (after checking semantic memory first), reminder
   ack, and (later) habit offer.
4. Depends on decision §9.1: follow-up listen window and/or nod/shake as
   yes/no.

**Tests:** thread lifecycle (open, resolve, expire); tap-flow greeting
suppression; each converted line opens the right thread.

### Phase C — One brain decides what's next · M–L

1. `Proposal` + `brain.propose()`. Move proactive sources off direct
   `tts.say`, one source per step. Start with reminders, because they're
   currently lost while you're away.
2. `decide_next()` with scoring, defer/expire, merge keys, and
   `user_controls` threshold mapping. Trigger it on the tick and on
   `welcomed_back`, focus-mode change, and `meeting_ended`.
3. Add `meeting_ended` detection.
4. User-serving goals (§5.5) and `goal_changed` consumers (quip pools,
   proposal weights).

**Tests:** pure `decide_next` table tests (held while locked, merged at
unlock, quip expires, reminder survives a meeting); regression check that
ambient lines per hour don't go up.

### Phase D — Memory that talks back · M

1. Episodic records for meaningful moments: interview, meeting, long coding
   stretch, reminder done/snoozed, plan-today answered.
2. Recap and briefing read from `journal.today_summary()` + episodic, and
   cross-reference each other (morning plan ↔ evening recap).
3. Welcome-back and next-day callbacks from journal segments and episodes.
4. Commands consult semantic memory before asking (weather, time-in, and
   project names).

**Tests:** recap/briefing content from a seeded journal; callback lines
only when supported by real entries (never invented).

### Phase E — Intent registry (prerequisite for F) · M–L

Turn `handle()`'s `if/elif` chain into a declarative table of
`IntentHandler(name, match, run → ActionResult, risk)`, in the same style as
`reactions.REACTIONS`. Move one HELP_SECTIONS group at a time, using the
existing `tests/test_commands_*.py` files as the safety net. Ordering rules
that the current chain encodes implicitly (e.g. "full system report" before
"cpu") become explicit priorities.

### Phase F — LLM as planner with tools (optional, key-gated) · L

1. Richer `build_context`: identity, facts, journal tail, open threads,
   goal, pending reminders, today's agenda.
2. Expose low-risk intents from the registry as tools (set reminder, open
   app, weather, search, play music, start interview, remember fact, list
   reminders, system status, focus mode). Medium-risk (lock screen) needs
   confirmation through a thread. Destructive actions are never exposed.
3. Let the model open threads and schedule follow-ups ("I'll check back
   after your meeting"), and journal every tool call.
4. The keyword fast path still runs first, and the no-key mode still works.

**Example unlocked:** "I've got an interview tomorrow at 10, help me get
ready" → sets a 9:15 reminder, starts a DSA warm-up on your weakest topic,
and the evening recap mentions it.

### Recommended order

A → B → C → D, with E done in parallel whenever convenient, then F. A and B
alone fix most of the "she forgets immediately" feeling. C fixes the "lines
pile up or get lost" feeling. D makes days connect to each other.

---

## 9. Open decisions (yours to make)

1. **Hearing the answer to Nikki's own questions.** The core identity says
   the mic opens only on tap.
   - *(a, recommended first)* Keep tap-only. The next tap resolves the open
     thread. No privacy change.
   - *(b)* After Nikki asks a direct question, open the mic for about 5s with
     the visible listening pose. It's still never unprompted, but it's a
     change to the stated guarantee.
   - *(c)* Nod/shake only, and only when the camera is already on for
     gestures or hand play.
2. **Journal persistence.** Session-only (simpler) vs. per-day JSONL with
   about 14 days of retention. Persistence is needed for "yesterday you...".
   Recommended: persisted, and covered by the existing forget/clear
   commands.
3. **LLM tool permissions.** Which intents may run without a spoken
   confirmation.
4. **Proactivity ceiling.** Confirm that the existing Quiet / Balanced /
   Playful / Very Social presets should govern the brain's speaking
   threshold.

---

## 10. Guardrails

- **Connected doesn't mean chattier.** The brain should merge and defer, so
  total ambient speech per hour stays flat or drops. Measure it in the debug
  HUD.
- **Don't rewrite features.** Reminders, games, interview, gestures,
  performance, and the reaction table all stay. They only change where their
  output goes.
- **Offline-first.** Phases A–E work with no LLM key.
- **Brain decides, existing systems execute.** New modules return decisions
  and results. They never touch sprites or TTS directly.
- **Privacy.** The journal holds summaries (intent names, app names,
  topics), never keystrokes, screen content, or audio. It's covered by every
  forget/clear command.
- **Incremental migration.** One source or intent group per step, with the
  test suite green after each one.

# Interview Buddy — End-to-End Flow & Improvement Notes

Source: [nikki/companion/interview.py](../nikki/companion/interview.py), wired into
[nikki/automation/commands.py](../nikki/automation/commands.py) (dispatch) and
[nikki/ai/character.py](../nikki/ai/character.py)/`NikkiState` (holds the
`interviews: InterviewStore` instance). Persisted to `data/interviews.json`.

Each section below is one "tab" of the pipeline: what it does today, the
exact code it lives in, and improvement ideas to consider.

---

## 1. Voice entry points

**File:** [nikki/automation/commands.py:528-569](../nikki/automation/commands.py)

Four spoken intents, matched by substring before falling to the LLM
fallback:

| Phrase pattern | Behavior |
|---|---|
| `"interview" + ("stats"/"progress"/"how am i doing")` | `interview.describe_stats(...)` |
| `"practice my weak topic"` | picks `weakest_topic()`, starts a session |
| `"interview" + ("revise"/"review") + ("last"/"previous")` | replays `revision_config()` |
| `"interview" + ("start"/"mock"/"practice"/"interview me")` | `parse_config(spoken_text)` → new session |

**Improvements to consider**
- No **cancel/pause mid-interview** intent — once `run_interview` starts,
  it's a blocking loop with no way to bail out on a bad day.
- No **explicit topic list / "what topics can I practice"** voice help
  beyond the static Help text — a user has to already know the topic
  vocabulary in `_TOPIC_ALIASES`.
- Intent matching is all substring-based (`"interview" in text`); a phrase
  like *"I don't want an interview right now"* could still misfire on the
  start branch. Same class of risk as the rest of `commands.py`, but worth
  a regression test given interview sessions are long/committing.
- No confirmation before a long (60-min/15-question) session starts — an
  accidental "start a 60 minute interview" is expensive to undo.

---

## 2. Config parsing

**File:** [nikki/companion/interview.py:78-117](../nikki/companion/interview.py)

`parse_config(text)` extracts topic/level/type/duration from one spoken
sentence via longest-phrase-first alias matching + a duration regex
snapped to `{5,15,30,60}` minutes.

**Improvements to consider**
- Duration snapping always rounds to nearest of 4 fixed slots — "20
  minutes" silently becomes 15. Fine for voice UX, but there's no
  spoken confirmation of what was actually chosen (see §4 opener — it
  does state it, so this is more minor).
- `itype` inference is special-cased only for `system design` and `hr`
  topics (interview.py:104-108). Other topic→type pairings that are
  almost always one type in practice (e.g. `devops` skewing technical,
  `communication` skewing behavioral) fall back to `"mixed"` and pull
  from `_GENERAL_QUESTIONS`/wrong-flavored LLM prompt.
- No negative/correction handling — if the user says two topics in one
  sentence ("react not node"), the alias scan just takes the first match
  by phrase length, not by intent.
- `_TOPIC_ALIASES`/`_QUESTION_BANK` topic lists are hand-maintained and
  must stay in sync (a topic alias with no bank entry silently falls back
  to `_GENERAL_QUESTIONS` — see §3).

---

## 3. Question sourcing (offline bank vs LLM)

**File:** [nikki/companion/interview.py:124-207, 265-276](../nikki/companion/interview.py)

- Offline: `_bank_questions()` shuffles a fixed per-topic list (4-5
  questions), padded with `_GENERAL_QUESTIONS` if the topic pool is
  smaller than the session's question count.
- Online: `_llm_question()` asks the model for one question at a time,
  given the questions already asked, so it can vary follow-ups.

**Improvements to consider**
- **Bank is small and static** — `java`/`python`/`postgresql`/etc. each
  have only 4 questions. A 60-minute/15-question offline session will
  necessarily repeat or lean heavily on `_GENERAL_QUESTIONS` padding
  (interview.py:201-205), which is a noticeably worse experience than the
  LLM path for the exact users who don't have an API key.
- No **difficulty scaling by `level`** in the offline bank — the same 4
  questions are shown to a "beginner" and a "lead" for a topic; only the
  LLM path actually varies with `config.level`.
- No **coding-type question dressing** — an `itype="coding"` session pulls
  from the same topic bank as `"technical"`; there's no bank content that
  reads as an actual coding prompt (e.g. "write a function that...").
- LLM path has no de-dup guard beyond prompting "don't repeat" — nothing
  checks the returned question against `asked` before using it.

---

## 4. Interview loop

**File:** [nikki/companion/interview.py:393-463](../nikki/companion/interview.py) `run_interview()`

One question → spoken → `listen_fn()` (25s phrase limit / 10s timeout,
[commands.py:233-250](../nikki/automation/commands.py)) → feedback → next, for
`question_count(duration_min)` questions, then a closing summary line.

**Improvements to consider**
- **No mid-session persistence.** If the app crashes, closes, or the user
  quits partway through, the entire session (including answers already
  given) is lost — `store.add_session()` only runs at the very end
  (interview.py:462). A per-question incremental save would survive a
  crash and also enable a future "resume interview" intent.
- **No timeout/silence handling feedback loop** — if `listen_fn()` returns
  `""` (timeout), the session just records an empty answer and moves on
  with generic "I didn't catch an answer" feedback; there's no retry or
  "want me to repeat the question?" branch.
- Fixed pacing: no way to ask for more time on a specific question, or to
  skip one, without going through the full question count.
- `question_count()` (interview.py:120-121) has a hardcoded 4-minute
  fallback for unmapped durations that can never actually be hit today
  (parse_config always snaps into the map) — effectively dead code /
  latent bug if the map or snapping logic ever changes independently.

---

## 5. Feedback (per-answer)

**File:** [nikki/companion/interview.py:210-216, 278-286](../nikki/companion/interview.py)

- Offline: `_heuristic_feedback()` — purely word-count based (0 words /
  <8 words / else), three canned responses.
- Online: `_llm_feedback()` — 1-2 sentence LLM critique per answer.

**Improvements to consider**
- The heuristic is **length, not content** — a confident, wrong, 20-word
  answer scores the same feedback tier as a correct one. This is the
  single biggest quality gap in the no-API-key path, and it's the
  *default* experience for anyone who hasn't configured
  `NIKKI_LLM_API_KEY`.
- No topic-keyword matching even as a cheap middle ground (e.g. checking
  the answer mentions concepts from the question) before falling all the
  way back to word count.

---

## 6. Session summary & scoring

**File:** [nikki/companion/interview.py:219-234, 289-307](../nikki/companion/interview.py)

- Offline: `_heuristic_summary()` — score is `(answered/total)*60 +
  min(40, avg_words*2)`, weak areas / strengths derived from average word
  count only.
- Online: `_llm_summary()` — asks the model for strict JSON
  (`overall_score`, `strengths`, `weak_areas`, `missed_concepts`,
  `suggestions`), with `json.loads` validated for a dict with
  `overall_score`.

**Improvements to consider**
- Same content-blindness as §5: the offline score literally cannot
  distinguish a correct answer from a confident wrong one of the same
  length — worth flagging explicitly to users so the offline score isn't
  read as a real assessment.
- `_llm_summary` failure mode (`ValueError`/missing key) silently falls
  back to the heuristic (interview.py:432-434) with no indication to the
  user that the "real" evaluation failed for this session — a score of,
  say, 45 could be either a genuine LLM judgment or the length heuristic,
  and there's no field in the saved record marking which one produced it.
  Worth adding a stored `"scored_by": "llm"|"heuristic"` field, both for
  user transparency and for future `weakest_topic()`/stats accuracy
  (mixing two very different scoring scales in one average is noisy).
- `missed_concepts` is captured from the LLM but never surfaced anywhere
  (not in the closing spoken line, not in `describe_stats`) — currently
  write-only data.

---

## 7. Persistence — `InterviewStore`

**File:** [nikki/companion/interview.py:312-388](../nikki/companion/interview.py)

Load-once/save-on-every-write over `data/interviews.json` (list of
session dicts), same pattern as `reminders.ReminderStore`.

**Improvements to consider**
- Unbounded growth — every session appends forever with no archiving/
  pruning, and the whole list round-trips through `save_json_atomic` on
  every single write (interview.py:321-323). Fine at dozens of sessions,
  but worth a cap or migration to an indexed store if this is meant to
  scale to months of daily practice.
- No schema versioning on the record dict (interview.py:446-461) — adding
  a field like the `"scored_by"` suggestion above, or changing a key
  name, has no migration path for already-saved sessions; `stats()` etc.
  all use `.get()` defensively, which masks this but doesn't solve it.

---

## 8. "Smart learning" hooks

**File:** [nikki/companion/interview.py:335-377](../nikki/companion/interview.py)

- `recall_line(topic)` — one-line callback to last session's first weak
  area for that topic.
- `weakest_topic()` — lowest-average-score topic across all history.
- `revision_config()` — replays the most recent session's config at a
  short 5-minute slot.

**Improvements to consider**
- `weakest_topic()` averages **raw scores across sessions of possibly
  different `type`/`level`** for the same topic — a "beginner hr" 90 and
  a "lead hr" 40 average to a misleading 65, and ties break alphabetically
  rather than by recency (interview.py:362) — an old single bad session
  can permanently anchor "weakest topic" even after real improvement,
  since there's no recency weighting.
- `recall_line` only ever surfaces the **first** weak area
  (`weak[0]`, interview.py:343) — if a session logged multiple weak
  areas, the rest are never referenced anywhere.
- No equivalent "recall a strength" — the hook is purely deficit-framed;
  a mixed positive/constructive opener might land better.

---

## 9. Stats / progress reporting

**File:** [nikki/companion/interview.py:379-388, 466-478](../nikki/companion/interview.py)

`stats()` → total/avg/last score + topics practiced list;
`describe_stats()` renders it as one spoken sentence
(voice-triggered by "interview stats"/"progress"/"how am i doing").

**Improvements to consider**
- No trend info ("improving" vs "plateaued") — `avg_score` and
  `last_score` alone can't tell the user whether they're getting better,
  only where they stand right now.
- No per-topic breakdown in the spoken summary — `topics_practiced` is
  just a name list, not "your best topic is X, weakest is Y", even though
  `weakest_topic()` already exists and could be folded in here for free.
- Everything here is voice-only; there's no visual/dashboard surface (the
  repo's `gold_dashboard.html` doesn't reference interview data at all)
  for a user who'd rather scan a written history than have it read aloud.

---

## 10. Test coverage

**Files:** [tests/test_interview.py](../tests/test_interview.py),
[tests/test_commands_interview.py](../tests/test_commands_interview.py)

Covers: config parsing/aliases, offline bank fallback, heuristic
feedback/summary, store methods (`recall_line`, `weakest_topic`,
`revision_config`), and the two newer dispatch branches
("practice my weak topic", "revise my last interview").

**Improvements to consider**
- No test exercises the **LLM-backed path** (`_llm_question`,
  `_llm_feedback`, `_llm_summary`) with a mocked `llm.chat` — everything
  today is `llm.available() -> False`, so regressions in the "has an API
  key" branch (the presumably higher-value experience) wouldn't be
  caught.
- No test for `_llm_summary`'s malformed-JSON fallback path specifically
  (`json.loads` raising, or a dict missing `overall_score`) even though
  that's a named, deliberate contract in the code.
- No test for the "start interview" main dispatch branch itself
  ([commands.py:564-569](../nikki/automation/commands.py)) — only the two side branches
  (weak-topic, revise) are covered by `test_commands_interview.py`.

---

## Suggested priority order

1. **§5/§6 — offline feedback quality** (content-blind scoring is the
   default experience for anyone without an API key; biggest UX gap).
2. **§4 — incremental session persistence** (data loss on crash mid-
   session is the most damaging failure mode).
3. **§10 — LLM-path test coverage** (currently the entire "good" path is
   untested).
4. **§8 — recency-aware `weakest_topic()`** (cheap fix, meaningfully
   better "smart learning" behavior).
5. Everything else (§3 bank depth/difficulty scaling, §9 dashboard
   surface, schema versioning) as follow-on polish.

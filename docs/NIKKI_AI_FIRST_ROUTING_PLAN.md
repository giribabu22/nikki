# Nikki AI-First Routing Plan: the model decides every request

- Date: 2026-12-09
- Ask: "I want Nikki to work like an AI agent." Choices made: **an AI decides
  every request**, using **local models only** for that decision.
- Builds on: [NIKKI_COMPUTER_AGENT_PLAN.md](NIKKI_COMPUTER_AGENT_PLAN.md) (A0–A6
  done) and [NIKKI_COMPUTER_CONTROL_V1_REVIEW.md](NIKKI_COMPUTER_CONTROL_V1_REVIEW.md) (C1–C7 done).

## 1. Where Nikki stands

Nikki already has the parts of an agent:

| Part | Where | State |
|---|---|---|
| Tool-calling planner over the intents (44 tools, up to 5 steps) | `nikki/ai/planner.py` `AIPlanner.plan_and_run` | works, but runs **last** |
| Multi-step agent: step loop, verifier, approvals, audit, stop | `nikki/agent/task_runner.py` and others | works, reached through `run_task` |
| About 200 fixed intents with risk tiers | `nikki/automation/command_intents.py` | the main path today |
| Tool permissions | `nikki/agent/tool_registry.py` | applied to planner tools |

What keeps Nikki from feeling like an agent is the order in
`commands.handle()`. A regex (`goals._ACTION_RE`) and the intent matchers decide
first. The model only gets a request when no keyword matched. So wording the
keywords don't know becomes chat instead of an action. Measured on 2026-12-09:

| Request | Keyword path today |
|---|---|
| "put on something relaxing to listen to" | chat; no music |
| "can you fire up vs code for me" | chat; nothing opens |
| "do i need an umbrella today" | chat; no weather lookup |
| "it's too loud" | chat; volume unchanged |
| "ping me tomorrow morning about the invoice" | `MCP_PING` (wrong tool) |
| "open github in a new tab" | `OPEN_APP` (wrong tool) |

## 2. Measurements (2026-12-09, this PC: RTX 4060 8 GB, 32 GB RAM)

The test set has 44 requests: commands, paraphrases, chat that must call no
tool, and multi-step goals. Each model made one tool-choice call through
Ollama with temperature 0. The script is in the session scratchpad; G1 makes
it a repo script.

| Router | Correct | Median | p90 |
|---|---|---|---|
| Keyword path (today) | about 28/44 | <10 ms | <10 ms |
| qwen2.5:1.5b-instruct, current planner tool set | 30/44 | 0.62 s | 0.80 s |
| qwen2.5:3b, current tool set | 35/44 | 0.77 s | 1.32 s |
| qwen2.5:7b-instruct, current tool set | 36/44 | 1.08 s | 1.98 s |
| qwen2.5:3b, clean tool set and examples | 36/44 | 0.66 s | 0.76 s |
| **qwen2.5:7b-instruct, clean tool set and examples** | **43/44** | **0.81 s** | **1.00 s** |

What the numbers say:

1. **Speed is fine on this GPU.** About 1 s for a full decision.
2. **The tool list matters as much as the model.** `tool_definitions()` adds
   MCP tools such as `get_wifi_details`, `open_editor_file` and
   `detailed_system_summary`, which pull small models off course. A clean list
   for the routing decision, plus about ten examples, took the 7B model from
   36 to 43.
3. **Keywords and the model fail differently.** Keywords are exact on standard
   wording and blind to paraphrase. The model handles paraphrase and
   sometimes over-acts on chat ("tell me a joke" went to `web_search`). The
   two together beat either alone.
4. **The examples were written by the same person as the test set.** 43/44 is
   an upper bound until G1's larger, unseen test set confirms it.
5. On an 8 GB CPU-only PC (the product target), 7B is too slow. There the
   3B model plus the keyword fast path is the floor (section 4).

## 3. Target flow

```
handle(text)
  safety first, unchanged: mute, crisis, open thread, resume
  1. Exact fast path:    standard wording of a precise intent ("open notepad",
                         "take a screenshot", "stop music") runs at once, no model
  2. AI router (local):  ONE call -> {tool + args} | {chat} | {ask: question}
       tool      -> AIPlanner executes through the intent handlers
                    (same risk tiers, confirmations, audit)
       run_task  -> TaskRunner (multi-step: web, files, apps)
       chat      -> streamed conversational reply, as today
       ask       -> one clarifying question instead of a guess
  3. Fallback:           router model missing, slow (>3 s) or erroring
                         -> today's keyword path, unchanged
```

Rules:

- The router role is **local only**: `router.endpoints_for("route")` returns
  local endpoints whatever `NIKKI_LLM_BACKEND` says. Nothing about which tool
  to use leaves the PC.
- The exact fast path is an allow-list of intents where a keyword match is
  right more than 99% of the time on standard wording (measured in G1), not
  "any keyword match".
- Safety doesn't change: the router chooses, and the existing handlers,
  `tool_registry.allowed`, approvals and risk tiers still decide whether it runs.
- Every decision is traced ("I picked play_music because …") in the existing
  `_trace_scope` and shown in the Hub.

## 4. Model choice

| Hardware | Router model | Why |
|---|---|---|
| NVIDIA GPU with ≥6 GB free | qwen2.5:7b-instruct (4.7 GB, Apache-2.0, installed) | 43/44, under 1 s |
| Otherwise | qwen2.5:3b (1.9 GB, Qwen Research licence: flag, don't decide) | 36/44; keyword fast path carries more |
| Ollama down or no model | none: today's keyword path | never worse than today |

`NIKKI_ROUTER_MODEL` overrides it. The model stays loaded (`keep_alive` 30m)
and is warmed at startup so the first request isn't slow.

**Video memory:** `.env` has `NIKKI_LOCAL_LLM_DEVICE=gpu` for Gemma, and
Whisper may also use the GPU. 7B (about 4.7 GB) plus Gemma won't both fit in
8 GB. G3 checks free memory and drops to 3B instead of thrashing.

**Your chat brain:** `.env` sets `NIKKI_LLM_BACKEND=cloud`. This plan makes the
*decision* local only and leaves chat replies as configured. Switching chat
to local is a separate one-line `.env` change, if you want it.

## 5. Tasks

One commit each, tests green, a Hub surface for each user-facing piece.

| # | Task | Files | Size |
|---|---|---|---|
| G1 | **Routing test set and script.** 150+ requests in `tests/data/route_cases.jsonl`: commands, paraphrases, Hinglish, negations ("don't play music"), chat, follow-ups ("play his songs"), multi-step. At least half are never used as examples. `scripts/route_eval.py` scores keyword, 3B and 7B, writes `docs/ROUTING_MEASUREMENTS.md`, and gives each intent a fast-path precision. | new | M |
| G2 | **Clean routing tool list.** `planner.route_tools()`: the 44 static tools plus `run_task`, without MCP extras, `ask_user`/`propose_later`/`recommend`, and with tighter descriptions. Holds about 12 examples that aren't in G1's unseen half. | `ai/planner.py` | S |
| G3 | **Local router role and model choice.** Add a `route` role in `ai/router.py` (local only), choose the model by hardware and free video memory, `NIKKI_ROUTER_MODEL`, warm-up and keep-alive. | `ai/router.py`, `ai/llm.py`, `core/settings.py` | S–M |
| G4 | **`nikki/ai/request_router.py`.** `decide(text, history) -> Decision(kind, tool, args, question, latency, reason)`: one call with a 3 s budget and `None` on failure. Pure and unit-tested with a fake model. | new | M |
| G5 | **Flip `handle()`.** After the safety checks: exact fast path, then `request_router.decide`, then execute (`AIPlanner.execute_tool`, `run_task` to TaskRunner, chat to `_stream_ai_reply`, ask to `_ask`), then fall back to today's chain. Behind `NIKKI_AI_FIRST` (on by default once G1 passes). A small hook in `commands.py`; the logic stays in G4's module. | `automation/commands.py` | M |
| G6 | **Fast-path allow-list.** Built from G1's per-intent precision. Includes `_SHORT_ONLY_INTENTS`/negation handling so "i don't want any music" never plays music. | `automation/commands.py` | S |
| G7 | **Hub: "How Nikki decides".** AI Brain page: AI-first on/off, router model and video memory, the last 20 decisions (request, path, tool, ms), and "That was wrong" feedback to `data/routing_review.tsv` (the file exists already). | `ui/…hub` page | M |
| G8 | **Prove it live.** Run in the live app (after Nikki restarts and `pip install -r requirements.txt` brings Playwright 1.65). Type 40 phrases into Hub chat and record path, tool and latency. Update this doc's status. | docs | S |

Gate before G5 is on by default: on G1's unseen half, **AI-first ≥ 95%
correct**, **no chat request does an action** (false actions matter more than
missed ones), and **p90 decision ≤ 1.5 s on this PC**.

## 6. Risks

| Risk | Mitigation |
|---|---|
| Model acts on chat ("tell me a joke" → search) | Gate counts false actions separately; chat examples in G2; risk tiers still confirm anything that isn't LOW risk |
| Extra latency before every chat reply (~0.8 s) | Social-cue fast path (greetings, thanks, feelings already caught by `social_cues`) goes straight to chat |
| Overfit examples | G1 holds out half the cases; the examples come from the other half |
| Video memory contention with Gemma or Whisper | G3 checks free memory and drops to 3B |
| The concurrent session's work in `commands.py`, `task_runner.py`, `router.py`, `llm.py` (cloud escalation, interview) | Logic lives in new modules; `commands.py` gets one small hook; commit through the private index and replay onto HEAD; G3 waits until the escalation work is committed |
| 8 GB CPU-only installs | 3B plus a larger fast path; never worse than today because of the fallback |

## 7. Status (2026-12-10)

| # | State | Where |
|---|---|---|
| G1 | done: 189 cases in three splits (dev 69, holdout 75, fresh 45) | `tests/fixtures/ai_routing_cases.jsonl`, `scripts/ai_route_eval.py`, `docs/ROUTING_MEASUREMENTS.md` |
| G2 | done: the routing tool list is the 42 static tools plus `run_task`, with 15 examples, none from the holdout or fresh split | `nikki/ai/request_router.py` |
| G3 | done, but in `request_router.py` rather than `ai/router.py` (the other session is editing that file) | `pick_model`, `router_model`, `warm` |
| G4 | done | `request_router.decide` / `plan` / `route` |
| G5 | done, on by default (`NIKKI_AI_FIRST=true`); with no 7B and no GPU room it does nothing | `commands.handle`, `main._prepare_brain` |
| G6 | done, as rules rather than a measured per-intent list: 3 words or fewer, or within 0.9 of a Help phrase, plus the existing overreach and negation guards | `request_router.pre_route` |
| G7 | done: switch, model state with "Load now", the last 10 decisions, "That was wrong" to `data/ai_routing_feedback.jsonl` | `nikki/ui/ui_hub_routing.py` |
| G8 | partly done: real `commands.handle()` in a separate process with the real model, scratch data and volume stubbed. **Not** in your running app, which runs code from before this change and needs a restart | session scratch script |

Results with realistic history (the previous 2 exchanges), qwen2.5:7b-instruct on the RTX 4060:

| Split | Keyword path | AI-first | False actions on chat | Asked first |
|---|---|---|---|---|
| dev (tuned on) | 49/69 | 69/69 | 0 | 0 |
| holdout (looked at once, then fixed) | 34/75 | 70/75 (93%) | 0 | 2 |
| fresh (run after all tuning) | 26/45 | 44/45 (98%) | 0 | 3 |
| all | 109/189 (58%) | 183/189 (97%) | 0 | 5 |

Median decision 0.67 s, p90 1.08 s. qwen2.5:3b scores 156/189 with 3 false actions, so it stays opt-in (`NIKKI_AI_FIRST_SMALL`).

What changed from the plan:

- **No `ask` decision from the model.** Asking is a rule instead. A request with no action word that would create something or interrupt (reminder, note, to-do, fact, goal, task, terminal, interview, lock, close, focus mode) is asked first ("Do you want me to set a timed reminder?"). It runs directly when the keyword match names the same intent.
- **The router runs commands the way your voice does.** A chosen tool becomes its command text and goes through `REGISTRY.dispatch` with your real source. The confirmations are the same as speaking the command, not the planner's ask-before-every-medium-risk rule. High-risk intents go back to the old flow.
- **History only for referring words.** History is sent only when the new line contains that, this, him, her, them, there and similar words, and as reference text in the user turn, never as earlier chat turns. As earlier turns, the model answered older lines (seen live: "what's on my plate" got the weather). In the system text, it slowed decisions to about 2 s.
- **Fixed on the way:**
  - the planner's `get_weather` with no city mapped to nothing;
  - `snap_window` with no app mapped to nothing;
  - "skip this track" matched Cancel;
  - "translate good night…" matched Good-night.

Open:

- `test_every_intent` fails at HEAD on ACTIVE_FIND and WHAT_CAN_WE_DO_HERE, from cab2b4d. Not this work.
- "can you stop talking about music" still mutes Nikki: the mute rule runs before routing.
- Restart Nikki, then run `pip install -r requirements.txt` for Playwright 1.65, to use this in the app.

## 8. Agent behaviour in everyday commands (2026-12-10)

You asked for four things. Where each one stands:

| # | What | State | Where |
|---|---|---|---|
| H1 | Several steps per request ("open vs code and snap it left", "play lofi and remind me in 25 minutes") | done: the model may call up to 3 tools, and they run in order. A later step that would create or interrupt something runs only if the request names it (for example "remind me" in its own clause). Otherwise Nikki runs the earlier steps, then asks about it. A high-risk step sends the whole request back to the keyword path. If a step fails, the remaining steps are skipped, and Nikki names them. | `request_router.parse_all` / `plan_all` / `route`, `nikki/agent/everyday.run_steps` |
| H2 | Check it really worked | done, for both the router and the keyword path. Checks: a window appears for opened apps; YouTube Music's video is actually playing; reminders, notes and to-dos were saved; the volume moved; a book page opened. A question back ("which one?") isn't counted as a failure. Music and window steps get one retry. If the handler didn't already say it failed, Nikki says "That didn't work: …". Every check goes in the audit log. You can turn it off with `NIKKI_ACTION_CHECKS`. | `nikki/agent/everyday.dispatch_checked` |
| H3 | Agent rescue when a flow breaks | done for book search: a failed Google Books open goes to the browser agent, under the usual approval rules. Music now falls back to the first track link itself. Meet isn't handed over: the agent's browser is a separate profile that isn't signed in, so it can't join a call for you. | `everyday._rescue`, `web_actions.play_song` |
| H4 | Agent controls everywhere | partly done. Stop-everything from the hotkey, tray menu, Hub or API also stops a multi-step plan between steps. "what are you doing" includes the plan's step. The tray menu shows the current task or step, with Pause/Resume for web tasks. Multi-step plans show "Step 1 of 2" and a finish toast. **Not done:** a spoken "stop" can't cut into a plan, because voice commands queue behind the running command. Use the stop hotkey or the tray menu. | `control.stop_everything` / `status_line`, `ui_menu._refresh_task_button`, `everyday._toast` |

Hub: Brain › How Nikki decides has a "Check it really worked" switch. Recent decisions show each step's result ("ok + retried").

Verified on this PC:

- In a muted scratch browser, `play_song("lofi beats")` played and `music_playing()` confirmed it in 8.4 s.
- The window lookup finds File Explorer and doesn't find a made-up app.
- The volume reads correctly.

Re-measured on 2026-12-10 with qwen2.5:7b-instruct on the GPU, after two fixes: clear reminder wording ("nudge me in half an hour", "wake me up in 15 minutes") and a plain list command ("add renew passport to my tasks", "note that …") now run without asking. A sentence about someone else ("my boss keeps adding tasks to my list") always asks first. Eight new unseen cases were added (four single, four several-step):

| Set | Correct | False actions on chat | Asked first | Median / p90 decision |
|---|---|---|---|---|
| single requests | 186/193 (96%) | 0 | 4 | 0.83 s / 1.16 s |
| several steps | 23/24 | - | - | - |

Still wrong: "note that the meeting moved to friday and add prepare slides to my tasks". The model drops the note, calls add_todo, and adds a step nobody asked for (show the day), so the note is lost.

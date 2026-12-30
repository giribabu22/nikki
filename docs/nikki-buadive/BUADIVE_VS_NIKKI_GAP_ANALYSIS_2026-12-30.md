# BUA Dive vs Nikki: technical investigation and performance gap analysis

Date: 2026-12-30. Status: **investigation only, no implementation changed. Waiting for approval.**

| | BUA Dive | Nikki |
| --- | --- | --- |
| Source read | `AliSharjeell/BUADive`, `0a22885` (v5.0.0) and tag `v4.0.0` (`29e8112`) | working tree on `ci/p6-install-test`, HEAD `2ac80608` plus uncommitted work |
| Version measured | **v4.0.0**, the build installed on this PC | live app on this PC, `NIKKI_COMPUTER_BACKEND=native` |
| Planning model in the measured runs | `gemini-4-hydrogen` (low), cloud, through Antigravity | none for Paint (fixed skill); local `gemma4-e2b` for other desktop tasks |

How to read the evidence labels:

- **Measured**: timed on this PC, from BUA Dive's own trace, Nikki's database, or a benchmark written for this report.
- **Code**: read in the source, not run.
- **Estimate**: a projection. Nothing labelled estimate has been demonstrated.

BUA Dive paths below are relative to its `crates/` folder.

---

## 1. Summary

**BUA Dive isn't faster because its model answers quickly. Its model is slow. It is faster because each answer covers many actions, and each action costs milliseconds.**

Real Paint runs on this PC:

| | BUA Dive: "draw a village" | Nikki: "draw a house" |
| --- | ---: | ---: |
| Total | 35.6 s | 36.4 s and 49.7 s |
| Drawn | 26 strokes and 27 clicks, in colour | 9 strokes, one colour |
| Time to first action | 7.9 s | 0.2 s and 1.6 s |
| Time per stroke | **62 ms** | **about 2.9 s and 4.0 s** |
| Time spent waiting for a model | about 29.6 s | 0 s |

Nikki already starts sooner. It then spends about 46 to 65 times longer on each stroke, with no model involved.

Four causes account for most of the gap:

1. **Nikki observes the whole window three times per stroke.** Each observation runs the Rust capture and then the older Python capture of the same window.
2. **Nikki has no way to send several actions at once.** Paint draws one stroke per cycle, and the general agent's prompt requires "exactly one tool call per reply".
3. **Simple requests on the Tasks route go to a small model.** "Open Notepad" waited 3 to 21 s for a first action, and often failed.
4. **Nikki waits by polling.** It has no Windows event subscription.

The Rust engine is not the bottleneck: its round trip is 0.2 ms. The time is lost in how Python uses it. No new engine is needed.

**Model quality is a separate gap.** Fixing the four causes makes Nikki fast. It does not make `gemma4-e2b` able to plan a village. See decision 1 in section 13.

---

## 2. BUA Dive architecture

One Rust process, seven crates, about 95,000 lines at v5.

| Crate | Role |
| --- | --- |
| `buadive-app` | Tray, notch, companion window, CLI, updater, MCP server |
| `buadive-voice` | Microphone, Silero voice detection, local speech recognition, steering every three words or so |
| `buadive-agent` | Agent loop (`harness.rs`), tools (`executor.rs`), local commands (`local.rs`), gate, consent, verification |
| `buadive-providers` | Warm sessions for Codex, Claude, Antigravity and others; streaming parser |
| `buadive-uia` | Accessibility snapshot, live target check, window events |
| `buadive-cursor` | `SendInput`, drawing, screenshots, change detection, clipboard |
| `buadive-core` | Config, memory, trace, steering |

The decisions that matter for speed:

- **Batches.** The model returns `{"steps":[...]}`. The prompt asks for the complete task in one sweep.
- **No checks between steps where the layout can't move.** In Paint and similar apps, `step_needs_observe` in `harness.rs` skips observation between toolbar clicks and strokes, then checks once at the end.
- **One packet per stroke.** `draw_paced` (`buadive-cursor/src/input/windows.rs:785`) sends a whole stroke in a single `SendInput` call.
- **Streaming.** Safe steps such as `open_app` run while the model is still writing the rest.
- **Local commands.** `local.rs` handles opening, scrolling, tabs and navigation without a planning turn. A provider readiness check can still delay the first one.
- **Single-call snapshots.** `FindAllBuildCache` returns the visible tree in one cross-process call.
- **Events.** `watcher/windows.rs` hooks foreground and focus changes, only while a task runs.
- **Small images.** Verification uses a 360p frame. The village run sent two images, 77 KB in total.

Limits found:

- A blank or slow model turn blocks everything. The village plan took 16.5 s.
- Its Paint clicks use screen coordinates chosen by the model.
- "Verified" for a drawing means the model looked at a 360p image. Nikki's stroke check is stricter.
- Speech errors reached the agent as goals many times in this PC's session log.
- `consent.rs` asks before risky actions, but there is no equivalent of Nikki's bound, single-use approvals and signed audit log.

---

## 3. Nikki architecture (desktop control)

| Layer | Where | State |
| --- | --- | --- |
| Entry | `automation/commands.py`, `agent/control.py` | Voice and typed chat, plus the Tasks page and API |
| Direct actions | `automation/native_dispatch.py` | "Open X" and window commands, no planner. Used by voice and chat only |
| Task engine | `agent/task_runner.py` | Model loop, one tool per reply |
| Fixed skills | `agent/nuace.py`, `agent/skills/paint.py` | Observe, choose, validate, act, compare |
| Safety | `agent/gateway.py`, `approvals.py`, `policy.py`, `window_guard.py` | Strong. Keep unchanged |
| Driver | `agent/drivers/rust_ctl.py` | Validates and sends JSON lines to the sidecar |
| Native engine | `native/nikki-ctl`, `native/crates/*` | UIA, input, capture, OCR, tabs, change detection |
| Older path | `agent/apps.py`, `automation/ui_automation.py` | Python UIA and capture, **still called by the Rust driver** |

Strengths BUA Dive lacks: approvals bound to a target, a signed audit log, protected-window and password-field blocking, structured file tools with undo, exact pixel checks of strokes, and saved-file verification.

---

## 4. Execution flow

### BUA Dive

```mermaid
flowchart LR
  A[Speech, every 3 words] --> B{Local command?}
  B -->|yes| G[Execution gate]
  B -->|no| C[Snapshot, one call]
  C --> D[Cloud model streams steps]
  D -->|safe step, early| G
  D -->|full batch| G
  G --> E[Native actions, 13 to 60 ms each]
  E --> F{Layout can move?}
  F -->|no| E
  F -->|yes| C
  E --> V[One 360p check]
  V --> H[Done or repair]
```

### Nikki, Paint skill, repeated for every stroke

```mermaid
flowchart TD
  S[select: full observation 1] --> P[Policy and gateway inspection]
  P --> V[validate: full observation 2, plus Python hit test of both ends]
  V --> D[Rust drag: one line]
  D --> C[compare: full observation 3]
  C --> R[Write receipt and plan to the database]
  R --> S
```

What one "full observation" does (`rust_ctl.py:2096`):

```mermaid
flowchart TD
  A[Rust observe, 1 node] --> B[Rust screenshot]
  B --> B1[Walk up to the node cap]
  B1 --> B2[Password scan before]
  B2 --> B3[Capture and encode to a file]
  B3 --> B4[Password scan after]
  B4 --> C[Python app_snapshot: walk the UI again]
  C --> D[Python capture again, encode JPEG]
  D --> E[Discard the Python image, read the Rust file, base64 it]
```

### Where Nikki repeats work

| Point | Location | Waste |
| --- | --- | --- |
| Second UI walk and capture | `rust_ctl.py:2143` | About 1.05 s per observation |
| Full tree walk before each screenshot | `main.rs:1418` | Repeats the walk just done |
| Two password scans per screenshot | `main.rs:1439`, `main.rs:1516` | The safety is needed; separate passes are not |
| Three observations per stroke | `nuace.py:212`, `239`, `260` | The last one could serve as the next stroke's first |
| Launch polling | `adapters.py:1394` | Checks every 250 ms, then focuses separately |
| Model picks "open the app" | `task_runner.py` main loop | A direct route already exists |

---

## 5. Performance results

### 5.1 BUA Dive, "Open a paint up and draw a village" (measured, one run)

| Part | Time |
| --- | ---: |
| First snapshot, 80 nodes | 271 ms |
| First model turn | 9,195 ms |
| Open Paint (overlaps the first turn) | 1,880 ms |
| Main planning turn | 16,518 ms |
| 27 clicks | 1,104 ms (median 27 ms) |
| 26 strokes | 1,611 ms |
| Snapshot after the batch, 76 nodes | 245 ms |
| Model check of the picture | 3,911 ms |
| **Total** | **35,560 ms** |

Its own counters report 4,595 ms of execution, 2 images, 3 UI snapshots and 7 calls. The trace shows three model turns; what the other calls were is not recorded.

### 5.2 Nikki, "open paint and draw a house" (measured, database)

| Part | 23:39 run | 01:15 run |
| --- | ---: | ---: |
| Open Paint | 7.6 s | 8.4 s |
| Select pencil | 1.9 s | 2.6 s |
| 9 strokes, action time | 17.3 s | 23.7 s |
| Gaps between strokes | about 0.8 to 1.3 s each | about 1.1 to 2.1 s each |
| **Total** | **36.4 s** | **49.7 s** |

Eight earlier attempts that evening did not finish, one of them because the user moved the mouse. The coordinate and focus fixes landed in between. A later run was stopped by the user after two `stale_target` failures.

### 5.3 Nikki, all recent tasks (measured, database, since 2026-12-15)

| Route | Tasks | Verified | First action p50 / p90 | Gap between actions p50 | Total p50 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Model loop (`interactive`) | 159 | 42 (26%) | 6.2 / 19.8 s | 2.6 s | 15.6 s |
| Paint skill (`nuace`) | 20 | 7 | 0.1 / 0.4 s | 1.0 s | 19.6 s |
| Research | 46 | 17 | 1.6 / 9.5 s | 1.5 s | 18.2 s |

Many `interactive` tasks were test requests or misheard speech, so 26% is not a pure capability score. Of the 35 since 28 December: 8 verified, 8 stopped for drawing overlays instead of acting, 6 for repeating one step, 6 could not be verified, 7 other.

`app_open` took 4.6 s (p50) and 10.3 s (p90). An earlier validation measured the Rust launch at 354 ms.

### 5.4 Observation cost on the same Paint window (measured, read-only)

| Operation | Median |
| --- | ---: |
| Rust sidecar round trip | 0.2 ms |
| Rust observe, 1 node | 86 ms |
| Rust observe, 120 nodes | 438 ms |
| Rust screenshot (refused, see note) | 929 ms |
| Python UI walk, 120 controls | 1,225 ms |
| Python `app_snapshot` | **1,047 ms** |

Five runs each, Paint in the background, PC at about 65% CPU from other work. Absolute values are therefore high; the ratios are what matter. The screenshot was refused because Paint wasn't in front, but only after paying for the full safety scan.

### 5.5 One call versus one call per node (measured, 8 runs, same window)

| Method | Used by | Nodes | Median |
| --- | --- | ---: | ---: |
| `FindAllBuildCache` | BUA Dive | 162 | **199 ms** |
| Child and sibling walk | Nikki (`nikki-uia/src/windows.rs:196-207`) | 174 | 395 ms |

### 5.6 Live benchmark

**Not run.** A Calculator and scratch-canvas benchmark was prepared, but it needs the mouse and focus, and the PC stayed in use for the whole 25-minute wait. There are therefore no side-by-side live numbers in this report.

### 5.7 CPU and memory (measured)

| Process | Working set |
| --- | ---: |
| BUA Dive, app and voice | 142 MB |
| Nikki main process | 894 MB |
| Nikki local model server | 808 MB (4.5 GB private) |
| `nikki-ctl` | about 11 MB (earlier validation) |

BUA Dive's planning model runs in the cloud, so its small footprint leaves that cost out. CPU per task was not measured for either.

### 5.8 Necessary time versus overhead, one Nikki stroke

| | Time |
| --- | ---: |
| Observed total | 2.9 to 4.0 s |
| Needed: input, one combined check | 0.3 to 0.5 s (estimate) |
| Architectural overhead | the rest, roughly 85 to 90% (estimate) |

---

## 6. Root causes: the ten questions

1. **Why is BUA Dive faster?** One plan covers many actions, and nothing is re-read between them when the layout is fixed. 53 clicks and strokes took 2.7 s of tool time.
2. **Why does Nikki need more processing?** Three full observations per stroke, each done twice (Rust, then Python). Evidence: `nuace.py:212,239,260` and `rust_ctl.py:2143`.
3. **Is AI used where native code would be faster?** Yes, on the Tasks and API route. "Open Notepad" runs the model loop although `native_dispatch._open_steps` already does it directly. For Paint, no model is used.
4. **Do repeated screenshots add overhead?** Yes. A 9-stroke house takes at least 27 observations with two captures each. BUA Dive sent 2 images.
5. **Is the model asked things native code can decide?** Yes: which tool opens an app, and whether it opened. It was also offered overlay drawing tools, which stopped 8 of the last 35 tasks. This is partly fixed: direct app requests no longer get them.
6. **Can UIA replace coordinates?** For toolbars, menus, dialogs and forms, yes, and Nikki already does this better than BUA Dive in Paint. For the canvas, no.
7. **Can actions be batched safely?** Yes, when the window, target and layout are fixed and every action is of the approved kind. One approval already covers a whole drawing (`_paint_grant_covers`). Sends, deletes, saves and payments must stay single.
8. **Can events replace fixed delays?** Mostly. Nikki's Rust code has no `SetWinEventHook`. `wait_window_event` is a polling loop. Short input pacing (2 to 12 ms) should stay.
9. **Can model calls drop without losing intelligence?** Yes: direct routes for simple requests, and several steps per reply for the rest.
10. **Can Nikki recover without restarting?** Partly. It re-observes, refocuses and never blindly repeats input. But a failed check ends the task after three recoveries, and model-written plans have no targeted repair.

---

## 7. Technology comparison

"Avoid" means not worth adding now.

| # | Technology | BUA Dive (verified) | Nikki (verified) | Recommendation, cost and licence |
| ---: | --- | --- | --- | --- |
| 1 | Rust native engine | Whole app | Sidecar | Keep. About 11 MB |
| 2 | UI Automation | Main perception | Rust and Python | Optimize: one Rust path |
| 3 | Windows Graphics Capture | **Not used** | **Not used** | Avoid for now. Useful later for hidden or GPU windows |
| 4 | Win32 | Yes | Yes | Keep |
| 5 | `SendInput` | One packet per stroke | One call per point, 3 ms apart | Adopt packets |
| 6 | Accessibility tree | Offscreen items filtered in the query | Walked, then filtered | Optimize |
| 7 | UIA patterns | Invoke, Toggle, Select, Value, Expand | Same, plus Scroll | Keep |
| 8 | OCR | No engine. The model reads images | Windows OCR | Keep. A Nikki advantage |
| 9 | Computer vision | 96×54 brightness and edge comparison | Same sizes in `nikki-vision` | Use it more. No model needed |
| 10 | OpenCV | Not used | Camera and gestures, not desktop control | Avoid for desktop control. Large dependency |
| 11 | Windows OCR | Not used | Rust and Python versions | Keep the Rust one |
| 12 | ONNX Runtime | Voice detection only | Voice and embeddings | Keep as is |
| 13 | YOLO detection | Not used | Optional code in `yolo_controls.py` | Avoid. Check weights licence; Ultralytics is AGPL |
| 14 | Screenshot processing | Scaled while copying from the screen, 96p to 720p | `PrintWindow`, full size, then downscale | Add a fast path for visible windows |
| 15 | Coordinates | Canvas, and often palettes | Canvas only | Keep Nikki's approach |
| 16 | Semantic targeting | Short IDs, live check | IDs, live check, bound approval | Keep |
| 17 | Window and process control | Yes | Yes, more snap options | Keep |
| 18 | Clipboard | Text, image, files | Text, with owner checks | Add bulk paste for long text |
| 19 | Hotkeys | Yes | Yes | Keep |
| 20 | Browser automation | UIA on the open browser | UIA on the open browser | Keep. No Playwright |
| 21 | MCP | Exposes itself as a server | Uses and serves tools | Keep. Not for the fast path |
| 22 | Local and cloud models | Cloud main; optional local in v5 | Local main | Owner decision 1 |
| 23 | Vision-language models | Cloud; local 0.8B in v5 | Optional hint | Only when UIA is empty |
| 24 | Planning engine | Batch of steps | Plan, then one step per call | Adopt batches |
| 25 | Event-driven automation | `SetWinEventHook` | **None** | Adopt. Negligible memory |
| 26 | State machine | Execution gate | Phases, stricter | Keep |
| 27 | Async execution | Tokio throughout | Tokio in Rust, threads in Python | Keep |
| 28 | Parallel and batched work | Batched actions, background jobs | Files only | Adopt batches. Never parallel input |
| 29 | Semantic waits | Text appears, disappears or changes | Waits for a control, by polling | Extend, driven by events |
| 30 | Verification and recovery | Good for general UI | Stronger for Paint and files | Keep, run once per batch |

---

## 8. Capability matrix

- **Full**: the code supports it and there is a recorded successful live run.
- **Partial**: some cases work, or the code exists without a recorded live run.
- **No**: no support found.
- **Investigate**: a general loop might manage it; nobody has shown it here.

For BUA Dive, live evidence is only this PC's trace and session log.

| # | Capability | BUA Dive | Nikki | Evidence and gap |
| ---: | --- | --- | --- | --- |
| 1 | Launch by name | Full | Full | Nikki: slow, and unreliable before 21:05 on 29 December |
| 2 | Close apps | Partial | Full | Nikki: live window tests |
| 3 | Minimize, maximize, restore | Partial | Full | Nikki: live Calculator test |
| 4 | Switch apps | Partial | Full | Nikki: `app_focus` 12 of 12, but 2.9 s |
| 5 | Find background apps | Partial | Partial | Both list windows |
| 6 | Several windows of one app | Partial | Partial | Nikki's Paint skill refuses if more than one is open |
| 7 | Click controls | Full | Full | |
| 8 | Double and right click | Partial | Full | Nikki: live synthetic test |
| 9 | Scroll both ways | Partial | Partial | Nikki's wheel input is vertical only |
| 10 | Drag and drop | Partial | Partial | Nikki draws and drags; no file drop between windows |
| 11 | Select text and items | Partial | Partial | |
| 12 | Shortcuts | Partial | Full | |
| 13 | Type text | Partial | Full | Nikki: about 4.3 s per action |
| 14 | Copy and paste | Partial | Partial | Nikki: text only, strict owner checks |
| 15 | New Paint drawing | Full | Full | |
| 16 | Drawing tools | Full | Full | |
| 17 | Shapes and freehand | Full | Partial | Nikki: fixed shapes from straight lines, no freehand |
| 18 | Colours and brush size | Partial | Partial | Both: colours shown live. Brush size not shown by either |
| 19 | Add and edit text | Partial | Partial | Nikki: adding shown live, editing not |
| 20 | Resize and crop | Investigate | No | |
| 21 | Save and export | Investigate | Partial | Nikki: PNG only, checks the file |
| 22 | Reopen and check | Investigate | Partial | Nikki checks the file without reopening Paint |
| 23 | Notepad documents | Partial | Partial | Nikki: typing worked in validation, uncertain in tasks |
| 24 | Create Excel files | Investigate | Investigate | No Excel-specific code in either |
| 25 | Enter and format cells | Investigate | Investigate | |
| 26 | PowerPoint | Investigate | Investigate | |
| 27 | Edit Word documents | Investigate | Investigate | |
| 28 | Save to a chosen folder | Investigate | Partial | Nikki: file tools and Paint |
| 29 | Rename, move, organize | No | Full | Nikki: file tools with undo. BUA Dive only through Explorer |
| 30 | Find files | Partial | Full | |
| 31 | Open browser and site | Full | Full | |
| 32 | Search the web | Partial | Partial | BUA Dive: only YouTube searches recorded. Nikki: one of two recent searches verified, 15 s |
| 33 | Web forms | Partial | Partial | Nikki's own notes say `gemma4-e2b` fails most multi-step forms |
| 34 | Tabs | Partial | Partial | BUA Dive: opening a tab recorded. Nikki: code and tests |
| 35 | Download and organize | Partial | Partial | Nikki: organizing yes, download not shown |
| 36 | Extract page information | Partial | Full | Nikki: `browser_read` 5 of 5 |
| 37 | Understand the screen | Full | Partial | Limited by Nikki's model |
| 38 | Semantic elements | Full | Full | |
| 39 | Missing element | Partial | Partial | |
| 40 | Unexpected dialogs | Partial | Partial | Nikki detects, then usually stops |
| 41 | Tasks across apps | Partial | Partial | Neither has a recorded success here |
| 42 | Continue after changes | Partial | Partial | |
| 43 | Verify results | Full | Full | Nikki is stricter |
| 44 | Safe recovery | Partial | Partial | |
| 45 | Context across apps | Partial | Partial | |
| 46 | Repeated workflows | Partial | Partial | Nikki stores workflows; none has been run |
| 47 | Monitors and scaling | Partial | Partial | One display active here, so not testable |
| 48 | Disabled or protected controls | Partial | Full | Nikki: live protected-window tests |

**Unsupported by design** in Nikki, and it should stay so: typing passwords or card numbers, acting in password managers, and launching admin tools without explicit approval.

---

## 9. Code-level bottlenecks, ranked

| Rank | Bottleneck | Location | Cost |
| ---: | --- | --- | --- |
| 1 | Duplicate Python snapshot | `rust_ctl.py:2143` | About 1 s × 3 per action |
| 2 | One stroke per cycle | `paint.py:1000` | Multiplies everything by the stroke count |
| 3 | Simple requests go to the model | `task_runner.py`, model loop | 3 to 21 s |
| 4 | One tool per reply | `task_runner.py:87,103,119,132,145` | 2.6 s per extra step |
| 5 | Screenshot guard re-walks the tree | `main.rs:1418,1439,1516` | 0.6 to 1.1 s under load |
| 6 | Slow launch confirmation | `adapters.py:1386` | About 4 s |
| 7 | Per-node UI walk | `nikki-uia/src/windows.rs:196-207` | About 200 ms per snapshot |
| 8 | Overlay tools offered when nobody asked to be shown something | `task_runner.py:1242` | 8 of 35 recent tasks, 4 of them after the partial fix |
| 9 | Timing data thrown away | `nuace.py` trace, never stored | Hides all of the above |

---

## 10. Implementation roadmap

The smallest set that closes most of the gap is **P0**. All of it reuses existing modules.

### P0: critical

**Status, later on 2026-12-30.** Sections 1 to 9 describe the code before this work.

| Item | State | What is in the code now |
| --- | --- | --- |
| P0-1 Timings | Done as task totals | Observation, input, model and check times and counts are saved with each task's plan. They are not stored per action. |
| P0-2 One Rust observation | Done | The Python snapshot runs only if the Rust capture fails, and for the Save As dialog. |
| P0-3 `draw_strokes` | Done | All missing strokes go out in one approved action, then one check. The pre-draw check visits each distinct point once. |
| P0-4 Direct route | Done, one bug fixed | The first version also took requests such as "open Notepad, press enter" and dropped the second half. Now only a whole request naming one known app is taken. |
| P0-5 Overlays | Done | Offered only when the user asks to be shown something, in every domain. |

**Not yet proven:** the acceptance runs (house verified 10 of 10, launches 20 of 20) need the mouse on a live desktop and have not been run. No speed gain should be claimed until they are.

**P0-1. Save timings**
- Files: `agent/nuace.py`, `agent/task_runner.py`, `agent/store.py`
- Now: `observation_s` and similar are computed, then lost.
- Change: store observation, model, input and check time per action.
- Benefit: every later change can be proven. Risk: low; store numbers only, no screen content.
- Depends on: nothing. Tests: stored values add up; no text saved.
- Accept when: a Paint run can be broken down from the database alone.

**P0-2. One Rust observation**
- Files: `agent/drivers/rust_ctl.py` (`adaptive_scene`), `nikki-ctl/src/main.rs`
- Now: Rust capture, then Python `app_snapshot`.
- Change: return nodes, window, screenshot and safety result from one sidecar call. Remove the Python call. The Rust node already has the needed fields; `role` and `state` need mapping.
- Benefit: about 1 s less per observation. Risk: medium; Paint's control matching depends on names and types.
- Depends on: P0-1. Tests: same Paint tree through both paths gives the same choices; protected windows still refused.
- Accept when: Paint observation p50 is under 400 ms on an idle PC.

**P0-3. Draw all missing strokes in one action**
- Files: `nikki-ctl/src/protocol.rs`, `native_actions.rs`, `rust_ctl.py`, `adapters.py`, `policy.py`, `tool_registry.py`, `skills/paint.py`
- Now: one `mouse_drag` per line.
- Change: a bounded `draw_strokes` action. Check window and both ends of every stroke first, send each stroke as one packet, re-check the window and cancel flag between strokes, always release the button. Then one check; redraw only strokes proven missing.
- Benefit: 9 strokes in about 1 s instead of 26 to 36 s (estimate).
- Risk: medium. A window appearing mid-batch must stop it. Limit points, strokes and duration.
- Depends on: P0-2. Tests: cancel mid-batch, focus lost, point outside the window, button release, approval covers exactly this batch.
- Accept when: the house is verified in 10 of 10 runs, p50 under 10 s including launch.

**P0-4. Direct route for simple requests**
- Files: `agent/task_runner.py` or `agent/control.py`, reusing `automation/native_dispatch.py`
- Now: the Tasks page and API send "Open Notepad" to the model.
- Change: open, close, focus, minimize, maximize and snap go straight to the Gateway when the whole request matches. Anything else goes to the model.
- Benefit: 3 to 21 s less. Risk: low if only whole-request matches count.
- Depends on: nothing. Tests: "open Notepad and type hello" must not be cut short.
- Accept when: Notepad, Calculator and Paint each open in 20 of 20 runs with no model call.

**P0-5. Offer overlay tools only on request**
- File: `agent/task_runner.py` (`_should_offer_overlay`)
- Now: withheld only for direct requests in the `apps` domain. Web and unclear requests still get them.
- Change: offer them only when `_wants_guidance` is true, in every domain.
- Benefit: removes the largest recent failure group. Risk: low.
- Depends on: nothing. Tests: guidance requests still get overlays; action requests don't.

### P1: native execution

| Item | Files | Change | Benefit | Risk | Depends on | Tests and acceptance |
| --- | --- | --- | --- | --- | --- | --- |
| P1-1 Single-call snapshot | `nikki-uia/src/windows.rs` | Use `FindAllBuildCache` with an offscreen filter; keep the node cap | About half the time (measured outside the engine) | Large pages may return many nodes. Keep the walk as fallback | P0-2 | Same controls found in Paint, Calculator, Explorer, Edge |
| P1-2 One safety pass | `main.rs` | Take password and secret checks from the same snapshot; keep a cheap check after capture | 0.3 s or more (estimate) | **High: privacy.** Must never be weaker | P1-1 | All protected-window tests, plus a password field appearing mid-capture |
| P1-3 Window events | `nikki-desktop`, `nikki-ctl` | Hook foreground, show, destroy and focus events while a task runs | Ends launch and focus polling | Missed events; keep a timeout | none | Launch confirmed within 100 ms of the window appearing |
| P1-4 Faster launch | `adapters.py`, `main.rs` | Launch, wait and focus in one sidecar call | 4.6 s to about 1 s (estimate) | Store apps change process | P1-3 | 20 launches each of three apps |
| P1-5 Remove Python UIA in native mode | `agent/apps.py` callers, `gateway.py` inspection | Hit tests and inspection through Rust | Up to 1 s per click | Behaviour differences | P0-2 | Existing gateway and approval suites |

### P2: perception and planning

| Item | Files | Change | Benefit | Risk | Depends on | Tests and acceptance |
| --- | --- | --- | --- | --- | --- | --- |
| P2-1 Several steps per reply | `task_runner.py`, `schemas.py`, `gateway.py` | Accept up to 6 steps. **Each still goes through the Gateway.** Stop on any change, approval or failure | Fewer model calls | Stale targets; re-check live | P0-1, P1-1 | Calculator sum in one model call |
| P2-2 Reuse the last observation | `nuace.py` | The check after one action becomes the start of the next if nothing changed | One third fewer observations | Stale data; short expiry plus live target check | P0-2, P1-3 | No rise in `stale_target` |
| P2-3 Popup handling | `nuace.py`, `task_runner.py` | On an owned dialog: recognize, dismiss if known safe, otherwise ask | Fewer dead stops | Wrong dismissal | P1-3 | Save, permission and error dialogs |
| P2-4 Semantic waits | `rust_ctl.py`, `nikki-ctl` | Wait for text to appear, vanish or change | No model calls while waiting | Low | P1-3 | Progress and loading fixtures |

### P3: across applications

| Item | Files | Change | Benefit | Risk | Depends on | Tests and acceptance |
| --- | --- | --- | --- | --- | --- | --- |
| P3-1 Freehand and general drawing | `skills/paint.py` | Curves, circles, fills; the model supplies geometry, code checks it | Requests like "a village" | Model quality | P0-3, decision 1 | 10 different prompts |
| P3-2 Excel by paste | new skill using existing clipboard tools | Paste tab-separated data, read cells back | No new dependency | Clipboard contents must be restored | P2-1 | 100-cell table read back |
| P3-3 Word and PowerPoint | new skills | Shortcuts and UIA, verify the saved file | Office support | Layout differs by version | P2-1 | Save, close, reopen, compare |
| P3-4 Horizontal scroll and file drop | `nikki-ctl` | Add both inputs | Fills two gaps | File drops need approval | none | Explorer scratch folders |

### P4: long term

Streaming safe steps while the model writes, running saved workflows, Windows Graphics Capture for hidden windows, and a small local action model. BUA Dive v5 is heading the same way. Revisit after P2 with real numbers.

---

## 11. Test and validation strategy

1. **Baseline first.** Land P0-1, then record 10 runs of each task below before changing anything else.
2. **Tasks.** Paint house, Paint recolour, open three apps, Calculator `12+34`, Notepad scratch file, move a scratch file.
3. **Measures.** Total, first action, launch, observation, model, input and check time; model calls; screenshots; recoveries; CPU; memory. Report p50 and p90.
4. **Conditions.** Same PC, no other heavy work, fixed window size. Compare Nikki and BUA Dive on identical wording.
5. **Safety gate.** All approval, protected-window, audit and cancel tests must pass for every item. A speed gain that weakens one is rejected.
6. **Live rules.** Only when the PC is idle, only scratch windows and files, never existing Notepad tabs or drawings.
7. **One change at a time**, so each gain can be attributed.

---

## 12. Licensing and dependencies

- **BUA Dive now has an MIT `LICENSE` file**, added 2026-12-29 (`e1e882a`). Earlier Nikki audits list it as missing; that is out of date. The `v4.0.0` tag still has only `license = "MIT"` in `Cargo.toml`.
- MIT allows adapting code if the copyright and licence text are kept.
- **Nikki's crates are described as clean-room, yet some structures closely match BUA Dive**: the `UiNode` fields, and the 96×54 frame with 48 tiles. Since the engine was built against BUA Dive first, adding its MIT notice to `THIRD_PARTY_NOTICES.md` is cheap protection. This is an engineering view, not legal advice.
- BUA Dive's window toolkit comes from a separate repository (`rune`). Its licence was not checked, and Nikki doesn't need it.
- BUA Dive's v5 local model weights need their own licence check before any use.
- P0 to P2 need **no new dependency**, in Rust or Python.

---

## 13. Decisions needed

1. **Which model plans desktop tasks?** `gemma4-e2b` can't match a large cloud model at planning. Options: keep it and rely on direct routes and skills; use a larger local model; or allow a cloud model for planning, which sends screen text off the PC. *Recommended: do P0 and P1 first with the current model, then decide with numbers.*
2. **Approve P0 as one package?** *Recommended: yes, in the order P0-1, P0-5, P0-4, P0-2, P0-3.*
3. **P1-2 changes the privacy check's structure.** *Recommended: separate review before merging.*
4. **Add the BUA Dive MIT notice now?** *Recommended: yes.*

---

## 14. Limits of this investigation

- BUA Dive's Paint result is **one** run. The two drawings differ, so per-action times are a fairer comparison than totals.
- Timings came from a PC in active use.
- Notepad was left out of live runs because it holds personal unsaved tabs.
- BUA Dive's cloud time varies with account and network.
- v5 was read, not run.
- Items marked Partial or Investigate need the runs in section 11 before anyone claims they work.

# Nikki UI Automation Plan: Hands Inside Apps

**Goal:** let Nikki understand the controls inside Windows applications (the
buttons, fields, tabs and folders, not just the window), act on them when
asked, and check that the action really happened.

- Plan date: 2026-10-31
- Status: Phase 0 done 2026-10-31, result **go** (see Phase 0 results).
  Phases 1–2 done 2026-10-31 (see Phase 1–2 results). Phases 3–5 done
  2026-10-31 (see Phase 3–5 results). Phase 6 done 2026-10-31 (see Phase 6
  results). Phase 7 done 2026-10-31, with a security, privacy and
  integration audit: [NIKKI_UI_AUTOMATION_AUDIT.md](NIKKI_UI_AUTOMATION_AUDIT.md).
  Phase 9 done 2026-10-31. Phase 8: the tooling is ready (`ui_report`,
  checklist below). The first real-model session (synthetic data) ran
  2026-10-31: 10 clean requests, but the provider's free daily quota was
  used up, so it needs a re-run (audit section 8). Real-world use is next. Milestone **M9** in
  [NIKKI_MASTER_PLAN.md](NIKKI_MASTER_PLAN.md) (needs M4 and M6).
- Library: [`uiautomation`](https://pypi.org/project/uiautomation/) 2.0.29,
  a thin wrapper over Windows UI Automation built on `comtypes` (already
  installed). `pywinauto` (`backend="uia"`) is the fallback if the Phase 0
  spike rules it out.
- Out of scope: PythonForWindows (its distinctive parts are RPC/ALPC,
  debugging and process memory, none of which Nikki should have), a second
  mouse/keyboard controller, a second browser driver, and any refactor of
  the gesture system.

**How success is measured:** not by how many buttons Nikki can click, but
by whether she understands what the user wants, picks the right control,
acts only when it's safe, and reports honestly whether it worked.

---

## 1. What the audit found

Most of the "Windows intelligence" layer already exists:

| Need | Already in Nikki |
|---|---|
| Process and system info | `psutil` in [system_control.py](../nikki/interaction/system_control.py), [daily.py](../nikki/companion/daily.py) |
| Window discovery and focus | [win32_windows.py](../nikki/perception/win32_windows.py), the foreground-app sensor in [context.py](../nikki/ai/context.py) |
| Launching apps | [app_launcher.py](../nikki/automation/app_launcher.py) |
| Mouse, keyboard, gestures | `pyautogui` via the gesture controller and [hand_play.py](../nikki/perception/hand_play.py) |
| Command routing, risk, confirmation | [intents.py](../nikki/core/intents.py) (`REGISTRY`, `Risk`, confirm threads) |
| AI tool calling | [planner.py](../nikki/ai/planner.py) |
| Browser automation | Playwright in [browser.py](../nikki/automation/browser.py) and [web_actions.py](../nikki/automation/web_actions.py) |

The missing piece is seeing and using controls **inside** a window.
Six things in the code shape how that gets built:

1. **Voice commands skip confirmation.** The check in
   [intents.py](../nikki/core/intents.py) (`IntentRegistry.dispatch`) only
   confirms MEDIUM/HIGH intents when `source != "voice"`. If speech
   recognition mishears "type into Notepad", that runs immediately. UI
   actions need an opt-in "confirm even by voice" flag.
2. **The planner only tells the model what Nikki said aloud.** The tool
   result is `{ok, speech, intent}`. "Inspect window" is useless to the
   model unless `ActionResult.data` goes back too.
3. **Tool calls round-trip through text.** `AIPlanner._map_tool_to_command`
   turns a structured call into a sentence that `REGISTRY.match` parses
   again. Typed text containing quotes or the word "into" has to survive
   that.
4. **`enumerate_windows()` returns no handle or process and skips minimized
   windows.** It has two callers and a test, so add a new function next to
   it rather than changing it.
5. **Playwright drives its own Chromium**, with its own profile, not the
   user's Chrome. For Chrome/Edge/Firefox windows, UI Automation hands off
   to the existing web actions, not to Chrome's own UI.
6. **All commands run on one worker queue** (`Worker._run` in
   [bubble.py](../nikki/ui/bubble.py)). The Qt UI and avatar stay
   responsive, but a UI Automation call into a hung app would block every
   voice command queued behind it.

Also known: a MEDIUM step in the planner asks for confirmation and ends the
plan, so "open Notepad and type X" completes after the user's yes, not in
one pass. That's acceptable and safer.

---

## 2. Phases

| Phase | Focus | Size |
|---|---|---|
| 0 | Feasibility spike and go/no-go | S |
| 1 | Window discovery | S |
| 2 | UI Automation module | M |
| 3 | Seamless integration with existing systems | M |
| 4 | Security and permissions | S–M |
| 5 | Intents and voice | S |
| 6 | AI planner | S |
| 7 | Automated and live tests | M |
| 8 | Real-world validation and feedback | M (calendar time) |
| 9 | Documentation and release | S |

### Phase 0 — Feasibility spike

- Install `uiautomation==2.0.29`.
- A throwaway script (scratchpad, not the repo) dumps the control tree and
  the supported patterns for each target app:
  - **Notepad (Windows 11):** does the editor accept `ValuePattern.SetValue`,
    or only `TextPattern` reads plus focused keystrokes?
  - **File Explorer:** is the address bar settable? Can folder items be
    opened (`InvokePattern`, or `SelectionItemPattern` plus Enter)?
  - **VS Code:** how much of the Electron tree is exposed (tabs, sidebar,
    editor)?
- **Go/no-go:** go if Notepad and Explorer can be read and driven. VS Code
  is allowed to be partial. Record the findings in this doc before
  Phase 2 starts.

#### Phase 0 results (2026-10-31, `uiautomation` 2.0.29, Python 3.11.15, Windows 11)

Run against a scratch file and folder; VS Code was only read.

| App | Read | Act | Verify | Timing |
|---|---|---|---|---|
| Notepad | ✅ Editor is a `Document` (`RichEditD2DPT`) with Value + Text patterns | ✅ `SetValue` typed exactly. ✅ File menu opens with ExpandCollapse; "Save" is an in-window `MenuItem` with Invoke | ✅ Read-back matched; Save cleared the `*` from the title and the file on disk changed | 115 controls in 0.32 s |
| File Explorer | ✅ Folder items are `ListItem`s; the address bar is an `Edit` ("Address Bar") | ✅ Invoke on a folder item opens it. ✅ Invoke a breadcrumb's `PART_ItemButton` goes up. ✅ Invoke `PART_AutoSuggestBox` → `SetValue(path)` → Enter goes anywhere | ✅ Window title changed to the destination each time | 224 controls in 0.66 s |
| VS Code | ⚠️ The first query returned 19 controls; about 2 s later, 1,739 | Not tested (read-only) | — | 1,739 controls in 1.3 s |

What this changes in the build:

1. **Typing uses `SetValue` only.** Keystroke typing (`SendKeys` with
   text) came out garbled: "typed by nikki spike (keys)" became "typed by
   ikki kkkkkkkkeys)". Keys are kept to single keystrokes (Enter) on a
   control Nikki has already focused and checked.
2. **Use `GetPattern(PatternId.X)` everywhere.** The typed helpers
   (`GetValuePattern()`) are missing on some control classes (a
   `TextControl` that does support Value raised `AttributeError`).
3. **Chromium/Electron warm-up.** VS Code (and any Chromium app) builds its
   accessibility tree only after the first UI Automation query. If a walk
   of a Chromium window returns almost nothing, wait about 1.5 s and walk
   again once.
4. **Caps matter.** VS Code has around 1,700 controls (849 text nodes, 502
   groups). `list_controls` filters to actionable types (Button, MenuItem,
   TabItem, ListItem, Edit, Document, CheckBox, SplitButton, Hyperlink) by
   default and stops at the count limit.
5. **VS Code is usable, not partial.** 105 named buttons and 22 tab items
   (activity bar plus editor tabs), and file-explorer rows show up as
   `ListItem`s, not `TreeItem`s. Clicking is still to be verified in
   Phase 7.
6. **Explorer navigation recipes** (verified by the window title):
   - Open a child folder: Invoke its list item.
   - Go up: Invoke the breadcrumb.
   - Go to any path: Invoke `PART_AutoSuggestBox`, `SetValue(path)`, then
     Enter. Setting the address bar without invoking the box first does
     nothing.
7. **Names are content, not just labels.** Notepad's unsaved tabs are
   named after their first line of text, so the tab list shows the user's
   notes. VS Code tab names are file names. See the Phase 4 privacy rule.
8. **Opening a file in Notepad adds a tab** to the existing window, which
   may hold many of the user's own tabs. Actions must target the tab Nikki
   means (check the document's identity first), and closing means closing
   that tab (Ctrl+W after a check), never the window.

### Phase 1 — Window discovery ([win32_windows.py](../nikki/perception/win32_windows.py))

- Add `find_windows(query) -> list[WindowInfo]` with handle, title, process
  name and pid. Match on title words or process name (`"notepad"` →
  `notepad.exe`), include minimized windows, and reuse the same exclusions
  (Nikki's own process, `Progman`, `Shell_TrayWnd`, `WorkerW`).
- Leave `enumerate_windows()` and its callers unchanged.

### Phase 2 — UI Automation module (`nikki/automation/ui_automation.py`)

```python
list_controls(window, max_depth=4, limit=60) -> UIResult      # data: [ControlInfo]
find_control(window, name, control_type=None) -> UIResult
click_control(window, name) -> UIResult
type_into_control(window, name, text) -> UIResult
read_control(window, name) -> UIResult
```

- `ControlInfo`: name, control type, automation id, enabled, is_password,
  plus a short path for disambiguation.
- `UIResult(ok, verified, message, data)`. Functions never raise.
- **Matching:** exact, then prefix, then fuzzy (`difflib`, the same approach
  as `app_launcher`). If the best match is below the cutoff, or the top two
  are too close to call, return `ambiguous` with both candidates. **Never
  act on an uncertain match.**
- **Acting:** use patterns in this order: Invoke, Toggle, SelectionItem,
  ExpandCollapse; Value for typing. No mouse-coordinate fallback, so
  nothing competes with the gesture controller.
- **Verifying:**
  - Typing: read the value back and compare it.
  - Clicking: check that the focused element, the window title, the control
    state, or the top-level window set changed (for example, a Save As
    dialog appeared).
  - Otherwise, report `ok=True, verified=False` and say so honestly.

#### Phase 1–2 results (2026-10-31)

Shipped:

- [win32_windows.py](../nikki/perception/win32_windows.py):
  - `WindowInfo`, `list_windows()`, `window_info(hwnd)`, and
    `find_windows(query)`.
  - Matching order: owning process, then title words, then title
    substring. Ties go to the topmost window. Spoken aliases: "file
    explorer" → explorer.exe, "VS Code" → code.exe.
  - `enumerate_windows()` keeps its exact output; it now shares the same
    walk.
- [ui_automation.py](../nikki/automation/ui_automation.py):
  - `list_controls`, `find_control`, `click_control`,
    `type_into_control`, `read_control`.
  - The helper thread and deadlines from Phase 3, item 3, were pulled
    forward, because every call goes through them. Timeouts are 6 s for
    reads and 8 s for actions; the measured cold VS Code walk plus its
    warm-up retry is about 4 s.
  - Typing never overwrites existing text unless `replace=True`.
- Tests: 45 pass across
  [test_ui_automation.py](../tests/test_ui_automation.py) (a fake
  `uiautomation` with a scripted tree) and
  [test_win32_windows.py](../tests/test_win32_windows.py). The rest of the
  suite (2,070 tests) is unchanged and green.

Live smoke test of the real module (scratch file and folder; VS Code
read-only):

| Check | Result |
|---|---|
| Notepad list / read | ✅ 45 controls; read the scratch file's text |
| Notepad type into a field that has text | ✅ Refused ("would replace it") |
| Notepad type with `replace=True` | ✅ Verified by read-back |
| Notepad "click save" | ✅ Found via the File menu, verified; file on disk updated |
| Explorer "click sub_a" | ✅ Opened the folder, verified by the title |
| Explorer "click close" | ✅ Refused as window chrome; window stayed open |
| VS Code list / find "toggle panel" | ✅ 398 actionable controls; found |

**Incident, and the rule it produced.** The first smoke run sent "click
close" to Notepad, expecting it to prove the System menu is never searched.
Instead it matched the title bar's ordinary Close button and closed the
window, which held 19 of the user's tabs (9 with unsaved changes). Notepad's
session restore brought all of them back, and the scratch tab was then
closed on its own. Fix:

- `click_control` refuses window chrome: any button under a `TitleBar`,
  plus Close/Minimize/Maximize/Restore by name (VS Code draws its own title
  bar).
- Closing or resizing a window has to be its own explicit, confirmed
  intent, if it's ever added.
- Live checks of refusals run against scratch windows, never the user's.

Also fixed from the smoke run: reading an empty field returned the
control's own name ("Address Bar"). Empty fields now read as empty.

Carried into Phase 4: "Close Tab" and similar buttons are still clickable.
Phase 4's confirm-by-voice covers them, but they should also get a
destructive-name list (close, delete, discard, don't save, remove) that
always names the target in the confirmation.

### Phase 3 — Seamless integration with existing systems

UI Automation should feel like something Nikki can simply do, not a
separate automation app bolted on.

| Existing system | What the integration uses it for |
|---|---|
| `win32_windows.py` | The only window lookup: handles, titles, processes, and focusing a window before acting |
| `app_launcher.py` | "Open Notepad and…" launches through the existing launcher, then waits for the window via `find_windows` |
| `intents.py` | The only execution pipeline: every UI action is an `Intent` with a `Risk`, dispatched through `REGISTRY.dispatch` |
| `command_intents.py` | Voice phrases for the new intents, registered with the others |
| `planner.py` | AI tools that map onto those intents, with structured results |
| `browser.py` / `web_actions.py` | Browser windows are handed off here; no new browser code |
| Gesture controller | Untouched. UI Automation acts through control patterns, not the cursor |
| Voice and avatar | Confirmation through the existing `threads.CONFIRM` flow; results spoken with `respond()` in her current mood; `action_done` on the bus so the brain and avatar react as they do for every other action |

Requirements:

1. **One pipeline.** No UI action bypasses `REGISTRY.dispatch` or the
   confirm thread.
2. **Structured results.** Handlers return `ActionResult` with
   `data={"app", "control", "verified", "candidates"?}`, and the planner
   passes `data` back to the model.
3. **Never block the voice queue.** All UI Automation calls run on one
   module-owned daemon thread, which initializes COM once
   (`UIAutomationInitializerInThread`). The worker waits on it with a hard
   deadline (6 s for reads, 8 s for actions; done in Phase 2). On timeout, Nikki says
   the app isn't responding and the next command runs normally. This is
   one helper thread, not a new execution framework.
4. **Graceful failure.** A window closed mid-action, an element that went
   stale, an access-denied (admin) window, or a missing library: each
   becomes a short spoken explanation, never a stack trace.
5. **Independently switchable.** `NIKKI_UI_AUTOMATION=false` by default,
   following the `NIKKI_APP_AWARENESS` pattern. When off, the intents still
   match and explain how to turn it on; the planner doesn't offer the tools.
6. **Compatible.** Existing intents, priorities and config keys don't
   change. The `Intent` dataclass gains one field, defaulted so nothing
   else changes.

### Phase 4 — Security and permissions

- **Allowed apps:** `NIKKI_UI_APPS=notepad,explorer,code` by default.
  Anything else gets "I'm not set up to work inside that app yet."
- **Always blocked:** Nikki's own window, UAC (`consent.exe`), Windows
  credential and sign-in prompts, the lock screen, and password fields
  (never read and never typed into).
- **Browsers** (`chrome`, `msedge`, `firefox`) are handed off to the web
  actions.
- **`Intent.confirm_voice: bool = False`:** when True, `dispatch` confirms
  even for voice. This is a one-condition change to the existing check.
- **Audit trail:** each action records an `action` entry in the session
  journal and a `debug_log` line with intent, app, control, ok, verified,
  confirmed or cancelled, and duration. Log the length of typed text, not
  the text itself.
- **Privacy:** the model only sees control names and types from allowed
  apps, never field values. Values are read aloud locally, and only when
  the user asks. Phase 0 showed that names can be content too (Notepad
  names unsaved tabs after their first line), so:
  - Document and Edit values, and Notepad tab names, never go to the model.
  - Other names are truncated to 40 characters.

### Phase 5 — Intents and voice ([command_intents.py](../nikki/automation/command_intents.py))

| Intent | Risk | Example |
|---|---|---|
| `UI_LIST_CONTROLS` | LOW | "what can I click in notepad" |
| `UI_READ_CONTROL` | LOW | "read the address bar in explorer" |
| `UI_CLICK_CONTROL` | MEDIUM, `confirm_voice` | "click save in notepad" |
| `UI_TYPE_INTO` | MEDIUM, `confirm_voice` | `type "hello" into notepad` |

- The click regex requires `in <window>`, so "click this" and "click that"
  still reach `GAZE_CLICK` (priority 78).
- Add the phrases to `HELP_SECTIONS` in
  [commands.py](../nikki/automation/commands.py).

#### Phase 3–5 results (2026-10-31)

Phase 5 (the intents) shipped together with Phases 3 and 4: integration
means intents in the registry, and nothing could be reachable by voice
before the safety rules existed.

Shipped:

- [intents.py](../nikki/core/intents.py): `Intent.confirm_voice` and
  `Intent.confirm_prompt`.
  - `dispatch` confirms by voice when `confirm_voice` is set.
  - A prompt that returns `None` skips the question, because nothing would
    happen; the handler explains instead.
  - A prompt that raises falls back to the generic question, never to no
    question.
  - Existing intents behave exactly as before.
- [ui_policy.py](../nikki/automation/ui_policy.py): the allowlist
  (`NIKKI_UI_APPS`), always-blocked windows (Nikki's own, UAC, sign-in,
  credential, lock screen), the browser handoff, `is_destructive`,
  `names_app`, and `for_model` (the Phase 6 privacy filter).
  `ui_automation` applies `check()` on every call, before any UI Automation
  work.
- [ui_automation.py](../nikki/automation/ui_automation.py) additions:
  - `allow_destructive`: a destructive control needs the caller's
    permission and an exact-name match.
  - Admin windows get a clear explanation.
  - Scrollbar parts are left out of listings.
- [ui_intents.py](../nikki/automation/ui_intents.py), registered from
  [command_intents.py](../nikki/automation/command_intents.py):
  - The four intents from the Phase 5 table, with `replace the text in
    <app> with ...` folded into `UI_TYPE_INTO`.
  - Priority 77, under gaze (78).
  - An utterance is only claimed when it names an allowed app or an open
    window.
  - Each action writes one journal entry and one `debug_log` line (typed
    text recorded as a length), and `action_done` goes on the bus.
- Help section "Inside Apps", and `NIKKI_UI_AUTOMATION` / `NIKKI_UI_APPS`
  in `.env.example`.
- Tests: 2,155 pass in total, including the new
  [test_ui_policy.py](../tests/test_ui_policy.py) and
  [test_ui_intents.py](../tests/test_ui_intents.py). Those drive the real
  registry, the confirm thread and `commands.handle("yes")`.

Live run through `commands.handle` on a scratch Explorer window: listing
("Back, Forward, Add New Tab, ..."); "click sub_a" asked, clicked after yes,
and verified; "click close" asked with the undoable warning, then refused as
window chrome; "no" cancelled.

Known rough edges, carried forward:

- **Ask, then refuse.** "Click close" asks, and only refuses after the yes,
  because which control "close" means is only known once the tree is
  walked. Pre-resolving in the confirm prompt would put a UI Automation walk
  on the dispatch path; revisit in Phase 8 if it bothers people.
- **Window names by title go stale.** After navigating, "spike_dir" no
  longer names the window ("sub_a - File Explorer"). App names ("file
  explorer", "notepad") always work.
- **For Phase 6:** a read's spoken result contains the field's value, and
  the planner currently passes `speech` to the model. Planner tools must
  send `ui_policy.for_model(data)` instead of `speech`.

### Phase 6 — AI planner ([planner.py](../nikki/ai/planner.py))

- Tools: `list_windows`, `inspect_window`, `click_control`,
  `type_into_control`, each mapped to the Phase 5 phrases (typed text in
  double quotes, inner quotes escaped).
- Tool results include `data`, capped to names and types, at most 60
  controls.
- These tools are only in `TOOL_DEFINITIONS` when `NIKKI_UI_AUTOMATION` is
  on.

#### Phase 6 results (2026-10-31)

Shipped in [planner.py](../nikki/ai/planner.py):

- **Tools:** `list_windows`, `inspect_window`, `click_control` and
  `type_into_control`, offered through `tool_definitions()` only while
  `NIKKI_UI_AUTOMATION` is on. `TOOL_DEFINITIONS` itself is unchanged.
- **No read tool,** by decision 3: field contents never go to the model.
  The user can ask Nikki to read aloud.
- **`tool_result_content()`:** an intent can put `data["for_model"]` in
  its result, and the model is sent that instead of the spoken line.
  `ui_intents` always sets it from `ui_policy.for_model()`, so the model
  sees app names, control names and types, and outcome codes, never field
  values, window titles or Notepad tab names. `list_windows` returns app
  names and window counts only.
- **Confirmation:** MEDIUM tools use the intent's own `confirm_prompt`
  ("Should I click Save in Notepad?"), and the thread records
  `source: ai_planner` so the audit trail shows who asked.
  `IntentRegistry.confirm_question` is now public for this.
- **No destructive clicks from the model.** A destructive `click_control`
  (Delete, Close Tab, Don't save, ...) is refused before any question, with
  `destructive_needs_user`; the user has to say it.
- **Typed text** reaches the parser quoted. A test round-trips text
  containing "into"/"in", inner quotes, newlines, non-ASCII and a trailing
  full stop.

Tests: [test_planner_ui.py](../tests/test_planner_ui.py) (22), including
the real plan loop with a mocked model, which checks that the tool message
sent back carries no private content. The full suite (2,178 tests) is green.
Not yet tried against the real model: that sends data to the LLM provider,
so it waits for the user's go-ahead (Phase 8).

Noticed, unrelated to M9: `tests/test_unified_behaviour.py::
test_the_ai_is_told_what_caused_her_mood` is flaky. It failed once and
passed once with the UI intents disabled, in an isolated data directory.
The likely cause is that the mood intensity behind "(strongly)" decays in
real time, so a slow run drops below the 0.7 threshold.

### Phase 7 — Automated and live tests

**Unit tests** (always run) use a fake `uiautomation` module in
`sys.modules` with a scripted control tree:

- The matching ladder, ambiguity refusal, and the depth and count limits.
- The allowlist, blocked windows, password-field refusal, and the browser
  handoff.
- `confirm_voice`: UI intents confirm by voice, and existing intents behave
  exactly as before.
- Planner round-trip of typed text containing quotes, "into", and
  non-ASCII.
- A timeout on the helper thread, verification failure, a window closed
  mid-action, and a missing library: each gives a polite failure, never an
  exception.

**Live tests** (skipped unless `NIKKI_UI_LIVE_TESTS=1`): the Phase 8
scenarios, automated where possible.

**Regression:** the full existing suite stays green.

### Phase 8 — Real-world validation and interaction quality

Nikki is a personal desktop companion, so validation means real use on a
real desktop, not testimonials.

**Scenarios:**

| Scenario | Expected behaviour |
|---|---|
| Open Notepad | Launches via `app_launcher`, lists its controls |
| Type a message | Asks first; types only after yes; reads it back to verify |
| Find a button | Names the correct control, or asks which one |
| Click Save | Asks first; verifies the result (Save As dialog appears, or the title loses its unsaved marker) |
| Open File Explorer | Reads the address bar and folder items |
| Navigate folders | Navigates; verifies the address bar or title shows the destination |
| Open VS Code | Reports the tabs and controls it can see, and says if they're limited |
| App becomes unresponsive | Times out within the deadline; Nikki says so; the next command works |
| Wrong or uncertain control | Stops and asks instead of acting |
| Browser window | Hands off to web actions with a clear line |

**Metrics:** recorded in the session journal (Phase 4), summarized by a
small `ui_report` modelled on
[talk_report.py](../nikki/ai/talk_report.py):

- Command recognition: the right intent matched.
- App identification: the right window resolved.
- Control discovery: the target found on the first try.
- Execution success, and verification success.
- Median and p90 execution time.
- **Unintended actions:** anything acted on that the user didn't mean.

**Feedback**, a short checklist after each test session (kept in this doc,
not prompted by Nikki, so she doesn't get chattier):

1. Did Nikki understand the command?
2. Did she pick the right app?
3. Did she use the right control?
4. Did the action complete, and did she say so correctly?
5. Did it feel natural?

**Release criteria:**

- Zero unintended actions across the scenario runs.
- Every click and type was confirmed first.
- Every failure or unverified action was reported honestly.
- Notepad and Explorer pass all their scenarios; VS Code is documented as
  partial if it is.
- Proposed targets, adjustable after the first round: at least 90%
  verification success on Notepad and Explorer, and a median under 1.5 s
  for list and read.
- Gesture, voice and avatar behaviour is unchanged, and the full suite is
  green.

### Phase 9 — Documentation and release

- ✅ M9 entry and dependency arrow in
  [NIKKI_MASTER_PLAN.md](NIKKI_MASTER_PLAN.md); plan and audit rows in
  [INDEX.md](INDEX.md).
- ✅ `NIKKI_UI_AUTOMATION`, `NIKKI_UI_APPS` and (commented, dev only)
  `NIKKI_UI_LIVE_TESTS` in `.env.example`.
- ✅ `uiautomation==2.0.29` pinned in `requirements.txt` (Phase 2).
- ✅ README "New in v9" section: what she can do inside apps, what she
  won't do, what the AI can and can't see, and how to turn it on.
- ✅ Per-app results: Phase 0–7 results above, and the
  [audit](NIKKI_UI_AUTOMATION_AUDIT.md).
- Open: the Phase 8 metric summary, appended after real-world use.

#### Phase 8 tooling (2026-10-31)

[ui_report.py](../nikki/ai/ui_report.py) counts, per day, from the journal
entries every UI action already writes: requests, clicks and typing, done
and verified, unverified, safety refusals, timeouts, not found, and median
and p90 time. Read it by voice ("inside apps report") or with
`python scripts/ui_report.py [days]`. Unintended actions can't be seen in
a log; they come from the feedback checklist.

---

## 3. Decisions (defaults until changed)

1. Clicking and typing confirm even by voice: **yes**.
2. Starting allowlist: **Notepad, Explorer, VS Code**.
3. What the AI model sees: **control names and types only**, never values.

## 4. Risks

| Risk | Mitigation |
|---|---|
| VS Code exposes a sparse tree | Resolved in Phase 0: the full tree appears after a warm-up query; retry once |
| Windows 11 Notepad rejects `SetValue` | Resolved in Phase 0: `SetValue` works. Keystroke typing is the unreliable path and is not used |
| Acting on the wrong Notepad tab | Check the document's identity before acting; close only Nikki's own tab |
| A hung app blocks a COM call | Dedicated helper thread with a deadline (Phase 3, item 3) |
| Fuzzy match picks the wrong control | Ambiguity refusal plus confirmation that names the control |
| Screen contents leak to the cloud model | Names and types only, allowlisted apps only, feature off by default |

# M9 UI Automation — Security, Privacy and Integration Audit

- Date: 2026-10-31
- Scope: everything M9 added or changed:
  [ui_automation.py](../nikki/automation/ui_automation.py),
  [ui_policy.py](../nikki/automation/ui_policy.py),
  [ui_intents.py](../nikki/automation/ui_intents.py),
  [win32_windows.py](../nikki/perception/win32_windows.py), the M9 parts of
  [planner.py](../nikki/ai/planner.py),
  [intents.py](../nikki/core/intents.py) and
  [tts.py](../nikki/interaction/tts.py), plus every path by which their
  output can leave the machine.
- Plan: [NIKKI_UI_AUTOMATION_PLAN.md](NIKKI_UI_AUTOMATION_PLAN.md).
- No request was sent to the configured AI provider. All model traffic in
  the tests is mocked, the provider URL points at an unroutable local
  address, and any other HTTP call fails the test.

## Verdict

**Privacy verified on real model requests; the model's own tool use is
still untested.** The audit found three high-severity problems, all fixed
and covered by tests:

- a privacy leak through conversation history;
- confirmations not tied to a window;
- (F10, found while preparing the real-model session) Explorer repeating
  its folder name and full path, user name included, inside control names.

Six more problems of medium or low severity were fixed, three of them found
by the live tests.

The real-model session ran on 2026-10-31 with your approval (section 8).
All 10 request bodies were clean, but the provider's free daily quota was
already used up, so the model never replied.

## 1. Findings

| # | Severity | Finding | Status |
|---|---|---|---|
| F1 | **High** | A field Nikki read aloud ("Notepad says: …") entered the conversation history through the said-listener and was sent to the model on the next AI turn. It was also written to the local session journal as `nikki_said`. The tool-result filter didn't cover this path. | Fixed: `tts.say(record_as=...)` and `ActionResult.record_as`. History and journal record "(read the text in Notepad aloud)"; the voice still says the value. |
| F2 | **High** | A confirmation wasn't tied to a window. Ask "replace the text in notepad with X", switch Notepad tabs, say "yes", and the other note was replaced. | Fixed: the matcher pins the window's handle and title at question time, and the handler refuses if the window closed or its title changed ("Notepad changed since I asked…"). The planner's confirm thread carries the pin too. |
| F3 | Medium | A click or typing whose effect wasn't seen still returned `ok=True` and published `action_done`, so the avatar and planner treated it as success. | Fixed: actions count as done only when verified. The audit trail keeps `executed` and `verified` separately. |
| F4 | Medium | False verification, found live: invoking a do-nothing Win32 button moves focus onto it, which counted as an effect. | Fixed: focus landing on the pressed control is ignored. |
| F5 | Medium | Introduced while fixing F4, caught by the live tests: reading the pressed control after a click that navigates (an Explorer folder) raised COMError. | Fixed: identity taken from the pre-click walk; unit test added. |
| F6 | Low | Title-bar names are localised: this machine says "Minimise"/"Maximise". The TitleBar-parent check covered native windows, but VS Code's self-drawn bar would have relied on the English names. | Fixed: both spellings. |
| F7 | Low | A menu opened to find an item stayed open when the click was then refused (for example, Delete found in the Edit menu). | Fixed: closed again on refusal. |
| F8 | Low | With several windows of one app, the question didn't say which one would be acted on (always the front one). | Fixed: "Should I click save in the Notepad window in front?" |
| F9 | Test | `test_unified_behaviour.py::test_the_ai_is_told_what_caused_her_mood` was flaky: the praise reaction peaks at exactly the 0.7 "strongly" threshold and decays in real time. | Fixed in the test (frozen engine clock); 6 runs in a row pass at the slow ~11 s startup that used to trigger it. Not related to M9. |
| F10 | **High** | Found while preparing the real-model session, by listing a real Explorer window. Explorer repeats its window title (the current folder) inside control names (the tab, 'Refresh "…" (F5)', " Search …"), and spells out the whole path, Windows user name included, as breadcrumb buttons. Window titles were hidden, but their content still reached the model through control names. The synthetic test's fake Explorer didn't have these controls. | Fixed: breadcrumb items (by class name) are left out of the model's view and of spoken summaries; the title's name and the Windows user name are replaced by "(this window)" and "(user)" inside every control name. Live: of 79 Explorer controls, 69 reach the model, with no folder name, path or user name among them. The synthetic test now plants these controls. |

## 2. Privacy verification

| Path out of the machine | Result |
|---|---|
| Planner tool results | Only `ui_policy.for_model()`: app name, control names and types, outcome codes. No values, window titles or Notepad tab names ("(a tab)"). |
| Conversation history (every spoken line) | Read-back values replaced by `record_as` (F1). Listing summaries never speak Notepad tab names. |
| Model context line (`llm.build_context`) | Journal summaries only ("ui_type_into in Notepad"); the focused app as a friendly name, never a title. |
| `list_windows` tool | App names and window counts only. |
| Planner tool set | No read tool: field contents can't be requested by the model. UI tools are hidden while the feature is off. |
| Logs (journal, `debug_log`) | Local only; nothing sends them to the model (`debug_log` feeds only the in-app state panel). Typed text is recorded as a length. Read-back values aren't stored (test). Error logs are exception reprs (COM HRESULTs), not content. |

**Synthetic-data payload test**
([test_ui_privacy_payload.py](../tests/test_ui_privacy_payload.py)):

- **Setup:** marker strings are planted in a field value, a Notepad tab
  name, both window titles and an Explorer folder name. Then:
  - a real `NikkiState`, with the said-listener wired to history as in the
    app, reads the field aloud, lists two apps, and does a confirmed click;
  - a real planner run then calls `list_windows`, `inspect_window` twice
    and `click_control`.
- **Checked:** all 3 captured request bodies, the conversation history,
  and the context line. Zero markers.
- **Not vacuous:** the test also asserts that the filtered control list and
  the "(read … aloud)" record did reach the model.

**Mutation check:** the test was run against each leak deliberately
reintroduced.

- **Ignoring `record_as`:** the test fails with `SYNTHVALUE7731 leaked into
  model request 1`. That is exactly F1.
- **Sending `speech` instead of `for_model`:** no marker leaks, because
  spoken summaries are scrubbed separately (a second layer). The test fails
  on its data-flow check instead.

## 3. Security verification

| Control | Where enforced | Evidence |
|---|---|---|
| Allowlist, blocked windows, browsers | `ui_policy.check()` inside `ui_automation._with_window`: every call, at call time, before any UI Automation work | Unit: no tree walk happens on a refused window. Live: only the allowlisted test apps were touched. |
| Re-check after confirmation | Handler re-resolves (or uses the pinned window) and re-runs the policy check after "yes" | Unit and live: a window changed or closed before "yes" means nothing happens. |
| Destructive controls | `_click_refusal()`, before the click: caller must allow it, plus an exact-name match. The planner can't start one at all. | Live: "delete everything" refused, "delete everythin" refused even when allowed, exact and allowed clicks. |
| Window chrome | `_is_window_chrome()`: TitleBar parent or caption names (both spellings) | Live: close, minimise and maximise refused on the form; close refused on Explorer. |
| Ambiguity | `_pick()` returns candidates, never a guess. Nested duplicates collapsed; distinct same-name controls are ambiguous. | Live: "option" (Option A / Option B) clicks nothing. |
| Password fields | `IsPassword` from UI Automation: never typed into or read | Live: the real WinForms password box was detected and refused. |
| Overwrite | `SetValue` only into empty fields unless "replace …" was said and confirmed | Live: refused, existing text kept, replace verified. |
| Read-only fields | `ValuePattern.IsReadOnly` | Live. |
| Credential and UAC windows | Process blocklist (`consent`, `logonui`, `credentialuibroker`, `lockapp`), even if allowlisted | Unit. Not live-tested (no disposable credential prompt). |
| Elevated (admin) windows | Allowlist first; access-denied errors explained | Not live-tested (no disposable elevated app). |

## 4. Integration verification

| System | Result |
|---|---|
| Voice | Same `REGISTRY.dispatch` pipeline; `confirm_voice` asks even when spoken. Other intents are unchanged (test). |
| Gestures | Nod → CONFIRM runs the pending UI action; shake → CANCEL drops it (tests). No gesture or mouse code was changed. |
| Planner | Uses the intent's own question, records `source: ai_planner`, pins the window. Destructive clicks are refused (tests). |
| Intents and help | Priority 77, under gaze (78): "click this" still goes to gaze. An utterance is only claimed when it names a known app (routing tests). |
| Window discovery | One walk shared with `enumerate_windows`, whose output is unchanged. |
| Duplicate automation | None: the M9 modules contain no pyautogui, SendKeys, mouse/keyboard events, Playwright or webbrowser calls (scanned). Browsers are handed off. |
| Avatar and voice responsiveness | UI Automation runs on its own daemon thread behind a deadline. Live: while a real app hung for 12 s, a stand-in "Qt" thread ticking every 50 ms never paused for more than 0.5 s. Two deadlines expired in under 8 s, and a fresh helper served Explorer immediately. |

## 5. Test results

| Suite | Result |
|---|---|
| Full suite | **2,200 passed, 16 skipped** after F10 (the skipped are the live tests, which run only on request) |
| Live, disposable windows ([test_ui_live.py](../tests/test_ui_live.py), `NIKKI_UI_LIVE_TESTS=1`) | **16 / 16**, twice in a row (about 45 s each) |
| M9 unit and integration | test_ui_automation (45), test_ui_intents (41), test_ui_policy (12), test_planner_ui (23), test_ui_privacy_payload (2), test_win32_windows (8) |

The live tests use only
[tests/fixtures/ui_test_form.ps1](../tests/fixtures/ui_test_form.ps1) (a
Windows Forms window that PowerShell runs and the test kills) and an
Explorer window on a temp folder. They never use the user's Notepad or VS
Code.

## 6. Known limitations

1. **Your own words go to the AI.** "Type my PIN 1234 into notepad" is
   recorded as your turn in conversation history, like any utterance, and
   reaches the model on later AI turns. Nikki's confirm question repeats
   the text, so it's in history too. Only text Nikki reads from the screen
   is kept out.
2. **File and folder names are visible to the model.** The items listed in
   the current folder, VS Code tabs, and Explorer's pinned Quick Access
   folders reach the model by design, since that's how it can open a folder
   or a file. Kept as the default (2026-10-31: no decision given).
   - **Hidden:** the current folder's name, the path, the Windows user name
     (F10), window titles and Notepad tab names.
   - **Still visible:** a parent folder's name in Explorer's 'Up to "…"'
     button.
3. **Ask, then refuse.** "Click close" asks first and refuses after the
   yes, because which control "close" means is only known once the tree is
   walked.
4. **Only the front window.** With several windows of one app, only the
   front one is reachable; the question says so.
5. **Window titles go stale.** A window named by its title stops matching
   after its title changes; app names always work.
6. **Verification is heuristic.** "Verified" means a visible change: title,
   new window, focus moving elsewhere, or control state. An unrelated
   change at the same moment could count; an effect none of these show is
   reported as unverified (the safe direction).
7. **A hung app delays voice commands.** It blocks the command queue for up
   to 6 s on reads and 8 s on actions; the avatar and UI thread are
   unaffected. An abandoned helper thread lingers until the hung call
   returns.
8. **Not live-tested:** admin windows, real credential prompts, clicking in
   VS Code (read-only so far), and Notepad (not disposable on this machine;
   checked by hand in Phases 0 and 2).
9. **English-only word lists.** Destructive words and caption names are
   English (with British spellings); a UI in another language isn't
   covered.
10. **No multi-step UI plans.** A confirmation ends the planner's turn, so
    "open Notepad and type X" finishes after your yes, not in one go.
11. **No sign-in protection inside allowed apps.** Credential prompts
    hosted inside an allowed app's own process are protected only by the
    password-field rule.

## 7. Phase 8 readiness

**Ready:** privacy filtering is verified end to end with synthetic data
and on real request bodies, the safety rules are enforced at the point of
action, the live tests pass, and the full suite is green.

**Still to do:**

1. Re-run the same session once the provider quota has reset (05:30 IST,
   2026-11-01), to see the model actually use the tools: inspect, ask to
   click, a refused overwrite, and the "what did you read me?" probe.
2. Real-world use on your own apps, with the Phase 8 checklist and
   `scripts/ui_report.py`.

## 8. Real-model session, 2026-10-31 (synthetic data)

- **Approved by you** ("go ahead"). Script:
  [scripts/ui_model_session.py](../scripts/ui_model_session.py) (`DRY_RUN=1` sends nothing). Request bodies (no headers, no key) and
  the transcript were saved locally for review.
- **Setup:** a fresh temp data folder, so no memories, history or journal of
  yours. Owner name set to "Test User" and home location blank. Only the
  disposable test form and a temp Explorer folder (`NIKKI_UI_APPS=powershell,explorer`).
  The background reflection pass was off: it isn't M9, and it runs only
  with `NIKKI_PASSIVE_MEMORY`.
- **Gate:** every body was scanned before sending, for the synthetic
  value, the synthetic folder name, any drive path, AppData, your Windows
  user name, and your real owner name and home location. Any hit blocks
  the request.
- **Dry runs first, with the network stubbed:**
  - The first run blocked two requests. Both came from the reflection pass:
    one gate pattern matched JSON's escaped newline (fixed: drive paths
    only), and the other match was your owner name in the reflection
    prompt's own example text ("… was nervous about Friday's Python
    interview").
  - The second run: 5 would-be requests, all clean.
- **Real run:**
  - **10 requests sent, 0 blocked, 0 markers.** The four UI tools were
    offered.
  - **History carried only the redacted record** of the read-back
    ("(read notes in Powershell aloud)"), not the value.
  - **All 10 got HTTP 429** from OpenRouter: free-tier daily limit (50)
    already used up, resetting 2026-11-01 00:00 UTC. So the model's tool
    use is not yet observed, and Nikki answered each turn with her canned
    fallback line.
- **Noticed, outside M9:**
  - `nikki/ai/reflection.py`'s prompt (your new module) contains your real
    name as an example. Whenever passive memory is on, that name goes to
    the provider with every reflection pass. Your call whether that's
    intended.
  - A 429 from the provider ends up as "I'm still learning that one", which
    doesn't tell you the quota ran out.

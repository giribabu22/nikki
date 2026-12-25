# 09 — Nikki Windows interaction correction plan

18 December 2026 · Research and proposed changes · Working tree over `549ae630`, including local Phase 4 edits

**Start by fixing how we judge a result. Then make Nikki prove which control it is about to use and what happened afterward.** Today a missed UI Automation (UIA) action can prompt a second click, while a coordinate click with no observable effect can count as verified. Increasing capture speed would leave both problems in place.

For example, if the user asks Nikki to save a document, Nikki should identify the document and its Save control, check that both still match, act once and look for the saved state. If a Save As dialog appears, report that the dialog needs a destination. If the result is unclear, check the document again without pressing Save a second time. If Save disappears and only Cancel remains, stop and say what changed.

## What Nikki does today

| Entry | Execution path | Consequence |
|---|---|---|
| Direct named control command | [Intent permissions](../../nikki/core/intents.py#L309) → [UI intent handler](../../nikki/automation/ui_intents.py#L190) → [UIA](../../nikki/automation/ui_automation.py#L648) | Can pin the window across confirmation. Requires an observed effect for action success. Calls UIA directly. |
| Planned task | [Task runner](../../nikki/agent/task_runner.py#L2287) → [gateway](../../nikki/agent/gateway.py#L146) → [Windows adapter](../../nikki/agent/adapters.py#L477) → [app tools](../../nikki/agent/apps.py#L163) → [verifier and receipt](../../nikki/agent/results.py#L153) | The gateway checks permission, policy and any required approval. Desktop inspection identifies the window. Controls inside that window can change while the user decides. |
| Visual fallback | [Snapshot](../../nikki/agent/apps.py#L981) → [scene](../../nikki/perception/desktop_scene.py) → [coordinate suggestions](../../nikki/agent/task_runner.py#L699) → [mouse tools](../../nikki/agent/apps.py#L507) | The snapshot has a frame ID. Suggestions retain a label and point. A final window check can miss a replacement button in the same window. |

Keep UIA patterns, duplicate-label refusal, scoped permissions, the broker, receipts, double Esc and browser-specific tools. Keep the existing browser and Windows permission boundaries. A denied browser action must never become an OS click.

## Evidence from this working tree

I exercised these cases offline with fake inputs and Windows calls. The table distinguishes a suggestion from an executed action. No live desktop benchmark ran.

| Probe | Observed result | Required regression |
|---|---|---|
| [Coordinate fallback](../../nikki/agent/task_runner.py#L761) with `target_hint="Save"` and only Cancel at `[10,20,30,40]` | Returned Cancel at (20,30). The runner can [recommend that coordinate](../../nikki/agent/task_runner.py#L2121) to the model. | Return zero executable matches. A tie asks for clarification. |
| [Mouse click](../../nikki/agent/apps.py#L565) with a fake pointer, stable window and empty state delta | One dispatch, `changed=False`, `verified=True`. The verifier accepted it. | Record delivery and uncertainty. Unrelated changes also cannot prove success. |
| [UIA click](../../nikki/agent/apps.py#L163) with `ok=True, verified=False` | [Verifier](../../nikki/agent/verifier.py#L434) returned failed. The control may already have acted. | Preserve uncertainty and forbid automatic replay through another tool. |
| [Open app](../../nikki/agent/apps.py#L60) with launcher success and no matching window | `window_ready=False` and verified. | Wait for the intended window before performing dependent input. |
| [Coordinate mapper](../../nikki/agent/apps.py#L438) with a 1920×1080 monitor left of the primary at 100% scale | (−100,100) mapped correctly. [Policy](../../nikki/agent/policy.py#L347) rejected the negative coordinate. | Apply the same monitor bounds and conversion in policy and dispatch. Reject gaps between monitors. |
| [Task verifier](../../nikki/agent/verifier.py#L461) given no steps and a success claim | Returned verified. [Finish handling](../../nikki/agent/task_runner.py#L2199) also updates the plan before verification. | A desktop change needs evidence of its requested end state. Allow an already-satisfied goal when observed. Keep informational answers separate. |

Two additional risks follow from code review. [Plan advancement](../../nikki/agent/task_runner.py#L2460) accepts an uncertain verdict when the tool returns OK. [UIA timeouts](../../nikki/automation/ui_automation.py#L195) stop the helper after its current work, so a timed-out operation can still finish. [Event reservation](../../nikki/agent/store.py#L302) compares adapter and argument hashes. [Guarded tools](../../nikki/agent/results.py#L120) do not cover every input or recognize a UIA press and a pixel click as the same intended action.

## What the references support

| Reference | Design decision for Nikki |
|---|---|
| [OpenAI's Skydive description](https://openai.com/index/meet-skydive/) describes continuous visual input, live steering and immediate user takeover. | Keep the user in control during planning and execution. Measure response time locally. Streaming the entire desktop is unnecessary for the initial Windows tests. |
| [FreeFall element table](https://github.com/walidboulanouar/freefall/blob/main/src/freefall/elements.py) documents rechecking role, name and bounds. Its [Windows client notes](https://github.com/walidboulanouar/freefall/blob/main/clients/windows/README.md) describe tagged input, key release and limitations of headless Drive. | Use short-lived element references and test takeover on Windows independently. The upstream design cannot establish Nikki's accuracy. These links track upstream main. [Earlier source notes](02_FREEFALL_SOURCE_CODE_ANALYSIS.md) cover revision `8fc22dd`. |
| [Microsoft UIA Invoke](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-implementinginvoke) describes asynchronous invocation and elements that disappear. [UIA screen scaling](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-screenscaling) distinguishes physical and logical coordinates. | Capture identifying properties before invocation and read the expected state afterward. Convert coordinates once at a defined boundary. |
| [Playwright actionability](https://playwright.dev/docs/actionability) checks uniqueness, visibility, stability, enabled state and whether a click reaches the target. | Adopt equivalent checks for pointer input. Prefer the existing DOM path in a browser and UIA in native apps. |

## Implementation order

This revises the sequence in [08](08_IMPLEMENTATION_PLAN.md). P4-R2/R3 already have implementation work, and the working tree contains R4/R5. Preserve the [Phase 4 review status](../../docs/nikki-phase-4/PHASE_4_IMPLEMENTATION_PLAN.md#81-task-status). Coordinate authorization changes with [P4-R6](../../docs/nikki-phase-4/P4-R6_APPROVAL_PERMISSION_INTEGRATION.md). No approval policy changes are assumed.

### 1. Fix the benchmark and establish a baseline

Start with [desktop_control_eval.py](../../scripts/desktop_control_eval.py#L187), [the WinForms fixture](../../scripts/desktop_fixture_app.ps1) and [its tests](../../tests/test_desktop_control_eval.py). Mocked evaluator runs showed that a correct stale refusal fails, a timeout passes as ambiguity, and wrong Unicode text passes with a text-change event. The fixture also records any mouse-up on its panel as a drag.

* Give each scenario explicit expected state, forbidden effects and input counts. In the stale case, confirm removal, put a decoy at the original point and require `stale_target` plus zero target or decoy input. Check both normal returns and exceptions. Require the exact ambiguity reason and zero presses.
* Compare exact Unicode content, selection range, final checked state, scroll position and drag start, movement and destination. Keep event-only checks as delivery measurements. Add delayed, unchanged and unrelated-change cases.
* Keep the direct tool benchmark. Add a second run through the actual runner and gateway with a scripted planner, then test the same goals through direct commands. The existing evaluator selects UIA rectangles itself and refreshes the moved target manually. It cannot establish planner recovery or OCR accuracy.
* Keep fixture state invisible to Nikki. Record goal achieved, correct refusal, wrong target, duplicate input, false success, uncertainty and duration separately. Preserve the historical report and write a fresh baseline before runtime changes.

### 2. Stop false completion and repeat input

Change `apps.py`, `ui_automation.py`, `verifier.py`, `results.py`, `store.py` and `task_runner.py` together with their regression tests. Keep the existing verdict enum. Add dispatch state (not sent, sent, unknown), observed change (yes, no, unavailable), expected effect and redacted evidence to the result.

| Situation | Next action |
|---|---|
| Definitely no input, target missing | Refresh once and resolve the same goal again. Stop on ambiguity, denial or a changed target requiring new consent. |
| Sent or possibly sent, expected state absent | Wait for a bounded, cancellable read of the relevant control or window. Keep the step pending. If unresolved, report uncertainty and pause. |
| Expected state observed | Mark that goal verified and advance. A screenshot, focus shift or pixel change alone cannot confirm a save or send. |
| User interrupts or policy blocks | Stop dispatch, release held inputs, invalidate queued actions and preserve the reason. |

Use one operation ID per intended effect across UIA, keyboard and pointer attempts. Reserve before dispatch. Retain an unresolved reservation across timeout and restart. Permit an intentional second operation with its own ID. Preserve specific UIA errors instead of collapsing them to `click_failed`. Check the goal before updating plan status, speech, task chip and history. Remove success based solely on a model finish or matching tool name.

### 3. Bind permission and approval to the actual control

Extend `desktop_scene.py`, `schemas.py`, `adapters.py`, `gateway.py`, `approvals.py`, `policy.py`, `apps.py` and `ui_intents.py`. Implement a shared resolver for direct and planned requests. Keep the direct route fast and retain its pinned-window behavior.

1. Resolve within the allowed app and document. Offer the planner scoped candidate IDs. Keep the frame, window handle, process lifetime, UIA identity where available, role, label, parent, bounds and intended effect locally. Treat UI text as untrusted data.
2. Prefer an exact enabled UIA control. Use contextual matches only when unique. For custom surfaces, inspect bounded containers and local OCR in the target region. An uncertain visual match can be highlighted for the user. Never present arbitrary coordinates as a fallback.
3. Check permission before observation. Classify the actual control and enclosing dialog before asking. Bind consent to that target and action. Recheck permission, cancellation, target identity, focus for keyboard input and hit testing for pointer input after approval and immediately before input. Validate both drag endpoints.
4. On a mismatch, discard the stale candidate and consent. Refresh and reassess. A replacement button, password field, protected window, Nikki overlay or unresolved target receives no input. Keep strict approvals and existing denials. Do not add cloud capture.

### 4. Make takeover reliable, then tune response time

Wire the runner's interrupt through `adapters.py` into [pointer motion](../../nikki/agent/mouse_motion.py#L100), typing, waits and UIA jobs. Check immediately before each dispatch. Cancel queued work and distinguish a running operation that can still complete. Replace [timed automatic resume](../../nikki/agent/task_runner.py#L1302) after takeover with explicit resume and a fresh observation. Ignore only input attributable to Nikki. Keep Stop and release available even after revocation. Test interruption during planning, approval, movement, typing and drag.

Measure observation, planning, approval wait, dispatch, app response and verification from the first baseline. Prefer targeted UIA reads and event-driven waits with bounded polling. Test a small active-task frame buffer only if measurements show a benefit. Retain no raw screen, typed content or clipboard data in timing logs. Keep the idle path free of new capture work.

## Acceptance and verification

* **First change** — evaluator tests distinguish the correct stale refusal from a timeout, a decoy click and generic failure. Wrong text, a mouse-up without movement and a duplicate press fail. No production changes in this first patch.
* **Before expanding automation** — require zero observed wrong-target actions, unauthorized dispatches, unintended repeats and false success claims in the test matrix. One failure blocks expansion. Count safe refusals separately from completed goals.
* **Proposed Windows trial** — run the corrected fixture and disposable Notepad, Calculator, Explorer and Settings tasks. Cover duplicate windows, a dialog replacing a target, delayed effects, mixed 100–200% scaling and monitors left of or above the primary. Test 100 interrupt trials with no new action after acknowledgement. Report any already-dispatched effect separately.
* **Performance** — retain the earlier proposed 90% end-to-end goal completion target for supported tasks. Publish counts, median and p95 by task and hardware, with approval time separate. Compare identical scenarios before and after each change. Report untested configurations explicitly.

The [16 December baseline](../../docs/DIRECT_DESKTOP_BASELINE_2026-12-16.md) recorded 13/20 direct scenarios and two later topology passes. It does not measure current end-to-end accuracy. This review ran **408 focused offline tests**, all passing. Those tests describe existing behavior. The new failure cases above still need regression coverage. The live fixture, full suite and hardware timing were outside this planning pass.

Offline test selection, run from the repository root in PowerShell with a fresh temporary directory

```powershell
$runDir = ".codex-tmp/plan-$([guid]::NewGuid())"
rtk proxy .venv\Scripts\python.exe -m pytest -o addopts= -q -p no:cacheprovider --basetemp=$runDir `
  tests/test_agent_apps.py tests/test_agent_verifier.py tests/test_desktop_scene.py `
  tests/test_desktop_control_eval.py tests/test_gateway.py tests/test_ui_automation.py `
  tests/test_ui_intents.py tests/test_agent_mouse_motion.py tests/test_agent_task_runner.py `
  tests/test_agent_policy.py tests/test_agent_approvals.py
```

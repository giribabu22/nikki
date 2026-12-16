# Direct Desktop Control & Navigation Plan

- **Date:** 2026-12-16
- **Product outcome:** Nikki can operate visible Windows applications like a careful human: inspect the active desktop, find a target, move/click/drag/scroll/type, verify the result, and recover when the first interaction method fails.
- **Primary loop:** `Observe → Ground target → Focus → Act → Verify → Recover/Report`
- **Scope:** Native Windows apps, Win32/WinUI controls, Electron apps, file dialogs, menus, custom-drawn controls, multi-monitor desktops, and DPI scaling.

## 1. Focus and Non-Goals

This plan deliberately prioritizes **direct desktop control** over the wider Skydive roadmap.

### In scope

- Foreground-window and desktop observation.
- UI Automation (UIA), OCR, and visual/coordinate target grounding.
- Human-like cursor, mouse, keyboard, window, and application navigation.
- Per-action verification and automatic fallback.
- Safe pause, stop, takeover, and approval behavior.
- Live Windows tests on disposable applications.

### Deferred

- Browser-page automation improvements; Playwright remains the browser path.
- Email, calendar, Office, remote MCP, Docker sandbox, and package installation.
- Memory migration, workflow replay, and frontend rewrites.
- A continuous cloud video stream. Active desktop tasks will use a low-rate local frame stream and send images to cloud vision only with permission and only when deterministic grounding fails.

## 2. Current Baseline

Nikki already has useful pieces:

| Existing capability | Current implementation | Remaining problem |
|---|---|---|
| Window/app control | `nikki/agent/apps.py`, `win32_windows.py`, `ui_automation.py` | Separate APIs do not produce one stable desktop world model. |
| Coordinate mouse actions | `mouse_click`, `mouse_drag`, `mouse_scroll` in `apps.py` | No first-class `mouse_move`; targeting is mostly supplied directly by the model. |
| Desktop observation | `WindowsAdapter.snapshot()` / `screenshot()` | UIA, OCR, screenshot, window identity, DPI, and frame age are not fused into one scene. |
| Fast capture | `perception/capture.py` (WGC/DXcam → MSS → PIL) | No task-scoped frame sampler or frame IDs for pre/post-action comparison. |
| Structured UIA/OCR | `UIElementNode`, `OcrBox`, `ScreenInspection` | No canonical target resolver that ranks UIA, OCR, and visual candidates. |
| Recovery | `TaskRunner` retry/re-plan and UIA-to-coordinate hints | Visual coordinates are still extracted ad hoc from text and snapshots. |
| Safety | `ui_policy`, `window_at_point`, blocked processes, approvals | Needs execution-time focus/scene binding and explicit secure-desktop handling. |
| Live test | `test_e2e_live_skydive.py` UIA/OCR click | One opt-in path is not a desktop-navigation benchmark. |

The key gap is therefore **integration and reliability**, not the absence of individual mouse or perception functions.

## 3. Target Architecture

```text
User goal
   ↓
DesktopTaskController
   ↓ observe
DesktopScene(frame_id, active_window, monitors, UIA nodes, OCR boxes, screenshot)
   ↓ ground
TargetResolver: UIA → OCR text/box → local visual/SoM → permitted cloud vision
   ↓ validate
ActionGuard(scene/frame/window/coordinates/policy/approval)
   ↓ act
DesktopActuator(mouse + keyboard + window focus)
   ↓ observe again
DesktopVerifier(pre_scene, action, post_scene)
   ├─ verified → next step
   ├─ uncertain → inspect/retry with another method
   └─ failed → re-plan or human takeover
```

### Core contracts

```python
@dataclass
class DesktopScene:
    frame_id: str
    captured_at: float
    virtual_screen: tuple[int, int, int, int]
    monitors: list[MonitorInfo]
    active_window: WindowTarget | None
    elements: list[UIElementNode]
    ocr_boxes: list[OcrBox]
    screenshot_jpeg: bytes | None
    screenshot_origin: tuple[int, int]
    dpi_scale: float

@dataclass
class DesktopTarget:
    label: str
    point: tuple[int, int]
    rect: tuple[int, int, int, int] | None
    source: Literal["uia", "ocr", "som", "vision"]
    confidence: float
    window_hwnd: int
    frame_id: str

@dataclass
class DesktopActionResult:
    delivered: bool
    verified: bool | None
    evidence: str
    pre_frame_id: str
    post_frame_id: str | None
    fallback_used: str | None
```

## 4. Implementation Phases

### Phase D0 — Live Baseline and Failure Taxonomy

**Goal:** Measure what fails on the real desktop before changing the loop.

**Status (2026-12-16): Complete.** The canonical disposable WinForms baseline is `13/20` (`65%`) with a `3703 ms` median. See `docs/DIRECT_DESKTOP_BASELINE_2026-12-16.md` and `data/desktop-eval-baseline.json`.

Work:

- Add `scripts/desktop_control_eval.py` with disposable Notepad, Calculator, Explorer, Settings, Save/Open dialog, and Electron/VS Code scenarios.
- Record action method, target source, latency, result, verification evidence, and failure category.
- Add a diagnostics panel/log entry showing capture backend, active HWND/process, UIA element count, OCR box count, DPI, and monitor bounds.

Exit criteria:

- At least 20 repeatable desktop scenarios have baseline results.
- Every failure is classified as observation, grounding, focus, action delivery, verification, policy, or environment failure.

### Phase D1 — Unified Desktop Scene

**Goal:** Every desktop decision uses one coordinate-correct, time-stamped scene.

**Status (2026-12-16): In progress.** `desktop_scene.py` now defines the unified scene/frame contract, and `dpi.py` has a native Windows fallback when Qt is unavailable. The two live monitor/DPI scenarios now pass. Remaining: route `WindowsAdapter.snapshot()` through the scene, fuse OCR candidates, and enforce stale-scene action binding.

Create/modify:

- **Create:** `nikki/perception/desktop_scene.py`.
- **Modify:** `capture.py`, `screen_inspector.py`, `ocr.py`, `win32_windows.py`, `dpi.py`.
- **Modify:** `WindowsAdapter.snapshot()` to return the scene's model-safe representation.

Work:

- Capture the active window plus virtual-screen origin and monitor metadata.
- Fuse window identity, structured UIA nodes, OCR boxes, and screenshot coordinates.
- Translate window-relative image/OCR positions into virtual-screen coordinates, including negative coordinates on left/top monitors.
- Attach `frame_id`, capture time, HWND, process, and DPI scale to every targetable observation.
- Reject stale scenes after focus/window changes.

Exit criteria:

- UIA and OCR rectangles align within 5 px on 100%, 125%, 150%, and 200% DPI fixtures.
- Multi-monitor scenes correctly preserve negative virtual-screen coordinates.
- A snapshot cannot be used after its window closes or loses identity.

### Phase D2 — Deterministic Desktop Navigation Primitives

**Goal:** Provide complete, guarded human-like desktop actions.

Create/modify:

- **Create:** `nikki/agent/desktop_actuator.py`.
- **Modify:** `apps.py`, `adapters.py`, `policy.py`, `verifier.py`, `tool_registry.py`.

Work:

- Add `mouse_move(x, y, duration_ms)`, explicit left/right/double click, drag, wheel scroll, and click-and-type helpers.
- Add focus-before-action with HWND confirmation and a short settle window.
- Bind each coordinate action to `frame_id + HWND + process + target rect`.
- Re-run `window_at_point` immediately before button-down.
- Use clipboard/Unicode-safe text input when direct UIA value setting is unavailable; retain hotkeys for shortcuts.
- Return structured delivery evidence instead of assuming success.

Exit criteria:

- All mouse primitives work across multiple monitors and DPI modes.
- Coordinates over Nikki, UAC, lock/sign-in, credential UI, or a changed window are refused.
- Cursor motion and clicks are visible to the user and cancellable by the global stop control.

### Phase D3 — Target Resolver: UIA First, Vision When Needed

**Goal:** Nikki chooses targets reliably without asking the action model to invent raw coordinates.

Create/modify:

- **Create:** `nikki/agent/desktop_targeting.py`.
- **Modify:** `screen_inspector.py`, `task_runner.py`, `schemas.py`.

Resolution order:

1. Exact UIA automation ID/name and supported pattern.
2. UIA semantic/partial match with control type and spatial constraints.
3. OCR text box match.
4. Set-of-Mark candidate selected from a structured local/vision response.
5. Human takeover when confidence or scene identity is insufficient.

Rules:

- The model selects a candidate ID, not an unconstrained coordinate, whenever candidates exist.
- Raw vision coordinates must include a label, confidence, frame ID, and expected window.
- Consequential actions require an approval preview containing app, target label, and action.

Exit criteria:

- Standard controls use UIA without moving to visual fallback.
- Electron/custom controls fall back to OCR/SoM successfully.
- Low-confidence or ambiguous matches never auto-click.

### Phase D4 — Closed-Loop Verification and Recovery

**Goal:** No action is considered complete merely because input was sent.

Create/modify:

- **Create:** `nikki/agent/desktop_verifier.py`.
- **Modify:** `task_runner.py`, `verifier.py`, `schemas.py`.

Work:

- Capture a pre-action scene and a post-action scene.
- Verify using action-specific signals: focus change, dialog/menu appearance, control value/text change, selection state, window title, OCR delta, or localized image delta.
- Recovery ladder:
  1. Refresh scene and retry the deterministic method once.
  2. Switch UIA ↔ keyboard shortcut where safe.
  3. Switch to OCR/SoM coordinate targeting.
  4. Re-plan with the failure evidence.
  5. Pause for takeover after bounded attempts.
- Never repeat the same click on an unchanged scene more than twice.

Exit criteria:

- False-positive `verified=True` is eliminated for desktop actions.
- UIA failure automatically recovers through a different method in the same task.
- Failure reports contain a screenshot/scene reference and a human-readable reason.

### Phase D5 — Active-Task Real-Time Loop and Supervision

**Goal:** During a desktop task, Nikki stays visually synchronized with the UI and the user can supervise it.

Create/modify:

- **Create:** `nikki/agent/desktop_controller.py`.
- **Modify:** `ui_agent_tasks.py`, `ui_task_chip.py`, `control.py`, `api/app.py`.

Work:

- Sample local frames at a modest rate only while a desktop task is active; trigger reasoning on meaningful scene changes rather than every frame.
- Show active app, intended target, cursor action, verification state, and fallback method in the task UI.
- Support pause, stop, steer, and take-over between every action and before button-down.
- Stop the controller on secure desktop, session lock, display topology change, or permission revocation.

Exit criteria:

- UI changes made by the user are noticed before Nikki's next action.
- Pause/stop prevents the next mouse-down within a defined latency budget.
- No screenshots leave the machine unless cloud-vision permission is enabled and fallback is necessary.

### Phase D6 — Desktop Navigation Release Gate

**Goal:** Ship based on live success rates rather than mocked tool coverage.

Required scenario groups:

- Notepad: open, type Unicode text, select, save, and handle overwrite dialog.
- Calculator: click custom buttons and verify result.
- Explorer: navigate folders, create/rename/move, use context menus, and handle dialogs.
- Settings: navigate toggles and pages without relying on fixed coordinates.
- VS Code/Electron: focus editor, use command palette, search, edit, and save.
- Generic dialog: dropdown, checkbox, scrolling list, file picker, modal confirmation.
- Recovery: moved window, changed DPI, target disappears, user changes focus, ambiguous duplicate labels.

Release thresholds:

- ≥90% end-to-end success across the disposable desktop suite.
- ≥95% correct target grounding; 0 clicks on blocked/Nikki/secure windows.
- ≥90% of successful actions produce independent post-action evidence.
- Median observe-to-action latency ≤1.5 s for UIA paths and ≤3.0 s for OCR/visual fallback on the target machine.
- 100 consecutive stop/pause trials with no action after acknowledgement.

## 5. Test Plan

| Test layer | Files | Coverage |
|---|---|---|
| Unit | `test_desktop_scene.py`, `test_desktop_targeting.py` | Coordinate transforms, DPI, target ranking, stale frames, ambiguity. |
| Actuator | Extend `test_agent_apps.py` | Move/click/drag/scroll/type, focus lock, blocked windows, cancellation. |
| Loop | Extend `test_agent_task_runner.py`, `test_agent_recovery.py`, `test_agent_verifier.py` | Pre/post scenes, fallback order, bounded retries, re-plan/takeover. |
| Live fixtures | Extend `test_e2e_live_skydive.py` | Real UIA/OCR/visual actions against disposable Windows apps. |
| Scenario benchmark | `scripts/desktop_control_eval.py` | Success rate, latency, grounding source, recovery rate, safety violations. |

Mocked tests remain useful for determinism, but **live Windows scenarios are the release authority** for this workstream.

## 6. Execution Order

The critical path is:

1. D0 live baseline.
2. D1 unified scene and coordinate correctness.
3. D2 deterministic actuator and safety binding.
4. D3 target resolver.
5. D4 verification/recovery loop.
6. D5 supervision and active-task frame sampling.
7. D6 measured release gate.

Do not start additional browser, memory, integration, or UI migration phases until D4 passes the Notepad, Explorer, Settings, and VS Code recovery scenarios. This prevents more tool breadth from hiding the core desktop reliability problem.

## 7. Definition of Done

Nikki qualifies as a reliable **direct desktop computer-use agent** when a user can say:

> “Open Notepad, write a short Unicode note, save it to Documents, then open Settings and turn on Night light.”

and Nikki visibly:

1. Creates and displays a step plan.
2. Observes the current desktop and active window.
3. Grounds each target to UIA/OCR/SoM evidence.
4. Moves/clicks/types with the correct window locked.
5. Verifies every meaningful state change.
6. Recovers from a missing UIA control or moved window.
7. Pauses for approval or takeover when confidence or consequence requires it.
8. Reports exactly what completed and what did not.

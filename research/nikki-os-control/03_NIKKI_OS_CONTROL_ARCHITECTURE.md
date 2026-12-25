# 03 — Nikki OS Control Architecture (proposal)

- **Status:** a research proposal. Nothing is implemented, and nothing here changes Phase 4 or P4-R2.
- **Design rule:** do not create a parallel stack. The 12 requested components are **roles** placed onto three plans that already exist in the repository:
  - the D-plan (`docs/DIRECT_DESKTOP_CONTROL_AND_NAVIGATION_PLAN.md`, D0–D6);
  - Phase 4's single per-action pipeline (`docs/nikki-phase-4/UNIFIED_EXECUTION_DESIGN.md`, `agent/gateway.py`);
  - the FreeFall items F1–F10 (`docs/NIKKI_FREEFALL_AUDIT_2026-12-16.md` §12).

## 1. Comparison table (requested in brief §C)

| Area | Skydive (public) | FreeFall (source) | Nikki opportunity |
|---|---|---|---|
| Architecture | ChatGPT app plus a rebuilt connector; cloud GPT-6 [V-PUB] | Python brain ↔ OS client over a loopback WebSocket; line grammar | Keep the single Python process; the Phase 4 gateway is the one choke point |
| Screen understanding | Continuous video to the model [V-PUB] | Change-gated JPEG frames + numbered AX/UIA table | UIA first, then WinRT OCR, then a small detector; a frame ring only while a task runs |
| Mouse control | Click/navigate; user-adjustable speed | SendInput tagged; background UIA patterns | pyautogui plus UIA patterns exist; add a name floor and stale-target checks |
| Keyboard control | Type [V-PUB] | 1 char per 15 ms, stops on user input, deny rules on typed text | Add typed-text rules and a long-text pacing test |
| Window management | [UNK] | `winlist.rs`: cloaked/minimized filtering, Private mode | `apps.py` + `win32_windows.py` exist; merge `window_controller.py` into them |
| Browser automation | Treated as a desktop app [INF] | None | Nikki is ahead: Playwright, DOM refs, SSRF guard |
| Application control | Navigates apps [V-PUB] | `open` app or URL; per-app notes | `app_launcher` + allow-list exist; add per-app notes |
| Task planning | Starts during speech [V-PUB]; otherwise [UNK] | Streamed lines; instant grammar; replan watch | Everyday ≤3 steps (CPU); TaskRunner (cloud or GPU); a line lane only if decided |
| Execution verification | [UNK]; likely implicit in the video [INF] | Settle + no-change + `step_done` | **Biggest Nikki gap:** hard-coded `verified: True` |
| Error recovery | [UNK] | No-change feedback, `needs_replan`, repeat guard | Recovery ladder (D4) |
| Security | Two-tier realtime monitor; no media retention [V-PUB] | Deterministic gate + decider + floor; owner token; egress lock | Five gates → one `policy.decide` (U2); add FreeFall rules |
| Human approval | Pause + review before send/delete; mouse takeover; Esc ×2 [V-PUB] | Confirm only irreversible actions; tagged takeover; Esc ×2 | Hash-bound broker exists; add risk tiers and full takeover |

## 2. Architecture diagram

```mermaid
flowchart TB
  subgraph FE["Front ends (existing)"]
    V[Voice / text<br/>commands.handle]
    R[request_router / everyday.run_steps]
    T[TaskRunner]
    M[MCP windows_automation_server]
    P[Proactive]
  end
  FE --> AP
  AP["7 Action Planner<br/>everyday / TaskRunner / optional line lane"] -->|ActionRequest| GW
  subgraph GW["8 Execution Manager = agent/gateway.py (Phase 4 U4)"]
    direction TB
    G1[resolve ToolSpec] --> G2["10 Approval & Permission<br/>policy.decide + ApprovalBroker"]
    G2 --> G3[reserve idempotency key]
    G3 --> G4[execute via OS Control Engine]
    G4 --> G5["9 Verification Engine"]
    G5 --> G6["11 Recovery Manager"]
    G6 --> G7["12 Audit Logger<br/>receipt + HMAC audit + clocks"]
  end
  subgraph OCE["1 OS Control Engine (executor family)"]
    MK["3 Mouse & Keyboard<br/>apps.py, mouse_motion.py"]
    WP["4 Window & Process<br/>win32_windows.py, apps.py, shell.py"]
    AC["5 Application Controller<br/>app_launcher.py, ui_automation.py"]
    BC["6 Browser Control<br/>browser_session.py, user_browser.py"]
  end
  G4 --> OCE
  subgraph OBS["2 Screen Observation Engine"]
    SC[DesktopScene<br/>desktop_scene.py]
    FR[FrameRing new<br/>active-task only]
    UIA[UIA tree<br/>ui_automation.py]
    OCR[WinRT OCR<br/>ocr.py]
    YD[yolo_controls.py<br/>optional]
  end
  OBS --> AP
  OBS --> G2
  OBS --> G5
  SUP["Supervision: kill_hotkey.py LL kbd + mouse<br/>injected-flag takeover, Esc×2, stop_everything"] -.pause/stop.-> OCE
```

## 3. Components: responsibilities, homes and interfaces

| # | Component | Responsibility | Home (existing → change) | Interface |
|---|---|---|---|---|
| 1 | OS Control Engine | One executor family behind the gateway; no policy inside it | `agent/adapters.py` `WindowsAdapter` → expose `snapshot()` (D1 task 1.1) | `execute(request) -> ToolOutcome` |
| 2 | Screen Observation Engine | Produce one `DesktopScene` per observation; sample **only** while a desktop task is active | `perception/desktop_scene.py`, `capture.py`, `ocr.py`, `ui_automation.py` → **new** `perception/frame_ring.py` | `observe(scope) -> DesktopScene`; `wait_change_after(t, timeout) -> Frame \| None` |
| 3 | Mouse & Keyboard Controller | Deliver input; report `delivered`, never `verified` | `agent/apps.py` (582/628/670), `mouse_motion.py` | `click(target: DesktopTarget)`, `type_text(text, pace_ms)`, `hotkey(keys)` |
| 4 | Window & Process Manager | Focus, enumerate, close windows; start, poll and stop processes; Job Object kill | `perception/win32_windows.py`, `apps.py`, `agent/shell.py` (U9, U11) | `windows() -> list[WindowTarget]`, `focus(hwnd)`, `proc_start/poll/stop` |
| 5 | Application Controller | Launch and close apps from the allow-list; UIA patterns (Invoke/Value/Toggle) before pixels | `automation/app_launcher.py`, `ui_automation.py`, `policy_file.may_launch` | `launch(name)`, `invoke(element_ref)` |
| 6 | Browser Control Engine | Unchanged; already isolated | `agent/browser_session.py`, `user_browser.py`, `net_guard.py` | Existing `browser_*` tools |
| 7 | Action Planner | Turn a goal into `ActionRequest`s. Deterministic first (CPU); model second | `everyday.py`, `task_runner.py`, `request_router.py` | `next_action(scene, goal) -> ActionRequest` |
| 8 | Execution Manager | The per-action pipeline: one path for every front end | **`agent/gateway.py` (Phase 4 U4)** | `run_action(request, …) -> (receipt, outcome, verification, decision)` |
| 9 | Action Verification Engine | Evidence from the pre and post scenes; verdict `verified / unchecked / failed / no_change` | `agent/verifier.py` → `desktop_verifier.py` (F1/D4) | `verify(pre: DesktopScene, action, post: DesktopScene) -> Verdict` |
| 10 | Approval & Permission Manager | Tier from rules, then name floor, then optional decider; hash-bound single-use approvals | `policy.py`, `approvals.py`, `danger.py`, `ui_policy.py` → `policy.decide` (U2), one broker (U3) | `decide(request, scene) -> PolicyDecision(tier, ALLOW/ASK/NEVER, reason)` |
| 11 | Recovery & Retry Manager | A ladder: refresh+retry once → switch UIA↔keys → OCR/visual → replan → pause for takeover | `task_runner.py` (replan, repeat guard), `everyday.py` → D4/U9 | `recover(failure, attempt) -> next ActionRequest \| Takeover` |
| 12 | Audit & Activity Logger | Receipt per action; HMAC chain; six clocks; **no screen media stored by default** | `core/audit.py`, `agent/store.py` → `agent/clocks.py` (F7) | `record(receipt, clocks)` |

## 4. Core data contracts

These extend the D-plan contracts in its §3. I propose no new names where the D-plan already has one.

```python
@dataclass
class DesktopTarget:
    label: str
    point: tuple[int, int]
    rect: tuple[int, int, int, int] | None
    source: Literal["uia", "ocr", "som", "vision"]
    confidence: float
    window_hwnd: int
    process_start_time: float
    frame_id: str
    element_fingerprint: str | None

@dataclass
class DesktopActionResult:
    delivered: bool
    changed: bool | None
    verified: bool | None
    evidence: str
    pre_frame_id: str
    post_frame_id: str | None
    fallback_used: str | None
    clocks: dict[str, float]
```

`ActionRequest` and `PolicyDecision.tier` come from Phase 4 U1 (`agent/schemas.py`).

## 5. Data flow for one desktop action

1. The planner reads `DesktopScene#n` and emits `ActionRequest(tool="app_click", target=DesktopTarget(frame_id=n, …))`.
2. The gateway looks up the `ToolSpec`. `policy.decide` then checks, in order:
   - hard deny;
   - always-confirm rules: a line break in typed text, close or send combos, Win+R, Win+L;
   - re-reading the UIA element under the point; if the role, name or rect changed → `stale_target` refusal;
   - the name floor: "Send", "Delete", "Pay" or "Sign in" asks whatever the tier;
   - the tier.
3. If the decision is ASK, the `ApprovalBroker` card shows the target, method and reason. The approval is hash-bound to (action, element fingerprint) and expires after 120 s. **Keys typed before the card appeared never answer it.**
4. The reserve step writes an idempotency key.
5. The executor delivers the input. The `DesktopActionResult` has `delivered=True` and `verified=None`.
6. The verifier waits, bounded, for a changed frame after the dispatch time, then checks action-specific signals. If nothing changed, the result is `no_change` and the planner gets the feedback.
7. The recovery ladder runs if needed.
8. A receipt, an audit entry and the clocks are recorded.
9. At any time, an untagged (physical) user input pauses the action, and Esc ×2 stops everything.

## 6. Resource policy (8 GB, CPU only)

| Rule | Reason |
|---|---|
| No continuous capture while idle; the frame ring runs only during an active desktop task, at ≤ 2 fps with a change gate | Skydive's continuous video needs a cloud model; on CPU it would only burn cycles |
| Observe in this order: UIA (cheapest, exact) → OCR region only → full-frame vision | OCR and vision cost seconds on CPU |
| Deterministic `everyday` paths and instant intents carry most work | Measured: CPU models take 7.6–18.9 s per step and failed the 4-action fixture (`docs/nikki-phase-4/PHASE_4_ARCHITECTURE_AUDIT.md` §13, P1) |
| The decider is the rules plus the offline heuristic by default; a local model decider is optional, and cloud only when the user opts in | Keeps the safety path free of model latency |
| Cloud vision frames: mask password fields and confine capture to the target window (FreeFall Private mode) | Privacy |

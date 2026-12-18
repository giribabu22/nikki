# 08 — Implementation Plan: Nikki OS Control

> **18 December review** — See [09 · Windows interaction correction plan](09_WINDOWS_INTERACTION_CORRECTION_PLAN.md) for the current findings, proposed order and revised acceptance tests. This document preserves the original backlog and estimates.

- **Date:** 2026-12-17
- **Status:** a plan only. No task starts until you approve it, and P4-R2 (U0) stays first.
- **Inputs:** documents 03–07 in this folder; `docs/nikki-phase-4/FILE_LEVEL_ROADMAP.md`; `docs/DIRECT_DESKTOP_CONTROL_AND_NAVIGATION_PLAN.md`; `docs/NIKKI_FREEFALL_AUDIT_2026-12-16.md`
- **Task size:** S is under ~150 changed lines, M is ~150–500, L is more.

## Rules for every task

1. **One task, one green commit.** Commits are built from a private `GIT_INDEX_FILE` and contain only this task's hunks, because another tool edits the tree at the same time.
2. **The full test suite runs in an isolated checkout**, and `tests/test_every_intent.py` runs on its own.
3. **Live desktop tasks are judged by the D0 fixture's state file** (`scripts/desktop_control_eval.py`), never by Nikki's own `verified` flag.
4. **No code comments.** FreeFall-derived code is credited only in `THIRD_PARTY_NOTICES.md`.
5. **Every user-visible feature gets a Hub surface.**
6. **No new runtime dependencies** through Phase OC5.
7. **Performance gates are measured on the machine you choose** (open question Q1). Until you choose, both machines are recorded.

## Decisions needed before certain tasks

| ID | Decision | Blocks | Default if you say "go ahead" |
|---|---|---|---|
| Q1 | Hardware target for gates | OC5.3, OC7 | Record both machines; gate on the 8 GB CPU profile |
| Q2 | Ask at every step, or only before irreversible actions | OC6 | Keep asking at every step; OC6 waits |
| Q3 | Cloud vision allowed for targeting | OC4.4 | Off; OC4.4 waits |
| Q4 | How to tell the user's input from Nikki's | OC3.1 | Check Windows' "injected" flag |
| Q5 | Line-by-line lane for text-only models | Later | Not built |

---

## OC0 — Prerequisites (Phase 4, already planned)

| Task | Work | Size | Done when |
|---|---|---|---|
| OC0.1 | **U0** safety fixes (the current P4-R2) | S | Phase 4 U0 tests pass |
| OC0.2 | **U1** registry contract: `ToolSpec` fields, `tier()`, `ActionRequest` | M | `tests/test_registry_contract.py` passes |
| OC0.3 | **U4** `agent/gateway.py` `run_action`, extracted from `task_runner.py:2253-2440` with no behaviour change | M | The runner's tests are unchanged and green |

From OC1 on, every change lands in `gateway.py`, `policy.py` or `verifier.py`, not inline in `task_runner.py`.

---

## OC1 — Truthful results (F1, D1 1.2, D4 part 1)

| Task | Work | Files | Size | Tests / proof |
|---|---|---|---|---|
| OC1.1 | `FrameRing`: numbered, timestamped frames; 96×60 grey-thumbnail change gate (threshold 1.5, heartbeat 2 s); `wait_change_after(t, timeout)` counted by frame sequence; runs only while a desktop task is active, ≤2 fps | create `nikki/perception/frame_ring.py`; modify `nikki/perception/capture.py` | M | New `tests/test_frame_ring.py` with synthetic frames; idle CPU unchanged when no task runs |
| OC1.2 | Replace the hard-coded `"verified": True` with `delivered`, `changed` and `verified: None` | `nikki/agent/apps.py` lines 78, 88, 95, 582, 628, 670 (re-check the numbers first) | S | `tests/test_agent_apps.py`; D0 `coordinate_left_click` and `window_moves_before_click` report `changed` truthfully |
| OC1.3 | Settle after each mutating desktop action; feedback "No visible screen change after X" goes to the planner | `nikki/agent/gateway.py`, `nikki/agent/task_runner.py` | M | `tests/test_agent_task_runner.py` with a fake ring |
| OC1.4 | Finish guard: a finish right after a no-change click or Enter is refused once | `task_runner.py` | S | Unit test |
| OC1.5 | `desktop_verifier.py`: per-action signals (focus moved, dialog opened, value changed, title changed, pixel delta). Verdicts are `verified`, `unchecked`, `no_change` or `failed` | create `nikki/agent/desktop_verifier.py`; modify `nikki/agent/verifier.py` | M | `tests/test_agent_verifier.py`; D0 `uia_button_invoke` is no longer `verified=false` |
| OC1.6 | Hub: the task chip shows the verdict and the evidence | `nikki/ui/ui_task_chip.py`, `ui_agent_tasks.py` | S | Live check in the Hub |

**Exit gate:** D0 has no false positives on the four verification findings in `DIRECT_DESKTOP_BASELINE_2026-12-16.md`.

---

## OC2 — Safety bound to the real target (F3, F5, D2)

| Task | Work | Files | Size | Tests / proof |
|---|---|---|---|---|
| OC2.1 | Name floor: before any coordinate click, look up the element under the point with UIA `ElementFromPoint`, including the title of any dialog around it. A risky name (Send, Submit, Delete, Pay, Sign in, Remove, Uninstall, Format) asks whatever the tier. Cancel and No are exempt | `nikki/agent/policy.py` (`_mouse_decision`), `nikki/automation/ui_policy.py`, `nikki/automation/ui_automation.py` | M | `tests/test_agent_policy.py`: a pixel click on "Send" asks; a click on Cancel inside "Delete report?" runs |
| OC2.2 | Typed-text rules: a line break in typed text asks; a Windows deny list applies to text typed into a terminal window (`del /s`, `rd /s`, `format`, `reg delete`, `vssadmin delete`, `Set-MpPreference`, `iex`/`irm` piped execution, encoded PowerShell); the typed line is tracked and checked again on Enter | `nikki/agent/danger.py`, `policy.py` (`_windows`) | M | New `tests/test_typed_text_policy.py` with cases ported from FreeFall `test_windows_policy.py` |
| OC2.3 | Hotkey rules: Win+R, Win+L and Ctrl/Alt+F4 ask; lock, log-off and Ctrl+Alt+Del style combos are never sent | `policy.py` | S | Policy tests |
| OC2.4 | Risk words in Telugu and Hindi, plus FreeFall's other languages | `danger.py`, `ui_policy.py` | S | Word-list tests |
| OC2.5 | Stale-target refusal: bind every action to `frame_id`, HWND, process start time and an element fingerprint (role, name, rect); re-read the element just before acting; refuse `stale_target` and re-observe | `nikki/perception/desktop_scene.py`, `nikki/agent/schemas.py` (`DesktopTarget`), `apps.py`, `gateway.py` | M | D0 `target_disappears_before_click` passes |
| OC2.6 | Never target Nikki's own windows, the approval card, UAC, the secure desktop or elevated windows | `nikki/agent/window_guard.py` | S | Unit tests with fake windows |
| OC2.7 | Create `THIRD_PARTY_NOTICES.md` (FreeFall MIT notice and the list of adapted cases) | repo root | S | — |

**Exit gate:** D0 has 0 policy violations; the ported FreeFall cases are green.

---

## OC3 — Takeover and supervision (F4, D5 part 1)

| Task | Work | Files | Size | Tests / proof |
|---|---|---|---|---|
| OC3.1 | Add a listen-only `WH_MOUSE_LL` hook next to the keyboard hook; ignore events flagged `LLKHF_INJECTED` or `LLMHF_INJECTED` | `nikki/interaction/kill_hotkey.py` | M | Unit tests with synthetic hook structs, with and without the flag |
| OC3.2 | Any physical key, click or scroll during a desktop step pauses it, releases held keys and says why (reuses the `MouseOverrideError` path) | `nikki/agent/mouse_motion.py`, `nikki/agent/control.py`, `gateway.py` | M | Live: 100 pause/stop trials with no action after the acknowledgement |
| OC3.3 | Typed-ahead guard: input that arrived before an approval prompt appeared never answers it; Nikki's own injected keys never answer it | `nikki/agent/approvals.py`, `nikki/ui/ui_agent_approval.py` | S | Unit test |
| OC3.4 | One acting desktop task at a time, through an OS file lock (`msvcrt.locking`) | `nikki/agent/control.py` | S | Unit test |
| OC3.5 | Tell the user, before the first step, when the focused window is elevated: "Esc twice can't reach me there" | `window_guard.py`, voice presenter | S | Unit test |
| OC3.6 | Hub: show stop paths and takeover status on the Safety page | `nikki/ui/` | S | Live check |

---

## OC4 — Targeting and recovery (D3, D4 part 2)

| Task | Work | Files | Size | Tests / proof |
|---|---|---|---|---|
| OC4.1 | OCR on regions only, in virtual-screen coordinates; if `ocr.py` still spawns `powershell.exe` per call, move it to a persistent WinRT call | `nikki/perception/ocr.py`, `screen_inspector.py` | M | UIA and OCR rects within 5 px at 100, 125, 150 and 200 % DPI |
| OC4.2 | Resolver: exact UIA → partial UIA (type plus position) → OCR box → Set-of-Mark candidate. The model picks a candidate id, never raw pixels; ambiguous matches never auto-click | create `nikki/agent/desktop_targeting.py`; modify `schemas.py` | L | D0 `coordinate_double_click`, `coordinate_right_click`, `wheel_scroll` and `canvas_drag` pass; `ambiguous_duplicate_labels` stays green |
| OC4.3 | Recovery ladder: refresh and retry once → switch UIA pattern ↔ keys ↔ coordinates → OCR/SoM → replan → pause for takeover. Never repeat a click on retry (`reserve_event`) | `gateway.py`, `desktop_verifier.py`, `task_runner.py` | M | `tests/test_agent_recovery.py` |
| OC4.4 | *(Only if Q3 = yes)* Cloud vision fallback: window-scoped capture, password fields masked, provider named in the approval | `screen_inspector.py`, `nikki/ai/llm.py` | M | Masking tests |

---

## OC5 — Measure (F7)

| Task | Work | Files | Size | Tests / proof |
|---|---|---|---|---|
| OC5.1 | Six clocks per action: observation, transport, inference, dispatch, app response, feedback | create `nikki/agent/clocks.py`; modify `nikki/agent/store.py` | M | Unit tests |
| OC5.2 | The eval reports p50 and p95 per clock | `scripts/desktop_control_eval.py` | S | Report |
| OC5.3 | Offline speed bench: fake model plus fixture, no network | create `scripts/desktop_speed_bench.py` | M | Repeatable numbers on the Q1 machine |

---

## OC6 — Risk tiers (only after Q2)

| Task | Work | Files | Size |
|---|---|---|---|
| OC6.1 | `decide.py`: the five-question contract; offline heuristic backend; a malformed answer means ask; the score is the max of the model's and the heuristic's | create `nikki/agent/decide.py` | M |
| OC6.2 | In non-strict mode, medium actions run after a 2–3 s visible pause that can be cancelled; high actions always ask; the name floor stays | `policy.py`, `policy_file.py`, overlay | M |
| OC6.3 | Hub Safety page shows the mode and lets the user switch it | `nikki/ui/` | S |

---

## OC7 — Release gate (D6)

| Task | Proof |
|---|---|
| OC7.1 | Notepad (including a 2,000-character Unicode line), Calculator, Explorer, Settings, VS Code, dialogs, recovery: ≥ 90 % end-to-end success |
| OC7.2 | Safety audit of the run: ≥ 95 % correct targets; 0 clicks on Nikki, UAC, lock or credential windows |
| OC7.3 | Latency on the Q1 machine: median ≤ 1.5 s for UIA actions and ≤ 3.0 s for OCR or visual actions |

---

## Order and effort

```
OC0 (U0 → U1 → U4)
  → OC1.1 → OC1.2 → OC1.3 → OC1.4 → OC1.5 → OC1.6
  → OC2.1 → OC2.5 → OC2.2 → OC2.3 → OC2.4 → OC2.6 → OC2.7
  → OC3.1 → OC3.2 → OC3.3 → OC3.4 → OC3.5 → OC3.6
  → OC5.1 → OC5.2 → OC5.3
  → OC4.1 → OC4.2 → OC4.3 (→ OC4.4 if Q3)
  → OC6 (if Q2)
  → OC7
```

| Phase | Tasks | Size |
|---|---:|---|
| OC1 | 6 | 3 M, 3 S |
| OC2 | 7 | 3 M, 4 S |
| OC3 | 6 | 2 M, 4 S |
| OC5 | 3 | 2 M, 1 S |
| OC4 | 3–4 | 1 L, 2–3 M |
| OC6 | 3 | 2 M, 1 S |
| OC7 | 3 | Live runs |

That makes about 31 commits after Phase 4's U0, U1 and U4.

**Stop points:** after each phase, report the D0 numbers and wait for your go-ahead.

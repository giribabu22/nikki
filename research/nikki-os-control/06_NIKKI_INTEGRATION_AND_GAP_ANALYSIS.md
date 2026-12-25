# 06 — Integration and Gap Analysis

- **Source:** the Nikki working tree on 2026-12-17 (HEAD `ac10bd54`, with uncommitted work from other sessions), read only.
- **Line numbers:** as of today. Re-check them before acting, because another tool edits this tree at the same time.

## 1. Existing capabilities (verified in code)

| Capability | Where | Note |
|---|---|---|
| Capture: WGC → DXcam → MSS → PIL | `nikki/perception/capture.py` (`_grab_wgc` 53, `_grab_dxcam` 141, `_grab_mss` 159) | Good backbone |
| Desktop scene with frame identity, monitors, UIA, OCR | `nikki/perception/desktop_scene.py` (`DesktopScene` 33, `capture_scene` 166) | D1 partly done |
| Native DPI and monitor topology | `nikki/perception/dpi.py` | Fixed after D0 (2 scenarios now pass) |
| UIA tree, password checks | `nikki/automation/ui_automation.py` (781 lines) | — |
| OCR | `nikki/perception/ocr.py` | Check how it is invoked (see 04 §1) |
| Mouse and keyboard, window ops, clipboard | `nikki/agent/apps.py` (1,292 lines), `mouse_motion.py` | — |
| Window enumeration | `nikki/perception/win32_windows.py`; `automation/window_controller.py` (duplicate) | — |
| App launch and allow-list | `automation/app_launcher.py`; `policy_file.may_launch` (72) | — |
| Policy | `agent/policy.py`: `_mouse_decision` 369, `_windows` 570, `classify` 774 | — |
| Approvals | `agent/approvals.py`: hash-bound, 120 s, single use; voice and Qt presenters | — |
| Danger words, destructive names | `agent/danger.py` (39 lines), `automation/ui_policy.is_destructive` (186) | English only |
| Emergency stop | `interaction/kill_hotkey.py` (`WH_KEYBOARD_LL` only, line 161) | No mouse hook, no injected-flag check |
| Sensitive-window preflight | `agent/window_guard.py` | — |
| Audit | `core/audit.py` (HMAC chain), `agent/store.py` | — |
| Browser | `agent/browser_session.py`, `user_browser.py`, `net_guard.py`, `egress_proxy.py` | Ahead of FreeFall |
| MCP Windows tools | `core/mcp/servers/windows_automation_server.py` | Bare boolean confirm (G4) |
| Live desktop eval | `scripts/desktop_control_eval.py` + WinForms fixture; D0: 13/20, then 15/20 after the DPI fixes | — |

## 2. Missing capabilities

| # | Gap | Evidence | Fix (ID) |
|---|---|---|---|
| X1 | Hard-coded `"verified": True` on coordinate and window actions | `apps.py:78, 88, 95, 582, 628, 670` | F1 / OC1 |
| X2 | No name lookup under coordinate clicks; `is_destructive` checks only the name the model passed | `policy.py:664` | F3 / OC2 |
| X3 | No typed-text line-break or terminal deny-list rules | `danger.py` (39 lines) | F3 / OC2 |
| X4 | No stale-target refusal | D0 `target_disappears_before_click` fails | F5 / OC2 |
| X5 | Takeover is keyboard Esc ×2 plus mouse drift during Nikki's own moves only | `kill_hotkey.py`; `mouse_motion.py` | F4 / OC3 |
| X6 | Approval fatigue: every desktop step asks by default | `policy_file.py:59` `desktop_needs_approval = True` | Owner decision / OC6 |
| X7 | No frame ring or settle step | No `frame_ring.py` | D1 1.2 / OC1 |
| X8 | No per-action clocks | — | F7 / OC5 |
| X9 | Five approval gates with different strength | Phase 4 audit §8.1 | U2/U3 |
| X10 | Grounding of custom controls, lists and canvas | D0: 4 grounding failures | D3 / OC4 |
| X11 | No Telugu or Hindi risk words | `danger.py`, `ui_policy.py` | F3 |
| X12 | Process start-with-args and monitor; Job Object kill | Phase 4 M8/M9 | U9/U11 |

## 3. Integration boundaries and conflicts

| Topic | Finding | Recommendation |
|---|---|---|
| **Phase 4 is the integration seam** | `gateway.run_action` (U4) is the planned single per-action path | Land OS-control rules **inside** `policy.decide` and the verifier, never as a second pipeline |
| **P4-R2 = U0** | Active next step | This research changes nothing in U0. OC0 explicitly waits for it |
| **D-plan rule** | "Do not start other phases until D4 passes Notepad, Explorer, Settings and VS Code" | OC1–OC4 *are* D1–D4, so they are consistent with it |
| **"Skydive" naming** | Nikki's tests and docs use "Skydive" for an internal spec (01 §0) | Do not cite OpenAI's Skydive as the source of that spec |
| **Hardware assumption** | The brief says 8 GB CPU-only; the development machine has an RTX 4060 and 31.7 GB; memory records Whisper on GPU and Gemma as default | Decide which machine sets the performance gates (question for the owner) |
| **Duplicate window code** | `apps.py` vs `window_controller.py` | Phase 4 §11 already says: intents call `apps.py` |
| **pyautogui input cannot be tagged** | Takeover needs to tell user input from Nikki's | Injected-flag check now; a ctypes `SendInput` actuator later |

## 4. Exact files to change, by phase

This is a recommendation only, and no file was changed.

| Phase | Create | Modify | Tests |
|---|---|---|---|
| OC1 | `nikki/perception/frame_ring.py`, `nikki/agent/desktop_verifier.py` | `nikki/agent/apps.py` (78, 88, 95, 582, 628, 670), `nikki/agent/verifier.py`, `nikki/agent/task_runner.py` (or `gateway.py` after U4) | `tests/test_agent_verifier.py`, `tests/test_agent_apps.py`, D0 live |
| OC2 | — | `nikki/agent/policy.py` (`_mouse_decision` 369, `_windows` 570), `nikki/agent/danger.py`, `nikki/automation/ui_policy.py`, `nikki/perception/desktop_scene.py`, `nikki/agent/schemas.py` | `tests/test_agent_policy.py` + ported FreeFall cases |
| OC3 | — | `nikki/interaction/kill_hotkey.py`, `nikki/agent/mouse_motion.py`, `nikki/agent/control.py`, `nikki/agent/approvals.py` (typed-ahead guard) | Hook-struct unit tests; 100-trial live check |
| OC4 | `nikki/agent/desktop_targeting.py` | `nikki/perception/screen_inspector.py`, `ocr.py`, `nikki/agent/schemas.py` | D0 grounding scenarios |
| OC5 | `nikki/agent/clocks.py`, `scripts/desktop_speed_bench.py` | `nikki/agent/store.py`, `scripts/desktop_control_eval.py` | Report p50/p95 |
| OC6 | `nikki/agent/decide.py` | `nikki/agent/policy.py`, `nikki/agent/policy_file.py`, Hub Safety page in `nikki/ui/` | Policy tests |
| Notice | `THIRD_PARTY_NOTICES.md` (first adapted FreeFall code) | — | — |

Every new feature also needs a Hub surface, per the project rule recorded in memory.

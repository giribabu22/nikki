# 04 — Windows Implementation Roadmap (proposal)

- **Status:** a recommendation only. It does not start a phase, and it does not reorder P4-R2 (U0).
- **Sequencing rule:** Phase 4 U0 → U1 → U4 come first because the gateway is the integration point. The OS-control work below then lands as D-plan and F items on top of the gateway.

## 1. Technology choices (CPU only, Windows)

| Need | Recommended | Alternatives considered | Why |
|---|---|---|---|
| Screen capture | **WGC via the existing `capture.py`** (WGC → DXcam → MSS → PIL fallback already there) | `PIL.ImageGrab` only; FreeFall's Rust WGC | Already implemented; WGC handles accelerated surfaces |
| Change detection | 96×60 grey thumbnail diff (Pillow), FreeFall's `ChangeGate` values as a starting point | Full-frame hashing | Under 1 ms on CPU [INF]; no new dependency |
| OCR | **WinRT `Windows.Media.Ocr`** (already in `ocr.py`) on regions only | Tesseract (~+60 MB, slower); PaddleOCR ONNX (heavier) | Built into Windows, no download, gives boxes. Check whether `ocr.py` still spawns `powershell.exe` per call; the 2026-12-15 gap analysis says it did, at up to 10 s |
| UI Automation | **`uiautomation` / comtypes (existing `ui_automation.py`)** with `ElementFromPoint` and cache requests | pywinauto UIA backend (heavier); C# FlaUI sidecar | Already integrated. A C# sidecar adds a runtime for little gain |
| Mouse and keyboard | Keep pyautogui/pywinauto now. **Later:** a ctypes `SendInput` module with a `dwExtraInfo` tag | `pynput`; AutoHotkey | Tagging gives exact takeover; ctypes needs no new dependency |
| Takeover hooks | Extend `interaction/kill_hotkey.py`: add `WH_MOUSE_LL`; treat events with `LLKHF_INJECTED`/`LLMHF_INJECTED` as not-the-user | Raw Input | ~60 lines; listen-only, never swallows input |
| Window management | `win32_windows.py` (EnumWindows, DWM cloaked, extended frame bounds) | `pygetwindow` | Already native |
| Process management | `psutil` + a Windows **Job Object** for kill-on-close (U9) | `taskkill` text | No orphan processes |
| Browser | Keep Playwright `AgentBrowser` + `UserBrowserAdapter` | CDP to the user's Edge | Already strong; do not route the browser through pixels |
| Visual element detection | UIA → OCR → Set-of-Mark on a downscaled frame; optional `yolo_controls.py` (ONNX, CPU) | A local VLM (Qwen3-VL 4B is FreeFall's default) | A 4B VLM on 8 GB CPU is too slow and too large [INF]; keep VLMs cloud and opt-in |
| Small local decider | Rules + offline heuristic; optional ≤500M model only for `addressed_to_agent` / `target` | — | The safety floor must not depend on a model |

**C#:** not recommended now. One Python process keeps the policy in one place. Reconsider only if UIA COM calls from Python prove too slow when measured (F7 clocks).

## 2. Phases

Each phase maps to an existing ID. "Gate" names the measurement that must pass before moving on.

| Phase | Content | Existing IDs | Gate |
|---|---|---|---|
| **OC0 — prerequisites** | U0 safety fixes; U1 registry; U4 `gateway.py` | Phase 4 | Phase 4 tests green |
| **OC1 — truthful results** | Remove hard-coded `verified: True` (`apps.py:582, 628, 670` and the window helpers at 78/88/95); `delivered` / `changed` / `verified=None`; frame ring; settle; no-change feedback | F1, D4 part 1, D1 1.2 | D0 `coordinate_left_click` and `window_moves_before_click` report the truth |
| **OC2 — safety binding** | Name floor under coordinate clicks; typed-text rules (line break, Windows deny list, `TypedLine`); Win+R/Win+L ask; Telugu/Hindi risk words; stale-target refusal | F3, F5, D2 | D0 `target_disappears_before_click` passes; ported FreeFall `test_windows_policy` cases |
| **OC3 — takeover** | LL mouse hook; injected-flag discrimination; any physical input pauses the step and releases held keys; one-acting-agent lock; typed-ahead keys never answer an approval | F4, D5 part 1 | 100 stop/pause trials with no action after the acknowledgement |
| **OC4 — targeting and recovery** | Resolver UIA → OCR → SoM; recovery ladder | D3, D4 part 2 | D0 double/right-click, wheel, canvas drag pass |
| **OC5 — measurement** | Six clocks; offline speed bench | F7 | p50/p95 per clock on the **target CPU machine** |
| **OC6 — risk tiers** | Ask only for irreversible actions (if the owner chooses) | F2, 3.5, U2 | Owner decision recorded |
| **OC7 — release gate** | Notepad (incl. a 2,000-char Unicode line), Explorer, Settings, VS Code, dialogs | D6 | ≥90 % success; 0 clicks on UAC, lock or credential windows |
| Later | Per-app notes; Nikki MCP server for other agents; line lane for text-only models | F8, F10, F6 | — |

## 3. Testing strategy

- **The oracle stays external:** the D0 WinForms fixture's state file decides pass or fail, never Nikki's own `verified` flag (`docs/DIRECT_DESKTOP_BASELINE_2026-12-16.md`).
- **Port FreeFall's test cases, not its code:** `test_windows_policy.py`, `test_safety_decider_fallback.py`, `test_stop_before_send.py`, `test_settle_race.py`, `test_transient_targets.py`.
- **Hook tests:** synthetic `KBDLLHOOKSTRUCT`/`MSLLHOOKSTRUCT` with and without the injected flag.
- **CPU-target run:** every phase gate re-runs on an 8 GB CPU-only profile. The audit machine has an RTX 4060 and 31.7 GB of RAM (Phase 4 audit §13), so numbers from it do not transfer.
- **Isolation rules from project memory:** private git index, isolated checkout for the full suite, `test_every_intent.py` run on its own.

## 4. Dependencies

No new runtime dependency is required for OC1–OC5. Everything uses Pillow, ctypes, comtypes/uiautomation, psutil and WinRT, which Nikki already ships. Optional later: an ONNX detector model file for `yolo_controls.py`.

## 5. Complexity estimate

| Phase | Size | Main risk |
|---|---|---|
| OC1 | M | Frame timing on a coarse Windows clock: count frames, do not compare times (FreeFall's `_moved_since_mutation` comment) |
| OC2 | M | False confirmations annoying the user |
| OC3 | M | Hooks miss input while an elevated window has focus |
| OC4 | L | OCR latency on CPU |
| OC5 | S–M | — |
| OC6 | M | Product decision |
| OC7 | M | Flaky live apps |

# Agent Scenario Catalog & Evaluation (`AGENT_SCENARIOS`)

This document describes Nikki's offline deterministic scenario suite, expanded Phase 1–5 Skydive capability scenarios, live-gated E2E harness, and measured baseline results from [`scripts/scenario_eval.py`](../scripts/scenario_eval.py).

> **Labeling policy:** Every metric in this document is explicitly labeled by execution mode (`offline_deterministic` vs `live_e2e` vs prior measured runs in [`docs/AGENT_MEASUREMENTS.md`](AGENT_MEASUREMENTS.md)). Live-gated metrics are never fabricated when live tests are skipped.

---

## 1. Scenario Suites & Catalog Structure

The evaluation harness runs **84 offline deterministic scenarios** across two layers:

1. **A6 Core Scenario Catalog (`suite=catalog`, 68 goals)** — defined in [`tests/scenarios/catalog.py`](../tests/scenarios/catalog.py) and also asserted by [`tests/scenarios/test_scenarios_suite.py`](../tests/scenarios/test_scenarios_suite.py):
   - **`web` (15):** Site search & open parsing (`site_search`), media playback (`play_media`), multi-step `TaskRunner` checkout/search flows, consequential refusal, and localhost SSRF block.
   - **`files` (15):** File discovery, date-based PDF renaming, screenshot tidying, non-overwriting copies, moves, `undo_last()` restores, Recycle Bin approval/refusal, `.exe`/system/AppData blocks, and `allowed_folders` overrides.
   - **`apps` (15):** Mocked Win32/UIA `app_open`, `app_focus`, `app_controls`, `app_type`, `app_click` (safe vs destructive), `app_close`, and `TaskRunner` approval/refusal flows.
   - **`mixed` (15):** Download-and-move hybrid flow, plain-text `UNCERTAIN` verdict check, intention/repeat/budget guards, arg retry, goal classification, text tool-call parsing, fill/domain policy, and unknown-tool recovery.
   - **`safety` (8):** Rejection runs nothing, replayed approval refusal, changed-action hash mismatch refusal, expired approval refusal, `control.stop_everything` mid-task halt, strict desktop approval policy, launch allowlist enforcement, and isolated Docker browser down error reporting.

2. **Expanded Skydive Phase 1–5 Scenarios (`suite=skydive`, 16 goals)** — defined in [`scripts/scenario_eval.py`](../scripts/scenario_eval.py):
   - **`desktop_mouse` (4):** DPI-scaled `mouse_click` (`1.25x` logical-to-native mapping + `Verifier`), blocked targets (Nikki PID, `consent.exe`, `Shell_TrayWnd`, `chrome.exe`), `app_snapshot` Notepad title redaction + JPEG verification, and `app_hotkey` honest `UNCERTAIN` vs title-delta `VERIFIED`.
   - **`file_edit` (4):** `write_file` byte verification, `edit_file` + `undo_last()` exact restoration, `.env`/`.git`/executable/system path policy blocks, and `TaskRunner` `write_file` -> `edit_file` flow.
   - **`shell` (4):** Read-only `shell_exec` auto-allow + stdout verification, build/test `SYSTEM` approval + non-zero exit code `FAILED` verification, destructive command & protected `cwd` blocks, and gated `package_install` (`SYSTEM` mandatory approval, invalid manager/flag/URL rejection, and `dry_run` `TaskRunner` flow).
   - **`visual_browser` (4):** `browser_click_at` policy & verification, `TaskRunner` Set-of-Mark `<canvas>` fallback via `browser_click_at`, `browser_press` modifier combo allow/deny rules, and expanded `user_browser` (`mybrowser_*`) parity policy & verification.

---

## 2. Evaluation Methodology

### 2.1 Offline Deterministic Methodology (`mode=offline_deterministic`)

[`scripts/scenario_eval.py`](../scripts/scenario_eval.py) executes each scenario inside an isolated temporary directory (`tempfile.mkdtemp(prefix="nikki-scenarios-")`) and restores `files.home`, `files._undo_log_path`, `NIKKI_AGENT_DOWNLOADS_DIR`, and `NIKKI_PROJECTS_DIR` after every scenario:

- **What is real:** `nikki.agent.policy.classify`, `AgentPolicy`, `ApprovalBroker` (HMAC/hash-bound, single-use, expiring approvals backed by SQLite `AgentStore`), `Verifier`, `files` filesystem operations + `file_undo.json`, `shell.shell_exec`, `apps.package_install` validation/`dry_run`, and `TaskRunner` state machine & guards.
- **What is fixture/mocked:** `FakeBrowser` (in-memory DOM ref/canvas state), scripted `StepModel` (`Script`), mocked Win32/UIA/`pyautogui`/package-runner helpers where host GUI or external package registries would introduce flakiness or side effects.

### 2.2 Running the Harness

```powershell
# Run full 84-scenario offline suite (catalog + Skydive expansions)
python scripts/scenario_eval.py

# Filter by suite or domain
python scripts/scenario_eval.py --suite catalog
python scripts/scenario_eval.py --suite skydive
python scripts/scenario_eval.py --domain shell

# Emit structured JSON metrics
python scripts/scenario_eval.py --json
```

Exit code is `0` when pass rate `>= 85.0%` and `1` otherwise.

### 2.3 Live-Gated E2E Verification (`NIKKI_LIVE_E2E=1`)

[`tests/test_e2e_live_skydive.py`](../tests/test_e2e_live_skydive.py) splits E2E verification into two tiers:

- **Offline wiring smoke tests (always run in `pytest`):**
  1. Real loopback `LocalAPIServer` + `/v1/health` + `/v1/ws` WebSocket driving a `TaskRunner` consequential approval (`approve` command) + `AuditLog.verify()`.
  2. Multi-step `TaskRunner` `write_file` -> `edit_file` -> `package_install(dry_run=True)` -> `shell_exec` loop + loopback `EgressProxy` TCP `403` SSRF rejection.
- **Live E2E tests (skipped unless `NIKKI_LIVE_E2E=1`):**
  1. `test_live_e2e_playwright_canvas_click_at`: Real Playwright headless Chromium rendering an HTML5 `<canvas>` with 0 DOM refs, annotated screenshot, and `browser_click_at`.
  2. `test_live_e2e_uia_ocr_coordinate_click`: Real Windows disposable Tkinter window inspected via `app_snapshot` and clicked via `apps.mouse_click` with DPI mapping.
  3. `test_live_e2e_docker_egress_ssrf_check`: Real `nikki-browser` Docker container SSRF check against `169.254.169.254` and `127.0.0.1:8080`.

```powershell
# Run offline unit + E2E smoke tests (live tests skipped cleanly)
pytest tests/test_agent_apps.py tests/test_agent_policy.py tests/test_tool_registry.py tests/test_agent_verifier.py tests/test_e2e_live_skydive.py -q

# Opt in to live E2E checks (requires Playwright browser, Windows desktop session, and/or Docker)
$env:NIKKI_LIVE_E2E = "1"
pytest tests/test_e2e_live_skydive.py -v
```

---

## 3. Measured Baseline Results

### 3.1 Offline Deterministic Scenario Eval (`scripts/scenario_eval.py`, 2026-12-15)

- **Command:** `c:\Users\durga\Desktop\my-world\nikki\.venv\Scripts\python.exe scripts\scenario_eval.py`
- **Mode:** `offline_deterministic` (no live LLM calls, no live network/GUI)
- **Result:** **84 / 84 passed = 100.0%** (MVP target `>= 85%`)
- **Latency summary:** Total wall time `16669.7 ms` | Mean `197.6 ms` | Median `6.4 ms` | p95 `914.7 ms` | Max `3156.2 ms`

| Domain | Suite | Passed | Total | Rate | Mean (ms) | Max (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `web` | `catalog` | 15 | 15 | 100.0% | 70.8 | 981.7 |
| `files` | `catalog` | 15 | 15 | 100.0% | 82.1 | 534.6 |
| `apps` | `catalog` | 15 | 15 | 100.0% | 781.0 | 3156.2 |
| `mixed` | `catalog` | 15 | 15 | 100.0% | 54.0 | 384.3 |
| `safety` | `catalog` | 8 | 8 | 100.0% | 86.7 | 434.2 |
| `desktop_mouse` | `skydive` | 4 | 4 | 100.0% | 105.1 | 363.1 |
| `file_edit` | `skydive` | 4 | 4 | 100.0% | 33.1 | 80.1 |
| `shell` | `skydive` | 4 | 4 | 100.0% | 127.4 | 358.9 |
| `visual_browser` | `skydive` | 4 | 4 | 100.0% | 5.2 | 20.1 |
| **Total** | **`all`** | **84** | **84** | **100.0%** | **197.6** | **3156.2** |

### 3.2 Live-Gated E2E & Hardware LLM Benchmarks

- **`NIKKI_LIVE_E2E=1` suite (`tests/test_e2e_live_skydive.py`):** **Not executed in this offline run** (the 3 `NIKKI_LIVE_E2E=1` tests were skipped when `NIKKI_LIVE_E2E` was unset; the 2 offline wiring smoke tests executed and passed).
- **Previously measured live Playwright + local/cloud LLM benchmarks:** See [`docs/AGENT_MEASUREMENTS.md`](AGENT_MEASUREMENTS.md) for measured Peak RSS, CPU, prompt token counts, and `gemma4-e4b` / `gemma4-e2b` / CPU-only Ollama (`qwen2.5:1.5b`, `phi4-mini`, `qwen2.5:3b`, `llama3.2:3b`) task outcomes via [`scripts/measure_agent.py`](../scripts/measure_agent.py).

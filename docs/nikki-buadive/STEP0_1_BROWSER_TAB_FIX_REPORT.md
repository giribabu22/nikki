# Step 0.1 — Browser Tab Discovery Fix Report

Date: 2026-12-29  
Scope: Fix live browser-tab discovery bug (Test B) inside `native/nikki-ctl/` without touching `external/BUADive`, add regression tests, and re-run real desktop validation.  
**P3-R2 NOT started. P8 paused. Zero commits/pushes.**

---

## 1. Root Cause

`buadive-uia::collect_browser_tab_elements_from_root` (`external/BUADive/crates/buadive-uia/src/engine/windows.rs`) hard-caps traversal at `depth > 6 || *visited > 96 || out.len() >= 48`.

Real desktop UIA diagnostics on this machine showed actual `TabItemControl` depths exceed that cap on every browser tested:

| Browser | HWND | Actual Depth | Class | Nodes Visited |
| --- | ---: | ---: | --- | ---: |
| Chrome | `66972` | **7** | `Tab` | `76` |
| Microsoft Edge | `197786` | **7** | `EdgeTab` | `94` |
| Opera | `66890` | **14** | `TabView` | `19` |

Because `external/BUADive` must remain untouched, the fix was implemented solely inside `native/nikki-ctl/`.

---

## 2. Files Modified / Created

- **Created:** `native/nikki-ctl/src/tabs.rs` — dedicated COM worker thread (`nikki-ctl-tabs`) with a pure, unit-testable, bounded, cycle-safe, deduplicating chrome-tree walker (`walk_tab_tree` + `TabDiscoveryEngine`).
- **Modified:** `native/nikki-ctl/Cargo.toml` — added `Win32_System_Com`, `Win32_System_Variant`, `Win32_UI_Accessibility`, and `windows-core = "0.58"` (all already cached offline from `buadive-uia`; zero new crate downloads).
- **Modified:** `native/nikki-ctl/src/main.rs` — wired `ListBrowserTabs` and `ActivateBrowserTab` to `state.tabs` while preserving `resolve_target_window` (`IsWindow`, `is_blocked_window`, private-browsing & excluded-PID hard-blocks) and `ensure_browser_window` (`not_a_browser`).
- **`external/BUADive`:** verified 100% untouched (`git -C external/BUADive status -s` empty).

---

## 3. Fix Strategy & Safety Invariants

- **Strict traversal bounds:** `MAX_TAB_DEPTH = 18`, `MAX_TAB_VISITED = 320`, `MAX_TABS = 48`, `MAX_CHILDREN_PER_NODE = 96`.
- **Cycle protection:** `RuntimeId` set (`visited_ids`) skips revisited nodes immediately.
- **Deduplication:** `seen_tabs` set deduplicates identical `(title_low, is_selected, has_finite_rect)` tab entries.
- **Unrelated subtree pruning:** skips `Document`, `ArcWebContents`, `MenuBar`, `Text`, `Image`, `Edit`, `Hyperlink`, `Button`, `SplitButton`, `ToolTip`, `StatusBar`, `ScrollBar`.
- **Chromium accessibility wake-up:** reuses `buadive_uia::chromium::wake_chromium_accessibility` once per HWND.
- **Multi-browser coverage:** supports `UIA_TabItemControlTypeId` (`Tab`, `EdgeTab`, `TabView`, etc.) plus Dia/Arc `TabListScrollViewer` → `ListItem`.
- **Private-browsing security preserved:** `resolve_target_window` blocks Incognito, InPrivate, Private Browsing, Private Window, Tor, browser-only `(private)`/`[private]`/`- private`, password managers, system/admin windows, and excluded PIDs **before** calling `state.tabs`. No URL shell launch fallback.
- **Timeout protection:** `TabDiscoveryEngine` replies are bounded by `2500 ms` `tokio::time::timeout` and outer sidecar request timeout + `cancel_gen`.

---

## 4. Tests Added & Regression Results

### New Rust Unit Tests (`native/nikki-ctl/src/tabs.rs`)
- `discovers_chrome_depth_7_and_edge_depth_7_tabs` — **PASS**
- `discovers_opera_depth_14_tabs` — **PASS**
- `rejects_tabs_beyond_depth_limit` — **PASS**
- `enforces_max_visited_node_limit` — **PASS**
- `handles_cycles_duplicates_and_malformed_nodes` — **PASS**
- `picks_best_tab_and_prefers_finite_rect` — **PASS**

### Suite Results
- `cargo test --offline --manifest-path native/nikki-ctl/Cargo.toml`: **`24 passed; 0 failed; 0 ignored`** (`0.07 s`).
- `cargo build --release --offline --manifest-path native/nikki-ctl/Cargo.toml`: **exit `0`** (`9.34 s`).
- Normal `pytest` (NO `--noconftest`) across all 9 suites (`test_rust_ctl_driver`, `test_buadive_phase2_wiring`, `test_driver_contract`, `test_agent_adapters`, `test_agent_policy`, `test_agent_approvals`, `test_gateway`, `test_agent_user_browser`, `test_ui_policy`): **`314 passed`**, exit `0` (`15 s`).

---

## 5. Real Unlocked-Desktop Browser Results (No Personal Titles Logged)

| Browser Window | Minimized | Before Fix | After Fix | `list_ms` | `has_selected` | `max_title_len` | `activate_selected_ok` (`ms`) | Missing Tab Error |
| --- | --- | ---: | ---: | ---: | --- | ---: | --- | --- |
| **Chrome** (`66972`) | No | `0` | **`11` tabs** | `42.61` | `true` | `114` | `true` (`35.46`) | `tab_not_found` |
| **Opera** (`66890`) | No | `0` | **`12` tabs** | `37.60` | `true` | `120` | `true` (`34.79`) | `tab_not_found` |
| **Edge** (`197786`) | No | `0` | **`6` tabs** | `69.75` | `true` | `76` | `true` (`75.14`) | `tab_not_found` |
| **Chrome** (`198388`) | **Yes** | `0` | **`1` tab** | `23.23` | `true` | `32` | `true` (`23.27`) | `tab_not_found` |

- `query_focused` on foreground: `ok=True`, `has_raw_value=False`.
- `cv_wait_transition(timeout_ms=500, settle_ms=100)`: `changed=False`, `changed_tiles=1`, `frames_sampled=11`, `settled=True`, `total_ms=526`.
- `stop_release_inputs()`: `stopped=True`, `cancel_generation=1`, `0` held keys/buttons.
- `orphan_after_shutdown`: **`false`**.

---

## 6. Performance Measurements (`nikki-ctl.exe` Release)

| Metric | Value |
| --- | ---: |
| Binary size | **`1,243,648` bytes (`1.19 MiB`)** |
| Startup → first `pong` | **`36.20 ms`** |
| Idle RSS | **`10.58 MiB`** |
| RSS after scanning 4 browsers / 30 tabs | **`23.82 MiB`** |
| Idle CPU (`0.6 s` window) | **`0.0%`** |
| Orphan processes after `shutdown()` | **`0`** |

---

## 7. Remaining Blocked Checks (Require User Windows Open)

- **Test A (Notepad):** Notepad was not open on desktop during run.
- **Test C (Incognito / InPrivate live check):** `private_windows_found = 0` (no private window open; unit-tested hard-block in Rust & Python).
- **Test E (`invoke_control`):** skipped automatic button click on live user apps (needs harmless Notepad button click).
- **Test F (active visual change):** static timeout passed; active visible-change trigger pending manual check.

**Note:** Because Tests A, C, E, and active F are still pending manual windows, **Step 0 is NOT yet 100% complete** — Test B is now **`PASS`**.

**Stopped before P3-R2 awaiting user completion of A/C/E/active-F or explicit approval.**

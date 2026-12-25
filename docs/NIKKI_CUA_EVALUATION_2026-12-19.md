# Nikki: CUA as an optional second backend (evaluation)

Date: 2026-12-19. Read-only evaluation. Nothing installed, no source changed, nothing committed.

Labels: **[V]** verified from a source I read, **[A]** assumption or estimate, **[?]** not found.

## 1. Executive summary

**Recommendation: defer.** CUA's driver is a credible, MIT-licensed, standalone computer-control binary. It could implement `ComputerDriver` without Docker or a VM. But the existing Windows backend already covers all 18 operations on Windows, with Nikki-specific safety checks that CUA does not replace. CUA's real advantage is Linux and macOS, which are stubs today. Revisit it when a Linux or macOS driver is actually needed, using a time-boxed spike behind the existing interface.

## 2. CUA technology and sources

"CUA" here is **trycua/cua**, not a generic term. Sources read:
- github.com/trycua/cua and `libs/cua-driver/README.md`
- cua.ai, cua.ai/docs/cua-driver (platform support, CLI, MCP tools, serve-and-configure)
- `libs/cua-driver/docs/action-support.md`
- `libs/cua/README.md`
- the cua.ai docs `llms.txt` index

Components **[V]**:
- **Cua Driver:** a background computer-use driver. It speaks MCP over stdio, has a CLI (`cua-driver call <tool> '<json>'`) and Python and TypeScript SDKs. It is standalone and "needs no Cua Spaces, no VM and no sandbox". It contains no LLM ("bring your own agent and model").
- **Cua Spaces:** a desktop app providing agent desktops. macOS Spaces are VMs built with Lume, and Linux Spaces use Docker or Podman. Windows Spaces are a preview.
- **cua SDK/CLI and cua-sandbox:** sandboxes using Lume, QEMU, Docker/Podman and gVisor.
- **Lume:** local macOS and Linux VMs on Apple Silicon only.
- **Cua Bench, CUA-S1 models:** evaluation tooling and small decision models.

Caveats **[V]**:
- The older PyPI packages (`cua-computer`, `cua-computer-server`, `cua-agent` and others) are deprecated and unmaintained. Any tutorial using them is out of date.
- `cuabot` (npm) is marked "do not run, known security issues".
- Cua Cloud's status is contradictory between cua.ai docs (ended 2026-10-18) and the homepage (still offers access).

## 3. Existing Nikki architecture

- **Flow:** `control.py` → `TaskRunner` → `policy.classify` → `ApprovalBroker` → `WindowsAdapter.call` → `apps.py` → UIA / win32 / capture.
- **Adapter:** `WindowsAdapter._local` dispatches about 25 tools straight to `apps.py`. One gate (added 2026-12-19) refuses desktop tools if the platform driver is unavailable.
- **Driver layer:** `nikki/agent/drivers/` is a parallel typed interface. It is not yet in the dispatch path.
- **Safety inside `apps.py` that CUA would bypass:**
  - protected-title blocking
  - own-window detection
  - point-target validation
  - observed-point versus element checks
  - UI-state delta reporting after hotkeys and keys
  - `window_guard.py` and `verifier.py` outside it
- **Baseline:** 316 policy, approval, adapter and driver tests pass.

## 4. Backend comparison

| Capability | Existing Windows backend | CUA driver |
|---|---|---|
| Screen capture | WGC, dxcam, mss, PIL (`capture.py`) **[V]** | `get_window_state`, `get_desktop_state`, `zoom`; no standalone screenshot tool **[V]** |
| Visual understanding | UIA tree plus Nikki OCR and inspector; vision model optional **[V]** | Accessibility tree plus optional perception extension, which is AGPL-3.0-only (OmniParser) **[V]** |
| Mouse control | `apps.mouse_*`, with point-target guards **[V]** | `click`, `double_click`, `right_click`, `move_cursor`, `drag` **[V]** |
| Keyboard control | `app_send_keys`, `app_hotkey` **[V]** | `type_text`, `press_key`, `hotkey`, `set_value` **[V]** |
| Scrolling | `mouse_scroll`, `app_scroll` **[V]** | `scroll` **[V]** |
| Drag and drop | `mouse_drag` **[V]** | `drag`; Electron drag refused in background **[V]** |
| Window management | focus, minimize, maximize, restore, snap, close **[V]** | `bring_to_front`, `set_window_frame`, `launch_app`, `kill_app` (minimize and snap not confirmed) **[?]** |
| Browser interaction | Separate browser agent (Playwright MCP) **[V]** | Own `browser_*` tools **[V]**; would duplicate Nikki's browser agent |
| Application interaction | UIA click and type by control name **[V]** | Accessibility element actions, background delivery **[V]** |
| CPU | Idle near zero between actions **[A]** | Extra native process; figures **[?]** |
| RAM | In-process **[V]** | Separate process; figure **[?]** |
| GPU | None required **[V]** | None for the default driver; perception extension needs model artifacts **[V]** |
| Dependencies | pywin32, UIA, mss and others, already installed **[V]** | Native binary from an installer script; PyPI name and size **[?]** |
| Offline | Fully offline **[V]** | Driver has no cloud requirement in the pages read **[V]**; telemetry on by default **[V]** |
| Privacy | Local only **[V]** | Content-free telemetry, default-on, disable with `cua-driver telemetry disable` **[V]** |
| Approval compatibility | Native (policy runs before `adapter.call`) | Compatible only if Nikki calls it through the adapter; its own MCP/CLI would bypass **[V]** by design |

**Real advantages:** background input without stealing focus, Linux (X11 and Wayland) and macOS drivers Nikki lacks, and a maintained set of Electron, WPF and WinUI cases. **Duplication:** screen capture, UIA, input, window and clipboard control, and browser tools all exist in Nikki already.

## 5. Dependencies and resources

- **Install [V]:** `irm https://cua.ai/driver/install.ps1 | iex` on Windows, a curl script on macOS and Linux. That installs a native binary.
- **Needs no Docker, VM or browser framework [V]** for the driver. Docker, Podman, Lume and QEMU apply only to Spaces and sandboxes, which Nikki does not need.
- **Not found [?]:** install size, RAM and CPU use, the driver's PyPI distribution name and Python version, and the latest release and date.
- **Low-RAM fit [A]:** a second resident process on a 2 GB laptop is a cost with no benefit on Windows. It needs measuring before any claim.
- **Licences [V]:** MIT for the driver and SDK. FSL-1.1-MIT for Spaces. AGPL-3.0-only for the OmniParser perception extension, which must not be bundled in Nikki.

## 6. Security and privacy

- **Unintended actions [A]:** any backend that can click can click wrongly. CUA's `delivery_mode` defaults to "background", so actions may land in windows the user isn't watching, which makes overlay and approval prompts more important.
- **Data leaving the machine [V]:** the driver has no model, so it sends no screenshots itself. Only telemetry (content-free, default-on) leaves. Anything the driver returns goes wherever Nikki sends it.
- **Cloud or API key [V]:** none required for the driver, as far as the pages read show. A local-model guide exists but I did not read it **[?]**.
- **Self-approval:** CUA provides no approval concept for Nikki to defer to. The risk is architectural: its MCP server and CLI are directly callable. **Rule:** Nikki must never register `cua-driver mcp` with an agent, and must call CUA only from inside `drivers/cua.py`, after `ApprovalBroker`.
- **Elevated apps [V]:** input into higher-integrity apps is refused (`background_uipi_blocked`). Nikki's own handling of elevated windows would need to map to this.
- **Timeouts and duplicates [A]:** CUA's `run_steps` and `run_script` batch tools must not be used, because a batch would skip per-action policy. Retries must stay in `TaskRunner`, not in the driver.
- **Verifying success [V]:** `verify_state` exists, but Nikki's `Verifier` plus `apps.py` state deltas should stay the judge.

## 7. Compatibility with `ComputerDriver` (18 operations)

| Operation | CUA mapping | Status |
|---|---|---|
| observe | `get_window_state`, `get_desktop_state` | Supported; map to `Observation` |
| list_windows | `list_windows` | Supported |
| focus | `bring_to_front` | Supported |
| click_control | `click` on an element | Supported; element addressing differs from UIA names, needs a mapping layer |
| click_point | `click` with coordinates | Supported |
| type_into | `type_text` or `set_value` | Supported |
| send_keys | `type_text`, `press_key` | Supported |
| hotkey | `hotkey` | Supported |
| scroll | `scroll` | Supported |
| drag | `drag` | Supported, with Electron limits |
| move | `move_cursor` | Supported |
| wait | none found | Fall back to the Windows driver, or poll `verify_state` |
| open_app | `launch_app` | Supported |
| close_app | `kill_app` | Different semantics (kill versus graceful close); fall back on Windows |
| manage_window | `set_window_frame` | Partial; fall back for snap and minimize |
| screen_info | `get_screen_size` | Partial |
| clipboard_read / write | `clipboard_read`, `clipboard_write` | Supported |

The interface needs **no change**. Tool argument names for several mappings were not confirmed and need checking against `cua-driver describe <tool>`.

## 8. Proposed integration

- **File:** `nikki/agent/drivers/cua.py` with `CuaDriver(ComputerDriver)`. It calls the local `cua-driver` through its CLI or SDK, with timeouts per call.
- **Composition:** `CuaDriver(fallback=WindowsDriver())`. Unsupported operations delegate to the fallback.
- **Selection:** `NIKKI_COMPUTER_BACKEND=native|cua`. Default `native`. `get_driver()` falls back to native if the CUA binary is missing or its health check fails.
- **One loop:** CUA is never an agent. There is no CUA MCP server in the tool registry, and `TaskRunner` stays the only execution loop.
- **Approvals:** the adapter calls `driver.*` only after `classify` and `ApprovalBroker`, as today. A test asserts that a "never" or "ask" action never reaches the CUA stub or fake.
- **Prerequisite:** the adapter must dispatch through the driver. Today it calls `apps.py` directly, so a CUA backend would have no effect until that migration is done and tested.

## 9. Risks and limitations

- Large, cross-cutting change to move adapter dispatch onto drivers; it must preserve every guard in `apps.py`.
- Default-on telemetry conflicts with Nikki's local-first privacy stance unless disabled at install.
- Install via `irm | iex` and a native binary of unknown size.
- Windows coverage gaps stated by CUA itself: WebView2 native input, elevated targets, background right-click and drag in Electron.
- Fast-moving project: deprecated packages, conflicting Cloud status, no release version found.
- The perception extension is AGPL and must stay out of Nikki.
- Nothing measured here on this machine.

## 10. Recommendation: **defer**

Reject adoption for Windows now. Keep CUA as the leading candidate for Linux and macOS when those drivers become real work.

**Triggers to revisit:**
1. A real Linux or macOS user or pipeline need.
2. The adapter dispatch migrated onto drivers.
3. A measured spike showing acceptable RAM and CPU.

## 11. Files that would change if approved

- New: `nikki/agent/drivers/cua.py`, `tests/test_cua_driver.py` (fake CUA binary, no install).
- Edit: `nikki/agent/drivers/__init__.py` (backend selection), `nikki/agent/adapters.py` (dispatch via the driver), `nikki/core/config.py` and `.env.example` (the backend setting), `tests/test_driver_contract.py` (run the same contract against `CuaDriver` with a fake).
- Docs: `docs/` note on telemetry and install.

## 12. Staged plan

1. **Prerequisite:** migrate `WindowsAdapter._local` desktop tools onto `get_driver()` with `WindowsDriver` unchanged. Gate: the 316-test baseline plus the new driver tests, with no behaviour change.
2. **Spike (outside the repo, user's approval to install):** install `cua-driver`, run `list-tools` and `describe` for each mapped tool, record install size, idle RAM and CPU, and confirm argument names. Gate: written numbers.
3. **`CuaDriver` with a fake transport:** contract tests, fallback tests, and a test that proves no CUA call happens before approval.
4. **Opt-in switch** (`NIKKI_COMPUTER_BACKEND`), telemetry disabled at install, health check, and a native fallback on any failure.
5. **Live Windows comparison** on scratch windows only: latency, reliability, and guard parity.
6. **Linux and macOS:** validate the CUA driver on real machines before replacing the stubs.

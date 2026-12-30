# Phase 3 Permission UI Design — Nikki Settings, Menu & Approval Dialog

Date: 2026-12-29  
Status: **DESIGN ONLY — GATE BLOCKED** (awaiting Step 0 live desktop validation; zero UI/code changes made).

---

## 1. Audit of Existing Nikki Permission & Approval Surfaces

| Component | File | Current State (Verified) | Phase 3 Adaptation |
| --- | --- | --- | --- |
| **Authoritative permission store** | `nikki/core/permissions.py` (`data/permissions.json`) | 11 flat booleans (`DEFAULT_PERMISSIONS`), cross-process lock file (`permissions.json.lock`), fail-closed on corrupt file, `add_revoke_listener()` wired to `ApprovalBroker.revoke_all()`. | Upgrade to `schema_version: 2` with granular permission IDs, per-permission approval mode, risk level, optional `last_used` metadata (no sensitive data), and safe v1 → v2 migration. **Single source of truth.** |
| **Approval & scope policy** | `nikki/agent/policy_file.py` (`data/automation_policy.json`) | Holds `fill_needs_approval`, `click_needs_approval`, `download`, `blocked_domains`, `allowed_folders`, `desktop_needs_approval`, `launch_apps`. | Keep as scope/strictness overlay — never duplicate permission booleans here. Sync `launch_apps` / `allowed_folders` display into the Permissions UI scope column. |
| **Hub Settings page** | `nikki/ui/ui_app_window.py` (lines 701–723) | `"What Nikki can access"` section renders flat `SwitchRow` list from `permissions.PERMISSION_METADATA` + `LinkRow` to `WindowsPermissionsDialog`, plus `"Windows privacy"` OS mic/camera section. | Group rows into the 6 clear categories with **status**, **risk badge**, **approval mode** (`Allow` / `Ask every time` / `Allow this session` / `Off`), **scope**, and **last used** (read-only timestamp, never content). |
| **Permissions dialog** | `nikki/ui/ui_permissions_dialog.py` | `WindowsPermissionsDialog` with flat `QCheckBox` cards + `Allow all` / `Essentials only` / `Save`. | Upgrade to categorized cards matching Hub Settings; remove dangerous one-click `Allow all` for high-risk/default-deny ops (or require explicit confirmation). |
| **Onboarding** | `nikki/ui/ui_onboarding.py` (lines 381, 527) | Reads `permissions.PERMISSION_METADATA`. | Keep backwards-compatible dictionary keys (`title`, `description`, `icon`, `category`) so onboarding continues working seamlessly. |
| **Agent approval card** | `nikki/ui/ui_agent_approval.py` (`AgentApprovalDialog`) | Non-modal, always-on-top card with countdown timer, masked key/value card, voice Yes/No sync, `"Not now"` / `"Go ahead"`. | Add **Risk badge**, **Application name**, **Target window/control**, **Reason**, and optional **"Allow for this session"** button *only* for eligible non-destructive tiers. **Explicitly do NOT copy BUADive's "Bypass all" button.** |
| **High-risk modal dialog** | `nikki/ui/ui_confirmation_dialog.py` | Used for destructive system actions (`Risk.HIGH`). | Keep for destructive confirmations (`close_app`, `shell_exec`, deletes). |
| **MCP validator** | `nikki/core/mcp/security/permission_manager.py` | Reads `nikki.core.permissions.is_granted(...)`; maps `kill_process`/`search_files`/`read_file` to `win_control`. | Continue delegating to `nikki.core.permissions` (no second store). |

### BUADive Confirmation UX — What We Borrow vs. Reject

Inspected `external/BUADive/crates/buadive-app/src/confirm.rs` and `companion.rs`:
- **Borrow:**
  - Confirm-dialog HWND protection (`set_confirm_dialog_hwnd`): synthetic mouse/keyboard **cannot** click Approve/Deny on Nikki's own approval dialog.
  - Clear structured card showing **Action**, **Target**, **Details**, and live voice Yes/No interception.
- **Explicitly reject:**
  - **`Bypass all` / `"don't ask again"` toggle** inside the popup/voice classifier (`confirm.rs` lines 113–126, `companion.rs` line 2798): a single misheard phrase or prompt injection must **never** disable approvals globally.

---

## 2. Versioned Permission Schema (`schema_version: 2`)

Proposed `data/permissions.json` shape (backward-compatible reader for v1 files):

```json
{
  "schema_version": 2,
  "prompted": true,
  "permissions": {
    "desktop_observe": { "enabled": true, "mode": "allow" },
    "clipboard_read":  { "enabled": false, "mode": "deny" }
  },
  "last_used": {
    "desktop_observe": "2026-12-29T00:45:12Z"
  }
}
```

Rules:
- Valid `mode` values: `"deny"`, `"ask"`, `"allow"` (`"session"` lives **in memory only** — never persisted to disk, cleared automatically on task end, lock, exit, or revocation!).
- Effective check is **backend-enforced** in `permissions.effective_decision(perm_id) -> PermissionDecision(enabled, mode, risk, reason)` — UI merely reflects backend state.
- **Fail closed:** unreadable, corrupt, unknown `schema_version`, or invalid mode entry resolves to `enabled=False, mode="deny"` (and refuses writes rather than overwriting a corrupt file).
- **Safe v1 → v2 migration:**
  - Existing v1 boolean grants map **only** to their corresponding existing scope (`win_control`, `browser_tabs`, `browser_agent`, `personal_info`, `files_read`, `files_write`, `comms_send`, `mic_access`, `camera_access`, `screen_inspection`, `network_lookup`).
  - **Every newly introduced sensitive permission defaults to `enabled=False, mode="deny"` or `mode="ask"`** (never auto-granted during migration!).
- **Immediate revocation:** turning a permission off or changing mode to `"deny"` fires `add_revoke_listener(...)`, which immediately calls `ApprovalBroker.revoke_all(...)` and `driver.stop_release_inputs()`.
- **No LLM self-grant:** no tool, intent, or MCP server may call `set_permission` or `save_permissions`.
- **`last_used` privacy:** stores ISO-8601 UTC timestamp only — never window titles, URLs, typed text, or clipboard contents.

---

## 3. Required Permission Categories & Safe Proposed Defaults

*(Exact existing v1 booleans stay preserved for migrating users; newly split IDs below are default-deny / ask.)*

| Category | Permission ID | Name | Default (Fresh Install) | Approval Mode | Risk | Notes / Scope |
| --- | --- | --- | --- | --- | --- | --- |
| **A. Desktop Observation** | `desktop_observe` | Observe desktop & window info | Enabled | `allow` | Low | Window bounds, titles (masked), `screen_info`, `cv_wait_transition` |
| | `ui_accessibility_read` | Read UI accessibility tree | Enabled | `allow` | Low | `observe`, `query_controls`, `query_focused` (raw values stripped) |
| | `screen_inspection` *(existing)* | Capture screenshots | Disabled | `ask` | Medium | Preserves existing v1 default (`False`) |
| **B. Mouse & Keyboard** | `mouse_click` | Mouse click | Disabled | `ask` | High | `click_point`; respects `window_guard` & bounds |
| | `mouse_move` | Mouse movement | Disabled | `ask` | Low | `move` |
| | `mouse_drag` | Drag and drop | Disabled | `ask` | High | `drag` |
| | `keyboard_type` | Keyboard typing | Disabled | `ask` | High | `type_into` (UIA SetValue), `send_keys` (password fields blocked) |
| | `keyboard_hotkey` | Keyboard shortcuts | Disabled | `ask` | High | `hotkey` (OS-escape combos forbidden) |
| | `input_scroll` | Scroll | Disabled | `ask` | Low | `scroll` |
| **C. Application Management** | `app_launch` | Launch applications | Disabled | `ask` | Medium | Scoped to `AgentPolicy.launch_apps` |
| | `app_close` | Close applications | Disabled | `ask` | High | Graceful `WM_CLOSE` only |
| | `window_manage` | Manage & switch windows | Existing `win_control` | `ask` | Medium | Focus, minimize, maximize, restore, position |
| **D. Browser Control** | `browser_tabs` *(existing)* | Read normal browser tabs | Existing `browser_tabs` | `ask` (in `uia` mode) | Medium | Normal windows only; private windows hard-blocked |
| | `browser_tab_switch` | Switch normal browser tabs | Disabled | `ask` | Medium | `activate_browser_tab`; no URL launch fallback |
| | `browser_agent` *(existing)* | Navigate & interact in agent browser | Disabled | `ask` | Medium | Preserves existing v1 default (`False`) |
| | *(Policy invariant)* | Private / Incognito browsing | **Hard-blocked** | N/A (read-only UI row) | Critical | Cannot be enabled from UI; enforced in Rust + Python |
| **E. Clipboard** | `clipboard_read` | Read clipboard | **Disabled** | `deny` | High | Never logged; never sent to unrelated tasks |
| | `clipboard_write` | Write clipboard | **Disabled** | `ask` | Medium | Approved execution contexts only; never logged |
| **F. Advanced Operations** | `files_read` / `files_write` *(existing)* | File & folder operations | Existing v1 | `ask` on write/delete | Medium/High | Scoped to `AgentPolicy.allowed_folders` |
| | `terminal_exec` | Terminal / shell execution | **Disabled** | `ask` | Critical | Not auto-enabled by Phase 3 |
| | `comms_send` *(existing)* | Send emails / invites | Disabled | `ask` | High | Preserves existing v1 default (`False`) |
| | `personal_info` *(existing)* | Personal info, calendar, memory | Existing v1 | `allow` | Medium | Decoupled from `clipboard_read` / `clipboard_write` |
| | `mic_access` / `camera_access` / `network_lookup` *(existing)* | Hardware & online lookups | Existing v1 | N/A | Low/Medium | Preserves existing behavior |

---

## 4. UI Layout in Nikki Hub Settings & Permissions Dialog

Inside `nikki/ui/ui_app_window.py` → Settings → **"What Nikki can access"**:
- Collapsible/grouped cards by the 6 categories above (Desktop Observation, Mouse & Keyboard, Application Management, Browser Control, Clipboard, Advanced Operations).
- Each row shows:
  1. Icon + **Permission name** + **Risk pill** (`Low`, `Medium`, `High`, `Critical`).
  2. One-line **explanation** of what Nikki can do.
  3. **Mode selector** (`Off` / `Ask every time` / `Allow`) — with `"Allow"` hidden/disabled for `Critical` / hard-blocked items (e.g., Private browsing = locked `Blocked` badge).
  4. **Scope & status subtitle**: e.g., `Scope: 28 allowed apps · Last used: 2 min ago` (or `Never used`).
- Live refresh via `permissions.add_revoke_listener` / signal so Hub Settings, `WindowsPermissionsDialog`, and backend always show the identical effective state.

---

## 5. Upgraded Approval Dialog Flow (`nikki/ui/ui_agent_approval.py`)

Fields shown on `AgentApprovalDialog`:
- **Application name** (friendly name from `ui_policy.FRIENDLY_NAMES`, e.g., `Notepad`, `Google Chrome`).
- **Requested action** (human-readable, e.g., `Type text`, `Switch tab`, `Close window`).
- **Target control / window** (masked via `approvals.mask_value`; **omitted** for protected/password fields).
- **Reason for the action** (concise step reason from gateway/policy).
- **Risk level badge** (`Low` / `Medium` / `High`).
- **Buttons:**
  - **Deny** (`Not now` / `Esc` / voice `"no"`)
  - **Allow once** (`Go ahead` / voice `"yes"`) — single-use, 120 s TTL, fingerprint-bound via `ApprovalBroker.consume()`
  - **Allow for this session** — shown *only* for eligible `Low`/`Medium` non-destructive, non-secret actions; stored in memory only, scoped to `(task_id | session_id, permission_id, app_process)`, revoked immediately on task end, permission change, or Stop.
- **No passwords, secret form fields, or clipboard contents are ever displayed in the dialog.**
- **Self-click protection:** register the dialog's HWND with `nikki-ctl` (analogous to BUADive's `set_confirm_dialog_hwnd`) once Phase 3 input injection is added so synthetic input can never approve its own prompt.

---

## 6. Security & Testing Checklist (For P3-R5 / P3-R6 Implementation)

- Unit tests for v1 → v2 migration (no new sensitive permission auto-granted).
- Fail-closed test for corrupt JSON, unknown `schema_version`, invalid `mode` string.
- Revocation test verifying `ApprovalBroker.revoke_all()` and `stop_release_inputs()` fire immediately when toggled off.
- UI/backend consistency test verifying every Hub row and `WindowsPermissionsDialog` row matches `permissions.effective_decision()`.
- Test verifying `AgentApprovalDialog` never displays secret/clipboard values and has no `Bypass all` action.
- Test verifying LLM/tool registry exposes zero permission-granting tools.

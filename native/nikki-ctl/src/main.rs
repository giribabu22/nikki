//! Supervised JSON-lines stdin/stdout native control sidecar for Nikki.
//!
//! Design:
//!   - Dedicated stdin reader thread parses and validates every line (64 KiB cap).
//!   - Fast-path ops (`ping`, `stop_release_inputs`, `shutdown`) execute immediately
//!     without waiting behind any blocked UIA COM or CV call.
//!   - UIA/CV ops (`observe`, `list_windows`, `query_controls`, `query_focused`,
//!     `list_browser_tabs`, `activate_browser_tab`, `verify_target`, `invoke_control`,
//!     `set_value`, `toggle`, `select`, `expand`, `focus`, `scroll`,
//!     `cv_wait_transition`) execute with strict per-request timeouts and cancel checks.
//!   - Stdout is strictly one serialized JSON response envelope per line.

mod native_actions;
mod window_capture;
mod protocol;
mod tabs;

use anyhow::Result;
use nikki_desktop::{emergency_release_all_inputs, held_inputs_count};
use nikki_uia::{TargetVerification, UiaEngine, WindowInfo};
use protocol::{
    array_to_rect, is_blocked_window, is_browser_process_exact, is_secret_token,
    parse_request_line, process_stem, sanitize_browser_tab, sanitize_cv_report,
    sanitize_invoke_message, sanitize_node, sanitize_snapshot, sanitize_verify_result,
    sanitize_window, Operation, ResponseEnvelope, SafeWindow, ValidRequest, MAX_LINE_BYTES,
    MAX_TABS_CAP, MAX_TIMEOUT_MS, PROTOCOL_VERSION,
};
use tabs::TabDiscoveryEngine;
use serde_json::{json, Value};
use std::collections::HashSet;
use std::io::{self, BufRead, Write};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

#[cfg(windows)]
fn foreground_hwnd() -> isize {
    unsafe { windows::Win32::UI::WindowsAndMessaging::GetForegroundWindow().0 as isize }
}

#[cfg(not(windows))]
fn foreground_hwnd() -> isize {
    0
}

#[cfg(windows)]
fn is_valid_window(hwnd: isize) -> bool {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::UI::WindowsAndMessaging::IsWindow;

    if hwnd == 0 {
        return false;
    }
    unsafe { IsWindow(HWND(hwnd as *mut core::ffi::c_void)).as_bool() }
}

#[cfg(not(windows))]
fn is_valid_window(hwnd: isize) -> bool {
    hwnd != 0
}

#[cfg(windows)]
fn hwnd_pid(hwnd: isize) -> Option<u32> {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId;

    if hwnd == 0 {
        return None;
    }
    let mut pid = 0u32;
    unsafe {
        GetWindowThreadProcessId(HWND(hwnd as *mut core::ffi::c_void), Some(&mut pid));
    }
    (pid != 0).then_some(pid)
}

#[cfg(not(windows))]
fn hwnd_pid(_hwnd: isize) -> Option<u32> {
    None
}

struct CancelGuard {
    flag: Arc<AtomicBool>,
}

impl Drop for CancelGuard {
    fn drop(&mut self) {
        self.flag.store(true, Ordering::Release);
    }
}

struct SidecarState {
    uia: UiaEngine,
    tabs: TabDiscoveryEngine,
    exclude_pids: HashSet<u32>,
    cancel_gen: AtomicU64,
    active_cancels: Mutex<Vec<Weak<AtomicBool>>>,
    shutting_down: AtomicBool,
    stdout_lock: Mutex<()>,
    operation_lock: Arc<tokio::sync::Mutex<()>>,
    last_observed_window: Mutex<Option<(isize, Option<u32>)>>,
}

impl SidecarState {
    fn write_response(&self, resp: &ResponseEnvelope) {
        let Ok(line) = serde_json::to_string(resp) else {
            return;
        };
        let _guard = self.stdout_lock.lock().unwrap_or_else(|e| e.into_inner());
        let mut out = io::stdout().lock();
        let _ = out.write_all(line.as_bytes());
        let _ = out.write_all(b"\n");
        let _ = out.flush();
    }

    fn register_cancel_flag(&self, start_gen: u64) -> Arc<AtomicBool> {
        let flag = Arc::new(AtomicBool::new(false));
        let mut list = self.active_cancels.lock().unwrap_or_else(|e| e.into_inner());
        list.retain(|w| w.strong_count() > 0);
        if self.cancel_gen.load(Ordering::Acquire) != start_gen
            || self.shutting_down.load(Ordering::Acquire)
        {
            flag.store(true, Ordering::Release);
        } else {
            list.push(Arc::downgrade(&flag));
        }
        flag
    }

    fn set_last_observed_window(&self, win: Option<(isize, Option<u32>)>) {
        let mut slot = self.last_observed_window.lock().unwrap_or_else(|e| e.into_inner());
        *slot = win;
    }

    fn get_last_observed_window(&self) -> Option<(isize, Option<u32>)> {
        *self.last_observed_window.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn release_and_cancel(&self) -> Value {
        let generation = self.cancel_gen.fetch_add(1, Ordering::AcqRel) + 1;
        self.set_last_observed_window(None);
        {
            let mut list = self.active_cancels.lock().unwrap_or_else(|e| e.into_inner());
            for weak in list.drain(..) {
                if let Some(flag) = weak.upgrade() {
                    flag.store(true, Ordering::Release);
                }
            }
        }
        let (released_keys, released_buttons) = emergency_release_all_inputs();
        json!({
            "stopped": true,
            "cancel_generation": generation,
            "released_keys": released_keys,
            "released_buttons": released_buttons,
        })
    }
}

async fn resolve_target_window(
    state: &SidecarState,
    hwnd: isize,
) -> Result<(WindowInfo, Option<u32>), anyhow::Error> {
    let target_info = if hwnd == 0 {
        let fg = state.uia.foreground_window_info().await?;
        if !is_valid_window(fg.hwnd) {
            return Err(anyhow::anyhow!(
                "no_foreground_window:No active foreground window is available."
            ));
        }
        fg
    } else {
        let wins = state.uia.list_windows().await?;
        wins.into_iter()
            .find(|w| w.hwnd == hwnd)
            .ok_or_else(|| anyhow::anyhow!("target_not_found:window hwnd {hwnd} not found"))?
    };
    let target_pid = hwnd_pid(target_info.hwnd);
    if let Some(reason) = is_blocked_window(&target_info, target_pid, &state.exclude_pids) {
        return Err(anyhow::anyhow!("blocked_window:{reason}"));
    }
    Ok((target_info, target_pid))
}

fn evaluate_hidden_clipboard_owner(
    owner_info: &WindowInfo,
    owner_pid: Option<u32>,
    same_pid_visible_windows: &[(&WindowInfo, Option<u32>)],
    exclude_pids: &HashSet<u32>,
) -> Result<(), &'static str> {
    if let Some(reason) = is_blocked_window(owner_info, owner_pid, exclude_pids) {
        return Err(reason);
    }
    let Some(pid) = owner_pid else {
        return Err("unverified_window");
    };
    if is_browser_process_exact(&owner_info.process_name) && same_pid_visible_windows.is_empty() {
        return Err("blocked_private_window");
    }
    for (win, w_pid) in same_pid_visible_windows {
        if *w_pid == Some(pid)
            && let Some(reason) = is_blocked_window(win, *w_pid, exclude_pids)
        {
            return Err(reason);
        }
    }
    Ok(())
}

async fn resolve_clipboard_owner_window(
    state: &SidecarState,
    owner_hwnd: isize,
) -> Result<(WindowInfo, Option<u32>), anyhow::Error> {
    let wins = state.uia.list_windows().await?;
    if let Some(visible) = wins.iter().find(|w| w.hwnd == owner_hwnd).cloned() {
        let pid = hwnd_pid(visible.hwnd);
        if let Some(reason) = is_blocked_window(&visible, pid, &state.exclude_pids) {
            return Err(anyhow::anyhow!("blocked_window:{reason}"));
        }
        return Ok((visible, pid));
    }
    // Hidden/message-only clipboard owner windows (e.g., Notepad CLIPBRDWNDCLASS,
    // Tkinter TkChild) are not returned by EnumWindows. Validate the owner process
    // directly and fail closed if any visible window of that PID is blocked, or if
    // a browser process has no visible windows to inspect for private mode.
    if !is_valid_window(owner_hwnd) {
        return Err(anyhow::anyhow!("stale_target:Clipboard owner window is invalid."));
    }
    let owner_pid = hwnd_pid(owner_hwnd);
    #[cfg(windows)]
    let owner_info = nikki_uia::window_info_from_hwnd(owner_hwnd, false);
    #[cfg(not(windows))]
    let owner_info = WindowInfo::default();
    if owner_info.hwnd == 0 {
        return Err(anyhow::anyhow!("blocked_window:unverified_window"));
    }
    let same_pid_windows: Vec<(&WindowInfo, Option<u32>)> = wins
        .iter()
        .filter_map(|w| {
            let p = hwnd_pid(w.hwnd);
            if owner_pid.is_some() && p == owner_pid {
                Some((w, p))
            } else {
                None
            }
        })
        .collect();
    if let Err(reason) = evaluate_hidden_clipboard_owner(
        &owner_info,
        owner_pid,
        &same_pid_windows,
        &state.exclude_pids,
    ) {
        return Err(anyhow::anyhow!("blocked_window:{reason}"));
    }
    Ok((owner_info, owner_pid))
}

fn ensure_browser_window(info: &WindowInfo) -> Result<(), anyhow::Error> {
    if !is_browser_process_exact(&info.process_name) {
        return Err(anyhow::anyhow!(
            "not_a_browser:Window process '{}' is not a supported browser.",
            process_stem(&info.process_name)
        ));
    }
    Ok(())
}

fn extract_changed_target_label(reason: &str) -> Option<&str> {
    let (_, after_to) = reason.rsplit_once(" to '")?;
    let trimmed = after_to.trim_end();
    if let Some(label) = trimmed.strip_suffix("' (destructive label!)") {
        return Some(label);
    }
    trimmed.strip_suffix('\'')
}

fn guard_verify_verdict(expected_name: &str, verdict: TargetVerification) -> TargetVerification {
    if !expected_name.trim().is_empty() && is_secret_token(expected_name) {
        return TargetVerification::ProtectedField {
            name: String::new(),
        };
    }
    match verdict {
        TargetVerification::StaleTarget { reason } => {
            if extract_changed_target_label(&reason).is_some_and(is_secret_token) {
                TargetVerification::ProtectedField {
                    name: String::new(),
                }
            } else {
                TargetVerification::StaleTarget { reason }
            }
        }
        other => other,
    }
}

fn evaluate_screenshot_guard(
    snapshot_ok: bool,
    pre_secret_check: std::result::Result<bool, &str>,
    post_secret_check: Option<std::result::Result<bool, &str>>,
) -> std::result::Result<(), &'static str> {
    if !snapshot_ok {
        return Err("protected_field:Cannot safely capture protected or incomplete UI content.");
    }
    match pre_secret_check {
        Ok(false) => {}
        Ok(true) => {
            return Err("protected_field:Detected password or secret control before capture.");
        }
        Err(_) => {
            return Err("protected_field:Unable to verify window is free of password or secret controls.");
        }
    }
    if let Some(post) = post_secret_check {
        match post {
            Ok(false) => {}
            Ok(true) => {
                return Err("protected_field:Detected password or secret control after capture.");
            }
            Err(_) => {
                return Err("protected_field:Unable to re-verify window after capture.");
            }
        }
    }
    Ok(())
}

#[cfg(windows)]
fn window_has_password_or_secret_control(hwnd: isize) -> Result<bool> {
    use windows::core::VARIANT;
    use windows::Win32::Foundation::HWND;
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_MULTITHREADED,
    };
    use windows::Win32::UI::Accessibility::{
        CUIAutomation, IUIAutomation, TreeScope_Descendants, UIA_ControlTypePropertyId,
        UIA_EditControlTypeId, UIA_IsPasswordPropertyId,
    };

    const MAX_EDIT_SCAN: i32 = 2000;
    struct ComGuard(bool);
    impl Drop for ComGuard {
        fn drop(&mut self) {
            if self.0 {
                unsafe { CoUninitialize() };
            }
        }
    }

    let h = HWND(hwnd as *mut core::ffi::c_void);
    if h.0.is_null() || !is_valid_window(hwnd) {
        return Err(anyhow::anyhow!("stale_target:Window handle is invalid."));
    }
    unsafe {
        let hr = CoInitializeEx(None, COINIT_MULTITHREADED);
        // S_OK (0) or S_FALSE (1) require CoUninitialize; RPC_E_CHANGED_MODE means already initialized.
        let need_uninit = hr.is_ok();
        if hr.is_err() && hr.0 != -2147417850_i32 {
            return Err(anyhow::anyhow!("COM initialization failed: {:?}", hr));
        }
        let _com = ComGuard(need_uninit);
        let automation: IUIAutomation =
            CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)?;
        let root = automation.ElementFromHandle(h)?;

        // 1. Direct password-property search across all descendants (never capped at 2400 nodes).
        // Use FindAll + Length so "not found" (length 0) is cleanly distinguished from COM errors.
        let pwd_var = VARIANT::from(true);
        let pwd_cond = automation.CreatePropertyCondition(UIA_IsPasswordPropertyId, &pwd_var)?;
        let pwd_matches = root.FindAll(TreeScope_Descendants, &pwd_cond)?;
        if pwd_matches.Length()? > 0 {
            return Ok(true);
        }

        // 2. Bounded scan of Edit controls for secret-token names/automation_ids.
        let edit_var = VARIANT::from(UIA_EditControlTypeId.0);
        let edit_cond = automation.CreatePropertyCondition(UIA_ControlTypePropertyId, &edit_var)?;
        let edits = root.FindAll(TreeScope_Descendants, &edit_cond)?;
        let len = edits.Length()?;
        if len > MAX_EDIT_SCAN {
            return Ok(true);
        }
        for i in 0..len {
            let elem = edits.GetElement(i)?;
            let is_pwd = elem
                .GetCurrentPropertyValue(UIA_IsPasswordPropertyId)
                .ok()
                .and_then(|v| bool::try_from(&v).ok())
                .unwrap_or(false);
            if is_pwd {
                return Ok(true);
            }
            let name = elem
                .CurrentName()
                .map(|b| b.to_string())
                .unwrap_or_default();
            let auto_id = elem
                .CurrentAutomationId()
                .map(|b| b.to_string())
                .unwrap_or_default();
            if is_secret_token(&name) || is_secret_token(&auto_id) {
                return Ok(true);
            }
        }
    }
    Ok(false)
}

#[cfg(not(windows))]
fn window_has_password_or_secret_control(_hwnd: isize) -> Result<bool> {
    Err(anyhow::anyhow!("not_supported:UIA verification requires Windows."))
}

fn evaluate_cv_guard(
    cancelled: bool,
    is_valid: bool,
    fg_hwnd: isize,
    target_hwnd: isize,
    live_pid: Option<u32>,
    target_pid: u32,
    blocked_reason: Option<&'static str>,
) -> window_capture::TransitionGuard {
    if cancelled {
        return window_capture::TransitionGuard::Cancelled;
    }
    if !is_valid || live_pid != Some(target_pid) || blocked_reason.is_some() {
        return window_capture::TransitionGuard::BlockedOrChanged;
    }
    if fg_hwnd != target_hwnd {
        return window_capture::TransitionGuard::WindowSwitched;
    }
    window_capture::TransitionGuard::Continue
}

fn map_op_error(id: String, msg: String) -> ResponseEnvelope {
    const PREFIX_MAP: &[(&str, &str)] = &[
        ("no_foreground_window:", "no_foreground_window"),
        ("target_not_found:", "target_not_found"),
        ("not_a_browser:", "not_a_browser"),
        ("tab_not_found:", "tab_not_found"),
        ("stale_target:", "stale_target"),
        ("protected_field:", "protected_field"),
        ("target_not_cached:", "target_not_cached"),
        ("pattern_unavailable:", "pattern_unavailable"),
        ("cv_error:", "cv_error"),
        ("cancelled:", "cancelled"),
    ];
    if let Some(reason) = msg.strip_prefix("blocked_window:") {
        return ResponseEnvelope::err(
            Some(id),
            "blocked_window",
            format!("Refused access to protected window ({reason})."),
        );
    }
    for (prefix, code) in PREFIX_MAP {
        if let Some(rest) = msg.strip_prefix(prefix) {
            return ResponseEnvelope::err(Some(id), code, rest.to_string());
        }
    }
    ResponseEnvelope::err(Some(id), "uia_error", msg)
}

fn require_observed_window(slot: Option<(isize, Option<u32>)>) -> Result<(isize, Option<u32>), anyhow::Error> {
    slot.ok_or_else(|| {
        anyhow::anyhow!("target_not_cached:No authorized UIA observation is active.")
    })
}

async fn verify_observed_window(state: &SidecarState) -> Result<(isize, Option<u32>), anyhow::Error> {
    let (obs_hwnd, obs_pid) = require_observed_window(state.get_last_observed_window())?;
    let (current_win, current_pid) = resolve_target_window(state, obs_hwnd).await?;
    if current_win.hwnd != obs_hwnd || current_pid != obs_pid {
        state.set_last_observed_window(None);
        return Err(anyhow::anyhow!(
            "stale_target:Observed window identity changed."
        ));
    }
    Ok((obs_hwnd, obs_pid))
}

async fn verify_target_before_action(
    state: &SidecarState,
    element_id: &str,
    expected_role: Option<&str>,
    expected_name: Option<&str>,
    expected_rect: Option<[i32; 4]>,
) -> Result<(), anyhow::Error> {
    verify_observed_window(state).await?;
    let exp_role = expected_role.unwrap_or("");
    let exp_name = expected_name.unwrap_or("");
    let exp_rect = expected_rect.map(array_to_rect).unwrap_or_default();
    let raw_verdict = state
        .uia
        .verify_target(element_id, exp_role, exp_name, exp_rect)
        .await?;
    let verdict = guard_verify_verdict(exp_name, raw_verdict);
    match verdict {
        TargetVerification::Matched { .. } => Ok(()),
        TargetVerification::StaleTarget { reason } => {
            let safe = sanitize_verify_result(&TargetVerification::StaleTarget { reason });
            Err(anyhow::anyhow!(
                "stale_target:{}",
                safe.reason.unwrap_or_else(|| "Target is stale.".to_string())
            ))
        }
        TargetVerification::ProtectedField { .. } => Err(anyhow::anyhow!(
            "protected_field:Refused to access protected credential field."
        )),
        TargetVerification::NotCached => Err(anyhow::anyhow!(
            "target_not_cached:Element is not cached in the latest UIA snapshot."
        )),
    }
}

fn format_verified_pattern_result(
    action_res: nikki_uia::UiaActionResult,
    safe_message: Option<&str>,
    unavailable_message: &str,
) -> Result<Value, anyhow::Error> {
    if !action_res.used_pattern {
        return Err(anyhow::anyhow!("pattern_unavailable:{unavailable_message}"));
    }
    let message = match safe_message {
        Some(msg) => sanitize_invoke_message(msg),
        None => sanitize_invoke_message(&action_res.message),
    };
    Ok(json!({
        "used_pattern": true,
        "verified": true,
        "message": message,
        "center": action_res.center.map(|(x, y)| [x, y]),
    }))
}

async fn execute_uia_op(
    state: Arc<SidecarState>,
    req: ValidRequest,
    start_gen: u64,
) -> ResponseEnvelope {
    let id = req.id.clone();
    let effective_timeout_ms = match &req.op {
        Operation::CvWaitTransition {
            timeout_ms,
            settle_ms,
        } if !req.timeout_explicit => timeout_ms
            .saturating_add(*settle_ms)
            .saturating_add(500)
            .min(MAX_TIMEOUT_MS),
        _ => req.timeout_ms,
    };
    let timeout = Duration::from_millis(effective_timeout_ms);

    let fut = async {
        // Serialize observation and mutation because UIA element IDs share a cache.
        let operation_guard = state.operation_lock.clone().lock_owned().await;
        if state.cancel_gen.load(Ordering::Acquire) != start_gen || state.shutting_down.load(Ordering::Acquire) {
            return Err(anyhow::anyhow!("cancelled:Operation cancelled before execution."));
        }
        match req.op {
            Operation::ListWindows { limit } => {
                let wins = state.uia.list_windows().await?;
                let mut items: Vec<SafeWindow> = Vec::new();
                for w in wins {
                    let pid = hwnd_pid(w.hwnd);
                    if is_blocked_window(&w, pid, &state.exclude_pids).is_some() {
                        continue;
                    }
                    items.push(sanitize_window(&w, pid));
                    if items.len() >= limit {
                        break;
                    }
                }
                Ok::<Value, anyhow::Error>(json!({
                    "count": items.len(),
                    "windows": items,
                }))
            }
            Operation::Observe { hwnd, max_nodes } => {
                state.set_last_observed_window(None);
                let (target_info, _target_pid) = resolve_target_window(&state, hwnd).await?;
                let snap = if hwnd == 0 {
                    state.uia.snapshot_foreground(max_nodes).await?
                } else {
                    state.uia.snapshot_window(target_info.hwnd, max_nodes).await?
                };
                if !is_valid_window(snap.window.hwnd) {
                    return Err(anyhow::anyhow!(
                        "no_foreground_window:No active foreground window is available."
                    ));
                }
                let snap_pid = hwnd_pid(snap.window.hwnd);
                if let Some(reason) = is_blocked_window(&snap.window, snap_pid, &state.exclude_pids) {
                    return Err(anyhow::anyhow!("blocked_window:{reason}"));
                }
                state.set_last_observed_window(Some((snap.window.hwnd, snap_pid)));
                let safe = sanitize_snapshot(&snap, snap_pid, max_nodes);
                Ok(serde_json::to_value(safe)?)
            }
            Operation::QueryControls {
                hwnd,
                roles,
                name_hint,
                limit,
            } => {
                state.set_last_observed_window(None);
                let (target_info, target_pid) = resolve_target_window(&state, hwnd).await?;
                let nodes = state
                    .uia
                    .query_controls(target_info.hwnd, roles, name_hint, limit)
                    .await?;
                state.set_last_observed_window(Some((target_info.hwnd, target_pid)));
                let safe_nodes: Vec<_> = nodes.iter().take(limit).map(sanitize_node).collect();
                Ok(json!({
                    "window": sanitize_window(&target_info, target_pid),
                    "count": safe_nodes.len(),
                    "controls": safe_nodes,
                }))
            }
            Operation::QueryFocused => {
                state.set_last_observed_window(None);
                let (fg, fg_pid) = resolve_target_window(&state, 0).await?;
                let focused = state.uia.query_focused().await?;
                state.set_last_observed_window(Some((fg.hwnd, fg_pid)));
                Ok(json!({
                    "window": sanitize_window(&fg, fg_pid),
                    "focused": focused.as_ref().map(sanitize_node),
                }))
            }
            Operation::ListBrowserTabs { hwnd } => {
                let (target_info, target_pid) = resolve_target_window(&state, hwnd).await?;
                ensure_browser_window(&target_info)?;
                let tabs = state
                    .tabs
                    .list_browser_tabs(
                        target_info.hwnd,
                        target_info.process_name.clone(),
                        target_info.class_name.clone(),
                    )
                    .await?;
                let safe_tabs: Vec<_> = tabs
                    .iter()
                    .take(MAX_TABS_CAP)
                    .map(sanitize_browser_tab)
                    .collect();
                Ok(json!({
                    "window": sanitize_window(&target_info, target_pid),
                    "count": safe_tabs.len(),
                    "tabs": safe_tabs,
                }))
            }
            Operation::ActivateBrowserTab { hwnd, query } => {
                let (target_info, target_pid) = resolve_target_window(&state, hwnd).await?;
                ensure_browser_window(&target_info)?;
                let expected_pid = target_pid
                    .ok_or_else(|| anyhow::anyhow!("blocked_window:unverified_window"))?;
                let cancel_flag = state.register_cancel_flag(start_gen);
                let _cancel_guard = CancelGuard {
                    flag: Arc::clone(&cancel_flag),
                };
                let matched = state
                    .tabs
                    .activate_browser_tab(
                        target_info.hwnd,
                        expected_pid,
                        target_info.process_name.clone(),
                        target_info.class_name.clone(),
                        vec![query],
                        cancel_flag,
                        state.exclude_pids.clone(),
                    )
                    .await?;
                match matched {
                    Some(tab) => Ok(json!({
                        "activated": true,
                        "tab": sanitize_browser_tab(&tab),
                    })),
                    None => Err(anyhow::anyhow!(
                        "tab_not_found:No matching browser tab found."
                    )),
                }
            }
            Operation::VerifyTarget {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            } => {
                verify_observed_window(&state).await?;
                let raw_verdict = state
                    .uia
                    .verify_target(
                        &element_id,
                        &expected_role,
                        &expected_name,
                        array_to_rect(expected_rect),
                    )
                    .await?;
                let verdict = guard_verify_verdict(&expected_name, raw_verdict);
                Ok(serde_json::to_value(sanitize_verify_result(&verdict))?)
            }
            Operation::InvokeControl {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            } => {
                verify_target_before_action(
                    &state,
                    &element_id,
                    expected_role.as_deref(),
                    expected_name.as_deref(),
                    expected_rect,
                )
                .await?;
                let action_res = state.uia.invoke(&element_id).await?;
                Ok(json!({
                    "used_pattern": action_res.used_pattern,
                    "message": sanitize_invoke_message(&action_res.message),
                    "center": action_res.center.map(|(x, y)| [x, y]),
                }))
            }
            Operation::SetValue {
                element_id,
                value,
                expected_role,
                expected_name,
                expected_rect,
            } => {
                verify_target_before_action(
                    &state,
                    &element_id,
                    expected_role.as_deref(),
                    expected_name.as_deref(),
                    expected_rect,
                )
                .await?;
                let action_res = state.uia.set_value(&element_id, &value).await?;
                format_verified_pattern_result(
                    action_res,
                    Some("Set value on element via UIA ValuePattern."),
                    "UIA ValuePattern is unavailable on this element.",
                )
            }
            Operation::Toggle {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            } => {
                verify_target_before_action(
                    &state,
                    &element_id,
                    expected_role.as_deref(),
                    expected_name.as_deref(),
                    expected_rect,
                )
                .await?;
                let action_res = state.uia.toggle(&element_id).await?;
                format_verified_pattern_result(
                    action_res,
                    Some("Toggled element via UIA TogglePattern."),
                    "UIA TogglePattern is unavailable on this element.",
                )
            }
            Operation::Select {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            } => {
                verify_target_before_action(
                    &state,
                    &element_id,
                    expected_role.as_deref(),
                    expected_name.as_deref(),
                    expected_rect,
                )
                .await?;
                let action_res = state.uia.select(&element_id).await?;
                format_verified_pattern_result(
                    action_res,
                    Some("Selected element via UIA SelectionItemPattern."),
                    "UIA SelectionItemPattern is unavailable on this element.",
                )
            }
            Operation::Expand {
                element_id,
                expand,
                expected_role,
                expected_name,
                expected_rect,
            } => {
                verify_target_before_action(
                    &state,
                    &element_id,
                    expected_role.as_deref(),
                    expected_name.as_deref(),
                    expected_rect,
                )
                .await?;
                let action_res = state.uia.expand(&element_id, expand).await?;
                let msg = if expand {
                    "Expanded element via UIA ExpandCollapsePattern."
                } else {
                    "Collapsed element via UIA ExpandCollapsePattern."
                };
                format_verified_pattern_result(
                    action_res,
                    Some(msg),
                    "UIA ExpandCollapsePattern is unavailable on this element.",
                )
            }
            Operation::Focus {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            } => {
                verify_target_before_action(
                    &state,
                    &element_id,
                    expected_role.as_deref(),
                    expected_name.as_deref(),
                    expected_rect,
                )
                .await?;
                let action_res = state.uia.focus(&element_id).await?;
                format_verified_pattern_result(
                    action_res,
                    Some("Focused element via UIA SetFocus."),
                    "UIA SetFocus is unavailable on this element.",
                )
            }
            Operation::Scroll {
                element_id,
                direction,
                expected_role,
                expected_name,
                expected_rect,
            } => {
                verify_target_before_action(
                    &state,
                    &element_id,
                    expected_role.as_deref(),
                    expected_name.as_deref(),
                    expected_rect,
                )
                .await?;
                let dir = direction.parse::<nikki_uia::ScrollDirection>()?;
                let action_res = state.uia.scroll(&element_id, dir).await?;
                format_verified_pattern_result(
                    action_res,
                    Some(&format!("Scrolled element {direction} via UIA ScrollPattern.")),
                    "UIA ScrollPattern is unavailable on this element.",
                )
            }
            Operation::CvWaitTransition {
                timeout_ms,
                settle_ms,
            } => {
                let (fg_info, fg_pid) = resolve_target_window(&state, 0).await?;
                let target_pid = fg_pid
                    .ok_or_else(|| anyhow::anyhow!("blocked_window:unverified_window"))?;
                let cancel_flag = state.register_cancel_flag(start_gen);
                let _cancel_guard = CancelGuard {
                    flag: Arc::clone(&cancel_flag),
                };
                let fg_hwnd = fg_info.hwnd;
                let exclude_pids = state.exclude_pids.clone();
                let report = tokio::task::spawn_blocking(move || {
                    let guard = || {
                        let cancelled = cancel_flag.load(Ordering::Acquire);
                        if cancelled {
                            return window_capture::TransitionGuard::Cancelled;
                        }
                        let valid = is_valid_window(fg_hwnd);
                        let live_pid = hwnd_pid(fg_hwnd);
                        let fg_now = foreground_hwnd();
                        let blocked_reason = if valid && live_pid == Some(target_pid) {
                            #[cfg(windows)]
                            {
                                let info = nikki_uia::window_info_from_hwnd(fg_hwnd, fg_now == fg_hwnd);
                                if info.hwnd == 0 {
                                    Some("unverified_window")
                                } else {
                                    is_blocked_window(&info, live_pid, &exclude_pids)
                                }
                            }
                            #[cfg(not(windows))]
                            {
                                Some("unverified_window")
                            }
                        } else {
                            None
                        };
                        evaluate_cv_guard(
                            cancelled,
                            valid,
                            fg_now,
                            fg_hwnd,
                            live_pid,
                            target_pid,
                            blocked_reason,
                        )
                    };
                    match guard() {
                        window_capture::TransitionGuard::Continue => {}
                        window_capture::TransitionGuard::Cancelled => {
                            return Err(anyhow::anyhow!("cancelled:Operation cancelled."));
                        }
                        window_capture::TransitionGuard::WindowSwitched => {
                            return Ok(nikki_vision::CvTransitionReport {
                                changed: false,
                                settled: false,
                                onset_ms: None,
                                total_ms: 0,
                                changed_tiles: 0,
                                dirty_mask: 0,
                                global_mad: 0.0,
                                window_switched: true,
                                frames_sampled: 0,
                            });
                        }
                        window_capture::TransitionGuard::BlockedOrChanged => {
                            return Err(anyhow::anyhow!(
                                "blocked_window:Target window became invalid, changed PID, or turned protected."
                            ));
                        }
                    }
                    let baseline = window_capture::capture_luma_frame(fg_hwnd)?;
                    window_capture::wait_for_transition_guarded(
                        &baseline,
                        fg_hwnd,
                        timeout_ms,
                        settle_ms,
                        33,
                        guard,
                        || window_capture::capture_luma_frame(fg_hwnd),
                        std::thread::sleep,
                    )
                })
                .await
                .map_err(|e| anyhow::anyhow!("cv_error:CV wait task failed: {e}"))?
                .map_err(|e| {
                    let s = e.to_string();
                    if s.starts_with("cancelled:") || s.starts_with("blocked_window:") {
                        e
                    } else {
                        anyhow::anyhow!("cv_error:{s}")
                    }
                })?;
                Ok(serde_json::to_value(sanitize_cv_report(&report))?)
            }
            Operation::NativeAction(request) => {
                let needs_target = native_actions::action_requires_target_window(&request.action);
                let has_target = request.hwnd > 0;
                let mut post_check_window: Option<(isize, Option<u32>, String, String)> = None;
                if needs_target || has_target {
                    let (window, pid) = resolve_target_window(&state, request.hwnd).await?;
                    if pid != Some(request.pid) || window.hwnd != request.hwnd {
                        return Err(anyhow::anyhow!("stale_target:Window identity changed."));
                    }
                    post_check_window = Some((window.hwnd, pid, window.title, window.process_name));
                }
                let mut expected_clipboard_owner: Option<isize> = None;
                if matches!(request.action, native_actions::NativeAction::ClipboardRead {}) {
                    #[cfg(windows)] {
                        let owner_hwnd = nikki_desktop::clipboard_owner_root_hwnd()
                            .ok_or_else(|| anyhow::anyhow!("blocked_window:Unknown clipboard owner."))?;
                        if has_target && owner_hwnd != request.hwnd {
                            return Err(anyhow::anyhow!("blocked_window:Clipboard owner is not the authorized window."));
                        }
                        let (owner_win, owner_pid) = resolve_clipboard_owner_window(&state, owner_hwnd).await?;
                        if owner_pid.is_none() || owner_win.hwnd != owner_hwnd {
                            return Err(anyhow::anyhow!("blocked_window:Clipboard owner could not be verified."));
                        }
                        expected_clipboard_owner = Some(owner_hwnd);
                        post_check_window = Some((owner_hwnd, owner_pid, owner_win.title, owner_win.process_name));
                    }
                }
                if matches!(request.action, native_actions::NativeAction::Screenshot {}) {
                    let snapshot = state.uia.snapshot_window(request.hwnd, protocol::MAX_NODES_CAP).await?;
                    let snap_pid = hwnd_pid(snapshot.window.hwnd);
                    if snapshot.window.hwnd != request.hwnd
                        || snap_pid != Some(request.pid)
                        || is_blocked_window(&snapshot.window, snap_pid, &state.exclude_pids).is_some()
                    {
                        return Err(anyhow::anyhow!("blocked_window:Target window changed or is protected."));
                    }
                    let snapshot_ok = !snapshot.is_sparse
                        && snapshot.nodes.len() < protocol::MAX_NODES_CAP
                        && !snapshot.nodes.iter().any(|node| sanitize_node(node).is_protected);
                    let target_hwnd_pre = request.hwnd;
                    let pre_has_secret = tokio::task::spawn_blocking(move || {
                        window_has_password_or_secret_control(target_hwnd_pre)
                    })
                    .await
                    .map_err(|e| anyhow::anyhow!("protected_field:Secret scan task failed: {e}"))?;
                    if let Err(msg) = evaluate_screenshot_guard(
                        snapshot_ok,
                        pre_has_secret.map_err(|_| "uia_error"),
                        None,
                    ) {
                        return Err(anyhow::anyhow!("{msg}"));
                    }
                }
                if matches!(request.action, native_actions::NativeAction::Type { .. } | native_actions::NativeAction::Hotkey { .. }) {
                    let (fg, fg_pid) = resolve_target_window(&state, 0).await?;
                    if fg.hwnd != request.hwnd || fg_pid != Some(request.pid) {
                        return Err(anyhow::anyhow!("stale_target:Foreground window does not match authorized target."));
                    }
                    let node = state.uia.query_focused().await?;
                    if node.as_ref().map(|n| sanitize_node(n).is_protected).unwrap_or(true) {
                        return Err(anyhow::anyhow!("protected_field:Focused control is protected or unavailable."));
                    }
                }
                let cancel_flag = state.register_cancel_flag(start_gen);
                let _cancel_guard = CancelGuard { flag: cancel_flag.clone() };
                let target_hwnd = request.hwnd;
                let is_screenshot = matches!(request.action, native_actions::NativeAction::Screenshot {});
                let private_result = is_screenshot || matches!(request.action, native_actions::NativeAction::ClipboardRead {});
                let result = tokio::task::spawn_blocking(move || {
                    let _operation_guard = operation_guard;
                    native_actions::execute_with_clipboard_owner(request, &cancel_flag, expected_clipboard_owner)
                }).await??;
                if private_result {
                    let (check_hwnd, check_pid, check_title, check_proc) = post_check_window
                        .ok_or_else(|| anyhow::anyhow!("stale_target:Observation target was not verified."))?;
                    let (current, pid) = if is_screenshot {
                        resolve_target_window(&state, check_hwnd).await?
                    } else {
                        resolve_clipboard_owner_window(&state, check_hwnd).await?
                    };
                    if pid != check_pid || current.title != check_title || current.process_name != check_proc {
                        return Err(anyhow::anyhow!("stale_target:Window changed during observation."));
                    }
                    if is_screenshot {
                        let post_has_secret = tokio::task::spawn_blocking(move || {
                            window_has_password_or_secret_control(target_hwnd)
                        })
                        .await
                        .map_err(|e| anyhow::anyhow!("protected_field:Post-capture secret scan failed: {e}"))?;
                        if let Err(msg) = evaluate_screenshot_guard(
                            true,
                            Ok(false),
                            Some(post_has_secret.map_err(|_| "uia_error")),
                        ) {
                            return Err(anyhow::anyhow!("{msg}"));
                        }
                    }
                }
                Ok(result)
            }
            Operation::Ping | Operation::StopReleaseInputs | Operation::Shutdown => {
                unreachable!("fast-path ops handled before UIA dispatch")
            }
        }
    };

    match tokio::time::timeout(timeout, fut).await {
        Err(_) => ResponseEnvelope::err(
            Some(id),
            "timeout",
            format!("Operation timed out after {effective_timeout_ms}ms."),
        ),
        Ok(Ok(val)) => {
            if state.cancel_gen.load(Ordering::Acquire) != start_gen {
                ResponseEnvelope::err(
                    Some(id),
                    "cancelled",
                    "Operation cancelled by stop_release_inputs.",
                )
            } else {
                ResponseEnvelope::ok(id, val)
            }
        }
        Ok(Err(e)) => map_op_error(id, format!("{e}")),
    }
}

fn parse_cli_args() -> Result<(HashSet<u32>, bool, bool)> {
    let mut exclude_pids = HashSet::new();
    let mut show_help = false;
    let mut show_version = false;

    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--help" | "-h" => show_help = true,
            "--version" | "-V" => show_version = true,
            "--exclude-pid" => {
                let raw = args
                    .next()
                    .ok_or_else(|| anyhow::anyhow!("--exclude-pid requires a numeric PID"))?;
                let pid: u32 = raw
                    .parse()
                    .map_err(|_| anyhow::anyhow!("invalid PID '{raw}' for --exclude-pid"))?;
                exclude_pids.insert(pid);
            }
            other => {
                return Err(anyhow::anyhow!("unknown argument: {other}"));
            }
        }
    }
    Ok((exclude_pids, show_help, show_version))
}

/// Reads a single newline-delimited line up to `max_bytes`.
/// Returns `Ok(None)` on EOF, `Ok(Some(Ok(line)))` for a normal line,
/// or `Ok(Some(Err(bytes_seen)))` if the line exceeded `max_bytes` (draining to `\n`).
fn read_bounded_line<R: BufRead>(
    reader: &mut R,
    max_bytes: usize,
) -> io::Result<Option<std::result::Result<String, usize>>> {
    let mut collected = Vec::new();
    let mut total = 0usize;
    let mut overflow = false;

    loop {
        let chunk = reader.fill_buf()?;
        if chunk.is_empty() {
            if total == 0 {
                return Ok(None);
            }
            break;
        }
        if let Some(pos) = chunk.iter().position(|&b| b == b'\n') {
            let take = pos + 1;
            total += take;
            if !overflow && collected.len() + take <= max_bytes {
                collected.extend_from_slice(&chunk[..take]);
            } else {
                overflow = true;
            }
            reader.consume(take);
            break;
        } else {
            let take = chunk.len();
            total += take;
            if !overflow && collected.len() + take <= max_bytes {
                collected.extend_from_slice(chunk);
            } else {
                overflow = true;
                collected.clear();
            }
            reader.consume(take);
        }
    }

    if overflow {
        return Ok(Some(Err(total)));
    }
    let text = String::from_utf8(collected)
        .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
    Ok(Some(Ok(text)))
}

fn main() -> Result<()> {
    let (exclude_pids, show_help, show_version) = parse_cli_args()?;
    if show_help {
        println!(
            "nikki-ctl {} (protocol {})\nUsage: nikki-ctl [--exclude-pid <PID>] [--version] [--help]",
            env!("CARGO_PKG_VERSION"),
            PROTOCOL_VERSION
        );
        return Ok(());
    }
    if show_version {
        println!("{}", env!("CARGO_PKG_VERSION"));
        return Ok(());
    }

    let uia = UiaEngine::start()?;
    let tabs = TabDiscoveryEngine::start()?;
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_time()
        .thread_name("nikki-ctl-rt")
        .build()?;

    let state = Arc::new(SidecarState {
        uia,
        tabs,
        exclude_pids,
        cancel_gen: AtomicU64::new(0),
        active_cancels: Mutex::new(Vec::new()),
        shutting_down: AtomicBool::new(false),
        stdout_lock: Mutex::new(()),
        operation_lock: Arc::new(tokio::sync::Mutex::new(())),
        last_observed_window: Mutex::new(None),
    });

    let stdin = io::stdin();
    let mut reader = stdin.lock();

    loop {
        let line = match read_bounded_line(&mut reader, MAX_LINE_BYTES) {
            Ok(None) => {
                // Parent closed stdin (EOF): clean shutdown & release any held inputs.
                let _ = state.release_and_cancel();
                break;
            }
            Ok(Some(Err(bytes))) => {
                state.write_response(&ResponseEnvelope::err(
                    None,
                    "request_too_large",
                    format!("Request line ({bytes} bytes) exceeds {MAX_LINE_BYTES} bytes."),
                ));
                continue;
            }
            Ok(Some(Ok(text))) => text,
            Err(e) => {
                if e.kind() == io::ErrorKind::InvalidData {
                    state.write_response(&ResponseEnvelope::err(
                        None,
                        "invalid_utf8",
                        "Request line must be valid UTF-8.",
                    ));
                    continue;
                }
                eprintln!("nikki-ctl stdin read error: {e}");
                break;
            }
        };
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let req = match parse_request_line(line) {
            Ok(r) => r,
            Err(err) => {
                state.write_response(&ResponseEnvelope::err(err.id, err.code, err.message));
                continue;
            }
        };

        match req.op {
            Operation::Ping => {
                let (held_keys, held_buttons) = held_inputs_count();
                state.write_response(&ResponseEnvelope::ok(
                    req.id,
                    json!({
                        "pong": true,
                        "version": env!("CARGO_PKG_VERSION"),
                        "protocol_version": PROTOCOL_VERSION,
                        "held_keys": held_keys,
                        "held_buttons": held_buttons,
                    }),
                ));
            }
            Operation::StopReleaseInputs => {
                let res = state.release_and_cancel();
                state.write_response(&ResponseEnvelope::ok(req.id, res));
            }
            Operation::Shutdown => {
                state.shutting_down.store(true, Ordering::Release);
                let _ = state.release_and_cancel();
                state.write_response(&ResponseEnvelope::ok(
                    req.id,
                    json!({ "shutting_down": true }),
                ));
                break;
            }
            _ => {
                let state_bg = Arc::clone(&state);
                let start_gen = state.cancel_gen.load(Ordering::Acquire);
                runtime.spawn(async move {
                    let resp = execute_uia_op(Arc::clone(&state_bg), req, start_gen).await;
                    if !state_bg.shutting_down.load(Ordering::Acquire) {
                        state_bg.write_response(&resp);
                    }
                });
            }
        }
    }

    runtime.shutdown_timeout(Duration::from_millis(500));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn timeout_returns_structured_error() {
        let rt = tokio::runtime::Builder::new_current_thread()
            .enable_time()
            .build()
            .unwrap();
        let res = rt.block_on(async {
            tokio::time::timeout(
                Duration::from_millis(50),
                tokio::time::sleep(Duration::from_millis(500)),
            )
            .await
        });
        assert!(res.is_err());
    }

    #[test]
    fn emergency_release_handles_idle_state_safely() {
        let (k, b) = emergency_release_all_inputs();
        assert_eq!((k, b), (0, 0));
    }

    #[test]
    fn cancel_generation_increments_on_stop() {
        let generation = AtomicU64::new(0);
        assert_eq!(generation.fetch_add(1, Ordering::AcqRel) + 1, 1);
        assert_eq!(generation.fetch_add(1, Ordering::AcqRel) + 1, 2);
    }

    #[test]
    fn cancel_flag_flips_on_stop_and_pre_cancelled_gen() {
        let cancel_gen = AtomicU64::new(0);
        let active_cancels: Mutex<Vec<Weak<AtomicBool>>> = Mutex::new(Vec::new());
        let flag = Arc::new(AtomicBool::new(false));
        active_cancels.lock().unwrap().push(Arc::downgrade(&flag));
        assert!(!flag.load(Ordering::Acquire));

        let _ = cancel_gen.fetch_add(1, Ordering::AcqRel);
        for weak in active_cancels.lock().unwrap().drain(..) {
            if let Some(f) = weak.upgrade() {
                f.store(true, Ordering::Release);
            }
        }
        assert!(flag.load(Ordering::Acquire));
    }

    #[test]
    fn map_op_error_maps_all_structured_codes() {
        let r1 = map_op_error("1".into(), "no_foreground_window:No active window.".into());
        assert_eq!(r1.error.unwrap().code, "no_foreground_window");

        let r2 = map_op_error("2".into(), "blocked_window:blocked_private_window".into());
        let e2 = r2.error.unwrap();
        assert_eq!(e2.code, "blocked_window");
        assert!(e2.message.contains("blocked_private_window"));

        let r3 = map_op_error("3".into(), "not_a_browser:not browser".into());
        assert_eq!(r3.error.unwrap().code, "not_a_browser");

        let r4 = map_op_error("4".into(), "tab_not_found:missing".into());
        assert_eq!(r4.error.unwrap().code, "tab_not_found");

        let r5 = map_op_error("5".into(), "stale_target:moved".into());
        assert_eq!(r5.error.unwrap().code, "stale_target");

        let r6 = map_op_error("6".into(), "protected_field:refused".into());
        assert_eq!(r6.error.unwrap().code, "protected_field");

        let r7 = map_op_error("7".into(), "target_not_cached:missing".into());
        assert_eq!(r7.error.unwrap().code, "target_not_cached");

        let r8 = map_op_error("8".into(), "cv_error:gdi failed".into());
        assert_eq!(r8.error.unwrap().code, "cv_error");

        let r9 = map_op_error("9".into(), "target_not_found:gone".into());
        assert_eq!(r9.error.unwrap().code, "target_not_found");

        let r10 = map_op_error("10".into(), "unexpected failure".into());
        assert_eq!(r10.error.unwrap().code, "uia_error");

        let r11 = map_op_error("11".into(), "pattern_unavailable:ValuePattern missing".into());
        assert_eq!(r11.error.unwrap().code, "pattern_unavailable");
    }

    #[test]
    fn format_verified_pattern_result_never_leaks_and_refuses_fallback() {
        let ok = format_verified_pattern_result(
            nikki_uia::UiaActionResult {
                used_pattern: true,
                message: "echoed SECRET-123".into(),
                center: Some((40, 80)),
            },
            Some("Set value on element via UIA ValuePattern."),
            "UIA ValuePattern is unavailable on this element.",
        )
        .unwrap();
        let ok_str = serde_json::to_string(&ok).unwrap();
        assert_eq!(ok["used_pattern"], true);
        assert_eq!(ok["verified"], true);
        assert_eq!(ok["center"], json!([40, 80]));
        assert!(!ok_str.contains("SECRET-123"));

        let err = format_verified_pattern_result(
            nikki_uia::UiaActionResult {
                used_pattern: false,
                message: "Focused e1 (ValuePattern unavailable; secret-999)".into(),
                center: Some((40, 80)),
            },
            Some("Set value on element via UIA ValuePattern."),
            "UIA ValuePattern is unavailable on this element.",
        )
        .unwrap_err();
        let msg = format!("{err}");
        assert!(msg.starts_with("pattern_unavailable:"));
        assert!(!msg.contains("secret-999"));
    }

    #[test]
    fn ensure_browser_window_rejects_non_browsers() {
        let notepad = WindowInfo {
            hwnd: 1,
            title: "Notes".into(),
            process_name: "notepad.exe".into(),
            ..Default::default()
        };
        assert!(ensure_browser_window(&notepad).is_err());

        let webview = WindowInfo {
            hwnd: 2,
            title: "App".into(),
            process_name: "msedgewebview2.exe".into(),
            ..Default::default()
        };
        assert!(ensure_browser_window(&webview).is_err());

        let chrome = WindowInfo {
            hwnd: 3,
            title: "Docs - Google Chrome".into(),
            process_name: "chrome.exe".into(),
            ..Default::default()
        };
        assert!(ensure_browser_window(&chrome).is_ok());

        // "obsidian.exe" contains substring "dia" and must NOT be treated as a browser.
        let obsidian = WindowInfo {
            hwnd: 4,
            title: "Notes - Obsidian".into(),
            process_name: "obsidian.exe".into(),
            ..Default::default()
        };
        assert!(ensure_browser_window(&obsidian).is_err());
    }

    #[test]
    fn screenshot_guard_fails_closed_on_error_or_secret_pre_and_post() {
        assert!(evaluate_screenshot_guard(true, Ok(false), Some(Ok(false))).is_ok());
        assert!(evaluate_screenshot_guard(false, Ok(false), None).is_err());
        assert!(evaluate_screenshot_guard(true, Ok(true), None).is_err());
        assert!(evaluate_screenshot_guard(true, Err("com_err"), None).is_err());
        assert!(evaluate_screenshot_guard(true, Ok(false), Some(Ok(true))).is_err());
        assert!(evaluate_screenshot_guard(true, Ok(false), Some(Err("com_err"))).is_err());
    }

    #[test]
    fn verify_verdict_guard_blocks_secret_token_morphs_and_names() {
        for secret in ["Enter OTP", "Card CVV", "PIN code", "API Token", "SSN", "IBAN", "Credit Card Number"] {
            let morphed = TargetVerification::StaleTarget {
                reason: format!("target label changed from 'Search' to '{secret}'"),
            };
            assert_eq!(
                guard_verify_verdict("Search", morphed),
                TargetVerification::ProtectedField { name: String::new() },
                "should block morph to {secret}"
            );
            assert_eq!(
                guard_verify_verdict(secret, TargetVerification::Matched { center: (10, 20) }),
                TargetVerification::ProtectedField { name: String::new() },
                "should block matched secret name {secret}"
            );
        }
        let safe_stale = TargetVerification::StaleTarget {
            reason: "target label changed from 'Save' to 'Delete' (destructive label!)".into(),
        };
        assert!(matches!(
            guard_verify_verdict("Save", safe_stale),
            TargetVerification::StaleTarget { .. }
        ));
        assert!(require_observed_window(None)
            .unwrap_err()
            .to_string()
            .starts_with("target_not_cached:"));
        assert_eq!(require_observed_window(Some((12, Some(34)))).unwrap(), (12, Some(34)));
    }

    #[test]
    fn cv_guard_aborts_on_cancel_focus_switch_pid_change_or_blocked() {
        assert_eq!(
            evaluate_cv_guard(false, true, 10, 10, Some(50), 50, None),
            window_capture::TransitionGuard::Continue
        );
        assert_eq!(
            evaluate_cv_guard(true, true, 10, 10, Some(50), 50, None),
            window_capture::TransitionGuard::Cancelled
        );
        assert_eq!(
            evaluate_cv_guard(false, true, 99, 10, Some(50), 50, None),
            window_capture::TransitionGuard::WindowSwitched
        );
        assert_eq!(
            evaluate_cv_guard(false, true, 10, 10, Some(51), 50, None),
            window_capture::TransitionGuard::BlockedOrChanged
        );
        assert_eq!(
            evaluate_cv_guard(false, true, 10, 10, Some(50), 50, Some("blocked_private_window")),
            window_capture::TransitionGuard::BlockedOrChanged
        );
        assert_eq!(
            evaluate_cv_guard(false, false, 10, 10, Some(50), 50, None),
            window_capture::TransitionGuard::BlockedOrChanged
        );
    }

    #[test]
    fn is_valid_window_rejects_null_and_non_windows() {
        assert!(!is_valid_window(0));
    }

    #[test]
    fn read_bounded_line_rejects_oversized_lines_without_unbounded_alloc() {
        let mut cursor = io::Cursor::new(b"hello world\nshort\n".to_vec());
        let first = read_bounded_line(&mut cursor, 8).unwrap().unwrap();
        assert!(first.is_err());
        let second = read_bounded_line(&mut cursor, 8).unwrap().unwrap().unwrap();
        assert_eq!(second, "short\n");
        assert!(read_bounded_line(&mut cursor, 8).unwrap().is_none());
    }

    #[test]
    fn hidden_clipboard_owner_allows_benign_helpers_and_blocks_sensitive_or_unverifiable() {
        let excl = HashSet::new();
        let notepad_helper = WindowInfo {
            hwnd: 200,
            title: String::new(),
            process_name: "Notepad.exe".into(),
            class_name: "CLIPBRDWNDCLASS".into(),
            ..Default::default()
        };
        let notepad_main = WindowInfo {
            hwnd: 201,
            title: "notes.txt - Notepad".into(),
            process_name: "Notepad.exe".into(),
            class_name: "Notepad".into(),
            is_minimized: true,
            ..Default::default()
        };
        assert!(evaluate_hidden_clipboard_owner(
            &notepad_helper,
            Some(500),
            &[(&notepad_main, Some(500))],
            &excl,
        ).is_ok());

        // Password manager hidden helper must still be blocked.
        let vault_helper = WindowInfo {
            hwnd: 300,
            title: String::new(),
            process_name: "1password.exe".into(),
            class_name: "CLIPBRDWNDCLASS".into(),
            ..Default::default()
        };
        assert!(evaluate_hidden_clipboard_owner(&vault_helper, Some(600), &[], &excl).is_err());

        // Browser hidden helper with NO visible windows fails closed (cannot check private mode).
        let chrome_helper = WindowInfo {
            hwnd: 400,
            title: String::new(),
            process_name: "chrome.exe".into(),
            class_name: "Chrome_MessageWindow".into(),
            ..Default::default()
        };
        assert_eq!(
            evaluate_hidden_clipboard_owner(&chrome_helper, Some(700), &[], &excl),
            Err("blocked_private_window"),
        );

        // Browser hidden helper with an InPrivate/Incognito window on same PID fails closed.
        let chrome_private = WindowInfo {
            hwnd: 401,
            title: "Bank - Incognito - Google Chrome".into(),
            process_name: "chrome.exe".into(),
            class_name: "Chrome_WidgetWin_1".into(),
            ..Default::default()
        };
        assert_eq!(
            evaluate_hidden_clipboard_owner(
                &chrome_helper,
                Some(700),
                &[(&chrome_private, Some(700))],
                &excl,
            ),
            Err("blocked_private_window"),
        );

        // Browser hidden helper with only a normal visible window is allowed.
        let chrome_normal = WindowInfo {
            hwnd: 402,
            title: "Docs - Google Chrome".into(),
            process_name: "chrome.exe".into(),
            class_name: "Chrome_WidgetWin_1".into(),
            ..Default::default()
        };
        assert!(evaluate_hidden_clipboard_owner(
            &chrome_helper,
            Some(700),
            &[(&chrome_normal, Some(700))],
            &excl,
        ).is_ok());

        // Benign helper with missing PID fails closed.
        assert!(evaluate_hidden_clipboard_owner(&notepad_helper, None, &[], &excl).is_err());
    }
}

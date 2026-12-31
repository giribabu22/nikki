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

mod act;
mod native_actions;
mod ocr;
mod window_capture;
mod protocol;
mod system_state;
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

const LOCK_WAIT_MS: u64 = 5_000;

fn now_epoch_ms() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis().min(u64::MAX as u128) as u64)
        .unwrap_or(0)
}

struct InFlightGuard {
    state: Arc<SidecarState>,
}

impl InFlightGuard {
    fn enter(state: Arc<SidecarState>, op_name: &str) -> Self {
        state
            .in_flight_started_ms
            .store(now_epoch_ms(), Ordering::Release);
        *state.in_flight_op.lock().unwrap_or_else(|e| e.into_inner()) = op_name.to_string();
        Self { state }
    }
}

impl Drop for InFlightGuard {
    fn drop(&mut self) {
        self.state.in_flight_started_ms.store(0, Ordering::Release);
        self.state
            .in_flight_op
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .clear();
    }
}

fn operation_name(op: &Operation) -> &'static str {
    match op {
        Operation::Ping => "ping",
        Operation::Observe { .. } => "observe",
        Operation::ObserveAndCapture { .. } => "observe_and_capture",
        Operation::ListWindows { .. } => "list_windows",
        Operation::QueryControls { .. } => "query_controls",
        Operation::QueryFocused => "query_focused",
        Operation::ElementFromPoint { .. } => "element_from_point",
        Operation::ListBrowserTabs { .. } => "list_browser_tabs",
        Operation::ActivateBrowserTab { .. } => "activate_browser_tab",
        Operation::VerifyTarget { .. } => "verify_target",
        Operation::InvokeControl { .. } => "invoke_control",
        Operation::SetValue { .. } => "set_value",
        Operation::Toggle { .. } => "toggle",
        Operation::Select { .. } => "select",
        Operation::Expand { .. } => "expand",
        Operation::Focus { .. } => "focus",
        Operation::Scroll { .. } => "scroll",
        Operation::CvWaitTransition { .. } => "cv_wait_transition",
        Operation::NativeAction(_) => "native_action",
        Operation::Watched(_) => "watched_native_action",
        Operation::Scene(_) => "scene",
        Operation::FindControl(_) => "find_control",
        Operation::Act(_) => "act",
        Operation::Pointer { .. } => "pointer",
        Operation::FindBrowser { .. } => "find_browser",
        Operation::ReadPage { .. } => "read_page",
        Operation::PageInput { .. } => "page_input",
        Operation::GridInfo { .. } => "grid_info",
        Operation::GridCell { .. } => "grid_cell",
        Operation::WindowPatternState { .. } => "window_pattern_state",
        Operation::WindowPatternAction { .. } => "window_pattern_action",
        Operation::ReadTextSelection { .. } => "read_text_selection",
        Operation::ClipboardFormats => "clipboard_formats",
        Operation::ClipboardReadFiles { .. } => "clipboard_read_files",
        Operation::ClipboardWriteFiles { .. } => "clipboard_write_files",
        Operation::StopReleaseInputs => "stop_release_inputs",
        Operation::Shutdown => "shutdown",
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
    in_flight_started_ms: AtomicU64,
    in_flight_op: Mutex<String>,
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
        ("control_not_found:", "control_not_found"),
        ("control_disabled:", "control_disabled"),
        ("control_covered:", "control_covered"),
        ("pattern_unavailable:", "pattern_unavailable"),
        ("cv_error:", "cv_error"),
        ("cancelled:", "cancelled"),
        ("failsafe:", "failsafe"),
        ("uipi_blocked:", "uipi_blocked"),
        ("ocr_error:", "ocr_error"),
        ("capture_failed:", "capture_failed"),
        ("invalid_args:", "invalid_args"),
        ("not_supported:", "not_supported"),
        ("busy:", "busy"),
        ("response_too_large:", "response_too_large"),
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

async fn reads_back(
    state: &SidecarState,
    element_id: &str,
    with_text: bool,
    reached: impl Fn(&nikki_uia::UiLive) -> bool,
) -> bool {
    for _ in 0..8 {
        if let Ok(Some(live)) = state.uia.live(element_id, with_text).await
            && reached(&live)
        {
            return true;
        }
        tokio::time::sleep(Duration::from_millis(70)).await;
    }
    false
}

fn format_verified_pattern_result(
    verified: bool,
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
        "verified": verified,
        "message": message,
        "center": action_res.center.map(|(x, y)| [x, y]),
    }))
}

async fn bring_forward(hwnd: isize, pid: u32) -> Result<(), anyhow::Error> {
    if foreground_hwnd() == hwnd {
        return Ok(());
    }
    if !is_valid_window(hwnd) || hwnd_pid(hwnd) != Some(pid) {
        return Err(anyhow::anyhow!("stale_target:Window identity changed."));
    }
    let focused = tokio::task::spawn_blocking(move || nikki_desktop::focus_window_by_hwnd(hwnd)).await?;
    for _ in 0..10 {
        if foreground_hwnd() == hwnd {
            tokio::time::sleep(Duration::from_millis(60)).await;
            return Ok(());
        }
        tokio::time::sleep(Duration::from_millis(40)).await;
    }
    focused?;
    Err(anyhow::anyhow!("stale_target:The window could not be brought to the front."))
}

#[cfg(windows)]
fn use_physical_pixels() {
    use windows::Win32::UI::HiDpi::{
        SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
    };
    if let Err(e) = unsafe { SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) } {
        eprintln!("nikki-ctl could not use physical pixels: {e}");
    }
}

#[cfg(not(windows))]
fn use_physical_pixels() {}

#[cfg(windows)]
fn is_owned_by(popup: isize, owner: isize) -> bool {
    popup != 0 && nikki_uia::root_owner(popup) == owner
}

#[cfg(not(windows))]
fn is_owned_by(_popup: isize, _owner: isize) -> bool {
    false
}

fn is_find_box(before: Option<&nikki_uia::UiNode>, now: &nikki_uia::UiNode, in_popup: bool) -> bool {
    if !matches!(now.role.to_ascii_lowercase().as_str(), "edit" | "combobox" | "combo box") || sanitize_node(now).is_protected {
        return false;
    }
    let label = format!("{} {}", now.name, now.automation_id).to_ascii_lowercase();
    let moved = before.is_some_and(|b| b.rect != now.rect || b.role != now.role);
    in_popup || moved || label.contains("find") || label.contains("search")
}

fn is_address_bar(node: &nikki_uia::UiNode, window: nikki_uia::Rect, page_top: Option<i32>) -> bool {
    if node.role != "edit" || sanitize_node(node).is_protected || node.rect.is_empty() {
        return false;
    }
    let limit = page_top.unwrap_or(window.top + (window.bottom - window.top) / 4);
    node.rect.top >= window.top && (node.rect.top + node.rect.bottom) / 2 <= limit
}

async fn ready_address_bar(state: &SidecarState, hwnd: isize, pid: u32) -> Result<(), anyhow::Error> {
    let mut steady = 0;
    for _ in 0..16 {
        tokio::time::sleep(Duration::from_millis(120)).await;
        let (fg, fg_pid) = resolve_target_window(state, 0).await?;
        if fg.hwnd != hwnd || fg_pid != Some(pid) {
            return Err(anyhow::anyhow!("stale_target:Foreground window does not match authorized target."));
        }
        let page_top = state.uia.read_page(hwnd, 1).await.ok().flatten().map(|p| p.rect.top);
        let focused = state.uia.query_focused().await?;
        steady = if focused.is_some_and(|n| is_address_bar(&n, fg.rect, page_top)) { steady + 1 } else { 0 };
        if steady >= 3 {
            return Ok(());
        }
    }
    Err(anyhow::anyhow!("pattern_unavailable:The address bar didn't take the keyboard, so nothing was typed."))
}

async fn opened_find_box(
    state: &SidecarState,
    hwnd: isize,
    pid: u32,
    before: Option<&nikki_uia::UiNode>,
) -> Result<isize, anyhow::Error> {
    for _ in 0..6 {
        let (fg, fg_pid) = resolve_target_window(state, 0).await?;
        let in_popup = fg.hwnd != hwnd;
        if fg_pid != Some(pid) || (in_popup && !is_owned_by(fg.hwnd, hwnd)) {
            return Err(anyhow::anyhow!("stale_target:Foreground window does not match authorized target."));
        }
        if let Some(node) = state.uia.query_focused().await?
            && is_find_box(before, &node, in_popup)
        {
            return Ok(fg.hwnd);
        }
        tokio::time::sleep(Duration::from_millis(120)).await;
    }
    Err(anyhow::anyhow!("pattern_unavailable:No find box opened, so nothing was typed."))
}

fn page_node(node: &nikki_uia::UiNode) -> Value {
    let mut out = serde_json::to_value(sanitize_node(node)).unwrap_or_default();
    if node.role == "link"
        && let Some(target) = node.value.as_deref().filter(|v| v.starts_with("http://") || v.starts_with("https://"))
        && let Some(map) = out.as_object_mut()
    {
        map.insert("href".into(), json!(target.chars().take(500).collect::<String>()));
    }
    out
}

fn shows_text(shown: Option<&str>, wanted: &str, choosing: bool) -> bool {
    let squash = |s: &str| s.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase();
    let (shown, wanted) = (squash(shown.unwrap_or_default()), squash(wanted));
    if choosing { !wanted.is_empty() && shown.starts_with(&wanted) } else { shown == wanted }
}

fn is_same_field(node: &nikki_uia::UiNode, role: &str, name: &str, rect: [i32; 4]) -> bool {
    if sanitize_node(node).is_protected {
        return false;
    }
    let (x, y) = ((node.rect.left + node.rect.right) / 2, (node.rect.top + node.rect.bottom) / 2);
    let inside = x >= rect[0] && x <= rect[2] && y >= rect[1] && y <= rect[3];
    inside || (node.role == role && !name.is_empty() && node.name == name)
}

fn is_main_browser_window(stem: &str, title: &str) -> bool {
    let brand = match stem {
        "msedge" => "edge",
        "chrome" | "opera" | "brave" | "vivaldi" | "firefox" | "chromium" => stem,
        _ => return !title.trim().is_empty(),
    };
    title
        .rsplit(['-', '\u{2013}', '\u{2014}'])
        .take(3)
        .any(|part| part.to_lowercase().contains(brand))
        && title.contains(['-', '\u{2013}', '\u{2014}'])
}

fn pick_browser<'a>(
    windows: &'a [WindowInfo],
    browser: &str,
    exclude_pids: &HashSet<u32>,
    pid_of: impl Fn(isize) -> Option<u32>,
    is_popup: impl Fn(isize) -> bool,
    is_automated: impl Fn(u32) -> bool,
) -> Option<(&'a WindowInfo, u32)> {
    let usable = |minimized: bool| {
        windows.iter().filter(move |w| w.is_minimized == minimized).find_map(|w| {
            let pid = pid_of(w.hwnd)?;
            let stem = process_stem(&w.process_name);
            let wanted = browser.is_empty() || stem == browser || (browser == "edge" && stem == "msedge");
            (wanted
                && is_browser_process_exact(&w.process_name)
                && is_main_browser_window(&stem, &w.title)
                && is_blocked_window(w, Some(pid), exclude_pids).is_none()
                && !is_popup(w.hwnd)
                && !is_automated(pid))
            .then_some((w, pid))
        })
    };
    usable(false).or_else(|| usable(true))
}

#[cfg(windows)]
fn is_popup(hwnd: isize) -> bool {
    use windows::Win32::UI::WindowsAndMessaging::{GetWindow, GW_OWNER};
    let handle = windows::Win32::Foundation::HWND(hwnd as *mut core::ffi::c_void);
    unsafe { GetWindow(handle, GW_OWNER) }.is_ok_and(|owner| !owner.0.is_null())
}

#[cfg(not(windows))]
fn is_popup(_hwnd: isize) -> bool {
    false
}

fn is_automation_command_line(command_line: &str) -> bool {
    let low = command_line.to_ascii_lowercase();
    ["--remote-debugging-p", "--enable-automation", ".browser_profile", "--headless"].iter().any(|flag| low.contains(flag))
}

#[cfg(windows)]
fn is_automated(pid: u32) -> bool {
    use windows::Wdk::System::Threading::{NtQueryInformationProcess, PROCESSINFOCLASS};
    use windows::Win32::Foundation::{CloseHandle, UNICODE_STRING};
    use windows::Win32::System::Threading::{OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION};

    const COMMAND_LINE_INFORMATION: PROCESSINFOCLASS = PROCESSINFOCLASS(60);
    let Ok(process) = (unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) }) else {
        return true;
    };
    let mut buffer = vec![0u64; 8_400];
    let bytes = (buffer.len() * 8) as u32;
    let mut used = 0u32;
    let status = unsafe {
        NtQueryInformationProcess(process, COMMAND_LINE_INFORMATION, buffer.as_mut_ptr().cast(), bytes, &mut used)
    };
    let _ = unsafe { CloseHandle(process) };
    if status.is_err() {
        return true;
    }
    let text = unsafe { &*buffer.as_ptr().cast::<UNICODE_STRING>() };
    if text.Buffer.is_null() {
        return true;
    }
    let units = unsafe { std::slice::from_raw_parts(text.Buffer.0, usize::from(text.Length) / 2) };
    is_automation_command_line(&String::from_utf16_lossy(units))
}

#[cfg(not(windows))]
fn is_automated(_pid: u32) -> bool {
    false
}

async fn ensure_keyboard_target(
    state: &SidecarState,
    hwnd: isize,
    pid: u32,
    attempts: u32,
) -> Result<(), anyhow::Error> {
    for attempt in 1..=attempts {
        let (fg, fg_pid) = resolve_target_window(state, 0).await?;
        let own_dialog = fg.hwnd != hwnd && act::own_dialog_in_front(hwnd, pid).is_some_and(|(front, _)| front == fg.hwnd);
        if (fg.hwnd != hwnd && !own_dialog) || fg_pid != Some(pid) {
            return Err(anyhow::anyhow!("stale_target:Foreground window does not match authorized target."));
        }
        match state.uia.query_focused().await? {
            Some(node) if !sanitize_node(&node).is_protected => return Ok(()),
            None if attempt < attempts => tokio::time::sleep(Duration::from_millis(120)).await,
            _ => break,
        }
    }
    Err(anyhow::anyhow!("protected_field:Focused control is protected or unavailable."))
}

async fn run_staged(
    state: &SidecarState,
    request: native_actions::NativeRequest,
    window: WindowInfo,
    start_gen: u64,
    mut operation_guard: tokio::sync::OwnedMutexGuard<()>,
) -> Result<Value, anyhow::Error> {
    let (hwnd, pid) = (request.hwnd, request.pid);
    let command = match &request.action {
        native_actions::NativeAction::Browser { command, .. } => {
            ensure_browser_window(&window)?;
            command.clone()
        }
        _ => "find".to_string(),
    };
    let cancel_flag = state.register_cancel_flag(start_gen);
    let _cancel_guard = CancelGuard { flag: cancel_flag.clone() };
    let list = || state.tabs.list_browser_tabs(hwnd, window.process_name.clone(), window.class_name.clone());
    let before = if native_actions::changes_tabs(&command) { list().await.ok() } else { None };

    bring_forward(hwnd, pid).await?;
    let focused_before = if command == "find" { state.uia.query_focused().await? } else { None };
    for (index, action) in native_actions::stages(&request.action).into_iter().enumerate() {
        let keyboard_hwnd = if command == "find" && index > 0 {
            opened_find_box(state, hwnd, pid, focused_before.as_ref()).await?
        } else if index > 0 {
            ready_address_bar(state, hwnd, pid).await?;
            hwnd
        } else {
            ensure_keyboard_target(state, hwnd, pid, 5).await?;
            hwnd
        };
        let step = native_actions::NativeRequest { hwnd: keyboard_hwnd, pid, activate: false, action };
        let flag = cancel_flag.clone();
        let (guard, sent) = tokio::task::spawn_blocking(move || {
            let sent = native_actions::execute(step, &flag);
            (operation_guard, sent)
        })
        .await?;
        operation_guard = guard;
        sent?;
        tokio::time::sleep(Duration::from_millis(150)).await;
    }

    let mut verified = false;
    if let Some(before) = before {
        for _ in 0..6 {
            if command == "close_tab" && !is_valid_window(hwnd) {
                verified = true;
            } else if let Ok(after) = list().await {
                verified = native_actions::tab_change_confirmed(&command, &before, &after);
            }
            if verified || cancel_flag.load(Ordering::Acquire) {
                break;
            }
            tokio::time::sleep(Duration::from_millis(150)).await;
        }
    }
    drop(operation_guard);
    Ok(json!({
        "hwnd": hwnd,
        "command": command,
        "sent": true,
        "verified": verified,
        "message": if verified { "Browser tabs changed as asked." } else { "Input sent; the result was not confirmed." },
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
        Operation::Act(_) | Operation::Watched(_) if !req.timeout_explicit => act::DEFAULT_ACT_TIMEOUT_MS,
        Operation::Scene(_) | Operation::FindControl(_) | Operation::ReadPage { .. } | Operation::ObserveAndCapture { .. } if !req.timeout_explicit => MAX_TIMEOUT_MS,
        Operation::NativeAction(native_req)
            if !req.timeout_explicit
                && matches!(
                    native_req.action,
                    native_actions::NativeAction::RunSteps { .. }
                        | native_actions::NativeAction::WaitWindowEvent { .. }
                        | native_actions::NativeAction::SystemKey { .. }
                        | native_actions::NativeAction::OcrWindow { .. }
                        | native_actions::NativeAction::FindTextOnWindow { .. }
                        | native_actions::NativeAction::Launch { .. }
                ) =>
        {
            MAX_TIMEOUT_MS
        }
        _ => req.timeout_ms,
    };
    let timeout = Duration::from_millis(effective_timeout_ms);

    let fut = async {
        // Read-only metadata ops do not touch the shared UIA element cache and
        // stay responsive even while another operation is blocked on a frozen app.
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
                return Ok::<Value, anyhow::Error>(json!({
                    "count": items.len(),
                    "windows": items,
                }));
            }
            Operation::ClipboardFormats => {
                let summary = tokio::task::spawn_blocking(nikki_desktop::clipboard_format_summary)
                    .await
                    .map_err(|e| anyhow::anyhow!("uia_error:clipboard format task failed: {e}"))?
                    .map_err(|e| anyhow::anyhow!("{e}"))?;
                return Ok::<Value, anyhow::Error>(serde_json::to_value(summary)?);
            }
            _ => {}
        }

        // Serialize observation and mutation because UIA element IDs share a cache.
        let lock_wait_ms = LOCK_WAIT_MS.min(effective_timeout_ms);
        let operation_guard = match tokio::time::timeout(
            Duration::from_millis(lock_wait_ms),
            state.operation_lock.clone().lock_owned(),
        )
        .await
        {
            Ok(guard) => guard,
            Err(_) => {
                let held_op = state
                    .in_flight_op
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .clone();
                let started = state.in_flight_started_ms.load(Ordering::Acquire);
                let elapsed = if started > 0 {
                    now_epoch_ms().saturating_sub(started)
                } else {
                    0
                };
                let label = if held_op.is_empty() { "unknown" } else { held_op.as_str() };
                return Err(anyhow::anyhow!(
                    "busy:Sidecar is busy with '{label}' ({elapsed}ms); retry or restart sidecar."
                ));
            }
        };
        let _in_flight = InFlightGuard::enter(Arc::clone(&state), operation_name(&req.op));
        if state.cancel_gen.load(Ordering::Acquire) != start_gen || state.shutting_down.load(Ordering::Acquire) {
            return Err(anyhow::anyhow!("cancelled:Operation cancelled before execution."));
        }
        let watched = matches!(req.op, Operation::Watched(_));
        match req.op {
            Operation::Scene(request) => act::scene(&state, request).await,
            Operation::FindControl(request) => act::find_control(&state, request).await,
            Operation::Act(request) => act::act(&state, request, start_gen, operation_guard).await,
            Operation::ListWindows { .. } | Operation::ClipboardFormats => {
                unreachable!("read-only metadata ops handled off operation_lock")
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
            Operation::ObserveAndCapture {
                hwnd,
                max_nodes,
                mode,
                out_dir,
                max_edge,
                quality,
                region,
            } => {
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
                let snap_hwnd = snap.window.hwnd;
                let snap_pid = hwnd_pid(snap_hwnd);
                if let Some(reason) = is_blocked_window(&snap.window, snap_pid, &state.exclude_pids) {
                    return Err(anyhow::anyhow!("blocked_window:{reason}"));
                }
                let pre_has_secret = state.uia.has_secret_control(snap_hwnd).await;
                if let Err(msg) = evaluate_screenshot_guard(true, pre_has_secret.map_err(|_| "uia_error"), None) {
                    return Err(anyhow::anyhow!("{msg}"));
                }
                let opts = window_capture::ScreenshotOptions {
                    mode,
                    out_dir,
                    max_edge,
                    quality,
                    region,
                };
                let (operation_guard, cap_res) = tokio::task::spawn_blocking(move || {
                    let guard = operation_guard;
                    let cap = window_capture::capture_with_options(snap_hwnd, &opts);
                    let monitors = native_actions::screen_info()
                        .get("monitors")
                        .cloned()
                        .unwrap_or_else(|| json!([]));
                    (guard, cap.map(|c| (c, monitors)))
                })
                .await?;
                let (mut capture, monitors) = cap_res?;
                let remove_orphan = |cap_val: &Value| {
                    if let Some(p) = cap_val.get("path").and_then(|v| v.as_str()) {
                        let _ = std::fs::remove_file(p);
                    }
                };
                let (after_win, after_pid) = match resolve_target_window(&state, snap_hwnd).await {
                    Ok(pair) => pair,
                    Err(err) => {
                        remove_orphan(&capture);
                        return Err(err);
                    }
                };
                if after_pid != snap_pid
                    || after_win.title != snap.window.title
                    || after_win.process_name != snap.window.process_name
                {
                    remove_orphan(&capture);
                    return Err(anyhow::anyhow!("stale_target:Window changed during observation."));
                }
                let post_has_secret = state.uia.has_secret_control(snap_hwnd).await;
                if let Err(msg) = evaluate_screenshot_guard(
                    true,
                    Ok(false),
                    Some(post_has_secret.map_err(|_| "uia_error")),
                ) {
                    remove_orphan(&capture);
                    return Err(anyhow::anyhow!("{msg}"));
                }
                if let Some(obj) = capture.as_object_mut() {
                    obj.insert("guard_mode".to_string(), json!("unbounded_secret_scan"));
                }
                state.set_last_observed_window(Some((snap_hwnd, snap_pid)));
                let safe = sanitize_snapshot(&snap, snap_pid, max_nodes);
                let mut out = serde_json::to_value(safe)?;
                if let Some(obj) = out.as_object_mut() {
                    obj.insert("screenshot".to_string(), capture);
                    obj.insert("monitors".to_string(), monitors);
                }
                drop(operation_guard);
                Ok(out)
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
            Operation::ElementFromPoint { x, y, expected_hwnd } => {
                let hit = state.uia.element_from_point(x, y).await?;
                let Some(hit) = hit else {
                    return Ok(json!({ "found": false, "point": [x, y] }));
                };
                if let Some(exp) = expected_hwnd
                    && hit.hwnd != exp
                {
                    return Err(anyhow::anyhow!("stale_target:The requested window isn't under that point."));
                }
                let hit_pid = hwnd_pid(hit.hwnd);
                let win_info = {
                    #[cfg(windows)]
                    {
                        nikki_uia::window_info_from_hwnd(hit.hwnd, foreground_hwnd() == hit.hwnd)
                    }
                    #[cfg(not(windows))]
                    {
                        nikki_uia::WindowInfo::default()
                    }
                };
                if let Some(reason) = is_blocked_window(&win_info, hit_pid, &state.exclude_pids) {
                    return Err(anyhow::anyhow!("blocked_window:{reason}"));
                }
                Ok(json!({
                    "found": true,
                    "hwnd": hit.hwnd,
                    "pid": hit_pid,
                    "control_type": hit.control_type,
                    "role": hit.role,
                    "runtime_id": hit.runtime_id,
                    "rect": [hit.rect.left, hit.rect.top, hit.rect.right, hit.rect.bottom],
                    "is_enabled": hit.is_enabled,
                    "is_protected": hit.is_protected,
                    "point": [x, y],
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
                let landed = action_res.used_pattern
                    && reads_back(&state, &element_id, true, |l| l.text.as_deref().is_some_and(|t| nikki_uia::same_text(t, &value))).await;
                format_verified_pattern_result(
                    landed,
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
                let before = state.uia.live(&element_id, false).await?.and_then(|l| l.node.state);
                let action_res = state.uia.toggle(&element_id).await?;
                let landed = action_res.used_pattern
                    && reads_back(&state, &element_id, false, |l| l.node.state.is_some() && l.node.state != before).await;
                format_verified_pattern_result(
                    landed,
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
                let landed = action_res.used_pattern
                    && reads_back(&state, &element_id, false, |l| matches!(l.node.state.as_deref(), Some("selected" | "on"))).await;
                format_verified_pattern_result(
                    landed,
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
                let wanted = if expand { "expanded" } else { "collapsed" };
                let landed = action_res.used_pattern
                    && reads_back(&state, &element_id, false, |l| l.node.state.as_deref() == Some(wanted)).await;
                format_verified_pattern_result(
                    landed,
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
                let mut landed = false;
                for _ in 0..6 {
                    landed = action_res.used_pattern && state.uia.holds_focus(&element_id).await.unwrap_or(false);
                    if landed || !action_res.used_pattern {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(60)).await;
                }
                format_verified_pattern_result(
                    landed,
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
                let before = state.uia.live(&element_id, false).await?.and_then(|l| l.scrolled);
                let action_res = state.uia.scroll(&element_id, dir).await?;
                let landed = action_res.used_pattern
                    && reads_back(&state, &element_id, false, |l| l.scrolled.is_some() && l.scrolled != before).await;
                format_verified_pattern_result(
                    landed,
                    action_res,
                    Some(&format!("Scrolled element {direction} via UIA ScrollPattern.")),
                    "UIA ScrollPattern is unavailable on this element.",
                )
            }
            Operation::GridInfo { element_id } => {
                verify_observed_window(&state).await?;
                let info = state.uia.grid_info(&element_id).await?;
                Ok(serde_json::to_value(info)?)
            }
            Operation::GridCell { element_id, row, column } => {
                verify_observed_window(&state).await?;
                let cell = state.uia.grid_cell(&element_id, row, column).await?;
                Ok(serde_json::to_value(cell)?)
            }
            Operation::WindowPatternState { element_id } => {
                verify_observed_window(&state).await?;
                let win_state = state.uia.window_state(&element_id).await?;
                Ok(serde_json::to_value(win_state)?)
            }
            Operation::WindowPatternAction { element_id, action } => {
                verify_observed_window(&state).await?;
                let res = state.uia.window_action(&element_id, action).await?;
                Ok(json!({
                    "used_pattern": res.used_pattern,
                    "message": sanitize_invoke_message(&res.message),
                    "center": res.center.map(|(x, y)| [x, y]),
                }))
            }
            Operation::ReadTextSelection { element_id, max_chars } => {
                verify_observed_window(&state).await?;
                let snap = state.uia.read_text_selection(&element_id, max_chars).await?;
                Ok(serde_json::to_value(snap)?)
            }
            Operation::ClipboardReadFiles { max_files } => {
                if let Some(owner) = nikki_desktop::clipboard_owner_root_hwnd() {
                    resolve_clipboard_owner_window(&state, owner).await?;
                }
                let paths = tokio::task::spawn_blocking(move || {
                    nikki_desktop::clipboard_read_files(max_files)
                })
                .await
                .map_err(|e| anyhow::anyhow!("uia_error:clipboard read_files task failed: {e}"))?
                .map_err(|e| anyhow::anyhow!("{e}"))?;
                Ok(json!({
                    "count": paths.len(),
                    "paths": paths,
                }))
            }
            Operation::ClipboardWriteFiles { paths } => {
                let _ = resolve_target_window(&state, 0).await?;
                let count = paths.len();
                tokio::task::spawn_blocking(move || nikki_desktop::clipboard_write_files(&paths))
                    .await
                    .map_err(|e| anyhow::anyhow!("uia_error:clipboard write_files task failed: {e}"))?
                    .map_err(|e| anyhow::anyhow!("{e}"))?;
                Ok(json!({
                    "written": count,
                }))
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
            Operation::FindBrowser { browser } => {
                let wins = state.uia.list_windows().await?;
                let (window, pid) = pick_browser(&wins, &browser, &state.exclude_pids, hwnd_pid, is_popup, is_automated)
                    .ok_or_else(|| anyhow::anyhow!("target_not_found:No browser window is open."))?;
                Ok(json!({ "window": sanitize_window(window, Some(pid)) }))
            }
            Operation::ReadPage { hwnd, max_nodes } => {
                state.set_last_observed_window(None);
                let (target_info, target_pid) = resolve_target_window(&state, hwnd).await?;
                ensure_browser_window(&target_info)?;
                let has_secret = state.uia.has_secret_control(target_info.hwnd).await;
                if !matches!(has_secret, Ok(false)) {
                    return Err(anyhow::anyhow!(
                        "protected_field:Browser page contains or may contain a protected credential field."
                    ));
                }
                let _ = state
                    .tabs
                    .list_browser_tabs(target_info.hwnd, target_info.process_name.clone(), target_info.class_name.clone())
                    .await;
                let page = state
                    .uia
                    .read_page(target_info.hwnd, max_nodes)
                    .await?
                    .ok_or_else(|| anyhow::anyhow!("pattern_unavailable:The browser shows no readable page."))?;
                if protocol::is_sensitive_tab_title(&page.title) {
                    return Err(anyhow::anyhow!("blocked_window:blocked_private_window"));
                }
                state.set_last_observed_window(Some((target_info.hwnd, target_pid)));
                let raw_url = page.url.split(&['?', '#'][..]).next().unwrap_or("");
                let url: String = raw_url.chars().take(2_000).collect();
                Ok(json!({
                    "window": sanitize_window(&target_info, target_pid),
                    "url": url,
                    "title": page.title.chars().take(200).collect::<String>(),
                    "rect": [page.rect.left, page.rect.top, page.rect.right, page.rect.bottom],
                    "nodes": page.nodes.iter().map(page_node).collect::<Vec<_>>(),
                    "truncated": page.truncated,
                }))
            }
            Operation::PageInput { element_id, event, text, submit, expected_role, expected_name, expected_rect } => {
                verify_observed_window(&state).await?;
                let (hwnd, pid) = require_observed_window(state.get_last_observed_window())?;
                let pid = pid.ok_or_else(|| anyhow::anyhow!("blocked_window:unverified_window"))?;
                bring_forward(hwnd, pid).await?;
                verify_target_before_action(&state, &element_id, Some(&expected_role), Some(&expected_name), Some(expected_rect)).await?;
                let center = match state
                    .uia
                    .verify_target(&element_id, &expected_role, &expected_name, array_to_rect(expected_rect))
                    .await?
                {
                    TargetVerification::Matched { center } => center,
                    _ => return Err(anyhow::anyhow!("stale_target:The control moved.")),
                };
                let cancel_flag = state.register_cancel_flag(start_gen);
                let _cancel_guard = CancelGuard { flag: cancel_flag.clone() };
                let (x, y) = center;
                let pointer = match event.as_str() {
                    "hover" => native_actions::NativeAction::Move {
                        x,
                        y,
                        modifiers: Vec::new(),
                        relative: false,
                    },
                    "right_click" => native_actions::NativeAction::Click {
                        x,
                        y,
                        button: "right".into(),
                        clicks: 1,
                        modifiers: Vec::new(),
                        restore_cursor: true,
                    },
                    "double_click" => native_actions::NativeAction::Click {
                        x,
                        y,
                        button: "left".into(),
                        clicks: 2,
                        modifiers: Vec::new(),
                        restore_cursor: true,
                    },
                    _ => native_actions::NativeAction::Click {
                        x,
                        y,
                        button: "left".into(),
                        clicks: 1,
                        modifiers: Vec::new(),
                        restore_cursor: true,
                    },
                };
                let mut steps = vec![pointer];
                let types = matches!(event.as_str(), "type" | "choose");
                if event == "type" {
                    steps.push(native_actions::NativeAction::Hotkey { keys: "ctrl+a".into() });
                    if text.is_empty() {
                        steps.push(native_actions::NativeAction::Hotkey { keys: "backspace".into() });
                    }
                }
                if !text.is_empty() {
                    steps.push(native_actions::NativeAction::Type { text: text.clone(), press_enter: false, delay_ms: None });
                }
                let mut operation_guard = operation_guard;
                for (index, action) in steps.into_iter().enumerate() {
                    if index > 0 {
                        let node = state.uia.query_focused().await?;
                        if !node.as_ref().is_some_and(|n| is_same_field(n, &expected_role, &expected_name, expected_rect)) {
                            return Err(anyhow::anyhow!("stale_target:The field didn't take the keyboard, so nothing was typed."));
                        }
                    }
                    let step = native_actions::NativeRequest { hwnd, pid, activate: false, action };
                    let flag = cancel_flag.clone();
                    let (guard, sent) = tokio::task::spawn_blocking(move || {
                        let sent = native_actions::execute(step, &flag);
                        (operation_guard, sent)
                    })
                    .await?;
                    operation_guard = guard;
                    sent?;
                    tokio::time::sleep(Duration::from_millis(120)).await;
                }
                let verified = if types {
                    let mut shown = false;
                    for _ in 0..8 {
                        shown = state.uia.query_focused().await?.is_some_and(|n| {
                            is_same_field(&n, &expected_role, &expected_name, expected_rect) && shows_text(n.value.as_deref(), &text, event == "choose")
                        });
                        if shown {
                            break;
                        }
                        tokio::time::sleep(Duration::from_millis(120)).await;
                    }
                    Some(shown)
                } else {
                    None
                };
                if submit && verified == Some(true) {
                    let step = native_actions::NativeRequest { hwnd, pid, activate: false, action: native_actions::NativeAction::Hotkey { keys: "enter".into() } };
                    let flag = cancel_flag.clone();
                    tokio::task::spawn_blocking(move || native_actions::execute(step, &flag)).await??;
                }
                drop(operation_guard);
                Ok(json!({ "sent": true, "verified": verified, "submitted": submit && verified == Some(true), "center": [x, y] }))
            }
            Operation::NativeAction(mut request) | Operation::Watched(mut request) => {
                let needs_target = native_actions::action_requires_target_window(&request.action);
                let has_target = request.hwnd > 0;
                let mut post_check_window: Option<(isize, Option<u32>, String, String)> = None;
                if needs_target || has_target {
                    let (window, pid) = resolve_target_window(&state, request.hwnd).await?;
                    if pid != Some(request.pid) || window.hwnd != request.hwnd {
                        return Err(anyhow::anyhow!("stale_target:Window identity changed."));
                    }
                    if !native_actions::stages(&request.action).is_empty() {
                        return run_staged(&state, request, window, start_gen, operation_guard).await;
                    }
                    post_check_window = Some((window.hwnd, pid, window.title, window.process_name));
                }
                if native_actions::is_input(&request.action)
                    && let Some((front, front_pid)) = act::own_dialog_in_front(request.hwnd, request.pid)
                {
                    let (dialog, _) = resolve_target_window(&state, front).await?;
                    request.hwnd = dialog.hwnd;
                    request.pid = front_pid;
                }
                if request.activate && native_actions::action_requires_foreground(&request.action) {
                    bring_forward(request.hwnd, request.pid).await?;
                }
                let evidence = if watched { act::begin_evidence(&state, &request).await } else { None };
                let watched_action = evidence.is_some().then(|| request.action.clone());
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
                let is_visual_capture = matches!(
                    request.action,
                    native_actions::NativeAction::Screenshot { .. }
                        | native_actions::NativeAction::OcrWindow { .. }
                        | native_actions::NativeAction::FindTextOnWindow { .. }
                );
                let mut screenshot_guard_mode: Option<&'static str> = None;
                if is_visual_capture {
                    // Routed through the persistent nikki-uia COM worker using a single
                    // combined FindAllBuildCache(IsPassword=true OR ControlType=Edit) scan.
                    // Always fails closed on COM error, password field, secret token, or cap hit.
                    screenshot_guard_mode = Some("unbounded_secret_scan");
                    let pre_has_secret = state.uia.has_secret_control(request.hwnd).await;
                    if let Err(msg) = evaluate_screenshot_guard(
                        true,
                        pre_has_secret.map_err(|_| "uia_error"),
                        None,
                    ) {
                        return Err(anyhow::anyhow!("{msg}"));
                    }
                }
                let paste_secret_verified = native_actions::action_uses_paste_text(&request.action);
                if paste_secret_verified {
                    let pre_has_secret = state.uia.has_secret_control(request.hwnd).await;
                    match pre_has_secret {
                        Ok(false) => {}
                        Ok(true) => {
                            return Err(anyhow::anyhow!(
                                "protected_field:Detected password or secret control before paste."
                            ));
                        }
                        Err(_) => {
                            return Err(anyhow::anyhow!(
                                "protected_field:Unable to verify window is free of password or secret controls."
                            ));
                        }
                    }
                }
                if matches!(
                    request.action,
                    native_actions::NativeAction::Type { .. }
                        | native_actions::NativeAction::Hotkey { .. }
                        | native_actions::NativeAction::PasteText { .. }
                ) {
                    ensure_keyboard_target(&state, request.hwnd, request.pid, 1).await?;
                }
                let type_verify_text = match &request.action {
                    native_actions::NativeAction::Type { text, press_enter: false, .. } if !text.is_empty() => {
                        Some(text.clone())
                    }
                    _ => None,
                };
                let cancel_flag = state.register_cancel_flag(start_gen);
                let _cancel_guard = CancelGuard { flag: cancel_flag.clone() };
                let target_hwnd = request.hwnd;
                let is_screenshot = is_visual_capture;
                let private_result = is_screenshot || matches!(request.action, native_actions::NativeAction::ClipboardRead {});
                let exclude_pids = state.exclude_pids.clone();
                let guard_state = state.clone();
                let guard_pid = request.pid;
                let runtime = tokio::runtime::Handle::current();
                let (operation_guard, exec_res) = tokio::task::spawn_blocking(move || {
                    let guard = operation_guard;
                    let keyboard_guard = || runtime.block_on(ensure_keyboard_target(&guard_state, target_hwnd, guard_pid, 3));
                    let res = native_actions::execute_with_context_and_guards(
                        request,
                        &cancel_flag,
                        expected_clipboard_owner,
                        &exclude_pids,
                        paste_secret_verified,
                        Some(&keyboard_guard),
                    );
                    (guard, res)
                }).await?;
                let mut result = exec_res?;
                if let Some(expected_text) = type_verify_text {
                    let needle = expected_text.trim().to_lowercase();
                    if !needle.is_empty()
                        && let Ok(Some(node)) = state.uia.query_focused().await
                        && !sanitize_node(&node).is_protected
                        && let Some(val) = node.value.as_deref()
                    {
                        let matched = val.to_lowercase().contains(&needle);
                        if matched && !watched && let Some(obj) = result.as_object_mut() {
                            obj.insert("verified".to_string(), json!(true));
                            obj.insert("message".to_string(), json!("Typed text verified in focused control."));
                        }
                    }
                }
                if let (Some(evidence), Some(action)) = (evidence, watched_action) {
                    act::finish_evidence(&state, evidence, &action, &mut result).await;
                }
                drop(operation_guard);
                if private_result {
                    let remove_orphan_file = |res: &Value| {
                        if is_screenshot
                            && let Some(p) = res.get("path").and_then(|v| v.as_str())
                        {
                            let _ = std::fs::remove_file(p);
                        }
                    };
                    let (check_hwnd, check_pid, check_title, check_proc) = match post_check_window {
                        Some(info) => info,
                        None => {
                            remove_orphan_file(&result);
                            return Err(anyhow::anyhow!("stale_target:Observation target was not verified."));
                        }
                    };
                    let (current, pid) = match if is_screenshot {
                        resolve_target_window(&state, check_hwnd).await
                    } else {
                        resolve_clipboard_owner_window(&state, check_hwnd).await
                    } {
                        Ok(pair) => pair,
                        Err(err) => {
                            remove_orphan_file(&result);
                            return Err(err);
                        }
                    };
                    if pid != check_pid || current.title != check_title || current.process_name != check_proc {
                        remove_orphan_file(&result);
                        return Err(anyhow::anyhow!("stale_target:Window changed during observation."));
                    }
                    if is_screenshot {
                        let post_has_secret = state.uia.has_secret_control(target_hwnd).await;
                        if let Err(msg) = evaluate_screenshot_guard(
                            true,
                            Ok(false),
                            Some(post_has_secret.map_err(|_| "uia_error")),
                        ) {
                            remove_orphan_file(&result);
                            return Err(anyhow::anyhow!("{msg}"));
                        }
                        if let (Some(mode), Some(obj)) = (screenshot_guard_mode, result.as_object_mut()) {
                            obj.insert("guard_mode".to_string(), json!(mode));
                        }
                    }
                }
                Ok(result)
            }
            Operation::Ping | Operation::Pointer { .. } | Operation::StopReleaseInputs | Operation::Shutdown => {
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

    use_physical_pixels();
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
        in_flight_started_ms: AtomicU64::new(0),
        in_flight_op: Mutex::new(String::new()),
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
                let in_flight_op = state
                    .in_flight_op
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .clone();
                let started_ms = state.in_flight_started_ms.load(Ordering::Acquire);
                let in_flight_ms = if started_ms > 0 {
                    now_epoch_ms().saturating_sub(started_ms)
                } else {
                    0
                };
                state.write_response(&ResponseEnvelope::ok(
                    req.id,
                    json!({
                        "pong": true,
                        "version": env!("CARGO_PKG_VERSION"),
                        "protocol_version": PROTOCOL_VERSION,
                        "features": [
                            "scene",
                            "find_control",
                            "act",
                            "evidence",
                            "observe_and_capture",
                            "blank_frame_fallback",
                            "lock_watchdog",
                            "ime_helper",
                            "clipboard_formats",
                            "grid_table",
                            "window_pattern",
                            "text_selection",
                        ],
                        "held_keys": held_keys,
                        "held_buttons": held_buttons,
                        "in_flight_op": in_flight_op,
                        "in_flight_ms": in_flight_ms,
                    }),
                ));
            }
            Operation::Pointer { event, x, y } => {
                let is_release = matches!(event.as_str(), "position" | "up" | "ctrl_up");
                let blocked_fg = if is_release {
                    None
                } else if state.shutting_down.load(Ordering::Acquire) {
                    Some("cancelled")
                } else {
                    #[cfg(windows)]
                    {
                        let fg = unsafe { windows::Win32::UI::WindowsAndMessaging::GetForegroundWindow() };
                        if fg.0.is_null() {
                            None
                        } else {
                            let info = nikki_uia::window_info_from_hwnd(fg.0 as isize, true);
                            let pid = hwnd_pid(fg.0 as isize);
                            protocol::is_blocked_window(&info, pid, &state.exclude_pids)
                        }
                    }
                    #[cfg(not(windows))]
                    {
                        None
                    }
                };
                let resp = if let Some(reason) = blocked_fg {
                    map_op_error(req.id, format!("blocked_window:{reason}"))
                } else {
                    match native_actions::pointer(&event, x, y) {
                        Ok(at) => ResponseEnvelope::ok(req.id, at),
                        Err(e) => map_op_error(req.id, format!("{e}")),
                    }
                };
                state.write_response(&resp);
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

        let r12 = map_op_error("12".into(), "busy:sidecar busy".into());
        assert_eq!(r12.error.unwrap().code, "busy");
    }

    #[test]
    fn parses_phase5d_protocol_ops_and_rejects_bad_args() {
        assert!(matches!(
            parse_request_line(r#"{"id":"1","op":"grid_info","args":{"element_id":"e1"}}"#).unwrap().op,
            Operation::GridInfo { .. }
        ));
        assert!(matches!(
            parse_request_line(r#"{"id":"2","op":"grid_cell","args":{"element_id":"e1","row":1,"column":2}}"#).unwrap().op,
            Operation::GridCell { row: 1, column: 2, .. }
        ));
        assert!(parse_request_line(r#"{"id":"3","op":"grid_cell","args":{"element_id":"e1","row":999,"column":0}}"#).is_err());
        assert!(matches!(
            parse_request_line(r#"{"id":"4","op":"window_pattern_action","args":{"element_id":"w1","action":"resize","width":640,"height":480}}"#).unwrap().op,
            Operation::WindowPatternAction { .. }
        ));
        assert!(parse_request_line(r#"{"id":"5","op":"window_pattern_action","args":{"element_id":"w1","action":"resize","width":0,"height":480}}"#).is_err());
        assert!(matches!(
            parse_request_line(r#"{"id":"6","op":"read_text_selection","args":{"element_id":"t1","max_chars":200}}"#).unwrap().op,
            Operation::ReadTextSelection { max_chars: 200, .. }
        ));
        assert!(matches!(
            parse_request_line(r#"{"id":"7","op":"clipboard_formats","args":{}}"#).unwrap().op,
            Operation::ClipboardFormats
        ));
        assert!(parse_request_line(r#"{"id":"8","op":"clipboard_write_files","args":{"paths":["C:\\Users\\me\\bad.exe"]}}"#).is_err());
        assert!(matches!(
            parse_request_line(r#"{"id":"9","op":"clipboard_write_files","args":{"paths":["C:\\Users\\me\\report.xlsx"]}}"#).unwrap().op,
            Operation::ClipboardWriteFiles { .. }
        ));
    }

    #[test]
    fn format_verified_pattern_result_never_leaks_and_refuses_fallback() {
        let ok = format_verified_pattern_result(
            true,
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
            true,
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
    fn the_browser_in_use_is_picked_over_popups_private_and_automated_ones() {
        let win = |hwnd: isize, title: &str, process: &str, min: bool| WindowInfo { hwnd, title: title.into(), process_name: process.into(), is_minimized: min, ..Default::default() };
        let wins = vec![
            win(1, "Notes", "notepad.exe", false),
            win(7, "Picture in picture", "opera.exe", false),
            win(2, "Restore pages?", "chrome.exe", false),
            win(3, "Secret - InPrivate", "msedge.exe", false),
            win(4, "Robot - Chrome", "chrome.exe", false),
            win(5, "Mail - Edge", "msedge.exe", true),
            win(6, "Docs - Google Chrome", "chrome.exe", false),
        ];
        let none = HashSet::new();
        let pick = |browser: &str| pick_browser(&wins, browser, &none, |h| Some(h as u32), |h| h == 2, |p| p == 4).map(|(w, _)| w.hwnd);
        assert_eq!(pick(""), Some(6));
        assert_eq!(pick("edge"), Some(5));
        assert_eq!(pick("firefox"), None);
        assert_eq!(pick("opera"), None);
        assert!(is_main_browser_window("msedge", "Mail and 1 more page - Personal - Microsoft\u{200b} Edge"));
        assert!(is_main_browser_window("firefox", "Docs \u{2014} Mozilla Firefox"));
        assert!(!is_main_browser_window("chrome", "Restore pages?"));
        assert!(is_automation_command_line("chrome.exe --user-data-dir=C:\\x\\.browser_profile-chrome"));
        assert!(is_automation_command_line("chrome.exe --remote-debugging-pipe"));
        assert!(!is_automation_command_line("chrome.exe --profile-directory=Default"));
    }

    #[test]
    fn only_links_reveal_their_value() {
        let node = |role: &str, value: &str| nikki_uia::UiNode { role: role.into(), name: "A".into(), value: Some(value.into()), ..Default::default() };
        assert_eq!(page_node(&node("link", "https://a.test/x"))["href"], "https://a.test/x");
        assert!(page_node(&node("link", "javascript:x")).get("href").is_none());
        let field = page_node(&node("edit", "https://private.test"));
        assert!(field.get("href").is_none() && !field.to_string().contains("private"));
    }

    #[test]
    fn typed_text_must_land_in_the_chosen_field() {
        let field = nikki_uia::UiNode { role: "edit".into(), name: "Search".into(), rect: nikki_uia::Rect { left: 10, top: 10, right: 110, bottom: 30 }, ..Default::default() };
        assert!(is_same_field(&field, "edit", "Search", [0, 0, 200, 50]));
        assert!(!is_same_field(&field, "edit", "Message", [300, 300, 400, 330]));
        let secret = nikki_uia::UiNode { is_protected: true, ..field.clone() };
        assert!(!is_same_field(&secret, "edit", "Search", [0, 0, 200, 50]));
        assert!(shows_text(Some("ada  lovelace"), "Ada Lovelace", false));
        assert!(!shows_text(Some("ada"), "Ada Lovelace", false));
        assert!(shows_text(Some("India (+91)"), "india", true));
        assert!(!shows_text(None, "x", true));
    }

    #[test]
    fn an_address_is_only_typed_into_the_address_bar() {
        let rect = |left, top, right, bottom| nikki_uia::Rect { left, top, right, bottom };
        let window = rect(0, 0, 1920, 1040);
        let node = |role: &str, r| nikki_uia::UiNode { role: role.into(), name: "x".into(), rect: r, ..Default::default() };
        assert!(is_address_bar(&node("edit", rect(200, 50, 1200, 80)), window, Some(100)));
        assert!(!is_address_bar(&node("edit", rect(200, 400, 1200, 430)), window, Some(100)));
        assert!(!is_address_bar(&node("doc", rect(0, 0, 1920, 90)), window, Some(100)));
        assert!(!is_address_bar(&node("edit", rect(200, 400, 1200, 430)), window, None));
    }

    #[test]
    fn find_text_is_only_typed_into_a_find_box() {
        let node = |name: &str, role: &str, rect| nikki_uia::UiNode { name: name.into(), role: role.into(), rect, ..Default::default() };
        let message = node("Type a message", "edit", Default::default());
        assert!(!is_find_box(Some(&message), &message, false));
        assert!(!is_find_box(None, &message, false));
        assert!(is_find_box(Some(&message), &node("Find on page", "edit", Default::default()), false));
        assert!(is_find_box(None, &node("", "edit", Default::default()), true));
        assert!(!is_find_box(None, &node("Find", "button", Default::default()), true));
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

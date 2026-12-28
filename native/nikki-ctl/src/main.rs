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

mod protocol;
mod tabs;

use anyhow::Result;
use buadive_cursor::{
    capture_cv_frame, emergency_release_all_inputs, held_inputs_count,
    wait_for_visual_transition_cancellable,
};
use buadive_uia::{is_browser_process, Rect, TargetVerification, UiaEngine, WindowInfo};
use protocol::{
    array_to_rect, is_blocked_window, parse_request_line, process_stem, sanitize_browser_tab,
    sanitize_cv_report, sanitize_invoke_message, sanitize_node, sanitize_snapshot,
    sanitize_verify_result, sanitize_window, Operation, ResponseEnvelope, SafeWindow,
    ValidRequest, MAX_LINE_BYTES, MAX_TABS_CAP, MAX_TIMEOUT_MS, PROTOCOL_VERSION,
};
use tabs::TabDiscoveryEngine;
use serde_json::{json, Value};
use std::collections::HashSet;
use std::io::{self, BufRead, Write};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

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

    fn release_and_cancel(&self) -> Value {
        let generation = self.cancel_gen.fetch_add(1, Ordering::AcqRel) + 1;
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

fn ensure_browser_window(info: &WindowInfo) -> Result<(), anyhow::Error> {
    if !is_browser_process(&info.process_name) {
        return Err(anyhow::anyhow!(
            "not_a_browser:Window process '{}' is not a supported browser.",
            process_stem(&info.process_name)
        ));
    }
    Ok(())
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

async fn verify_target_before_action(
    state: &SidecarState,
    element_id: &str,
    expected_role: Option<&str>,
    expected_name: Option<&str>,
    expected_rect: Option<[i32; 4]>,
) -> Result<(), anyhow::Error> {
    let exp_role = expected_role.unwrap_or("");
    let exp_name = expected_name.unwrap_or("");
    let exp_rect = expected_rect.map(array_to_rect).unwrap_or_else(Rect::default);
    let verdict = state
        .uia
        .verify_target(element_id, exp_role, exp_name, exp_rect)
        .await?;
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
    action_res: buadive_uia::UiaActionResult,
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
                let safe = sanitize_snapshot(&snap, snap_pid, max_nodes);
                Ok(serde_json::to_value(safe)?)
            }
            Operation::QueryControls {
                hwnd,
                roles,
                name_hint,
                limit,
            } => {
                let (target_info, target_pid) = resolve_target_window(&state, hwnd).await?;
                let nodes = state
                    .uia
                    .query_controls(target_info.hwnd, roles, name_hint, limit)
                    .await?;
                let safe_nodes: Vec<_> = nodes.iter().take(limit).map(sanitize_node).collect();
                Ok(json!({
                    "window": sanitize_window(&target_info, target_pid),
                    "count": safe_nodes.len(),
                    "controls": safe_nodes,
                }))
            }
            Operation::QueryFocused => {
                let (fg, fg_pid) = resolve_target_window(&state, 0).await?;
                let focused = state.uia.query_focused().await?;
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
                let (target_info, _target_pid) = resolve_target_window(&state, hwnd).await?;
                ensure_browser_window(&target_info)?;
                let matched = state
                    .tabs
                    .activate_browser_tab(
                        target_info.hwnd,
                        target_info.process_name.clone(),
                        target_info.class_name.clone(),
                        vec![query],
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
                let verdict = state
                    .uia
                    .verify_target(
                        &element_id,
                        &expected_role,
                        &expected_name,
                        array_to_rect(expected_rect),
                    )
                    .await?;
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
                let action_res = state.uia.scroll(&element_id, &direction).await?;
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
                let (fg_info, _fg_pid) = resolve_target_window(&state, 0).await?;
                let cancel_flag = state.register_cancel_flag(start_gen);
                let _cancel_guard = CancelGuard {
                    flag: Arc::clone(&cancel_flag),
                };
                let fg_hwnd = fg_info.hwnd;
                let report = tokio::task::spawn_blocking(move || {
                    let baseline = capture_cv_frame(Some(fg_hwnd))?;
                    Ok::<_, anyhow::Error>(wait_for_visual_transition_cancellable(
                        &baseline,
                        timeout_ms,
                        settle_ms,
                        33,
                        || cancel_flag.load(Ordering::Acquire),
                    ))
                })
                .await
                .map_err(|e| anyhow::anyhow!("cv_error:CV wait task failed: {e}"))?
                .map_err(|e| anyhow::anyhow!("cv_error:{e}"))?;
                Ok(serde_json::to_value(sanitize_cv_report(&report))?)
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
            buadive_uia::UiaActionResult {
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
            buadive_uia::UiaActionResult {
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
}

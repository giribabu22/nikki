//! Bounded desktop primitives. Planning and authorization remain in Nikki.
use anyhow::{bail, Result};
use nikki_browser::BrowserTab;
use nikki_desktop::{self as desktop, WindowAction};
use crate::system_state;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::HashSet;
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NativeRequest {
    pub hwnd: isize,
    pub pid: u32,
    #[serde(default)]
    pub activate: bool,
    pub action: NativeAction,
}

pub const MAX_DRAW_STROKES: usize = 64;
pub const MAX_TOTAL_STROKE_POINTS: usize = 512;
pub const TYPE_CHUNK_CHARS: usize = 16;
pub const MAX_RUN_STEPS: usize = 32;
pub const MAX_WAIT_MS: u64 = 500;
pub const MAX_BATCH_WAIT_MS: u64 = 6_000;
const DEFAULT_EVENT_WAIT_MS: u64 = 1_500;
pub const MAX_POINTER_MODIFIERS: usize = 3;
pub const MAX_PASTE_TEXT_BYTES: usize = 40_000;
pub const PASTE_SETTLE_MS: u64 = 220;

const fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Stroke {
    pub points: Vec<[i32; 2]>,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum NativeAction {
    Focus {},
    Click {
        x: i32,
        y: i32,
        button: String,
        clicks: u8,
        #[serde(default)]
        modifiers: Vec<String>,
        #[serde(default = "default_true")]
        restore_cursor: bool,
    },
    Move {
        x: i32,
        y: i32,
        #[serde(default)]
        modifiers: Vec<String>,
        #[serde(default)]
        relative: bool,
    },
    Scroll {
        x: i32,
        y: i32,
        delta: i32,
        #[serde(default)]
        horizontal: bool,
        #[serde(default)]
        modifiers: Vec<String>,
        #[serde(default = "default_true")]
        restore_cursor: bool,
    },
    Drag {
        x1: i32,
        y1: i32,
        x2: i32,
        y2: i32,
        #[serde(default)]
        button: Option<desktop::MouseButton>,
        #[serde(default)]
        modifiers: Vec<String>,
        #[serde(default = "default_true")]
        restore_cursor: bool,
    },
    DrawStrokes {
        strokes: Vec<Stroke>,
        #[serde(default)]
        restore_cursor: bool,
    },
    Type {
        text: String,
        press_enter: bool,
        #[serde(default)]
        delay_ms: Option<u8>,
    },
    PasteText {
        text: String,
        #[serde(default = "default_true")]
        restore_clipboard: bool,
    },
    Hotkey { keys: String },
    WaitMs { ms: u64 },
    RunSteps {
        steps: Vec<NativeAction>,
        #[serde(default = "default_true")]
        stop_on_error: bool,
    },
    Manage { action: String },
    ClipboardRead {},
    ClipboardWrite { text: String },
    ClipboardMeta {},
    Screenshot {
        #[serde(default)]
        mode: Option<String>,
        #[serde(default)]
        out_dir: Option<String>,
        #[serde(default)]
        max_edge: Option<u32>,
        #[serde(default)]
        quality: Option<u8>,
        #[serde(default)]
        region: Option<[i32; 4]>,
    },
    ScreenInfo {},
    Launch {
        app: String,
        #[serde(default)]
        approved_dev_admin: bool,
    },
    Browser {
        command: String,
        #[serde(default)]
        text: String,
    },
    Find { text: String },
    SystemKey { key: String, presses: u8 },
    SetVolume { percent: u8 },
    SetMute { muted: bool },
    AudioState {},
    OcrWindow {
        #[serde(default)]
        region: Option<[i32; 4]>,
        #[serde(default)]
        max_chars: Option<usize>,
    },
    FindTextOnWindow {
        query: String,
        #[serde(default)]
        region: Option<[i32; 4]>,
        #[serde(default)]
        max_matches: Option<usize>,
    },
    MoveToMonitor {
        monitor: usize,
    },
    WaitWindowEvent {
        #[serde(default)]
        timeout_ms: Option<u64>,
        #[serde(default)]
        poll_ms: Option<u64>,
    },
}

const MAX_URL_CHARS: usize = 2_000;
const MAX_FIND_CHARS: usize = 200;

fn system_key_vk(key: &str) -> Option<u16> {
    Some(match key {
        "volume_mute" => 0xAD,
        "volume_down" => 0xAE,
        "volume_up" => 0xAF,
        "media_next" => 0xB0,
        "media_previous" => 0xB1,
        "media_stop" => 0xB2,
        "media_play_pause" | "media_play" | "media_pause" => 0xB3,
        _ => return None,
    })
}

fn browser_shortcut(command: &str) -> Option<&'static str> {
    Some(match command {
        "new_tab" => "ctrl+t",
        "close_tab" => "ctrl+w",
        "reopen_tab" => "ctrl+shift+t",
        "next_tab" => "ctrl+tab",
        "previous_tab" => "ctrl+shift+tab",
        "reload" => "ctrl+r",
        "back" => "alt+left",
        "forward" => "alt+right",
        "zoom_in" => "ctrl++",
        "zoom_out" => "ctrl+-",
        "zoom_reset" => "ctrl+0",
        "navigate" => "ctrl+l",
        _ => return None,
    })
}

fn is_web_address(text: &str) -> bool {
    let lower = text.to_ascii_lowercase();
    let rest = lower.strip_prefix("https://").or_else(|| lower.strip_prefix("http://"));
    rest.is_some_and(|r| !r.is_empty())
        && text.chars().count() <= MAX_URL_CHARS
        && !text.chars().any(|c| c.is_control() || c.is_whitespace())
}

pub(crate) fn changes_tabs(command: &str) -> bool {
    matches!(command, "new_tab" | "close_tab" | "reopen_tab" | "next_tab" | "previous_tab")
}

pub(crate) fn tab_change_confirmed(command: &str, before: &[BrowserTab], after: &[BrowserTab]) -> bool {
    let active = |tabs: &[BrowserTab]| tabs.iter().position(|t| t.is_active);
    match command {
        "new_tab" | "reopen_tab" => {
            after.len() > before.len()
                || (after.len() == before.len() && active(before).is_some() && active(after).is_none())
        }
        "close_tab" => {
            after.len() < before.len()
                || (after.len() == before.len() && active(before).is_none() && active(after).is_some())
        }
        "next_tab" | "previous_tab" => {
            before.len() == after.len()
                && active(before).is_some()
                && active(after).is_some()
                && active(before) != active(after)
        }
        _ => false,
    }
}

pub(crate) fn stages(action: &NativeAction) -> Vec<NativeAction> {
    let hotkey = |keys: &str| NativeAction::Hotkey { keys: keys.to_string() };
    let entry = |text: &str| NativeAction::Type { text: text.to_string(), press_enter: true, delay_ms: None };
    match action {
        NativeAction::Browser { command, text } => {
            let mut out: Vec<NativeAction> = browser_shortcut(command).map(hotkey).into_iter().collect();
            if !text.is_empty() {
                out.push(entry(text));
            }
            out
        }
        NativeAction::Find { text } => vec![hotkey("ctrl+f"), entry(text)],
        _ => Vec::new(),
    }
}

fn action_kind_name(action: &NativeAction) -> &'static str {
    match action {
        NativeAction::Focus {} => "focus",
        NativeAction::Click { .. } => "click",
        NativeAction::Move { .. } => "move",
        NativeAction::Scroll { .. } => "scroll",
        NativeAction::Drag { .. } => "drag",
        NativeAction::DrawStrokes { .. } => "draw_strokes",
        NativeAction::Type { .. } => "type",
        NativeAction::PasteText { .. } => "paste_text",
        NativeAction::Hotkey { .. } => "hotkey",
        NativeAction::WaitMs { .. } => "wait_ms",
        NativeAction::RunSteps { .. } => "run_steps",
        NativeAction::Manage { .. } => "manage",
        NativeAction::ClipboardRead {} => "clipboard_read",
        NativeAction::ClipboardWrite { .. } => "clipboard_write",
        NativeAction::ClipboardMeta {} => "clipboard_meta",
        NativeAction::Screenshot { .. } => "screenshot",
        NativeAction::ScreenInfo {} => "screen_info",
        NativeAction::Launch { .. } => "launch",
        NativeAction::Browser { .. } => "browser",
        NativeAction::Find { .. } => "find",
        NativeAction::SystemKey { .. } => "system_key",
        NativeAction::SetVolume { .. } => "set_volume",
        NativeAction::SetMute { .. } => "set_mute",
        NativeAction::AudioState {} => "audio_state",
        NativeAction::OcrWindow { .. } => "ocr_window",
        NativeAction::FindTextOnWindow { .. } => "find_text_on_window",
        NativeAction::MoveToMonitor { .. } => "move_to_monitor",
        NativeAction::WaitWindowEvent { .. } => "wait_window_event",
    }
}

pub(crate) fn is_allowed_run_step(action: &NativeAction) -> bool {
    matches!(
        action,
        NativeAction::Click { .. }
            | NativeAction::Move { .. }
            | NativeAction::Drag { .. }
            | NativeAction::DrawStrokes { .. }
            | NativeAction::Scroll { .. }
            | NativeAction::Type { .. }
            | NativeAction::Hotkey { .. }
            | NativeAction::PasteText { .. }
            | NativeAction::WaitMs { .. }
            | NativeAction::WaitWindowEvent { .. }
            | NativeAction::Focus {}
            | NativeAction::Manage { .. }
    )
}

pub(crate) type KeyboardGuard<'a> = Option<&'a dyn Fn() -> Result<()>>;

pub(crate) fn is_input(action: &NativeAction) -> bool {
    is_keyboard_action(action)
        || matches!(
            action,
            NativeAction::Click { .. }
                | NativeAction::Move { .. }
                | NativeAction::Scroll { .. }
                | NativeAction::Drag { .. }
                | NativeAction::DrawStrokes { .. }
                | NativeAction::RunSteps { .. }
        )
}

pub(crate) fn is_keyboard_action(action: &NativeAction) -> bool {
    matches!(
        action,
        NativeAction::Type { .. } | NativeAction::Hotkey { .. } | NativeAction::PasteText { .. }
    )
}

fn keyboard_ready(action: &NativeAction, keyboard_guard: KeyboardGuard<'_>) -> Result<()> {
    if !is_keyboard_action(action) {
        return Ok(());
    }
    match keyboard_guard {
        Some(guard) => guard(),
        None => bail!("protected_field:Focused control was not verified before keyboard input."),
    }
}

fn planned_wait_ms(action: &NativeAction) -> u64 {
    match action {
        NativeAction::WaitMs { ms } => *ms,
        NativeAction::WaitWindowEvent { timeout_ms, .. } => timeout_ms.unwrap_or(DEFAULT_EVENT_WAIT_MS),
        NativeAction::Type { text, delay_ms, .. } => {
            text.chars().count() as u64 * u64::from(delay_ms.unwrap_or(0))
        }
        _ => 0,
    }
}

pub(crate) fn action_uses_paste_text(action: &NativeAction) -> bool {
    match action {
        NativeAction::PasteText { .. } => true,
        NativeAction::RunSteps { steps, .. } => steps.iter().any(|s| matches!(s, NativeAction::PasteText { .. })),
        _ => false,
    }
}

fn validate_action(action: &NativeAction) -> Result<()> {
    match action {
        NativeAction::Click { x, y, button, clicks, modifiers, .. } => {
            if x.unsigned_abs() > 100_000 || y.unsigned_abs() > 100_000 {
                bail!("Click coordinate out of bounds.");
            }
            if !matches!(button.as_str(), "left" | "right" | "middle") || !(1..=3).contains(clicks) {
                bail!("Click requires left/right/middle button and one to three clicks.");
            }
            parse_pointer_modifiers(modifiers)?;
        }
        NativeAction::Move { x, y, modifiers, .. } => {
            if x.unsigned_abs() > 100_000 || y.unsigned_abs() > 100_000 {
                bail!("Move coordinate out of bounds.");
            }
            parse_pointer_modifiers(modifiers)?;
        }
        NativeAction::Drag { x1, y1, x2, y2, modifiers, .. } => {
            if x1.unsigned_abs() > 100_000
                || y1.unsigned_abs() > 100_000
                || x2.unsigned_abs() > 100_000
                || y2.unsigned_abs() > 100_000
            {
                bail!("Drag coordinate out of bounds.");
            }
            parse_pointer_modifiers(modifiers)?;
        }
        NativeAction::Scroll { x, y, delta, modifiers, .. } => {
            if x.unsigned_abs() > 100_000 || y.unsigned_abs() > 100_000 {
                bail!("Scroll coordinate out of bounds.");
            }
            if *delta == 0 || delta.unsigned_abs() > 100 {
                bail!("Scroll delta must be nonzero and bounded to 100 ticks.");
            }
            parse_pointer_modifiers(modifiers)?;
        }
        NativeAction::DrawStrokes { strokes, .. } => {
            validate_draw_strokes(strokes)?;
        }
        NativeAction::Type { text, delay_ms, .. } => {
            if text.chars().count() > 4000 || text.contains('\0') {
                bail!("Text exceeds the limit or contains NUL.");
            }
            if let Some(ms) = delay_ms
                && *ms > 15
            {
                bail!("Typing delay must be in 0..=15 ms.");
            }
        }
        NativeAction::PasteText { text, .. } => {
            if text.is_empty() || text.len() > MAX_PASTE_TEXT_BYTES || text.contains('\0') {
                bail!("Paste text must be non-empty, <= {MAX_PASTE_TEXT_BYTES} UTF-8 bytes, and contain no NUL bytes.");
            }
        }
        NativeAction::WaitMs { ms } => {
            if !(1..=MAX_WAIT_MS).contains(ms) {
                bail!("wait_ms must be in 1..={MAX_WAIT_MS}.");
            }
        }
        NativeAction::RunSteps { steps, .. } => {
            if steps.is_empty() || steps.len() > MAX_RUN_STEPS {
                bail!("run_steps requires 1..={MAX_RUN_STEPS} steps.");
            }
            for step in steps {
                if !is_allowed_run_step(step) {
                    bail!("Action '{}' is not allowed inside run_steps.", action_kind_name(step));
                }
                validate_action(step)?;
            }
            if steps.iter().map(planned_wait_ms).sum::<u64>() > MAX_BATCH_WAIT_MS {
                bail!("run_steps may wait at most {MAX_BATCH_WAIT_MS} ms in total.");
            }
        }
        NativeAction::ClipboardWrite { text } if text.chars().count() > 4000 || text.contains('\0') => {
            bail!("Clipboard text exceeds the limit or contains NUL.");
        }
        NativeAction::Launch { app, .. } if app.is_empty() || app.len() > 100 || !app.chars().all(|c| c.is_alphanumeric() || matches!(c, ' ' | '-' | '_' | '.')) => {
            bail!("Expected an installed application name, without arguments or paths.");
        }
        NativeAction::Hotkey { keys } if keys.is_empty() || keys.len() > 120 || !keys.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '_' | '-' | ' ')) => {
            bail!("Invalid shortcut.");
        }
        NativeAction::Browser { command, text } => {
            if browser_shortcut(command).is_none() {
                bail!("Unsupported browser command.");
            }
            match command.as_str() {
                "navigate" if !is_web_address(text) => bail!("Expected an http or https address."),
                "new_tab" if !text.is_empty() && !is_web_address(text) => bail!("Expected an http or https address."),
                "navigate" | "new_tab" => {}
                _ if !text.is_empty() => bail!("This browser command takes no text."),
                _ => {}
            }
        }
        NativeAction::Find { text } if text.trim().is_empty() || text.chars().count() > MAX_FIND_CHARS || text.chars().any(char::is_control) => {
            bail!("Expected short plain text to find.");
        }
        NativeAction::SystemKey { key, presses } if system_key_vk(key).is_none() || !(1..=50).contains(presses) => {
            bail!("Unsupported system key.");
        }
        NativeAction::SetVolume { percent } if *percent > 100 => {
            bail!("Volume percent must be in 0..=100.");
        }
        NativeAction::OcrWindow { region, max_chars } => {
            crate::ocr::validate_region(*region)?;
            if let Some(n) = max_chars
                && !(1..=crate::ocr::HARD_MAX_OCR_CHARS).contains(n)
            {
                bail!("OCR max_chars must be in 1..=4000.");
            }
        }
        NativeAction::FindTextOnWindow { query, region, max_matches } => {
            crate::ocr::validate_region(*region)?;
            let q = query.trim();
            if q.is_empty() || q.chars().count() > crate::ocr::MAX_OCR_QUERY_CHARS || q.chars().any(char::is_control) {
                bail!("OCR query must be non-empty plain text.");
            }
            if let Some(n) = max_matches
                && !(1..=crate::ocr::HARD_MAX_OCR_MATCHES).contains(n)
            {
                bail!("OCR max_matches must be in 1..=25.");
            }
        }
        NativeAction::MoveToMonitor { monitor } if *monitor > 15 => {
            bail!("Monitor index must be in 0..=15.");
        }
        NativeAction::WaitWindowEvent { timeout_ms, poll_ms } => {
            if let Some(t) = timeout_ms
                && !(100..=5_000).contains(t)
            {
                bail!("Window event timeout_ms must be in 100..=5000.");
            }
            if let Some(p) = poll_ms
                && !(25..=250).contains(p)
            {
                bail!("Window event poll_ms must be in 25..=250.");
            }
        }
        NativeAction::Manage { action } if !matches!(
            action.as_str(),
            "minimize"
                | "maximize"
                | "restore"
                | "close"
                | "snap_left"
                | "snap_right"
                | "snap_top_left"
                | "snap_top_right"
                | "snap_bottom_left"
                | "snap_bottom_right"
                | "center"
                | "pin_top"
                | "unpin_top"
        ) => {
            bail!("Unsupported window action.");
        }
        NativeAction::Screenshot { mode, out_dir, max_edge, quality, region } => {
            crate::window_capture::ScreenshotOptions {
                mode: mode.clone(),
                out_dir: out_dir.clone(),
                max_edge: *max_edge,
                quality: *quality,
                region: *region,
            }
            .validate()?;
        }
        _ => {}
    }
    Ok(())
}

impl NativeRequest {
    pub fn validate(&self) -> Result<()> {
        if self.hwnd < 0 {
            bail!("Window handle must be non-negative.");
        }
        if action_requires_target_window(&self.action) {
            if self.hwnd == 0 || self.pid == 0 {
                bail!("A concrete window and process identity are required.");
            }
        } else if (self.hwnd == 0) != (self.pid == 0) {
            bail!("Target window handle and process identity must both be provided or both be zero.");
        }
        validate_action(&self.action)
    }
}

fn check(req: &NativeRequest, cancelled: &AtomicBool, foreground: bool) -> Result<()> {
    if cancelled.load(Ordering::Acquire) { bail!("cancelled:Operation cancelled."); }
    if req.hwnd == 0 && req.pid == 0 && !action_requires_target_window(&req.action) {
        return Ok(());
    }
    if !crate::is_valid_window(req.hwnd) || crate::hwnd_pid(req.hwnd) != Some(req.pid) {
        bail!("stale_target:Window identity changed.");
    }
    if foreground && foreground_hwnd() != req.hwnd {
        bail!("stale_target:Foreground window changed.");
    }
    Ok(())
}

#[cfg(windows)]
fn foreground_hwnd() -> isize {
    unsafe { windows::Win32::UI::WindowsAndMessaging::GetForegroundWindow().0 as isize }
}

#[cfg(not(windows))]
fn foreground_hwnd() -> isize { 0 }

const SHELL_OR_CREDENTIAL_CLASSES: &[&str] = &[
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "TopLevelWindowForOverflowXamlIsland",
    "Progman",
    "WorkerW",
    "Credential Dialog Xaml Host",
];

pub(crate) fn is_shell_or_credential_class(class_name: &str) -> bool {
    SHELL_OR_CREDENTIAL_CLASSES
        .iter()
        .any(|cls| cls.eq_ignore_ascii_case(class_name.trim()))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct PointTargetSnapshot<'a> {
    authorized_hwnd: isize,
    authorized_pid: u32,
    authorized_is_valid: bool,
    foreground_hwnd: isize,
    hit_root_hwnd: isize,
    hit_root_pid: Option<u32>,
    hit_class_name: &'a str,
}

fn validate_strict_point_target(snap: &PointTargetSnapshot<'_>) -> Result<()> {
    if snap.authorized_hwnd <= 0 || snap.authorized_pid == 0 || !snap.authorized_is_valid {
        bail!("stale_target:Authorized window is no longer valid.");
    }
    if snap.foreground_hwnd != snap.authorized_hwnd {
        bail!("stale_target:Foreground window changed.");
    }
    if snap.hit_root_hwnd == 0 {
        bail!("stale_target:Point is outside any visible window.");
    }
    if is_shell_or_credential_class(snap.hit_class_name) {
        bail!("blocked_window:Point belongs to a shell or credential surface.");
    }
    if snap.hit_root_hwnd != snap.authorized_hwnd {
        bail!("stale_target:Point does not belong to the authorized window.");
    }
    if snap.hit_root_pid != Some(snap.authorized_pid) {
        bail!("stale_target:Point window PID does not match authorized process.");
    }
    Ok(())
}

#[cfg(windows)]
fn check_point_in_hwnd(req: &NativeRequest, x: i32, y: i32) -> Result<()> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::WindowsAndMessaging::{
        GetAncestor, GetClassNameW, WindowFromPoint, GA_ROOT,
    };
    unsafe {
        let child = WindowFromPoint(POINT { x, y });
        let root = if child.0.is_null() {
            windows::Win32::Foundation::HWND::default()
        } else {
            GetAncestor(child, GA_ROOT)
        };
        let hit_root_hwnd = root.0 as isize;
        let hit_root_pid = crate::hwnd_pid(hit_root_hwnd);
        let mut buf = [0u16; 128];
        let class_name = if !root.0.is_null() {
            let len = GetClassNameW(root, &mut buf);
            if len > 0 {
                String::from_utf16_lossy(&buf[..len as usize])
            } else {
                String::new()
            }
        } else {
            String::new()
        };
        let may_use_popup = matches!(
            req.action,
            NativeAction::Click { .. } | NativeAction::Move { .. } | NativeAction::Scroll { .. }
        );
        let own_popup = may_use_popup && crate::act::is_own_popup(hit_root_hwnd, req.hwnd, req.pid);
        validate_strict_point_target(&PointTargetSnapshot {
            authorized_hwnd: req.hwnd,
            authorized_pid: req.pid,
            authorized_is_valid: crate::is_valid_window(req.hwnd),
            foreground_hwnd: foreground_hwnd(),
            hit_root_hwnd: if own_popup { req.hwnd } else { hit_root_hwnd },
            hit_root_pid,
            hit_class_name: &class_name,
        })
    }
}

#[cfg(not(windows))]
fn check_point_in_hwnd(_req: &NativeRequest, _x: i32, _y: i32) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
}

fn normalize_virtual_desktop_xy(x: i32, y: i32, vx: i32, vy: i32, vw: i32, vh: i32) -> (i32, i32) {
    let inside_pixel = |offset: i32, size: i32| -> i32 {
        let size = i64::from(size.max(1));
        let offset = i64::from(offset).clamp(0, size - 1);
        ((offset * 65_536 + 16_384 + size - 1) / size).clamp(0, 65_535) as i32
    };
    (inside_pixel(x.saturating_sub(vx), vw), inside_pixel(y.saturating_sub(vy), vh))
}

#[cfg(any(windows, test))]
fn relative_move_flags() -> u32 {
    0x0001 // MOUSEEVENTF_MOVE (no ABSOLUTE / VIRTUALDESK)
}

#[cfg(windows)]
struct ModifierGuard {
    guards: Vec<desktop::KeyGuard<'static>>,
}

#[cfg(windows)]
impl ModifierGuard {
    fn hold(req: &NativeRequest, cancelled: &AtomicBool, modifiers: &[KeySpec]) -> Result<Self> {
        let mut this = Self { guards: Vec::with_capacity(modifiers.len()) };
        for &spec in modifiers {
            check(req, cancelled, true)?;
            desktop::send_vk_with_tracker(spec.vk, spec.extended, false)?;
            this.guards.push(desktop::KeyGuard::global(spec.vk, spec.extended));
        }
        if !this.guards.is_empty() {
            std::thread::sleep(Duration::from_millis(6));
        }
        Ok(this)
    }

    fn release_all(mut self) {
        while let Some(guard) = self.guards.pop() {
            guard.release();
        }
    }
}

#[cfg(windows)]
impl Drop for ModifierGuard {
    fn drop(&mut self) {
        while let Some(guard) = self.guards.pop() {
            guard.release();
        }
    }
}

#[cfg(windows)]
fn dispatch_mouse_click(
    req: &NativeRequest,
    cancelled: &AtomicBool,
    x: i32,
    y: i32,
    btn: desktop::MouseButton,
    clicks: u8,
    modifiers: &[KeySpec],
    restore_cursor: bool,
) -> Result<()> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::WindowsAndMessaging::{GetCursorPos, SetCursorPos};

    let mut saved = POINT::default();
    let have_saved = restore_cursor && unsafe { GetCursorPos(&mut saved).is_ok() };
    let mod_guard = ModifierGuard::hold(req, cancelled, modifiers)?;

    for i in 0..clicks {
        check(req, cancelled, true)?;
        check_point_in_hwnd(req, x, y)?;
        send_mouse_abs(x, y)?;
        desktop::send_mouse_button_with_tracker(btn, true)?;
        let guard = desktop::ButtonGuard::global(btn);
        std::thread::sleep(Duration::from_millis(6));
        guard.release();
        if i + 1 < clicks {
            std::thread::sleep(Duration::from_millis(12));
        }
    }
    mod_guard.release_all();

    if have_saved {
        std::thread::sleep(Duration::from_millis(2));
        let _ = send_mouse_abs(saved.x, saved.y);
        unsafe {
            let _ = SetCursorPos(saved.x, saved.y);
        }
    }
    Ok(())
}

#[cfg(not(windows))]
#[allow(clippy::too_many_arguments)]
fn dispatch_mouse_click(
    _req: &NativeRequest,
    _cancelled: &AtomicBool,
    _x: i32,
    _y: i32,
    _btn: desktop::MouseButton,
    _clicks: u8,
    _modifiers: &[KeySpec],
    _restore_cursor: bool,
) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
}

#[cfg(windows)]
fn dispatch_mouse_move(
    req: &NativeRequest,
    cancelled: &AtomicBool,
    x: i32,
    y: i32,
    modifiers: &[KeySpec],
    relative: bool,
) -> Result<()> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSE_EVENT_FLAGS, MOUSEINPUT,
    };
    use windows::Win32::UI::WindowsAndMessaging::GetCursorPos;

    check(req, cancelled, true)?;
    if relative {
        let mut cur = POINT::default();
        if unsafe { GetCursorPos(&mut cur).is_ok() } {
            check_point_in_hwnd(req, cur.x, cur.y)?;
        }
        let mod_guard = ModifierGuard::hold(req, cancelled, modifiers)?;
        let input = INPUT {
            r#type: INPUT_MOUSE,
            Anonymous: INPUT_0 {
                mi: MOUSEINPUT {
                    dx: x,
                    dy: y,
                    mouseData: 0,
                    dwFlags: MOUSE_EVENT_FLAGS(relative_move_flags()),
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        let sent = unsafe { SendInput(&[input], std::mem::size_of::<INPUT>() as i32) };
        if sent != 1 {
            bail!("uipi_blocked:SendInput failed for relative mouse move.");
        }
        mod_guard.release_all();
    } else {
        check_point_in_hwnd(req, x, y)?;
        let mod_guard = ModifierGuard::hold(req, cancelled, modifiers)?;
        send_mouse_abs(x, y)?;
        mod_guard.release_all();
    }
    Ok(())
}

#[cfg(not(windows))]
fn dispatch_mouse_move(
    _req: &NativeRequest,
    _cancelled: &AtomicBool,
    _x: i32,
    _y: i32,
    _modifiers: &[KeySpec],
    _relative: bool,
) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
}

fn validate_draw_strokes(strokes: &[Stroke]) -> Result<usize> {
    if strokes.is_empty() || strokes.len() > MAX_DRAW_STROKES {
        bail!("draw_strokes requires 1..={MAX_DRAW_STROKES} strokes.");
    }
    let mut total_points = 0usize;
    for stroke in strokes {
        if stroke.points.len() < 2 {
            bail!("Each stroke requires at least 2 points.");
        }
        total_points = total_points.saturating_add(stroke.points.len());
        if total_points > MAX_TOTAL_STROKE_POINTS {
            bail!("draw_strokes exceeds {MAX_TOTAL_STROKE_POINTS} total points.");
        }
        for &[x, y] in &stroke.points {
            if x.unsigned_abs() > 100_000 || y.unsigned_abs() > 100_000 {
                bail!("Stroke coordinate out of bounds.");
            }
        }
    }
    Ok(total_points)
}

#[cfg(any(windows, test))]
fn scroll_wheel_flag(horizontal: bool) -> u32 {
    if horizontal {
        0x1000 // MOUSEEVENTF_HWHEEL
    } else {
        0x0800 // MOUSEEVENTF_WHEEL
    }
}

#[cfg(any(windows, test))]
fn chunk_type_text(text: &str, max_chars: usize) -> Vec<&str> {
    let cap = max_chars.max(1);
    let mut out = Vec::new();
    let mut start = 0usize;
    let mut count = 0usize;
    for (idx, _) in text.char_indices() {
        if count == cap {
            out.push(&text[start..idx]);
            start = idx;
            count = 0;
        }
        count += 1;
    }
    if start < text.len() {
        out.push(&text[start..]);
    }
    out
}

#[cfg(windows)]
#[allow(clippy::too_many_arguments)]
fn dispatch_mouse_scroll(
    req: &NativeRequest,
    cancelled: &AtomicBool,
    x: i32,
    y: i32,
    delta: i32,
    horizontal: bool,
    modifiers: &[KeySpec],
    restore_cursor: bool,
) -> Result<()> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSE_EVENT_FLAGS, MOUSEINPUT,
    };
    use windows::Win32::UI::WindowsAndMessaging::{GetCursorPos, SetCursorPos};

    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x, y)?;
    let mut saved = POINT::default();
    let have_saved = restore_cursor && unsafe { GetCursorPos(&mut saved).is_ok() };
    let mod_guard = ModifierGuard::hold(req, cancelled, modifiers)?;
    send_mouse_abs(x, y)?;
    std::thread::sleep(Duration::from_millis(10));
    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x, y)?;
    let wheel_data = (delta.clamp(-100, 100) * 120) as u32;
    let input = INPUT {
        r#type: INPUT_MOUSE,
        Anonymous: INPUT_0 {
            mi: MOUSEINPUT {
                dx: 0,
                dy: 0,
                mouseData: wheel_data,
                dwFlags: MOUSE_EVENT_FLAGS(scroll_wheel_flag(horizontal)),
                time: 0,
                dwExtraInfo: 0,
            },
        },
    };
    let sent = unsafe { SendInput(&[input], std::mem::size_of::<INPUT>() as i32) };
    if sent != 1 {
        bail!("SendInput failed for mouse scroll.");
    }
    mod_guard.release_all();
    if have_saved {
        std::thread::sleep(Duration::from_millis(6));
        let _ = send_mouse_abs(saved.x, saved.y);
        unsafe {
            let _ = SetCursorPos(saved.x, saved.y);
        }
    }
    Ok(())
}

#[cfg(not(windows))]
#[allow(clippy::too_many_arguments)]
fn dispatch_mouse_scroll(
    _req: &NativeRequest,
    _cancelled: &AtomicBool,
    _x: i32,
    _y: i32,
    _delta: i32,
    _horizontal: bool,
    _modifiers: &[KeySpec],
    _restore_cursor: bool,
) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
}

#[cfg(windows)]
#[allow(clippy::too_many_arguments)]
fn dispatch_mouse_drag(
    req: &NativeRequest,
    cancelled: &AtomicBool,
    x1: i32,
    y1: i32,
    x2: i32,
    y2: i32,
    btn: desktop::MouseButton,
    modifiers: &[KeySpec],
    restore_cursor: bool,
) -> Result<()> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::WindowsAndMessaging::{GetCursorPos, SetCursorPos};

    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x1, y1)?;
    check_point_in_hwnd(req, x2, y2)?;

    let mut saved = POINT::default();
    let have_saved = restore_cursor && unsafe { GetCursorPos(&mut saved).is_ok() };
    let mod_guard = ModifierGuard::hold(req, cancelled, modifiers)?;

    send_mouse_abs(x1, y1)?;
    std::thread::sleep(Duration::from_millis(8));
    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x1, y1)?;

    desktop::send_mouse_button_with_tracker(btn, true)?;
    let guard = desktop::ButtonGuard::global(btn);
    std::thread::sleep(Duration::from_millis(12));

    let dist = ((x2 - x1) as f64).hypot((y2 - y1) as f64).max(1.0);
    let steps = ((dist / 16.0).ceil() as i32).clamp(8, 36);
    for i in 1..=steps {
        check(req, cancelled, true)?;
        let t = i as f64 / steps as f64;
        let ix = (x1 as f64 + (x2 - x1) as f64 * t).round() as i32;
        let iy = (y1 as f64 + (y2 - y1) as f64 * t).round() as i32;
        send_mouse_abs(ix, iy)?;
        std::thread::sleep(Duration::from_millis(3));
    }
    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x2, y2)?;
    std::thread::sleep(Duration::from_millis(8));
    guard.release();
    mod_guard.release_all();

    if have_saved {
        std::thread::sleep(Duration::from_millis(6));
        let _ = send_mouse_abs(saved.x, saved.y);
        unsafe {
            let _ = SetCursorPos(saved.x, saved.y);
        }
    }
    Ok(())
}

#[cfg(not(windows))]
#[allow(clippy::too_many_arguments)]
fn dispatch_mouse_drag(
    _req: &NativeRequest,
    _cancelled: &AtomicBool,
    _x1: i32,
    _y1: i32,
    _x2: i32,
    _y2: i32,
    _btn: desktop::MouseButton,
    _modifiers: &[KeySpec],
    _restore_cursor: bool,
) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
}

#[cfg(any(windows, test))]
fn build_stroke_move_release_events(
    points: &[[i32; 2]],
    vx: i32,
    vy: i32,
    vw: i32,
    vh: i32,
) -> Vec<(i32, i32, u32)> {
    const MOVE_NOCOALESCE_ABS_VDESK: u32 = 0x0001 | 0x2000 | 0x8000 | 0x4000;
    const LEFTUP: u32 = 0x0004;
    let mut events = Vec::with_capacity(points.len());
    for &[x, y] in points.iter().skip(1) {
        let (nx, ny) = normalize_virtual_desktop_xy(x, y, vx, vy, vw, vh);
        events.push((nx, ny, MOVE_NOCOALESCE_ABS_VDESK));
    }
    events.push((0, 0, LEFTUP));
    events
}

#[cfg(windows)]
fn dispatch_draw_strokes(
    req: &NativeRequest,
    cancelled: &AtomicBool,
    strokes: &[Stroke],
    restore_cursor: bool,
) -> Result<Value> {
    use std::time::Instant;
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSE_EVENT_FLAGS, MOUSEINPUT,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        GetCursorPos, GetSystemMetrics, SetCursorPos, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN,
        SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
    };

    let t0 = Instant::now();
    let total_points = validate_draw_strokes(strokes)?;
    check(req, cancelled, true)?;
    // Fail closed upfront if ANY vertex across ANY stroke leaves the authorized HWND or hits shell/credential surface.
    for stroke in strokes {
        for &[x, y] in &stroke.points {
            check_point_in_hwnd(req, x, y)?;
        }
    }

    let mut saved = POINT::default();
    let have_saved = restore_cursor && unsafe { GetCursorPos(&mut saved).is_ok() };
    let (vx, vy, vw, vh) = unsafe {
        (
            GetSystemMetrics(SM_XVIRTUALSCREEN),
            GetSystemMetrics(SM_YVIRTUALSCREEN),
            GetSystemMetrics(SM_CXVIRTUALSCREEN),
            GetSystemMetrics(SM_CYVIRTUALSCREEN),
        )
    };

    let btn = desktop::MouseButton::Left;
    for (idx, stroke) in strokes.iter().enumerate() {
        check(req, cancelled, true)?;
        for &[x, y] in &stroke.points {
            check_point_in_hwnd(req, x, y)?;
        }
        let [sx, sy] = stroke.points[0];
        send_mouse_abs(sx, sy)?;
        desktop::send_mouse_button_with_tracker(btn, true)?;
        let guard = desktop::ButtonGuard::global(btn);
        std::thread::sleep(Duration::from_millis(3));
        check(req, cancelled, true)?;

        let events = build_stroke_move_release_events(&stroke.points, vx, vy, vw, vh);
        let packet: Vec<INPUT> = events
            .into_iter()
            .map(|(dx, dy, flags)| INPUT {
                r#type: INPUT_MOUSE,
                Anonymous: INPUT_0 {
                    mi: MOUSEINPUT {
                        dx,
                        dy,
                        mouseData: 0,
                        dwFlags: MOUSE_EVENT_FLAGS(flags),
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            })
            .collect();
        let sent = unsafe { SendInput(&packet, std::mem::size_of::<INPUT>() as i32) };
        if sent as usize == packet.len() {
            guard.disarm();
        } else if sent == 0 {
            bail!("uipi_blocked:SendInput returned 0 for draw_strokes.");
        } else {
            bail!(
                "SendInput dispatched {sent}/{} events for draw_strokes.",
                packet.len()
            );
        }
        if idx + 1 < strokes.len() {
            std::thread::sleep(Duration::from_millis(4));
        }
    }

    if have_saved {
        let _ = send_mouse_abs(saved.x, saved.y);
        unsafe {
            let _ = SetCursorPos(saved.x, saved.y);
        }
    }

    Ok(json!({
        "hwnd": req.hwnd,
        "sent": true,
        "verified": false,
        "strokes_sent": strokes.len(),
        "points_sent": total_points,
        "duration_ms": t0.elapsed().as_millis() as u64,
        "message": "Native strokes sent; canvas outcome requires observation."
    }))
}

#[cfg(not(windows))]
fn dispatch_draw_strokes(
    _req: &NativeRequest,
    _cancelled: &AtomicBool,
    _strokes: &[Stroke],
    _restore_cursor: bool,
) -> Result<Value> {
    bail!("not_supported:draw_strokes requires Windows.")
}

#[cfg(windows)]
fn send_mouse_abs(x: i32, y: i32) -> Result<()> {
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_MOVE,
        MOUSEEVENTF_VIRTUALDESK, MOUSEINPUT,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        GetSystemMetrics, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
        SM_YVIRTUALSCREEN,
    };
    let (vx, vy, vw, vh) = unsafe {
        (
            GetSystemMetrics(SM_XVIRTUALSCREEN),
            GetSystemMetrics(SM_YVIRTUALSCREEN),
            GetSystemMetrics(SM_CXVIRTUALSCREEN),
            GetSystemMetrics(SM_CYVIRTUALSCREEN),
        )
    };
    let (nx, ny) = normalize_virtual_desktop_xy(x, y, vx, vy, vw, vh);
    let input = INPUT {
        r#type: INPUT_MOUSE,
        Anonymous: INPUT_0 {
            mi: MOUSEINPUT {
                dx: nx,
                dy: ny,
                mouseData: 0,
                dwFlags: MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time: 0,
                dwExtraInfo: 0,
            },
        },
    };
    let sent = unsafe { SendInput(&[input], std::mem::size_of::<INPUT>() as i32) };
    if sent != 1 {
        bail!("SendInput failed for mouse move.");
    }
    Ok(())
}

pub(crate) fn clipboard_sequence_number() -> u32 {
    desktop::clipboard_sequence_number()
}

fn clipboard_owner_root_hwnd() -> Option<isize> {
    desktop::clipboard_owner_root_hwnd()
}

fn should_read_back_clipboard(
    authorized_hwnd: isize,
    seq_before: u32,
    seq_after_write: u32,
    seq_now: u32,
    owner_root: Option<isize>,
) -> bool {
    authorized_hwnd > 0
        && seq_after_write != seq_before
        && seq_now == seq_after_write
        && owner_root == Some(authorized_hwnd)
}

fn should_restore_clipboard(seq_before: u32, seq_after_write: u32, seq_now: u32) -> bool {
    seq_after_write != seq_before && seq_now == seq_after_write
}

fn parse_pointer_modifiers(modifiers: &[String]) -> Result<Vec<KeySpec>> {
    if modifiers.len() > MAX_POINTER_MODIFIERS {
        bail!("At most {MAX_POINTER_MODIFIERS} pointer modifiers are allowed.");
    }
    let mut specs = Vec::with_capacity(modifiers.len());
    for raw in modifiers {
        let key = raw.trim().to_ascii_lowercase();
        let spec = match key.as_str() {
            "ctrl" => KeySpec { vk: VK_CODE_CONTROL, extended: false, is_modifier: true },
            "shift" => KeySpec { vk: VK_CODE_SHIFT, extended: false, is_modifier: true },
            "alt" => KeySpec { vk: VK_CODE_MENU, extended: false, is_modifier: true },
            _ => bail!("Unsupported pointer modifier (allowed: ctrl, shift, alt)."),
        };
        if specs.iter().any(|existing: &KeySpec| existing.vk == spec.vk) {
            bail!("Duplicate pointer modifier.");
        }
        specs.push(spec);
    }
    Ok(specs)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct KeySpec {
    vk: u16,
    extended: bool,
    is_modifier: bool,
}

const VK_CODE_BACK: u16 = 0x08;
const VK_CODE_TAB: u16 = 0x09;
const VK_CODE_RETURN: u16 = 0x0D;
const VK_CODE_SHIFT: u16 = 0x10;
const VK_CODE_CONTROL: u16 = 0x11;
const VK_CODE_MENU: u16 = 0x12;
const VK_CODE_ESCAPE: u16 = 0x1B;
const VK_CODE_SPACE: u16 = 0x20;
const VK_CODE_PRIOR: u16 = 0x21;
const VK_CODE_NEXT: u16 = 0x22;
const VK_CODE_END: u16 = 0x23;
const VK_CODE_HOME: u16 = 0x24;
const VK_CODE_LEFT: u16 = 0x25;
const VK_CODE_UP: u16 = 0x26;
const VK_CODE_RIGHT: u16 = 0x27;
const VK_CODE_DOWN: u16 = 0x28;
const VK_CODE_INSERT: u16 = 0x2D;
const VK_CODE_DELETE: u16 = 0x2E;
const VK_CODE_LWIN: u16 = 0x5B;
const VK_CODE_RWIN: u16 = 0x5C;
const VK_CODE_NUMPAD0: u16 = 0x60;
const VK_CODE_MULTIPLY: u16 = 0x6A;
const VK_CODE_ADD: u16 = 0x6B;
const VK_CODE_SUBTRACT: u16 = 0x6D;
const VK_CODE_DECIMAL: u16 = 0x6E;
const VK_CODE_DIVIDE: u16 = 0x6F;
const VK_CODE_F1: u16 = 0x70;
const VK_CODE_NUMLOCK: u16 = 0x90;
const VK_CODE_LSHIFT: u16 = 0xA0;
const VK_CODE_RSHIFT: u16 = 0xA1;
const VK_CODE_LCONTROL: u16 = 0xA2;
const VK_CODE_RCONTROL: u16 = 0xA3;
const VK_CODE_LMENU: u16 = 0xA4;
const VK_CODE_RMENU: u16 = 0xA5;
const VK_CODE_VOLUME_MUTE: u16 = 0xAD;
const VK_CODE_VOLUME_DOWN: u16 = 0xAE;
const VK_CODE_VOLUME_UP: u16 = 0xAF;
const VK_CODE_MEDIA_NEXT_TRACK: u16 = 0xB0;
const VK_CODE_MEDIA_PREV_TRACK: u16 = 0xB1;
const VK_CODE_MEDIA_PLAY_PAUSE: u16 = 0xB3;
const VK_CODE_OEM_PLUS: u16 = 0xBB;
const VK_CODE_OEM_MINUS: u16 = 0xBD;

fn parse_key_spec(token: &str) -> Option<KeySpec> {
    let key = token.trim().to_ascii_lowercase();
    let spec = match key.as_str() {
        "ctrl" | "control" => KeySpec { vk: VK_CODE_CONTROL, extended: false, is_modifier: true },
        "lctrl" | "lcontrol" => KeySpec { vk: VK_CODE_LCONTROL, extended: false, is_modifier: true },
        "rctrl" | "rcontrol" => KeySpec { vk: VK_CODE_RCONTROL, extended: true, is_modifier: true },
        "alt" | "menu" => KeySpec { vk: VK_CODE_MENU, extended: false, is_modifier: true },
        "lalt" | "lmenu" => KeySpec { vk: VK_CODE_LMENU, extended: false, is_modifier: true },
        "ralt" | "rmenu" | "altgr" => KeySpec { vk: VK_CODE_RMENU, extended: true, is_modifier: true },
        "shift" => KeySpec { vk: VK_CODE_SHIFT, extended: false, is_modifier: true },
        "lshift" => KeySpec { vk: VK_CODE_LSHIFT, extended: false, is_modifier: true },
        "rshift" => KeySpec { vk: VK_CODE_RSHIFT, extended: false, is_modifier: true },
        "win" | "super" | "meta" | "lwin" => KeySpec { vk: VK_CODE_LWIN, extended: true, is_modifier: true },
        "rwin" => KeySpec { vk: VK_CODE_RWIN, extended: true, is_modifier: true },
        "enter" | "return" => KeySpec { vk: VK_CODE_RETURN, extended: false, is_modifier: false },
        "tab" => KeySpec { vk: VK_CODE_TAB, extended: false, is_modifier: false },
        "esc" | "escape" => KeySpec { vk: VK_CODE_ESCAPE, extended: false, is_modifier: false },
        "space" => KeySpec { vk: VK_CODE_SPACE, extended: false, is_modifier: false },
        "backspace" | "bksp" => KeySpec { vk: VK_CODE_BACK, extended: false, is_modifier: false },
        "ins" | "insert" => KeySpec { vk: VK_CODE_INSERT, extended: true, is_modifier: false },
        "del" | "delete" => KeySpec { vk: VK_CODE_DELETE, extended: true, is_modifier: false },
        "home" => KeySpec { vk: VK_CODE_HOME, extended: true, is_modifier: false },
        "end" => KeySpec { vk: VK_CODE_END, extended: true, is_modifier: false },
        "pageup" | "pgup" => KeySpec { vk: VK_CODE_PRIOR, extended: true, is_modifier: false },
        "pagedown" | "pgdn" => KeySpec { vk: VK_CODE_NEXT, extended: true, is_modifier: false },
        "up" => KeySpec { vk: VK_CODE_UP, extended: true, is_modifier: false },
        "down" => KeySpec { vk: VK_CODE_DOWN, extended: true, is_modifier: false },
        "left" => KeySpec { vk: VK_CODE_LEFT, extended: true, is_modifier: false },
        "right" => KeySpec { vk: VK_CODE_RIGHT, extended: true, is_modifier: false },
        "numlock" => KeySpec { vk: VK_CODE_NUMLOCK, extended: true, is_modifier: false },
        "media_play_pause" | "play_pause" | "playpause" => KeySpec { vk: VK_CODE_MEDIA_PLAY_PAUSE, extended: false, is_modifier: false },
        "media_next" | "next_track" => KeySpec { vk: VK_CODE_MEDIA_NEXT_TRACK, extended: false, is_modifier: false },
        "media_prev" | "prev_track" | "previous_track" => KeySpec { vk: VK_CODE_MEDIA_PREV_TRACK, extended: false, is_modifier: false },
        "volume_mute" | "mute" => KeySpec { vk: VK_CODE_VOLUME_MUTE, extended: false, is_modifier: false },
        "volume_up" | "vol_up" => KeySpec { vk: VK_CODE_VOLUME_UP, extended: false, is_modifier: false },
        "volume_down" | "vol_down" => KeySpec { vk: VK_CODE_VOLUME_DOWN, extended: false, is_modifier: false },
        "minus" | "hyphen" | "-" => KeySpec { vk: VK_CODE_OEM_MINUS, extended: false, is_modifier: false },
        "plus" | "equal" | "equals" | "+" => KeySpec { vk: VK_CODE_OEM_PLUS, extended: false, is_modifier: false },
        "numpadadd" | "add" => KeySpec { vk: VK_CODE_ADD, extended: false, is_modifier: false },
        "numpadsubtract" | "subtract" => KeySpec { vk: VK_CODE_SUBTRACT, extended: false, is_modifier: false },
        "numpadmultiply" | "multiply" => KeySpec { vk: VK_CODE_MULTIPLY, extended: false, is_modifier: false },
        "numpaddivide" | "divide" => KeySpec { vk: VK_CODE_DIVIDE, extended: true, is_modifier: false },
        "numpaddecimal" | "decimal" => KeySpec { vk: VK_CODE_DECIMAL, extended: false, is_modifier: false },
        s if s.starts_with("numpad") && s.len() == 7 && s.as_bytes()[6].is_ascii_digit() => {
            KeySpec { vk: VK_CODE_NUMPAD0 + (s.as_bytes()[6] - b'0') as u16, extended: false, is_modifier: false }
        }
        s if s.starts_with("num") && s.len() == 4 && s.as_bytes()[3].is_ascii_digit() => {
            KeySpec { vk: VK_CODE_NUMPAD0 + (s.as_bytes()[3] - b'0') as u16, extended: false, is_modifier: false }
        }
        s if s.starts_with('f') && s.len() >= 2 && s.len() <= 3 => {
            let n: u16 = s[1..].parse().ok()?;
            if !(1..=12).contains(&n) {
                return None;
            }
            KeySpec { vk: VK_CODE_F1 + (n - 1), extended: false, is_modifier: false }
        }
        s if s.len() == 1 && s.as_bytes()[0].is_ascii_alphanumeric() => {
            KeySpec { vk: s.as_bytes()[0].to_ascii_uppercase() as u16, extended: false, is_modifier: false }
        }
        _ => return None,
    };
    Some(spec)
}

fn parse_hotkey_specs(combo: &str) -> Result<Vec<KeySpec>> {
    let trimmed = combo.trim();
    if trimmed.is_empty() {
        bail!("Invalid shortcut.");
    }
    let parts: Vec<&str> = if trimmed == "+" {
        vec!["+"]
    } else if let Some(prefix) = trimmed.strip_suffix("++") {
        let mut v: Vec<&str> = prefix
            .split('+')
            .map(str::trim)
            .collect();
        if v.iter().any(|p| p.is_empty()) {
            bail!("Malformed shortcut.");
        }
        v.push("+");
        v
    } else {
        let v: Vec<&str> = trimmed.split('+').map(str::trim).collect();
        if v.iter().any(|p| p.is_empty()) {
            bail!("Malformed shortcut.");
        }
        v
    };
    let mut specs = Vec::with_capacity(parts.len());
    for part in parts {
        let spec = parse_key_spec(part)
            .ok_or_else(|| anyhow::anyhow!("Unknown key in shortcut."))?;
        if spec.is_modifier && specs.iter().any(|existing: &KeySpec| existing.vk == spec.vk) {
            continue;
        }
        specs.push(spec);
    }
    if specs.is_empty() {
        bail!("Invalid shortcut.");
    }
    Ok(specs)
}

trait KeyInputSink {
    fn send_key(&mut self, spec: KeySpec, key_up: bool) -> Result<()>;
    fn sleep_ms(&mut self, ms: u64);
}

struct PressedKeyGuard<'a, S: KeyInputSink> {
    sink: &'a mut S,
    pressed: Vec<KeySpec>,
}

impl<'a, S: KeyInputSink> PressedKeyGuard<'a, S> {
    fn press(&mut self, spec: KeySpec) -> Result<()> {
        self.sink.send_key(spec, false)?;
        self.pressed.push(spec);
        Ok(())
    }

    fn release_last(&mut self, expected: KeySpec) -> Result<()> {
        if let Some(pos) = self.pressed.iter().rposition(|k| k.vk == expected.vk) {
            let spec = self.pressed.remove(pos);
            self.sink.send_key(spec, true)?;
        }
        Ok(())
    }

    fn release_all_remaining(&mut self) -> Result<()> {
        let mut first_err = None;
        while let Some(spec) = self.pressed.pop() {
            if let Err(err) = self.sink.send_key(spec, true)
                && first_err.is_none()
            {
                first_err = Some(err);
            }
        }
        match first_err {
            Some(err) => Err(err),
            None => Ok(()),
        }
    }
}

impl<S: KeyInputSink> Drop for PressedKeyGuard<'_, S> {
    fn drop(&mut self) {
        while let Some(spec) = self.pressed.pop() {
            let _ = self.sink.send_key(spec, true);
        }
    }
}

fn dispatch_hotkey_with_sink<S, F>(specs: &[KeySpec], sink: &mut S, mut check_step: F) -> Result<()>
where
    S: KeyInputSink,
    F: FnMut() -> Result<()>,
{
    if specs.is_empty() {
        bail!("Invalid shortcut.");
    }
    let mut guard = PressedKeyGuard { sink, pressed: Vec::with_capacity(specs.len()) };
    if specs.len() == 1 {
        let key = specs[0];
        check_step()?;
        guard.press(key)?;
        guard.sink.sleep_ms(8);
        let step_res = check_step();
        let rel_res = guard.release_last(key);
        step_res?;
        rel_res?;
        return Ok(());
    }

    let (mods, main_keys) = specs.split_at(specs.len() - 1);
    for &m in mods {
        check_step()?;
        guard.press(m)?;
    }
    guard.sink.sleep_ms(10);

    for &main in main_keys {
        check_step()?;
        guard.press(main)?;
        guard.sink.sleep_ms(10);
        let step_res = check_step();
        guard.release_last(main)?;
        step_res?;
    }
    guard.sink.sleep_ms(6);

    guard.release_all_remaining()?;
    Ok(())
}

#[cfg(windows)]
struct WinKeySink;

#[cfg(windows)]
impl KeyInputSink for WinKeySink {
    fn send_key(&mut self, spec: KeySpec, key_up: bool) -> Result<()> {
        desktop::send_vk_with_tracker(spec.vk, spec.extended, key_up)
            .map_err(|e| anyhow::anyhow!("{e}"))
    }

    fn sleep_ms(&mut self, ms: u64) {
        std::thread::sleep(Duration::from_millis(ms));
    }
}

#[cfg(windows)]
fn dispatch_hotkey(req: &NativeRequest, cancelled: &AtomicBool, keys: &str) -> Result<()> {
    let specs = parse_hotkey_specs(keys)?;
    let mut sink = WinKeySink;
    dispatch_hotkey_with_sink(&specs, &mut sink, || check(req, cancelled, true))
}

#[cfg(not(windows))]
fn dispatch_hotkey(_req: &NativeRequest, _cancelled: &AtomicBool, _keys: &str) -> Result<()> {
    bail!("not_supported:Hotkey dispatch requires Windows.")
}

const BLOCKED_LAUNCH_STEMS: &[&str] = &[
    "powershell", "pwsh", "cmd", "terminal", "wt",
    "task manager", "command prompt", "registry editor", "git bash",
    "windows terminal", "windows powershell", "credential manager",
    "group policy", "local security policy",
    "mmc", "secpol", "gpedit", "regedit", "taskmgr",
    "regsvr32", "rundll32", "certutil", "bitsadmin", "schtasks",
    "consent", "logonui", "credentialuibroker", "lockapp",
    // Defense-in-depth launch-block safeguard retained after BUADive dependency removal.
    "cmdkey", "runas", "nikki", "buadive", "wscript", "cscript", "mshta",
    "1password", "bitwarden", "keepass", "lastpass", "dashlane",
    "enpass", "nordpass", "roboform", "protonpass", "keeper", "keypass",
];

const BLOCKED_LAUNCH_EXACT_STEMS: &[&str] = &[
    "tor", "tor browser", "wsl", "bash", "git-bash", "sh", "reg",
];

const BLOCKED_LAUNCH_EXTENSIONS: &[&str] = &[
    "bat", "cmd", "ps1", "vbs", "vbe", "js", "jse", "wsf", "wsh", "hta", "msc", "reg", "scr", "pif",
];

const SENSITIVE_SHORTCUT_HINTS: &[&str] = &[
    "manager", "prompt", "shell", "admin", "console", "terminal", "editor",
    "policy", "reg", "script", "pass", "vault", "cred", "tor", "git", "bash",
    "wsl", "system32", "syswow64",
];

fn extract_launch_executable(raw: &str) -> String {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return String::new();
    }
    let first = if let Some(rest) = trimmed.strip_prefix('"') {
        rest.split('"').next().unwrap_or("")
    } else if let Some(pos) = trimmed.to_ascii_lowercase().find(".exe ") {
        &trimmed[..pos + 4]
    } else if let Some(pos) = trimmed.to_ascii_lowercase().find(".lnk ") {
        &trimmed[..pos + 4]
    } else {
        trimmed
    };
    let normalized = first.replace('/', "\\");
    normalized
        .rsplit('\\')
        .next()
        .unwrap_or(&normalized)
        .trim()
        .to_ascii_lowercase()
}

const APPROVED_DEV_ADMIN_EXACT: &[&str] = &[
    "taskmgr", "task manager", "cmd", "command prompt",
    "windows terminal", "wt", "windowsterminal", "git bash", "git-bash", "bash",
];

fn is_approved_dev_admin_token(raw: &str) -> bool {
    let lower = raw.trim().to_ascii_lowercase();
    if lower.is_empty() {
        return false;
    }
    let basename = extract_launch_executable(&lower);
    if let Some((_, ext)) = basename.rsplit_once('.')
        && BLOCKED_LAUNCH_EXTENSIONS.contains(&ext)
    {
        return false;
    }
    let stem_raw = basename.strip_suffix(".exe").or_else(|| basename.strip_suffix(".lnk")).unwrap_or(&basename).trim();
    let stem_full = lower.strip_suffix(".exe").or_else(|| lower.strip_suffix(".lnk")).unwrap_or(&lower).trim();
    APPROVED_DEV_ADMIN_EXACT.contains(&stem_raw) || APPROVED_DEV_ADMIN_EXACT.contains(&stem_full)
}

fn is_allowed_approved_dev_admin_entry(
    app: &str,
    found_name: &str,
    found_target: &str,
    resolved_lnk_targets: Option<&[String]>,
) -> bool {
    if !is_approved_dev_admin_token(app) || !is_approved_dev_admin_token(found_name) {
        return false;
    }
    let is_lnk = extract_launch_executable(found_target).ends_with(".lnk");
    if is_lnk {
        let Some(targets) = resolved_lnk_targets else {
            return false;
        };
        if targets.is_empty() {
            return false;
        }
        return targets.iter().all(|t| is_approved_dev_admin_token(t));
    }
    is_approved_dev_admin_token(found_target)
}

fn is_blocked_launch_app(name: &str) -> bool {
    let lower = name.trim().to_ascii_lowercase();
    if lower.is_empty() {
        return false;
    }
    let basename = extract_launch_executable(&lower);
    if let Some((_, ext)) = basename.rsplit_once('.')
        && BLOCKED_LAUNCH_EXTENSIONS.contains(&ext)
    {
        return true;
    }
    let stem_raw = basename.strip_suffix(".exe").or_else(|| basename.strip_suffix(".lnk")).unwrap_or(&basename).trim();
    let stem_full = lower.strip_suffix(".exe").or_else(|| lower.strip_suffix(".lnk")).unwrap_or(&lower).trim();
    for candidate in [stem_raw, stem_full] {
        if BLOCKED_LAUNCH_EXACT_STEMS.contains(&candidate) {
            return true;
        }
        if BLOCKED_LAUNCH_STEMS.iter().any(|b| candidate.contains(b)) {
            return true;
        }
    }
    false
}

fn read_u16_le(bytes: &[u8], off: usize) -> Option<u16> {
    let slice = bytes.get(off..off + 2)?;
    Some(u16::from_le_bytes([slice[0], slice[1]]))
}

fn read_u32_le(bytes: &[u8], off: usize) -> Option<u32> {
    let slice = bytes.get(off..off + 4)?;
    Some(u32::from_le_bytes([slice[0], slice[1], slice[2], slice[3]]))
}

fn read_cstr_ascii(bytes: &[u8], off: usize) -> Option<String> {
    if off >= bytes.len() {
        return None;
    }
    let end = bytes[off..].iter().position(|&b| b == 0)?;
    Some(String::from_utf8_lossy(&bytes[off..off + end]).into_owned())
}

fn read_cstr_utf16(bytes: &[u8], off: usize) -> Option<String> {
    if off >= bytes.len() {
        return None;
    }
    let mut units = Vec::new();
    let mut pos = off;
    while pos + 1 < bytes.len() {
        let u = u16::from_le_bytes([bytes[pos], bytes[pos + 1]]);
        if u == 0 {
            return Some(String::from_utf16_lossy(&units));
        }
        units.push(u);
        pos += 2;
    }
    None
}

/// Bounds-checked pure-Rust MS-SHLLINK target/argument extractor.
fn parse_lnk_targets(bytes: &[u8]) -> Option<Vec<String>> {
    // Header must be 76 bytes with HeaderSize == 0x4C.
    if bytes.len() < 76 || read_u32_le(bytes, 0)? != 0x4C {
        return None;
    }
    let flags = read_u32_le(bytes, 20)?;
    let has_id_list = (flags & 0x01) != 0;
    let has_link_info = (flags & 0x02) != 0;
    let has_name = (flags & 0x04) != 0;
    let has_rel_path = (flags & 0x08) != 0;
    let has_working_dir = (flags & 0x10) != 0;
    let has_args = (flags & 0x20) != 0;
    let has_icon = (flags & 0x40) != 0;
    let is_unicode = (flags & 0x80) != 0;

    let mut pos = 76usize;
    let mut out = Vec::new();

    if has_id_list {
        let list_len = read_u16_le(bytes, pos)? as usize;
        pos = pos.checked_add(2)?.checked_add(list_len)?;
        if pos > bytes.len() {
            return None;
        }
    }

    if has_link_info {
        let info_start = pos;
        let info_size = read_u32_le(bytes, info_start)? as usize;
        let info_hdr_size = read_u32_le(bytes, info_start.checked_add(4)?)? as usize;
        let info_end = info_start.checked_add(info_size)?;
        if info_size < 28 || info_hdr_size < 28 || info_end > bytes.len() {
            return None;
        }
        let local_base_off = read_u32_le(bytes, info_start + 16)? as usize;
        if local_base_off != 0
            && let Some(s) = read_cstr_ascii(bytes, info_start.checked_add(local_base_off)?)
            && !s.is_empty()
        {
            out.push(s);
        }
        let common_suffix_off = read_u32_le(bytes, info_start + 24)? as usize;
        if common_suffix_off != 0
            && let Some(s) = read_cstr_ascii(bytes, info_start.checked_add(common_suffix_off)?)
            && !s.is_empty()
        {
            out.push(s);
        }
        if info_hdr_size >= 36 {
            let local_base_u_off = read_u32_le(bytes, info_start + 28)? as usize;
            if local_base_u_off != 0
                && let Some(s) = read_cstr_utf16(bytes, info_start.checked_add(local_base_u_off)?)
                && !s.is_empty()
            {
                out.push(s);
            }
            let common_suffix_u_off = read_u32_le(bytes, info_start + 32)? as usize;
            if common_suffix_u_off != 0
                && let Some(s) = read_cstr_utf16(bytes, info_start.checked_add(common_suffix_u_off)?)
                && !s.is_empty()
            {
                out.push(s);
            }
        }
        pos = info_end;
    }

    for (present, collect) in [
        (has_name, false),
        (has_rel_path, true),
        (has_working_dir, false),
        (has_args, true),
        (has_icon, true),
    ] {
        if !present {
            continue;
        }
        let count = read_u16_le(bytes, pos)? as usize;
        pos = pos.checked_add(2)?;
        let byte_len = if is_unicode { count.checked_mul(2)? } else { count };
        let end = pos.checked_add(byte_len)?;
        if end > bytes.len() {
            return None;
        }
        if collect {
            let text = if is_unicode {
                let units: Vec<u16> = bytes[pos..end]
                    .as_chunks::<2>()
                    .0
                    .iter()
                    .map(|c| u16::from_le_bytes([c[0], c[1]]))
                    .collect();
                String::from_utf16_lossy(&units)
            } else {
                String::from_utf8_lossy(&bytes[pos..end]).into_owned()
            };
            if !text.trim().is_empty() {
                out.push(text);
            }
        }
        pos = end;
    }

    // Parse trailing ExtraData blocks for EnvironmentVariableDataBlock (0xA0000001).
    while pos.checked_add(4).is_some_and(|n| n <= bytes.len()) {
        let block_size = match read_u32_le(bytes, pos) {
            Some(sz) if sz >= 4 => sz as usize,
            _ => break,
        };
        let Some(block_end) = pos.checked_add(block_size) else {
            break;
        };
        if block_end > bytes.len() {
            break;
        }
        if block_size >= 788 && read_u32_le(bytes, pos + 4) == Some(0xA000_0001) {
            if let Some(s) = read_cstr_ascii(&bytes[..pos + 268], pos + 8)
                && !s.is_empty()
            {
                out.push(s);
            }
            if let Some(s) = read_cstr_utf16(&bytes[..pos + 788], pos + 268)
                && !s.is_empty()
            {
                out.push(s);
            }
        }
        pos = block_end;
    }

    Some(out)
}

fn looks_sensitive_shortcut(app: &str, name: &str, target: &str) -> bool {
    [app, name, target].iter().any(|s| {
        let low = s.to_ascii_lowercase();
        SENSITIVE_SHORTCUT_HINTS.iter().any(|hint| low.contains(hint))
    })
}

fn is_blocked_launch_entry(
    app: &str,
    found_name: &str,
    found_target: &str,
    resolved_lnk_targets: Option<&[String]>,
) -> bool {
    if is_blocked_launch_app(app)
        || is_blocked_launch_app(found_name)
        || is_blocked_launch_app(found_target)
    {
        return true;
    }
    let is_lnk = extract_launch_executable(found_target).ends_with(".lnk");
    if is_lnk {
        match resolved_lnk_targets {
            Some(targets) => {
                if targets.iter().any(|t| is_blocked_launch_app(t)) {
                    return true;
                }
            }
            None => {
                if looks_sensitive_shortcut(app, found_name, found_target) {
                    return true;
                }
            }
        }
    }
    false
}

fn read_lnk_targets_safe(path: &str) -> Option<Vec<String>> {
    let p = Path::new(path);
    let ext = p.extension()?.to_str()?;
    if !ext.eq_ignore_ascii_case("lnk") {
        return None;
    }
    let meta = std::fs::metadata(p).ok()?;
    if meta.len() > 65_536 {
        return None;
    }
    let bytes = std::fs::read(p).ok()?;
    parse_lnk_targets(&bytes)
}

pub(crate) fn action_requires_target_window(action: &NativeAction) -> bool {
    match action {
        NativeAction::Launch { .. }
        | NativeAction::ScreenInfo {}
        | NativeAction::ClipboardRead {}
        | NativeAction::ClipboardWrite { .. }
        | NativeAction::ClipboardMeta {}
        | NativeAction::SystemKey { .. }
        | NativeAction::SetVolume { .. }
        | NativeAction::SetMute { .. }
        | NativeAction::AudioState {}
        | NativeAction::WaitWindowEvent { .. }
        | NativeAction::WaitMs { .. } => false,
        NativeAction::RunSteps { steps, .. } => steps.iter().any(action_requires_target_window),
        _ => true,
    }
}

pub(crate) fn action_requires_foreground(action: &NativeAction) -> bool {
    if !action_requires_target_window(action) {
        return false;
    }
    match action {
        NativeAction::Focus {} | NativeAction::MoveToMonitor { .. } => false,
        NativeAction::RunSteps { steps, .. } => steps.iter().any(action_requires_foreground),
        NativeAction::Manage { action } => !matches!(
            action.as_str(),
            "minimize"
                | "maximize"
                | "restore"
                | "snap_left"
                | "snap_right"
                | "snap_top_left"
                | "snap_top_right"
                | "snap_bottom_left"
                | "snap_bottom_right"
                | "center"
                | "pin_top"
                | "unpin_top"
        ),
        _ => true,
    }
}

pub(crate) const POINTER_EVENTS: &[&str] = &[
    "position", "move", "down", "up", "click", "right_click", "double_click", "scroll", "ctrl_down", "ctrl_up",
];

#[cfg(windows)]
pub(crate) fn pointer(event: &str, x: i32, y: i32) -> Result<Value> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSEEVENTF_WHEEL, MOUSEINPUT,
    };
    use windows::Win32::UI::WindowsAndMessaging::GetCursorPos;

    let position = || -> Result<(i32, i32)> {
        let mut at = POINT::default();
        unsafe { GetCursorPos(&mut at) }?;
        Ok((at.x, at.y))
    };
    let press = |button: desktop::MouseButton, times: u8| -> Result<()> {
        for _ in 0..times {
            desktop::send_mouse_button_with_tracker(button, true)?;
            desktop::send_mouse_button_with_tracker(button, false)?;
        }
        Ok(())
    };
    let releases = matches!(event, "position" | "up" | "ctrl_up");
    if !releases && position()? == (0, 0) {
        bail!("failsafe:The pointer is in the stop corner.");
    }
    match event {
        "position" => {}
        "move" => {
            if !(-32_768..=32_768).contains(&x) || !(-32_768..=32_768).contains(&y) {
                bail!("invalid_args:Pointer move coordinates are out of range.");
            }
            send_mouse_abs(x, y)?;
        }
        "down" => desktop::send_mouse_button_with_tracker(desktop::MouseButton::Left, true)?,
        "up" => desktop::send_mouse_button_with_tracker(desktop::MouseButton::Left, false)?,
        "click" => press(desktop::MouseButton::Left, 1)?,
        "right_click" => press(desktop::MouseButton::Right, 1)?,
        "double_click" => press(desktop::MouseButton::Left, 2)?,
        "ctrl_down" => desktop::send_vk_with_tracker(0x11, false, false)?,
        "ctrl_up" => desktop::send_vk_with_tracker(0x11, false, true)?,
        "scroll" => {
            if y == 0 || !(-1200..=1200).contains(&y) {
                bail!("invalid_args:Pointer scroll delta must be non-zero and within -1200..=1200.");
            }
            let input = INPUT {
                r#type: INPUT_MOUSE,
                Anonymous: INPUT_0 {
                    mi: MOUSEINPUT {
                        dx: 0,
                        dy: 0,
                        mouseData: y as u32,
                        dwFlags: MOUSEEVENTF_WHEEL,
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            };
            if unsafe { SendInput(&[input], std::mem::size_of::<INPUT>() as i32) } != 1 {
                bail!("uipi_blocked:Windows refused the scroll input.");
            }
        }
        _ => bail!("Unsupported pointer event."),
    }
    let (at_x, at_y) = position()?;
    Ok(json!({ "x": at_x, "y": at_y }))
}

#[cfg(not(windows))]
pub(crate) fn pointer(_event: &str, _x: i32, _y: i32) -> Result<Value> {
    bail!("not_supported:Pointer control requires Windows.")
}

/// Called only after the async privacy check, on a blocking worker. Input state is
/// released on every error, cancellation, or unwind; successful sends are not
/// represented as verified application effects.
#[allow(dead_code)]
pub fn execute(req: NativeRequest, cancelled: &AtomicBool) -> Result<Value> {
    let empty = HashSet::new();
    execute_with_context(req, cancelled, None, &empty)
}

/// Executes a validated native action, optionally pinning `ClipboardRead` to an
/// already-verified clipboard owner root HWND when the request itself has no
/// target window (`hwnd == 0, pid == 0`).
#[allow(dead_code)]
pub(crate) fn execute_with_clipboard_owner(
    req: NativeRequest,
    cancelled: &AtomicBool,
    expected_clipboard_owner: Option<isize>,
) -> Result<Value> {
    let empty = HashSet::new();
    execute_with_context(req, cancelled, expected_clipboard_owner, &empty)
}

/// Executes a validated native action with clipboard-owner pinning and the
/// sidecar's excluded PID set for privacy checks (e.g. `wait_window_event`).
#[allow(dead_code)]
pub(crate) fn execute_with_context(
    req: NativeRequest,
    cancelled: &AtomicBool,
    expected_clipboard_owner: Option<isize>,
    exclude_pids: &HashSet<u32>,
) -> Result<Value> {
    execute_with_context_and_guards(req, cancelled, expected_clipboard_owner, exclude_pids, false, None)
}

/// Executes a validated native action with clipboard-owner pinning, excluded PIDs,
/// and whether `has_secret_control` has already been verified negative for `paste_text`.
pub(crate) fn execute_with_context_and_guards(
    req: NativeRequest,
    cancelled: &AtomicBool,
    expected_clipboard_owner: Option<isize>,
    exclude_pids: &HashSet<u32>,
    paste_secret_verified: bool,
    keyboard_guard: KeyboardGuard<'_>,
) -> Result<Value> {
    struct Release;
    impl Drop for Release { fn drop(&mut self) { let _ = desktop::emergency_release_all_inputs(); } }
    let _release = Release;
    check(&req, cancelled, action_requires_foreground(&req.action))?;
    match &req.action {
        NativeAction::Focus {} => {
            desktop::focus_window_by_hwnd(req.hwnd)?;
            if cancelled.load(Ordering::Acquire) {
                bail!("cancelled:Operation cancelled; delivery is uncertain.");
            }
            let verified = crate::is_valid_window(req.hwnd)
                && crate::hwnd_pid(req.hwnd) == Some(req.pid)
                && foreground_hwnd() == req.hwnd;
            return Ok(json!({
                "hwnd": req.hwnd,
                "sent": true,
                "verified": verified,
                "window_ready": verified,
                "message": if verified {
                    "Window focused."
                } else {
                    "Focus request sent; foreground window was not confirmed."
                }
            }));
        }
        NativeAction::Click { x, y, button, clicks, modifiers, restore_cursor } => {
            let btn = match button.as_str() {
                "right" => desktop::MouseButton::Right,
                "middle" => desktop::MouseButton::Middle,
                _ => desktop::MouseButton::Left,
            };
            let mod_specs = parse_pointer_modifiers(modifiers)?;
            dispatch_mouse_click(&req, cancelled, *x, *y, btn, *clicks, &mod_specs, *restore_cursor)?;
        }
        NativeAction::Move { x, y, modifiers, relative } => {
            let mod_specs = parse_pointer_modifiers(modifiers)?;
            dispatch_mouse_move(&req, cancelled, *x, *y, &mod_specs, *relative)?;
        }
        NativeAction::Scroll { x, y, delta, horizontal, modifiers, restore_cursor } => {
            let mod_specs = parse_pointer_modifiers(modifiers)?;
            dispatch_mouse_scroll(&req, cancelled, *x, *y, *delta, *horizontal, &mod_specs, *restore_cursor)?;
        }
        NativeAction::Drag { x1, y1, x2, y2, button, modifiers, restore_cursor } => {
            let btn = button.unwrap_or(desktop::MouseButton::Left);
            let mod_specs = parse_pointer_modifiers(modifiers)?;
            dispatch_mouse_drag(&req, cancelled, *x1, *y1, *x2, *y2, btn, &mod_specs, *restore_cursor)?;
        }
        NativeAction::DrawStrokes { strokes, restore_cursor } => {
            return dispatch_draw_strokes(&req, cancelled, strokes, *restore_cursor);
        }
        NativeAction::Type { text, press_enter, delay_ms } => {
            // Recheck identity/focus per small chunk (or per char when paced) so Stop
            // and human focus changes cannot leave a long queued keyboard payload executing.
            let pace = delay_ms.unwrap_or(0);
            if pace == 0 {
                for chunk in chunk_type_text(text, TYPE_CHUNK_CHARS) {
                    check(&req, cancelled, true)?;
                    desktop::type_unicode_text(chunk)?;
                }
            } else {
                for ch in text.chars() {
                    check(&req, cancelled, true)?;
                    desktop::type_unicode_text(&ch.to_string())?;
                    std::thread::sleep(Duration::from_millis(u64::from(pace)));
                }
            }
            if *press_enter {
                check(&req, cancelled, true)?;
                dispatch_hotkey(&req, cancelled, "enter")?;
            }
        }
        NativeAction::PasteText { text, restore_clipboard } => {
            return dispatch_paste_text(&req, cancelled, text, *restore_clipboard, paste_secret_verified);
        }
        NativeAction::WaitMs { ms } => {
            return dispatch_wait_ms(&req, cancelled, *ms);
        }
        NativeAction::RunSteps { steps, stop_on_error } => {
            return dispatch_run_steps(
                &req,
                cancelled,
                steps,
                *stop_on_error,
                exclude_pids,
                paste_secret_verified,
                keyboard_guard,
            );
        }
        NativeAction::Hotkey { keys } => {
            dispatch_hotkey(&req, cancelled, keys)?;
        }
        NativeAction::Browser { .. } | NativeAction::Find { .. } => {
            bail!("invalid_args:Staged actions run one step at a time.");
        }
        NativeAction::SystemKey { key, presses } => {
            let vk = system_key_vk(key).ok_or_else(|| anyhow::anyhow!("Unsupported system key."))?;
            let before = system_state::read(key);
            if system_state::already_done(key, &before) {
                return Ok(before.report(false, true));
            }
            if before.media.is_none() && matches!(key.as_str(), "media_play" | "media_pause") {
                return Ok(before.report(false, false));
            }
            for _ in 0..*presses {
                if cancelled.load(Ordering::Acquire) {
                    bail!("cancelled:Operation cancelled.");
                }
                desktop::send_vk_with_tracker(vk, true, false)?;
                desktop::send_vk_with_tracker(vk, true, true)?;
                std::thread::sleep(Duration::from_millis(4));
            }
            let tries = if key.starts_with("volume_") { 10 } else if before.media.is_none() { 1 } else { 40 };
            let mut after = system_state::read(key);
            for _ in 1..tries {
                if system_state::confirmed(key, &before, &after) || cancelled.load(Ordering::Acquire) {
                    break;
                }
                std::thread::sleep(Duration::from_millis(100));
                after = system_state::read(key);
            }
            let verified = system_state::confirmed(key, &before, &after);
            return Ok(after.report(true, verified));
        }
        NativeAction::SetVolume { percent } => {
            if cancelled.load(Ordering::Acquire) {
                bail!("cancelled:Operation cancelled.");
            }
            let after = system_state::set_volume(*percent);
            let verified = system_state::volume_matches(*percent, &after);
            return Ok(after.report(true, verified));
        }
        NativeAction::SetMute { muted } => {
            if cancelled.load(Ordering::Acquire) {
                bail!("cancelled:Operation cancelled.");
            }
            let after = system_state::set_mute(*muted);
            let verified = system_state::mute_matches(*muted, &after);
            return Ok(after.report(true, verified));
        }
        NativeAction::AudioState {} => {
            if cancelled.load(Ordering::Acquire) {
                bail!("cancelled:Operation cancelled.");
            }
            let state = system_state::read_all();
            let verified = state.volume.is_some() || state.muted.is_some() || state.media.is_some();
            return Ok(state.report(false, verified));
        }
        NativeAction::OcrWindow { region, max_chars } => {
            check(&req, cancelled, true)?;
            let result = crate::ocr::ocr_window(
                req.hwnd,
                *region,
                max_chars.unwrap_or(crate::ocr::DEFAULT_MAX_OCR_CHARS),
            )?;
            check(&req, cancelled, true)?;
            return Ok(result);
        }
        NativeAction::FindTextOnWindow { query, region, max_matches } => {
            check(&req, cancelled, true)?;
            let result = crate::ocr::find_text_on_window(
                req.hwnd,
                query,
                *region,
                max_matches.unwrap_or(crate::ocr::DEFAULT_MAX_OCR_MATCHES),
            )?;
            check(&req, cancelled, true)?;
            return Ok(result);
        }
        NativeAction::MoveToMonitor { monitor } => {
            let result = move_window_to_monitor(req.hwnd, req.pid, *monitor)?;
            if cancelled.load(Ordering::Acquire) {
                bail!("cancelled:Operation cancelled; delivery is uncertain.");
            }
            return Ok(result);
        }
        NativeAction::WaitWindowEvent { timeout_ms, poll_ms } => {
            let result = wait_for_window_event(
                req.hwnd,
                timeout_ms.unwrap_or(DEFAULT_EVENT_WAIT_MS),
                poll_ms.unwrap_or(50),
                cancelled,
                exclude_pids,
            )?;
            return Ok(result);
        }
        NativeAction::Manage { action } => {
            match action.as_str() {
                "snap_left"
                | "snap_right"
                | "snap_top_left"
                | "snap_top_right"
                | "snap_bottom_left"
                | "snap_bottom_right"
                | "center" => apply_layout_hwnd(req.hwnd, action)?,
                "pin_top" => set_topmost_hwnd(req.hwnd, true)?,
                "unpin_top" => set_topmost_hwnd(req.hwnd, false)?,
                _ => {
                    desktop::manage_window_hwnd(req.hwnd, match action.as_str() {
                        "minimize" => WindowAction::Minimize,
                        "maximize" => WindowAction::Maximize,
                        "restore" => WindowAction::Restore,
                        "close" => WindowAction::Close,
                        _ => unreachable!("validated action"),
                    })?;
                    if action == "restore" {
                        let _ = recover_offscreen_window_hwnd(req.hwnd);
                    }
                }
            }
            if cancelled.load(Ordering::Acquire) {
                bail!("cancelled:Operation cancelled; delivery is uncertain.");
            }
            let verified = verify_manage_window_state(req.hwnd, req.pid, action);
            return Ok(json!({
                "hwnd": req.hwnd,
                "sent": true,
                "verified": verified,
                "message": if verified {
                    format!("Window {action} verified.")
                } else {
                    format!("Window {action} sent; resulting state was not confirmed.")
                }
            }));
        }
        NativeAction::ClipboardRead {} => {
            let owner_hwnd = match expected_clipboard_owner {
                Some(hwnd) if hwnd > 0 => hwnd,
                _ if req.hwnd > 0 => req.hwnd,
                _ => clipboard_owner_root_hwnd()
                    .ok_or_else(|| anyhow::anyhow!("blocked_window:Unknown clipboard owner."))?,
            };
            let sequence = clipboard_sequence_for(owner_hwnd)?;
            // Only text is exposed; file lists and image content are excluded.
            let value = desktop::clipboard_read(4000)?;
            check(&req, cancelled, false)?;
            if clipboard_sequence_for(owner_hwnd)? != sequence {
                bail!("stale_target:Clipboard changed during read.");
            }
            return Ok(match value {
                desktop::ClipboardContent::Text(text) => json!({"length": text.chars().count(), "text": text, "verified": true}),
                _ => json!({"length": 0, "text": "", "verified": true}),
            });
        }
        NativeAction::ClipboardWrite { text } => {
            let seq_before = clipboard_sequence_number();
            desktop::clipboard_write_text(text)?;
            let seq_after_write = clipboard_sequence_number();
            check(&req, cancelled, false)?;
            let seq_now = clipboard_sequence_number();
            let owner_root = clipboard_owner_root_hwnd();
            // Never read back foreign clipboard bytes if sequence changed or owner is unverified.
            let verified = if should_read_back_clipboard(req.hwnd, seq_before, seq_after_write, seq_now, owner_root) {
                let value = desktop::clipboard_read(4000)?;
                clipboard_sequence_number() == seq_after_write
                    && clipboard_owner_root_hwnd() == Some(req.hwnd)
                    && matches!(value, desktop::ClipboardContent::Text(ref v) if v == text)
            } else {
                false
            };
            return Ok(json!({"length": text.chars().count(), "verified": verified}));
        }
        NativeAction::ClipboardMeta {} => {
            if cancelled.load(Ordering::Acquire) {
                bail!("cancelled:Operation cancelled.");
            }
            let sequence = clipboard_sequence_number();
            let owner_hwnd = clipboard_owner_root_hwnd();
            #[cfg(windows)]
            let has_text = unsafe {
                windows::Win32::System::DataExchange::IsClipboardFormatAvailable(13).is_ok()
            };
            #[cfg(not(windows))]
            let has_text = false;
            return Ok(json!({
                "sequence": sequence,
                "owner_hwnd": owner_hwnd,
                "has_text": has_text,
                "verified": true,
            }));
        }
        NativeAction::Screenshot { mode, out_dir, max_edge, quality, region } => {
            check(&req, cancelled, true)?;
            let opts = crate::window_capture::ScreenshotOptions {
                mode: mode.clone(),
                out_dir: out_dir.clone(),
                max_edge: *max_edge,
                quality: *quality,
                region: *region,
            };
            let capture = crate::window_capture::capture_with_options(req.hwnd, &opts)?;
            if let Err(err) = check(&req, cancelled, true) {
                if let Some(p) = capture.get("path").and_then(|v| v.as_str()) {
                    let _ = std::fs::remove_file(p);
                }
                return Err(err);
            }
            return Ok(capture);
        }
        NativeAction::ScreenInfo {} => {
            return Ok(screen_info());
        }
        NativeAction::Launch { app, approved_dev_admin } => {
            if is_blocked_launch_app(app) && !(*approved_dev_admin && is_approved_dev_admin_token(app)) {
                bail!("blocked_window:Application requires a separate privileged workflow.");
            }
            let catalog = desktop::AppCatalog::default();
            catalog.refresh();
            let found = catalog.search(Some(app), 250).into_iter()
                .find(|item| item.name.eq_ignore_ascii_case(app))
                .ok_or_else(|| anyhow::anyhow!("target_not_found:No exact installed application match."))?;
            let target = found.launch_target();
            let lnk_targets = read_lnk_targets_safe(target);
            let blocked = is_blocked_launch_entry(app, &found.name, target, lnk_targets.as_deref());
            let allowed_override = *approved_dev_admin
                && is_allowed_approved_dev_admin_entry(app, &found.name, target, lnk_targets.as_deref());
            if blocked && !allowed_override {
                bail!("blocked_window:Application requires a separate privileged workflow.");
            }
            check(&req, cancelled, false)?;
            catalog.launch_entry(&found)?;
        }
    }
    if cancelled.load(Ordering::Acquire) { bail!("cancelled:Operation cancelled; delivery is uncertain."); }
    Ok(json!({"hwnd": req.hwnd, "sent": true, "verified": false,
        "message": "Native action sent; application outcome requires observation."}))
}

fn dispatch_wait_ms(req: &NativeRequest, cancelled: &AtomicBool, ms: u64) -> Result<Value> {
    use std::time::Instant;
    let clamped = ms.clamp(1, MAX_WAIT_MS);
    let started = Instant::now();
    let total = Duration::from_millis(clamped);
    let check_fg = req.hwnd > 0;
    loop {
        check(req, cancelled, check_fg)?;
        let elapsed = started.elapsed();
        if elapsed >= total {
            break;
        }
        let slice = total.saturating_sub(elapsed).min(Duration::from_millis(20));
        std::thread::sleep(slice);
    }
    Ok(json!({
        "hwnd": req.hwnd,
        "waited_ms": started.elapsed().as_millis() as u64,
        "verified": true,
    }))
}

fn dispatch_paste_text(
    req: &NativeRequest,
    cancelled: &AtomicBool,
    text: &str,
    restore_clipboard: bool,
    paste_secret_verified: bool,
) -> Result<Value> {
    if text.is_empty() || text.len() > MAX_PASTE_TEXT_BYTES || text.contains('\0') {
        bail!("invalid_args:Paste text must be non-empty, <= {MAX_PASTE_TEXT_BYTES} UTF-8 bytes, and contain no NUL bytes.");
    }
    check(req, cancelled, true)?;
    if !paste_secret_verified {
        bail!("protected_field:Secret control check is required before paste_text.");
    }
    let prior_text = if restore_clipboard {
        match desktop::clipboard_read(desktop::HARD_MAX_CLIPBOARD_CHARS)? {
            desktop::ClipboardContent::Text(s) => Some(s),
            desktop::ClipboardContent::NonText | desktop::ClipboardContent::Empty => None,
        }
    } else {
        None
    };

    let seq_before = clipboard_sequence_number();
    desktop::clipboard_write_text(text)?;
    let seq_after_write = clipboard_sequence_number();

    struct RestoreClipboardGuard {
        prior: Option<String>,
        seq_before: u32,
        seq_after_write: u32,
        restored: bool,
    }

    impl RestoreClipboardGuard {
        fn try_restore(&mut self) {
            if let Some(prior) = self.prior.take()
                && should_restore_clipboard(self.seq_before, self.seq_after_write, clipboard_sequence_number())
                && desktop::clipboard_write_text(&prior).is_ok()
            {
                self.restored = true;
            }
        }
    }

    impl Drop for RestoreClipboardGuard {
        fn drop(&mut self) {
            self.try_restore();
        }
    }

    let mut restore_guard = RestoreClipboardGuard {
        prior: prior_text,
        seq_before,
        seq_after_write,
        restored: false,
    };

    check(req, cancelled, true)?;
    dispatch_hotkey(req, cancelled, "ctrl+v")?;
    std::thread::sleep(Duration::from_millis(PASTE_SETTLE_MS));
    restore_guard.try_restore();
    let restored_clipboard = restore_guard.restored;
    Ok(json!({
        "hwnd": req.hwnd,
        "sent": true,
        "verified": false,
        "bytes": text.len(),
        "restored_clipboard": restored_clipboard,
        "message": "Pasted text sent; application outcome requires observation."
    }))
}

fn is_fatal_batch_error(msg: &str) -> bool {
    const FATAL_PREFIXES: &[&str] = &[
        "cancelled:",
        "stale_target:",
        "blocked_window:",
        "protected_field:",
        "uipi_blocked:",
        "failsafe:",
    ];
    FATAL_PREFIXES.iter().any(|p| msg.starts_with(p))
}

fn dispatch_run_steps(
    req: &NativeRequest,
    cancelled: &AtomicBool,
    steps: &[NativeAction],
    stop_on_error: bool,
    exclude_pids: &HashSet<u32>,
    paste_secret_verified: bool,
    keyboard_guard: KeyboardGuard<'_>,
) -> Result<Value> {
    use std::time::Instant;
    if steps.is_empty() || steps.len() > MAX_RUN_STEPS {
        bail!("invalid_args:run_steps requires 1..={MAX_RUN_STEPS} steps.");
    }
    let started = Instant::now();
    let total_steps = steps.len();
    let mut results: Vec<Value> = Vec::with_capacity(total_steps);
    let mut steps_completed = 0usize;
    let mut stopped_reason: Option<String> = None;

    for (idx, step) in steps.iter().enumerate() {
        let kind = action_kind_name(step);
        if !is_allowed_run_step(step) {
            let reason = format!("invalid_args:Action '{kind}' is not allowed inside run_steps.");
            let _ = desktop::emergency_release_all_inputs();
            stopped_reason = Some(reason);
            break;
        }
        let own_dialog = if is_input(step) { crate::act::own_dialog_in_front(req.hwnd, req.pid) } else { None };
        let (hwnd, pid) = own_dialog.unwrap_or((req.hwnd, req.pid));
        if matches!(step, NativeAction::PasteText { .. }) && own_dialog.is_some() {
            let reason = "protected_field:Refusing paste_text inside an owned dialog switched to mid-batch.".to_string();
            let _ = desktop::emergency_release_all_inputs();
            results.push(json!({ "index": idx, "kind": kind, "ok": false, "error": reason }));
            stopped_reason = Some(reason);
            break;
        }
        let step_req = NativeRequest {
            hwnd,
            pid,
            activate: false,
            action: step.clone(),
        };
        let needs_fg = action_requires_foreground(step);
        let ready = check(&step_req, cancelled, needs_fg).and_then(|()| keyboard_ready(step, keyboard_guard));
        if let Err(err) = ready {
            let reason = err.to_string();
            let _ = desktop::emergency_release_all_inputs();
            results.push(json!({ "index": idx, "kind": kind, "ok": false, "error": reason }));
            stopped_reason = Some(reason);
            break;
        }
        match execute_with_context_and_guards(step_req, cancelled, None, exclude_pids, paste_secret_verified, None) {
            Ok(val) => {
                steps_completed += 1;
                results.push(json!({ "index": idx, "kind": kind, "ok": true, "result": val }));
            }
            Err(err) => {
                let reason = err.to_string();
                let _ = desktop::emergency_release_all_inputs();
                results.push(json!({ "index": idx, "kind": kind, "ok": false, "error": reason }));
                if stop_on_error || is_fatal_batch_error(&reason) {
                    stopped_reason = Some(reason);
                    break;
                }
            }
        }
    }

    let mut out = json!({
        "hwnd": req.hwnd,
        "sent": steps_completed > 0,
        "verified": false,
        "steps_completed": steps_completed,
        "total_steps": total_steps,
        "results": results,
        "duration_ms": started.elapsed().as_millis() as u64,
    });
    if let Some(reason) = stopped_reason
        && let Some(obj) = out.as_object_mut()
    {
        obj.insert("stopped_reason".to_string(), json!(reason));
    }
    Ok(out)
}

#[cfg(windows)]
fn verify_manage_window_state(hwnd: isize, pid: u32, action: &str) -> bool {
    use windows::Win32::Foundation::{HWND, RECT};
    use windows::Win32::Graphics::Gdi::{GetMonitorInfoW, MonitorFromWindow, MONITORINFO, MONITOR_DEFAULTTONEAREST};
    use windows::Win32::UI::WindowsAndMessaging::{GetWindowRect, IsIconic, IsZoomed};
    unsafe {
        let h = HWND(hwnd as *mut core::ffi::c_void);
        match action {
            "close" => {
                for _ in 0..90 {
                    if !crate::is_valid_window(hwnd) || crate::hwnd_pid(hwnd) != Some(pid) {
                        return true;
                    }
                    std::thread::sleep(Duration::from_millis(15));
                }
                false
            }
            "minimize" => crate::is_valid_window(hwnd) && IsIconic(h).as_bool(),
            "maximize" => crate::is_valid_window(hwnd) && IsZoomed(h).as_bool(),
            "restore" => crate::is_valid_window(hwnd) && !IsIconic(h).as_bool() && !IsZoomed(h).as_bool(),
            "pin_top" | "unpin_top" => {
                if !crate::is_valid_window(hwnd) {
                    return false;
                }
                let ex_style = windows::Win32::UI::WindowsAndMessaging::GetWindowLongPtrW(
                    h,
                    windows::Win32::UI::WindowsAndMessaging::GWL_EXSTYLE,
                );
                const WS_EX_TOPMOST_FLAG: isize = 0x0000_0008;
                let is_topmost = (ex_style & WS_EX_TOPMOST_FLAG) != 0;
                if action == "pin_top" { is_topmost } else { !is_topmost }
            }
            "snap_left"
            | "snap_right"
            | "snap_top_left"
            | "snap_top_right"
            | "snap_bottom_left"
            | "snap_bottom_right"
            | "center" => {
                if !crate::is_valid_window(hwnd) || IsIconic(h).as_bool() {
                    return false;
                }
                let monitor = MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST);
                let mut info = MONITORINFO {
                    cbSize: std::mem::size_of::<MONITORINFO>() as u32,
                    ..Default::default()
                };
                if !GetMonitorInfoW(monitor, &mut info).as_bool() {
                    return false;
                }
                let mut rect = RECT::default();
                if GetWindowRect(h, &mut rect).is_err() {
                    return false;
                }
                let w = info.rcWork;
                let Some([ex, ey, ew, eh]) = compute_layout_rect(
                    [w.left, w.top, w.right, w.bottom],
                    [rect.right - rect.left, rect.bottom - rect.top],
                    action,
                ) else {
                    return false;
                };
                let actual_w = rect.right - rect.left;
                let actual_h = rect.bottom - rect.top;
                (rect.left - ex).abs() <= 24
                    && (rect.top - ey).abs() <= 24
                    && (actual_w - ew).abs() <= 32
                    && (actual_h - eh).abs() <= 32
            }
            _ => false,
        }
    }
}

#[cfg(not(windows))]
fn verify_manage_window_state(_hwnd: isize, _pid: u32, _action: &str) -> bool {
    false
}

#[cfg(windows)]
fn clipboard_sequence_for(hwnd: isize) -> Result<u32> {
    use windows::Win32::System::DataExchange::{GetClipboardOwner, GetClipboardSequenceNumber};
    use windows::Win32::UI::WindowsAndMessaging::{GetAncestor, GA_ROOT};
    unsafe {
        let owner = GetClipboardOwner()?;
        if GetAncestor(owner, GA_ROOT).0 as isize != hwnd {
            bail!("blocked_window:Clipboard owner is not the authorized window.");
        }
        Ok(GetClipboardSequenceNumber())
    }
}

#[cfg(not(windows))]
fn clipboard_sequence_for(_hwnd: isize) -> Result<u32> { bail!("not_supported:Clipboard requires Windows.") }

fn monitor_entry_json(
    index: usize,
    device: &str,
    is_primary: bool,
    native_rect: [i32; 4],
    work_rect: [i32; 4],
    dpi_x: u32,
    dpi_y: u32,
) -> Value {
    let scale = (f64::from(dpi_x.max(1)) / 96.0).max(1.0);
    let [left, top, right, bottom] = native_rect;
    let logical_w = f64::from(right.saturating_sub(left)) / scale;
    let logical_h = f64::from(bottom.saturating_sub(top)) / scale;
    json!({
        "index": index,
        "device": device,
        "is_primary": is_primary,
        "native_rect": native_rect,
        "work_rect": work_rect,
        // Qt's per-monitor coordinate space keeps native origin (left, top) and scales (width, height).
        "logical_rect": [f64::from(left), f64::from(top), logical_w, logical_h],
        "dpi_x": dpi_x,
        "dpi_y": dpi_y,
        "scale": scale,
    })
}

#[cfg(windows)]
fn enumerate_monitors() -> Vec<Value> {
    use windows::Win32::Foundation::{BOOL, LPARAM, RECT};
    use windows::Win32::Graphics::Gdi::{
        EnumDisplayMonitors, GetMonitorInfoW, HDC, HMONITOR, MONITORINFOEXW,
    };
    use windows::Win32::UI::HiDpi::{GetDpiForMonitor, MDT_EFFECTIVE_DPI};
    use windows::Win32::UI::WindowsAndMessaging::MONITORINFOF_PRIMARY;

    #[derive(Default)]
    struct Collector {
        items: Vec<Value>,
    }

    unsafe extern "system" fn visit(
        hmonitor: HMONITOR,
        _hdc: HDC,
        _rect_ptr: *mut RECT,
        data: LPARAM,
    ) -> BOOL {
        let collector = unsafe { &mut *(data.0 as *mut Collector) };
        let mut info = MONITORINFOEXW::default();
        info.monitorInfo.cbSize = std::mem::size_of::<MONITORINFOEXW>() as u32;
        if !unsafe { GetMonitorInfoW(hmonitor, (&mut info.monitorInfo) as *mut _) }.as_bool() {
            return BOOL(1);
        }
        let mut dpi_x = 96u32;
        let mut dpi_y = 96u32;
        if unsafe { GetDpiForMonitor(hmonitor, MDT_EFFECTIVE_DPI, &mut dpi_x, &mut dpi_y) }.is_err()
            || dpi_x == 0
        {
            dpi_x = 96;
            dpi_y = 96;
        }
        let dev_len = info
            .szDevice
            .iter()
            .position(|&c| c == 0)
            .unwrap_or(info.szDevice.len());
        let device = String::from_utf16_lossy(&info.szDevice[..dev_len]);
        let r = info.monitorInfo.rcMonitor;
        let w = info.monitorInfo.rcWork;
        let is_primary = (info.monitorInfo.dwFlags & MONITORINFOF_PRIMARY) != 0;
        let idx = collector.items.len();
        collector.items.push(monitor_entry_json(
            idx,
            &device,
            is_primary,
            [r.left, r.top, r.right, r.bottom],
            [w.left, w.top, w.right, w.bottom],
            dpi_x,
            dpi_y,
        ));
        BOOL(1)
    }

    let mut collector = Collector::default();
    let ptr = (&mut collector as *mut Collector) as isize;
    let _ = unsafe { EnumDisplayMonitors(None, None, Some(visit), LPARAM(ptr)) };
    collector.items
}

#[cfg(windows)]
pub(crate) fn screen_info() -> Value {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::WindowsAndMessaging::{
        GetCursorPos, GetSystemMetrics, SM_CXSCREEN, SM_CXVIRTUALSCREEN, SM_CYSCREEN,
        SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
    };
    unsafe {
        let primary_w = GetSystemMetrics(SM_CXSCREEN);
        let primary_h = GetSystemMetrics(SM_CYSCREEN);
        let left = GetSystemMetrics(SM_XVIRTUALSCREEN);
        let top = GetSystemMetrics(SM_YVIRTUALSCREEN);
        let width = GetSystemMetrics(SM_CXVIRTUALSCREEN);
        let height = GetSystemMetrics(SM_CYVIRTUALSCREEN);
        let monitors = enumerate_monitors();
        let dpi_scale = monitors
            .iter()
            .find(|m| m.get("is_primary").and_then(Value::as_bool) == Some(true))
            .or_else(|| monitors.first())
            .and_then(|m| m.get("scale").and_then(Value::as_f64))
            .unwrap_or(1.0);
        let mut cursor = POINT::default();
        let cursor_json = if GetCursorPos(&mut cursor).is_ok() {
            json!([cursor.x, cursor.y])
        } else {
            Value::Null
        };
        json!({
            "width": primary_w,
            "height": primary_h,
            "virtual_left": left,
            "virtual_top": top,
            "virtual_width": width,
            "virtual_height": height,
            "dpi_scale": dpi_scale,
            "cursor": cursor_json,
            "monitors": monitors,
            "verified": true,
        })
    }
}

#[cfg(not(windows))]
pub(crate) fn screen_info() -> Value {
    json!({
        "width": 0,
        "height": 0,
        "dpi_scale": 1.0,
        "cursor": null,
        "monitors": [],
        "verified": false,
    })
}

/// Pure-Rust layout geometry helper returning `[x, y, width, height]` inside `work_rect`.
fn compute_layout_rect(work: [i32; 4], current_size: [i32; 2], action: &str) -> Option<[i32; 4]> {
    let [wl, wt, wr, wb] = work;
    let total_w = wr - wl;
    let total_h = wb - wt;
    if total_w <= 0 || total_h <= 0 {
        return None;
    }
    let half_w = total_w / 2;
    let half_h = total_h / 2;
    let cur_w = current_size[0].clamp(1, total_w);
    let cur_h = current_size[1].clamp(1, total_h);
    Some(match action {
        "snap_left" => [wl, wt, half_w, total_h],
        "snap_right" => [wl + half_w, wt, total_w - half_w, total_h],
        "snap_top_left" => [wl, wt, half_w, half_h],
        "snap_top_right" => [wl + half_w, wt, total_w - half_w, half_h],
        "snap_bottom_left" => [wl, wt + half_h, half_w, total_h - half_h],
        "snap_bottom_right" => [wl + half_w, wt + half_h, total_w - half_w, total_h - half_h],
        "center" => [wl + (total_w - cur_w) / 2, wt + (total_h - cur_h) / 2, cur_w, cur_h],
        _ => return None,
    })
}

#[cfg(windows)]
fn apply_layout_hwnd(hwnd: isize, action: &str) -> Result<()> {
    use windows::Win32::Foundation::{HWND, RECT};
    use windows::Win32::Graphics::Gdi::{GetMonitorInfoW, MonitorFromWindow, MONITORINFO, MONITOR_DEFAULTTONEAREST};
    use windows::Win32::UI::WindowsAndMessaging::{GetWindowRect, SetWindowPos, SWP_NOZORDER, SWP_SHOWWINDOW};
    unsafe {
        let h = HWND(hwnd as *mut core::ffi::c_void);
        let monitor = MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST);
        let mut info = MONITORINFO {
            cbSize: std::mem::size_of::<MONITORINFO>() as u32,
            ..Default::default()
        };
        if !GetMonitorInfoW(monitor, &mut info).as_bool() {
            bail!("uia_error:Could not query monitor work area.");
        }
        let mut cur = RECT::default();
        let _ = GetWindowRect(h, &mut cur);
        let w = info.rcWork;
        let [x, y, width, height] = compute_layout_rect(
            [w.left, w.top, w.right, w.bottom],
            [cur.right - cur.left, cur.bottom - cur.top],
            action,
        )
        .ok_or_else(|| anyhow::anyhow!("uia_error:Unsupported layout action."))?;
        SetWindowPos(h, HWND::default(), x, y, width, height, SWP_NOZORDER | SWP_SHOWWINDOW)?;
        Ok(())
    }
}

#[cfg(not(windows))]
fn apply_layout_hwnd(_hwnd: isize, _action: &str) -> Result<()> {
    bail!("not_supported:Window layout requires Windows.")
}

#[cfg(windows)]
fn set_topmost_hwnd(hwnd: isize, topmost: bool) -> Result<()> {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::UI::WindowsAndMessaging::{
        SetWindowPos, HWND_NOTOPMOST, HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE,
    };
    unsafe {
        let h = HWND(hwnd as *mut core::ffi::c_void);
        let z = if topmost { HWND_TOPMOST } else { HWND_NOTOPMOST };
        SetWindowPos(h, z, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)?;
        Ok(())
    }
}

#[cfg(not(windows))]
fn set_topmost_hwnd(_hwnd: isize, _topmost: bool) -> Result<()> {
    bail!("not_supported:Window pinning requires Windows.")
}

/// Returns a safe repositioned `[x, y, width, height]` when `win_rect` has less
/// than a `64x32` visible overlap with every active monitor's `work_rect`, or
/// `None` when the window is already sufficiently visible.
fn compute_offscreen_recovery_rect(win_rect: [i32; 4], work_rects: &[[i32; 4]]) -> Option<[i32; 4]> {
    if work_rects.is_empty() {
        return None;
    }
    let [wl, wt, wr, wb] = win_rect;
    let cur_w = wr.saturating_sub(wl);
    let cur_h = wb.saturating_sub(wt);
    if cur_w <= 0 || cur_h <= 0 {
        return None;
    }
    for &[ml, mt, mr, mb] in work_rects {
        let ov_w = wr.min(mr).saturating_sub(wl.max(ml));
        let ov_h = wb.min(mb).saturating_sub(wt.max(mt));
        if ov_w >= 64.min(cur_w) && ov_h >= 32.min(cur_h) {
            return None;
        }
    }
    let target = work_rects[0];
    let [tl, tt, tr, tb] = target;
    let tw = tr.saturating_sub(tl);
    let th = tb.saturating_sub(tt);
    if tw <= 0 || th <= 0 {
        return None;
    }
    let w = cur_w.clamp(1, tw);
    let h = cur_h.clamp(1, th);
    Some([tl + (tw - w) / 2, tt + (th - h) / 2, w, h])
}

#[cfg(windows)]
fn recover_offscreen_window_hwnd(hwnd: isize) -> Result<bool> {
    use windows::Win32::Foundation::{HWND, RECT};
    use windows::Win32::UI::WindowsAndMessaging::{GetWindowRect, SetWindowPos, SWP_NOZORDER, SWP_SHOWWINDOW};
    let monitors = enumerate_monitors();
    let mut work_rects: Vec<[i32; 4]> = Vec::new();
    let mut primary_work: Option<[i32; 4]> = None;
    for m in &monitors {
        let Some(arr) = m.get("work_rect").and_then(Value::as_array) else {
            continue;
        };
        if arr.len() != 4 {
            continue;
        }
        let Some(vals) = arr.iter().map(Value::as_i64).collect::<Option<Vec<_>>>() else {
            continue;
        };
        let rect = [vals[0] as i32, vals[1] as i32, vals[2] as i32, vals[3] as i32];
        if m.get("is_primary").and_then(Value::as_bool) == Some(true) {
            primary_work = Some(rect);
        } else {
            work_rects.push(rect);
        }
    }
    if let Some(pw) = primary_work {
        work_rects.insert(0, pw);
    }
    unsafe {
        let h = HWND(hwnd as *mut core::ffi::c_void);
        let mut cur = RECT::default();
        if GetWindowRect(h, &mut cur).is_err() {
            return Ok(false);
        }
        if let Some([x, y, width, height]) =
            compute_offscreen_recovery_rect([cur.left, cur.top, cur.right, cur.bottom], &work_rects)
        {
            SetWindowPos(h, HWND::default(), x, y, width, height, SWP_NOZORDER | SWP_SHOWWINDOW)?;
            return Ok(true);
        }
    }
    Ok(false)
}

#[cfg(not(windows))]
fn recover_offscreen_window_hwnd(_hwnd: isize) -> Result<bool> {
    Ok(false)
}

/// Pure-Rust helper placing a window inside `target_work` while preserving size (clamped to fit).
fn compute_monitor_move_rect(target_work: [i32; 4], current_size: [i32; 2]) -> Option<[i32; 4]> {
    let [wl, wt, wr, wb] = target_work;
    let total_w = wr - wl;
    let total_h = wb - wt;
    if total_w <= 0 || total_h <= 0 {
        return None;
    }
    let w = current_size[0].clamp(1, total_w);
    let h = current_size[1].clamp(1, total_h);
    Some([wl + (total_w - w) / 2, wt + (total_h - h) / 2, w, h])
}

#[cfg(windows)]
fn move_window_to_monitor(hwnd: isize, pid: u32, monitor_index: usize) -> Result<Value> {
    use windows::Win32::Foundation::{HWND, RECT};
    use windows::Win32::UI::WindowsAndMessaging::{GetWindowRect, SetWindowPos, SWP_NOZORDER, SWP_SHOWWINDOW};

    let monitors = enumerate_monitors();
    let target = monitors
        .get(monitor_index)
        .ok_or_else(|| anyhow::anyhow!("target_not_found:Monitor index {monitor_index} not found."))?;
    let wr_arr = target
        .get("work_rect")
        .and_then(Value::as_array)
        .ok_or_else(|| anyhow::anyhow!("uia_error:Monitor work_rect unavailable."))?;
    let work = [
        wr_arr.first().and_then(Value::as_i64).unwrap_or(0) as i32,
        wr_arr.get(1).and_then(Value::as_i64).unwrap_or(0) as i32,
        wr_arr.get(2).and_then(Value::as_i64).unwrap_or(0) as i32,
        wr_arr.get(3).and_then(Value::as_i64).unwrap_or(0) as i32,
    ];
    let h = HWND(hwnd as *mut core::ffi::c_void);
    let mut cur = RECT::default();
    let _ = unsafe { GetWindowRect(h, &mut cur) };
    let [x, y, w, ht] = compute_monitor_move_rect(work, [cur.right - cur.left, cur.bottom - cur.top])
        .ok_or_else(|| anyhow::anyhow!("uia_error:Invalid target monitor work area."))?;
    unsafe {
        SetWindowPos(h, HWND::default(), x, y, w, ht, SWP_NOZORDER | SWP_SHOWWINDOW)?;
    }
    let mut after = RECT::default();
    let ok = unsafe { GetWindowRect(h, &mut after) }.is_ok();
    let cx = (after.left + after.right) / 2;
    let cy = (after.top + after.bottom) / 2;
    let verified = ok
        && crate::is_valid_window(hwnd)
        && crate::hwnd_pid(hwnd) == Some(pid)
        && cx >= work[0]
        && cx < work[2]
        && cy >= work[1]
        && cy < work[3];
    Ok(json!({
        "hwnd": hwnd,
        "monitor": monitor_index,
        "sent": true,
        "verified": verified,
        "rect": [after.left, after.top, after.right, after.bottom],
        "message": if verified {
            format!("Moved window to monitor {monitor_index}.")
        } else {
            format!("Move to monitor {monitor_index} sent; position not confirmed.")
        }
    }))
}

#[cfg(not(windows))]
fn move_window_to_monitor(_hwnd: isize, _pid: u32, _monitor_index: usize) -> Result<Value> {
    bail!("not_supported:Moving windows across monitors requires Windows.")
}

fn redact_or_format_window_event(
    event: &'static str,
    hwnd: isize,
    info: &nikki_uia::WindowInfo,
    pid: Option<u32>,
    exclude_pids: &HashSet<u32>,
    elapsed_ms: u64,
) -> Value {
    if crate::protocol::is_blocked_window(info, pid, exclude_pids).is_some() {
        return json!({
            "changed": true,
            "event": "blocked_window",
            "elapsed_ms": elapsed_ms,
            "verified": true,
        });
    }
    match event {
        "title_changed" => json!({
            "changed": true,
            "event": "title_changed",
            "hwnd": hwnd,
            "title": crate::protocol::truncate_chars(&info.title, crate::protocol::MAX_TITLE_CHARS),
            "elapsed_ms": elapsed_ms,
            "verified": true,
        }),
        "window_shown" => json!({
            "changed": true,
            "event": "window_shown",
            "hwnd": hwnd,
            "title": crate::protocol::truncate_chars(&info.title, crate::protocol::MAX_TITLE_CHARS),
            "process": crate::protocol::process_stem(&info.process_name),
            "elapsed_ms": elapsed_ms,
            "verified": true,
        }),
        _ => json!({
            "changed": true,
            "event": "foreground_changed",
            "hwnd": hwnd,
            "title": crate::protocol::truncate_chars(&info.title, crate::protocol::MAX_TITLE_CHARS),
            "process": crate::protocol::process_stem(&info.process_name),
            "elapsed_ms": elapsed_ms,
            "verified": true,
        }),
    }
}

fn win_event_wait_slice(has_target_hwnd: bool, remaining: Duration, fallback_poll: Duration) -> Duration {
    if has_target_hwnd {
        // Wake immediately on WinEvent (destroy/namechange/focus), while still
        // capping the slice to fallback_poll for apps that mutate titles silently.
        remaining.min(fallback_poll)
    } else {
        remaining
    }
}

fn wait_for_window_event(
    target_hwnd: isize,
    timeout_ms: u64,
    poll_ms: u64,
    cancelled: &AtomicBool,
    exclude_pids: &HashSet<u32>,
) -> Result<Value> {
    use std::time::Instant;

    let started = Instant::now();
    let limit = Duration::from_millis(timeout_ms.clamp(100, 5_000));
    let step = Duration::from_millis(poll_ms.clamp(25, 250));
    let base_fg = foreground_hwnd();
    let base_title = if target_hwnd > 0 {
        #[cfg(windows)]
        {
            nikki_uia::window_info_from_hwnd(target_hwnd, base_fg == target_hwnd).title
        }
        #[cfg(not(windows))]
        {
            String::new()
        }
    } else {
        String::new()
    };

    // Task-scoped SetWinEventHook waiter (automatically unhooked via RAII on return/timeout/cancel/panic).
    // Falls back to polling only if hook installation fails or for silent title updates.
    let filter = if target_hwnd > 0 {
        desktop::WinEventFilter::for_window(target_hwnd)
    } else {
        desktop::WinEventFilter::for_any_window_appearance()
    };
    let mut waiter = desktop::WinEventWaiter::start(filter).ok();

    loop {
        if cancelled.load(Ordering::Acquire) {
            bail!("cancelled:Operation cancelled.");
        }
        if target_hwnd > 0 {
            if !crate::is_valid_window(target_hwnd) {
                return Ok(json!({
                    "changed": true,
                    "event": "window_closed",
                    "hwnd": target_hwnd,
                    "elapsed_ms": started.elapsed().as_millis() as u64,
                    "verified": true,
                }));
            }
            #[cfg(windows)]
            {
                let cur = nikki_uia::window_info_from_hwnd(target_hwnd, foreground_hwnd() == target_hwnd);
                if cur.title != base_title {
                    return Ok(redact_or_format_window_event(
                        "title_changed",
                        target_hwnd,
                        &cur,
                        crate::hwnd_pid(target_hwnd),
                        exclude_pids,
                        started.elapsed().as_millis() as u64,
                    ));
                }
            }
        } else {
            let fg = foreground_hwnd();
            if fg != base_fg && fg != 0 {
                #[cfg(windows)]
                {
                    let info = nikki_uia::window_info_from_hwnd(fg, true);
                    return Ok(redact_or_format_window_event(
                        "foreground_changed",
                        fg,
                        &info,
                        crate::hwnd_pid(fg),
                        exclude_pids,
                        started.elapsed().as_millis() as u64,
                    ));
                }
                #[cfg(not(windows))]
                {
                    return Ok(json!({
                        "changed": true,
                        "event": "foreground_changed",
                        "hwnd": fg,
                        "title": "",
                        "process": "",
                        "elapsed_ms": started.elapsed().as_millis() as u64,
                        "verified": true,
                    }));
                }
            }
        }
        let elapsed = started.elapsed();
        if elapsed >= limit {
            return Ok(json!({
                "changed": false,
                "event": "timeout",
                "hwnd": if target_hwnd > 0 { target_hwnd } else { base_fg },
                "elapsed_ms": elapsed.as_millis() as u64,
                "verified": true,
            }));
        }
        let remaining = limit.saturating_sub(elapsed);
        if let Some(ref w) = waiter {
            let budget = win_event_wait_slice(target_hwnd > 0, remaining, step);
            match w.wait_event(budget, cancelled) {
                desktop::WinEventWaitOutcome::Event(ev) => {
                    if target_hwnd == 0
                        && matches!(ev.kind, desktop::WinEventKind::Create | desktop::WinEventKind::Show)
                        && ev.hwnd > 0
                        && crate::is_valid_window(ev.hwnd)
                    {
                        #[cfg(windows)]
                        {
                            let info = nikki_uia::window_info_from_hwnd(ev.hwnd, foreground_hwnd() == ev.hwnd);
                            if !info.title.trim().is_empty() && !info.is_minimized {
                                return Ok(redact_or_format_window_event(
                                    "window_shown",
                                    ev.hwnd,
                                    &info,
                                    crate::hwnd_pid(ev.hwnd),
                                    exclude_pids,
                                    started.elapsed().as_millis() as u64,
                                ));
                            }
                        }
                    }
                    continue;
                }
                desktop::WinEventWaitOutcome::Timeout => continue,
                desktop::WinEventWaitOutcome::Cancelled => {
                    bail!("cancelled:Operation cancelled.");
                }
                desktop::WinEventWaitOutcome::Disconnected => {
                    waiter = None;
                    std::thread::sleep(remaining.min(step));
                }
            }
        } else {
            std::thread::sleep(remaining.min(step));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct MockKeySink {
        events: Vec<(KeySpec, bool)>,
        fail_on_call: Option<usize>,
        panic_on_call: Option<usize>,
        calls: usize,
    }

    impl MockKeySink {
        fn new() -> Self {
            Self { events: Vec::new(), fail_on_call: None, panic_on_call: None, calls: 0 }
        }
    }

    impl KeyInputSink for MockKeySink {
        fn send_key(&mut self, spec: KeySpec, key_up: bool) -> Result<()> {
            let idx = self.calls;
            self.calls += 1;
            if self.panic_on_call == Some(idx) {
                panic!("simulated panic during SendInput");
            }
            if self.fail_on_call == Some(idx) {
                bail!("simulated SendInput failure");
            }
            self.events.push((spec, key_up));
            Ok(())
        }
        fn sleep_ms(&mut self, _ms: u64) {}
    }

    #[test]
    fn validates_before_desktop_access() {
        let req = NativeRequest { hwnd: 1, pid: 1, activate: false, action: NativeAction::Scroll { x: 0, y: 0, delta: i32::MIN, horizontal: false, modifiers: Vec::new(), restore_cursor: true } };
        assert!(req.validate().is_err());
        assert!(serde_json::from_value::<NativeRequest>(json!({"hwnd":1,"pid":1,"action":{"kind":"focus","extra":true}})).is_err());
        assert!(serde_json::from_value::<NativeRequest>(json!({"hwnd":true,"pid":1,"action":{"kind":"focus"}})).is_err());
    }

    #[test]
    fn cancellation_precedes_os_access() {
        let req = NativeRequest { hwnd: 1, pid: 1, activate: false, action: NativeAction::Focus {} };
        assert!(check(&req, &AtomicBool::new(true), false).unwrap_err().to_string().starts_with("cancelled:"));
    }

    #[test]
    fn launch_blocklist_handles_case_and_system_stems() {
        for blocked in ["POWERSHELL.EXE", "consent.exe", "logonui", "credentialuibroker", "lockapp", "cmdkey", "runas", "tor.exe", "Tor Browser", "KeePassXC", "1Password", "Task Manager", "Command Prompt", "Registry Editor", "Git Bash", "Windows Terminal", "wsl.exe", "bash.exe"] {
            assert!(is_blocked_launch_app(blocked), "should block {blocked}");
        }
        for allowed in ["Notepad", "Calculator", "Editor", "History Viewer", "Google Chrome", "Microsoft Edge"] {
            assert!(!is_blocked_launch_app(allowed), "should allow {allowed}");
        }
    }

    #[test]
    fn launch_entry_blocks_alias_targets_paths_and_shortcuts() {
        assert!(is_blocked_launch_entry("Task Manager", "Task Manager", "taskmgr.exe", None));
        assert!(is_blocked_launch_entry("Command Prompt", "Command Prompt", r"C:\Windows\System32\cmd.exe", None));
        assert!(is_blocked_launch_entry("Registry Editor", "Registry Editor", r"C:\Windows\REGEDIT.EXE", None));
        assert!(is_blocked_launch_entry("Friendly Name", "Friendly Name", r#""C:\Windows\System32\cmd.exe" /k"#, None));
        assert!(is_blocked_launch_entry("My App", "My App", r"C:\Users\u\Start Menu\My App.lnk", Some(&[r"C:\Windows\System32\powershell.exe".into()])));
        assert!(is_blocked_launch_entry("Custom Shell", "Custom Shell", r"C:\Users\u\Start Menu\Custom Shell.lnk", None));
        assert!(!is_blocked_launch_entry("Notepad", "Notepad", "notepad.exe", None));
        assert!(!is_blocked_launch_entry("My Notes", "My Notes", r"C:\Users\u\Start Menu\My Notes.lnk", Some(&[r"C:\Windows\notepad.exe".into()])));
        assert!(is_blocked_launch_entry("Helper", "Helper", r"C:\temp\run.ps1", None));
    }

    #[test]
    fn hotkey_guard_releases_all_modifiers_including_win_keys_on_ok_err_cancel_and_panic() {
        let specs = parse_hotkey_specs("win+rwin+ctrl+alt+shift+a").unwrap();
        assert!(specs.iter().any(|k| k.vk == VK_CODE_LWIN && k.extended && k.is_modifier));
        assert!(specs.iter().any(|k| k.vk == VK_CODE_RWIN && k.extended && k.is_modifier));

        // Unknown / malformed rejected fail-closed.
        assert!(parse_hotkey_specs("ctrl+nonexistentkey").is_err());
        assert!(parse_hotkey_specs("ctrl++").is_ok());
        assert!(parse_hotkey_specs("ctrl+").is_err());

        // Normal completion releases every pressed key with extended flags intact.
        let mut ok_sink = MockKeySink::new();
        dispatch_hotkey_with_sink(&specs, &mut ok_sink, || Ok(())).unwrap();
        for pressed in &specs {
            assert!(
                ok_sink.events.iter().any(|&(k, up)| up && k.vk == pressed.vk && k.extended == pressed.extended),
                "missing key-up for vk={:#x}", pressed.vk
            );
        }

        // Mid-chord SendInput error releases all previously pressed modifiers.
        let mut err_sink = MockKeySink::new();
        err_sink.fail_on_call = Some(5); // fail on main key 'a' down
        assert!(dispatch_hotkey_with_sink(&specs, &mut err_sink, || Ok(())).is_err());
        for m in &specs[..5] {
            assert!(
                err_sink.events.iter().any(|&(k, up)| up && k.vk == m.vk && k.extended == m.extended),
                "error path leaked modifier vk={:#x}", m.vk
            );
        }

        // Mid-chord cancellation releases all previously pressed modifiers.
        let mut cancel_sink = MockKeySink::new();
        let mut step = 0usize;
        assert!(dispatch_hotkey_with_sink(&specs, &mut cancel_sink, || {
            step += 1;
            if step == 4 { bail!("cancelled:stop"); }
            Ok(())
        }).is_err());
        let pressed_vks: Vec<u16> = cancel_sink.events.iter().filter(|(_, up)| !up).map(|(k, _)| k.vk).collect();
        assert!(!pressed_vks.is_empty());
        for vk in pressed_vks {
            assert!(cancel_sink.events.iter().any(|&(k, up)| up && k.vk == vk), "cancel leaked vk={:#x}", vk);
        }

        // Panic unwind releases all previously pressed modifiers.
        let mut panic_sink = MockKeySink::new();
        panic_sink.panic_on_call = Some(5);
        let res = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _ = dispatch_hotkey_with_sink(&specs, &mut panic_sink, || Ok(()));
        }));
        assert!(res.is_err());
        for m in &specs[..5] {
            assert!(
                panic_sink.events.iter().any(|&(k, up)| up && k.vk == m.vk && k.extended == m.extended),
                "panic path leaked modifier vk={:#x}", m.vk
            );
        }
    }

    #[test]
    fn strict_point_target_rejects_shell_same_process_pid_and_focus_mismatches() {
        let valid = PointTargetSnapshot {
            authorized_hwnd: 100,
            authorized_pid: 555,
            authorized_is_valid: true,
            foreground_hwnd: 100,
            hit_root_hwnd: 100,
            hit_root_pid: Some(555),
            hit_class_name: "Notepad",
        };
        assert!(validate_strict_point_target(&valid).is_ok());

        for shell in ["Shell_TrayWnd", "Progman", "WorkerW", "NotifyIconOverflowWindow", "Credential Dialog Xaml Host"] {
            let s = PointTargetSnapshot { hit_class_name: shell, ..valid };
            assert!(validate_strict_point_target(&s).is_err(), "must reject {shell}");
        }
        // Same-process different HWND must be rejected!
        let popup = PointTargetSnapshot { hit_root_hwnd: 200, ..valid };
        assert!(validate_strict_point_target(&popup).is_err());
        // PID mismatch must be rejected!
        let pid_diff = PointTargetSnapshot { hit_root_pid: Some(999), ..valid };
        assert!(validate_strict_point_target(&pid_diff).is_err());
        // Focus mismatch must be rejected!
        let focus_diff = PointTargetSnapshot { foreground_hwnd: 200, ..valid };
        assert!(validate_strict_point_target(&focus_diff).is_err());
        // Invalid authorized HWND must be rejected!
        let invalid = PointTargetSnapshot { authorized_is_valid: false, ..valid };
        assert!(validate_strict_point_target(&invalid).is_err());
    }

    #[test]
    fn clipboard_read_back_gate_requires_sequence_and_owner_match() {
        assert!(should_read_back_clipboard(100, 10, 11, 11, Some(100)));
        assert!(!should_read_back_clipboard(100, 10, 10, 10, Some(100)), "unchanged sequence");
        assert!(!should_read_back_clipboard(100, 10, 11, 12, Some(100)), "foreign write changed sequence");
        assert!(!should_read_back_clipboard(100, 10, 11, 11, Some(999)), "foreign owner");
        assert!(!should_read_back_clipboard(100, 10, 11, 11, None), "unverified/null owner");
    }

    #[test]
    fn manage_layout_actions_skip_foreground_requirement_but_close_and_inputs_require_it() {
        assert!(!action_requires_foreground(&NativeAction::Focus {}));
        for act in ["minimize", "maximize", "restore", "snap_left", "snap_right"] {
            assert!(
                !action_requires_foreground(&NativeAction::Manage { action: act.to_string() }),
                "{act} must work on a non-foreground/minimized authorized window"
            );
        }
        assert!(action_requires_foreground(&NativeAction::Manage { action: "close".to_string() }));
        assert!(action_requires_foreground(&NativeAction::Type { text: "hi".to_string(), press_enter: false, delay_ms: None }));
        assert!(action_requires_foreground(&NativeAction::Hotkey { keys: "ctrl+a".to_string() }));
        assert!(action_requires_foreground(&NativeAction::Click { x: 1, y: 1, button: "left".to_string(), clicks: 1, modifiers: Vec::new(), restore_cursor: true }));
    }

    #[test]
    fn approved_dev_admin_only_allows_exact_four_user_tools() {
        for (app, name, target) in [
            ("Task Manager", "Task Manager", r"C:\Windows\System32\taskmgr.exe"),
            ("Command Prompt", "Command Prompt", r"C:\Windows\System32\cmd.exe"),
            ("Windows Terminal", "Windows Terminal", "wt.exe"),
            ("Git Bash", "Git Bash", r"C:\Program Files\Git\git-bash.exe"),
        ] {
            assert!(is_allowed_approved_dev_admin_entry(app, name, target, None), "{app} should be allowed with approval");
        }
        // Still HARD-BLOCKED even when approved_dev_admin=true!
        for (app, name, target) in [
            ("Registry Editor", "Registry Editor", r"C:\Windows\regedit.exe"),
            ("PowerShell", "Windows PowerShell", r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"),
            ("1Password", "1Password", "1Password.exe"),
            ("Task Manager", "Task Manager", r"C:\Windows\regedit.exe"),
        ] {
            assert!(!is_allowed_approved_dev_admin_entry(app, name, target, None), "{app}->{target} must stay hard-blocked");
        }
    }

    #[test]
    fn g03_target_optional_actions_accept_unbound_or_bound_and_reject_partial_or_negative() {
        let optional_actions = [
            NativeAction::Launch { app: "Notepad".into(), approved_dev_admin: false },
            NativeAction::ScreenInfo {},
            NativeAction::ClipboardRead {},
            NativeAction::ClipboardWrite { text: "hello".into() },
        ];
        for action in &optional_actions {
            assert!(!action_requires_target_window(action));
            assert!(!action_requires_foreground(action));
            assert!(NativeRequest { hwnd: 0, pid: 0, activate: false, action: action.clone() }.validate().is_ok());
            assert!(NativeRequest { hwnd: 123, pid: 321, activate: false, action: action.clone() }.validate().is_ok());
            assert!(NativeRequest { hwnd: -1, pid: 0, activate: false, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: -1, pid: 321, activate: false, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: 123, pid: 0, activate: false, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: 0, pid: 321, activate: false, action: action.clone() }.validate().is_err());
        }
        // Payload validation remains enforced when unbound.
        assert!(NativeRequest {
            hwnd: 0,
            pid: 0,
            activate: false,
            action: NativeAction::Launch { app: r"C:\Windows\notepad.exe".into(), approved_dev_admin: false },
        }.validate().is_err());
        assert!(NativeRequest {
            hwnd: 0,
            pid: 0,
            activate: false,
            action: NativeAction::ClipboardWrite { text: "bad\0text".into() },
        }.validate().is_err());
    }

    #[test]
    fn g03_target_requiring_actions_still_require_positive_hwnd_and_pid() {
        let target_actions = [
            NativeAction::Focus {},
            NativeAction::Click { x: 1, y: 2, button: "left".into(), clicks: 1, modifiers: Vec::new(), restore_cursor: true },
            NativeAction::Move { x: 1, y: 2, modifiers: Vec::new(), relative: false },
            NativeAction::Scroll { x: 1, y: 2, delta: 1, horizontal: false, modifiers: Vec::new(), restore_cursor: true },
            NativeAction::Drag { x1: 0, y1: 0, x2: 10, y2: 10, button: None, modifiers: Vec::new(), restore_cursor: true },
            NativeAction::DrawStrokes {
                strokes: vec![Stroke { points: vec![[1, 2], [10, 20]] }],
                restore_cursor: false,
            },
            NativeAction::Type { text: "hi".into(), press_enter: false, delay_ms: None },
            NativeAction::Hotkey { keys: "ctrl+s".into() },
            NativeAction::Manage { action: "minimize".into() },
            NativeAction::Screenshot {
                mode: None,
                out_dir: None,
                max_edge: None,
                quality: None,
                region: None,
            },
        ];
        for action in &target_actions {
            assert!(action_requires_target_window(action));
            assert!(NativeRequest { hwnd: 0, pid: 0, activate: false, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: 0, pid: 321, activate: false, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: 123, pid: 0, activate: false, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: -1, pid: 321, activate: false, action: action.clone() }.validate().is_err());
        }
    }

    #[test]
    fn g03_unbound_check_ignores_foreground_but_honors_cancel_and_target_requirement() {
        let optional_actions = [
            NativeAction::Launch { app: "Notepad".into(), approved_dev_admin: false },
            NativeAction::ScreenInfo {},
            NativeAction::ClipboardRead {},
            NativeAction::ClipboardWrite { text: "hello".into() },
        ];
        for action in optional_actions {
            let req = NativeRequest { hwnd: 0, pid: 0, activate: false, action };
            assert!(check(&req, &AtomicBool::new(false), false).is_ok());
            assert!(check(&req, &AtomicBool::new(false), true).is_ok());
            assert!(check(&req, &AtomicBool::new(true), false).unwrap_err().to_string().starts_with("cancelled:"));
        }
        // Defense in depth: target-requiring action with zero HWND/PID fails even if check() is called directly.
        let focus_req = NativeRequest { hwnd: 0, pid: 0, activate: false, action: NativeAction::Focus {} };
        assert!(check(&focus_req, &AtomicBool::new(false), false).unwrap_err().to_string().starts_with("stale_target:"));
        // Unbound clipboard write never triggers read-back.
        assert!(!should_read_back_clipboard(0, 10, 11, 11, None));
        assert!(!should_read_back_clipboard(0, 10, 11, 11, Some(100)));
    }

    #[test]
    fn g03_execute_screen_info_works_without_hwnd_and_honors_cancel() {
        let req = NativeRequest { hwnd: 0, pid: 0, activate: false, action: NativeAction::ScreenInfo {} };
        let out = execute_with_clipboard_owner(req.clone(), &AtomicBool::new(false), None).unwrap();
        assert!(out.get("width").is_some() && out.get("height").is_some());
        let err = execute_with_clipboard_owner(req, &AtomicBool::new(true), None).unwrap_err();
        assert!(err.to_string().starts_with("cancelled:"));
    }

    #[test]
    fn uwp_aumid_blocklist_blocks_terminal_and_password_managers_and_allows_benign_apps() {
        assert!(is_blocked_launch_entry(
            "Terminal",
            "Terminal",
            "Microsoft.WindowsTerminal_8wekyb3d8bbwe!App",
            None,
        ));
        assert!(is_blocked_launch_entry(
            "Vault",
            "1Password",
            "AgileBits.1Password_amwdx215b4h02!App",
            None,
        ));
        assert!(!is_blocked_launch_entry(
            "Calculator",
            "Calculator",
            "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
            None,
        ));
        assert!(!is_blocked_launch_entry(
            "Notepad",
            "Notepad",
            "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            None,
        ));
        assert!(!is_blocked_launch_entry(
            "Paint",
            "Paint",
            "Microsoft.Paint_8wekyb3d8bbwe!App",
            None,
        ));
    }

    #[test]
    fn pointer_coordinates_map_back_to_the_same_pixel() {
        for (vx, size) in [(0, 1920), (0, 1080), (-1920, 4480), (0, 864), (0, 7680)] {
            for x in vx..vx + size {
                let (n, _) = normalize_virtual_desktop_xy(x, 0, vx, 0, size, 1);
                assert_eq!((i64::from(n) * i64::from(size) / 65_536) as i32, x - vx);
                assert_eq!((i64::from(n) * i64::from(size) + 32_768) / 65_536, i64::from(x - vx));
            }
        }
    }

    #[test]
    fn activate_is_opt_in() {
        let plain: NativeRequest = serde_json::from_str(r#"{"hwnd":1,"pid":2,"action":{"kind":"hotkey","keys":"ctrl+s"}}"#).unwrap();
        assert!(!plain.activate);
        let forward: NativeRequest = serde_json::from_str(r#"{"hwnd":1,"pid":2,"activate":true,"action":{"kind":"manage","action":"close"}}"#).unwrap();
        assert!(forward.activate && action_requires_foreground(&forward.action));
    }

    fn browser(command: &str, text: &str) -> NativeRequest {
        NativeRequest { hwnd: 1, pid: 2, activate: false, action: NativeAction::Browser { command: command.into(), text: text.into() } }
    }

    #[test]
    fn browser_commands_accept_only_web_addresses() {
        assert!(browser("navigate", "https://example.com/a?b=1").validate().is_ok());
        assert!(browser("new_tab", "").validate().is_ok());
        for bad in ["", "example.com", "javascript:alert(1)", "file:///c:/x", "https://", "https://a b", "https://a\n"] {
            assert!(browser("navigate", bad).validate().is_err(), "{bad:?}");
        }
        assert!(browser("reload", "https://example.com").validate().is_err());
        assert!(browser("devtools", "").validate().is_err());
        let detached = NativeRequest { hwnd: 0, pid: 0, ..browser("reload", "") };
        assert!(detached.validate().is_err());
    }

    #[test]
    fn staged_actions_expand_to_parseable_shortcuts() {
        for command in ["new_tab", "close_tab", "reopen_tab", "next_tab", "previous_tab", "reload", "back", "forward", "zoom_in", "zoom_out", "zoom_reset"] {
            let steps = stages(&browser(command, "").action);
            assert_eq!(steps.len(), 1);
            let NativeAction::Hotkey { keys } = &steps[0] else { panic!("expected a shortcut") };
            assert!(parse_hotkey_specs(keys).is_ok(), "{command}");
        }
        assert_eq!(stages(&browser("navigate", "https://a.test").action), vec![
            NativeAction::Hotkey { keys: "ctrl+l".into() },
            NativeAction::Type { text: "https://a.test".into(), press_enter: true, delay_ms: None },
        ]);
        assert_eq!(stages(&NativeAction::Find { text: "cats".into() }).len(), 2);
        assert!(stages(&NativeAction::Focus {}).is_empty());
    }

    #[test]
    fn tab_changes_are_confirmed_from_the_tab_list() {
        let tabs = |count: usize, active: usize| -> Vec<BrowserTab> {
            (0..count).map(|i| BrowserTab { index: i, title: format!("t{i}"), is_active: i == active, ..Default::default() }).collect()
        };
        assert!(tab_change_confirmed("new_tab", &tabs(2, 0), &tabs(3, 2)));
        assert!(!tab_change_confirmed("new_tab", &tabs(2, 0), &tabs(2, 0)));
        assert!(tab_change_confirmed("close_tab", &tabs(2, 0), &tabs(1, 0)));
        assert!(tab_change_confirmed("new_tab", &tabs(2, 0), &tabs(2, 9)));
        assert!(tab_change_confirmed("close_tab", &tabs(2, 9), &tabs(2, 1)));
        assert!(!tab_change_confirmed("new_tab", &tabs(2, 9), &tabs(2, 9)));
        assert!(!tab_change_confirmed("close_tab", &tabs(2, 0), &tabs(2, 1)));
        assert!(tab_change_confirmed("next_tab", &tabs(3, 0), &tabs(3, 1)));
        assert!(!tab_change_confirmed("next_tab", &tabs(3, 0), &tabs(3, 0)));
        assert!(!tab_change_confirmed("reload", &tabs(3, 0), &tabs(3, 0)));
    }

    #[test]
    fn system_keys_are_bounded_and_need_no_window() {
        let key = |key: &str, presses: u8| NativeRequest { hwnd: 0, pid: 0, activate: false, action: NativeAction::SystemKey { key: key.into(), presses } };
        assert!(key("volume_up", 5).validate().is_ok());
        assert!(key("media_next", 1).validate().is_ok());
        assert!(key("volume_up", 0).validate().is_err());
        assert!(key("volume_up", 51).validate().is_err());
        assert!(key("win", 1).validate().is_err());
    }

    #[test]
    fn exact_audio_actions_are_bounded_and_need_no_window() {
        let vol_ok = NativeRequest { hwnd: 0, pid: 0, activate: false, action: NativeAction::SetVolume { percent: 50 } };
        assert!(vol_ok.validate().is_ok());
        assert!(!action_requires_target_window(&vol_ok.action));

        let vol_bad = NativeRequest { hwnd: 0, pid: 0, activate: false, action: NativeAction::SetVolume { percent: 101 } };
        assert!(vol_bad.validate().is_err());

        let mute_ok = NativeRequest { hwnd: 0, pid: 0, activate: false, action: NativeAction::SetMute { muted: true } };
        assert!(mute_ok.validate().is_ok());
        assert!(!action_requires_target_window(&mute_ok.action));

        let state_ok = NativeRequest { hwnd: 0, pid: 0, activate: false, action: NativeAction::AudioState {} };
        assert!(state_ok.validate().is_ok());
        assert!(!action_requires_target_window(&state_ok.action));
    }

    #[test]
    fn ocr_actions_require_target_window_and_validate_inputs() {
        let ocr_ok = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::OcrWindow { region: Some([0, 0, 400, 300]), max_chars: Some(1200) },
        };
        assert!(ocr_ok.validate().is_ok());
        assert!(action_requires_target_window(&ocr_ok.action));

        let ocr_zero = NativeRequest { hwnd: 0, pid: 0, ..ocr_ok };
        assert!(ocr_zero.validate().is_err());

        let find_ok = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::FindTextOnWindow { query: "Save".into(), region: None, max_matches: Some(5) },
        };
        assert!(find_ok.validate().is_ok());

        let find_bad = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::FindTextOnWindow { query: "  ".into(), region: None, max_matches: None },
        };
        assert!(find_bad.validate().is_err());
    }

    #[test]
    fn phase5_layout_rects_and_clipboard_meta_validate() {
        let work = [-1920, 0, 0, 1000];
        assert_eq!(compute_layout_rect(work, [800, 600], "snap_left"), Some([-1920, 0, 960, 1000]));
        assert_eq!(compute_layout_rect(work, [800, 600], "snap_right"), Some([-960, 0, 960, 1000]));
        assert_eq!(compute_layout_rect(work, [800, 600], "snap_top_left"), Some([-1920, 0, 960, 500]));
        assert_eq!(compute_layout_rect(work, [800, 600], "snap_bottom_right"), Some([-960, 500, 960, 500]));
        assert_eq!(compute_layout_rect(work, [800, 600], "center"), Some([-1360, 200, 800, 600]));

        for act in ["snap_top_left", "snap_top_right", "snap_bottom_left", "snap_bottom_right", "center", "pin_top", "unpin_top"] {
            let req = NativeRequest { hwnd: 1, pid: 2, activate: false, action: NativeAction::Manage { action: act.into() } };
            assert!(req.validate().is_ok(), "{act}");
            assert!(!action_requires_foreground(&req.action), "{act}");
        }

        let meta = NativeRequest { hwnd: 0, pid: 0, activate: false, action: NativeAction::ClipboardMeta {} };
        assert!(meta.validate().is_ok());
        assert!(!action_requires_target_window(&meta.action));
    }

    #[test]
    fn offscreen_recovery_moves_only_when_insufficiently_visible() {
        let primary = [0, 0, 1920, 1040];
        let secondary = [1920, 0, 3840, 1040];
        assert_eq!(compute_offscreen_recovery_rect([100, 100, 900, 700], &[primary, secondary]), None);
        assert_eq!(compute_offscreen_recovery_rect([2000, 50, 2600, 500], &[primary, secondary]), None);
        // Window left on a disconnected monitor snaps safely centered onto primary work area.
        assert_eq!(
            compute_offscreen_recovery_rect([3000, 100, 3800, 700], &[primary]),
            Some([560, 220, 800, 600])
        );
        // Oversized off-screen window is clamped to fit inside primary work area.
        assert_eq!(
            compute_offscreen_recovery_rect([-4000, -2000, -1000, 1000], &[primary]),
            Some([0, 0, 1920, 1040])
        );
    }

    #[test]
    fn move_to_monitor_and_wait_window_event_validate() {
        assert_eq!(
            compute_monitor_move_rect([-1920, 0, 0, 1080], [2200, 1400]),
            Some([-1920, 0, 1920, 1080])
        );
        let mv_ok = NativeRequest { hwnd: 1, pid: 2, activate: false, action: NativeAction::MoveToMonitor { monitor: 1 } };
        assert!(mv_ok.validate().is_ok());
        assert!(action_requires_target_window(&mv_ok.action));
        assert!(!action_requires_foreground(&mv_ok.action));

        let mv_bad = NativeRequest { hwnd: 1, pid: 2, activate: false, action: NativeAction::MoveToMonitor { monitor: 16 } };
        assert!(mv_bad.validate().is_err());

        let wt_ok = NativeRequest {
            hwnd: 0,
            pid: 0,
            activate: false,
            action: NativeAction::WaitWindowEvent { timeout_ms: Some(500), poll_ms: Some(50) },
        };
        assert!(wt_ok.validate().is_ok());
        assert!(!action_requires_target_window(&wt_ok.action));

        let wt_bad = NativeRequest {
            hwnd: 0,
            pid: 0,
            activate: false,
            action: NativeAction::WaitWindowEvent { timeout_ms: Some(9000), poll_ms: None },
        };
        assert!(wt_bad.validate().is_err());
    }

    #[test]
    fn screenshot_action_supports_legacy_and_file_modes() {
        let legacy: NativeRequest = serde_json::from_str(r#"{"hwnd":1,"pid":2,"action":{"kind":"screenshot"}}"#).unwrap();
        assert!(legacy.validate().is_ok());

        let tmp = std::env::temp_dir();
        let file_req = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::Screenshot {
                mode: Some("full_png_file".into()),
                out_dir: Some(tmp.to_string_lossy().into_owned()),
                max_edge: Some(1920),
                quality: Some(82),
                region: Some([10, 20, 410, 320]),
            },
        };
        assert!(file_req.validate().is_ok());

        let bad_mode: NativeRequest = serde_json::from_str(r#"{"hwnd":1,"pid":2,"action":{"kind":"screenshot","mode":"bmp"}}"#).unwrap();
        assert!(bad_mode.validate().is_err());
    }

    #[test]
    fn middle_click_and_type_delay_are_validated() {
        let mid = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::Click { x: 10, y: 20, button: "middle".into(), clicks: 1, modifiers: Vec::new(), restore_cursor: true },
        };
        assert!(mid.validate().is_ok());

        let paced = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::Type { text: "hello".into(), press_enter: false, delay_ms: Some(4) },
        };
        assert!(paced.validate().is_ok());

        let too_slow = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::Type { text: "hello".into(), press_enter: false, delay_ms: Some(50) },
        };
        assert!(too_slow.validate().is_err());
    }

    #[test]
    fn monitor_entry_computes_qt_logical_rect() {
        let m = monitor_entry_json(
            1,
            r"\\.\DISPLAY2",
            false,
            [-1920, 0, 0, 1080],
            [-1920, 0, 0, 1040],
            120,
            120,
        );
        assert_eq!(m["scale"], 1.25);
        assert_eq!(m["logical_rect"], json!([-1920.0, 0.0, 1536.0, 864.0]));
        assert_eq!(m["native_rect"], json!([-1920, 0, 0, 1080]));
        assert_eq!(m["is_primary"], false);
    }

    #[test]
    fn wait_window_event_redacts_blocked_and_excluded_windows() {
        let empty = HashSet::new();
        let private_win = nikki_uia::WindowInfo {
            hwnd: 9001,
            title: "Secret Vault - InPrivate".to_string(),
            process_name: "msedge.exe".to_string(),
            class_name: "Chrome_WidgetWin_1".to_string(),
            rect: nikki_uia::Rect { left: 0, top: 0, right: 800, bottom: 600 },
            is_foreground: true,
            is_minimized: false,
            is_maximized: false,
            is_hung: false,
        };
        let redacted_fg = redact_or_format_window_event("foreground_changed", 9001, &private_win, Some(4242), &empty, 12);
        assert_eq!(redacted_fg["changed"], true);
        assert_eq!(redacted_fg["event"], "blocked_window");
        assert_eq!(redacted_fg["elapsed_ms"], 12);
        assert_eq!(redacted_fg["verified"], true);
        assert!(redacted_fg.get("hwnd").is_none());
        assert!(redacted_fg.get("title").is_none());
        assert!(redacted_fg.get("process").is_none());

        let mut excluded = HashSet::new();
        excluded.insert(7777);
        let normal_win = nikki_uia::WindowInfo {
            hwnd: 9002,
            title: "Untitled - Notepad".to_string(),
            process_name: "notepad.exe".to_string(),
            class_name: "Notepad".to_string(),
            rect: nikki_uia::Rect { left: 0, top: 0, right: 800, bottom: 600 },
            is_foreground: true,
            is_minimized: false,
            is_maximized: false,
            is_hung: false,
        };
        let redacted_title = redact_or_format_window_event("title_changed", 9002, &normal_win, Some(7777), &excluded, 25);
        assert_eq!(redacted_title["event"], "blocked_window");
        assert!(redacted_title.get("hwnd").is_none());
        assert!(redacted_title.get("title").is_none());
        assert!(redacted_title.get("process").is_none());

        let allowed_fg = redact_or_format_window_event("foreground_changed", 9002, &normal_win, Some(8888), &excluded, 30);
        assert_eq!(allowed_fg["event"], "foreground_changed");
        assert_eq!(allowed_fg["hwnd"], 9002);
        assert_eq!(allowed_fg["title"], "Untitled - Notepad");
        assert_eq!(allowed_fg["process"], "notepad");
    }

    #[test]
    fn draw_strokes_validates_bounds_and_builds_single_packet() {
        let valid = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::DrawStrokes {
                strokes: vec![
                    Stroke { points: vec![[10, 20], [30, 40], [50, 60]] },
                    Stroke { points: vec![[100, 100], [120, 130]] },
                ],
                restore_cursor: false,
            },
        };
        assert!(valid.validate().is_ok());
        assert!(action_requires_target_window(&valid.action));
        assert!(action_requires_foreground(&valid.action));

        // JSON schema round-trip with default restore_cursor=false.
        let parsed: NativeRequest = serde_json::from_str(
            r#"{"hwnd":10,"pid":20,"action":{"kind":"draw_strokes","strokes":[{"points":[[1,2],[3,4]]}]}}"#,
        )
        .unwrap();
        assert!(parsed.validate().is_ok());
        assert!(matches!(parsed.action, NativeAction::DrawStrokes { restore_cursor: false, .. }));

        // Empty strokes rejected.
        let empty = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::DrawStrokes { strokes: vec![], restore_cursor: false },
        };
        assert!(empty.validate().is_err());

        // Single-point stroke rejected.
        let short = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::DrawStrokes {
                strokes: vec![Stroke { points: vec![[10, 20]] }],
                restore_cursor: false,
            },
        };
        assert!(short.validate().is_err());

        // Too many strokes rejected (>64).
        let many_strokes = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::DrawStrokes {
                strokes: (0..=MAX_DRAW_STROKES)
                    .map(|_| Stroke { points: vec![[1, 1], [2, 2]] })
                    .collect(),
                restore_cursor: false,
            },
        };
        assert!(many_strokes.validate().is_err());

        // Too many total points rejected (>512).
        let many_points = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::DrawStrokes {
                strokes: vec![Stroke { points: vec![[10, 10]; MAX_TOTAL_STROKE_POINTS + 1] }],
                restore_cursor: false,
            },
        };
        assert!(many_points.validate().is_err());

        // Out-of-bounds vertex rejected.
        let bad_coord = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::DrawStrokes {
                strokes: vec![Stroke { points: vec![[10, 10], [200_000, 10]] }],
                restore_cursor: false,
            },
        };
        assert!(bad_coord.validate().is_err());

        // Packet packs (points.len() - 1) MOVE_NOCOALESCE|ABS|VDESK events + 1 LEFTUP.
        let pkt = build_stroke_move_release_events(&[[0, 0], [960, 540], [1919, 1079]], 0, 0, 1920, 1080);
        assert_eq!(pkt.len(), 3);
        const EXPECTED_MOVE_FLAGS: u32 = 0x0001 | 0x2000 | 0x8000 | 0x4000;
        assert_eq!(pkt[0].2, EXPECTED_MOVE_FLAGS);
        assert_eq!(pkt[1].2, EXPECTED_MOVE_FLAGS);
        assert_eq!(pkt[2], (0, 0, 0x0004));
    }

    #[test]
    fn horizontal_scroll_flag_and_serde_default() {
        assert_eq!(scroll_wheel_flag(false), 0x0800); // MOUSEEVENTF_WHEEL
        assert_eq!(scroll_wheel_flag(true), 0x1000); // MOUSEEVENTF_HWHEEL

        let vert: NativeRequest =
            serde_json::from_str(r#"{"hwnd":1,"pid":2,"action":{"kind":"scroll","x":10,"y":20,"delta":-3}}"#)
                .unwrap();
        assert!(matches!(vert.action, NativeAction::Scroll { horizontal: false, delta: -3, .. }));

        let horiz: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"scroll","x":10,"y":20,"delta":2,"horizontal":true}}"#,
        )
        .unwrap();
        assert!(horiz.validate().is_ok());
        assert!(matches!(horiz.action, NativeAction::Scroll { horizontal: true, delta: 2, .. }));
    }

    #[test]
    fn type_chunking_preserves_utf8_and_surrogate_pairs() {
        assert!(chunk_type_text("", 16).is_empty());
        let ascii = "abcdefghijklmnopqrstuvwxyz0123456789";
        let chunks = chunk_type_text(ascii, 16);
        assert_eq!(chunks.len(), 3);
        assert_eq!(chunks[0].chars().count(), 16);
        assert_eq!(chunks[1].chars().count(), 16);
        assert_eq!(chunks[2].chars().count(), 4);
        assert_eq!(chunks.concat(), ascii);

        let unicode = "a😀b😀cé";
        let u_chunks = chunk_type_text(unicode, 3);
        assert_eq!(u_chunks, vec!["a😀b", "😀cé"]);
        assert_eq!(u_chunks.concat(), unicode);
    }

    #[test]
    fn win_event_wait_slice_waits_full_remaining_for_fg_and_caps_for_target_title() {
        let rem = Duration::from_millis(1_500);
        let poll = Duration::from_millis(50);
        assert_eq!(win_event_wait_slice(false, rem, poll), rem);
        assert_eq!(win_event_wait_slice(true, rem, poll), poll);
        assert_eq!(
            win_event_wait_slice(true, Duration::from_millis(20), poll),
            Duration::from_millis(20)
        );
    }

    #[test]
    fn pointer_modifiers_validate_and_parse_strictly() {
        assert!(parse_pointer_modifiers(&[]).unwrap().is_empty());
        let parsed = parse_pointer_modifiers(&[
            "ctrl".into(),
            " SHIFT ".into(),
            "Alt".into(),
        ])
        .unwrap();
        assert_eq!(
            parsed.iter().map(|k| k.vk).collect::<Vec<_>>(),
            vec![VK_CODE_CONTROL, VK_CODE_SHIFT, VK_CODE_MENU]
        );
        assert!(parse_pointer_modifiers(&["win".into()]).is_err());
        assert!(parse_pointer_modifiers(&["meta".into()]).is_err());
        assert!(parse_pointer_modifiers(&["ctrl".into(), "ctrl".into()]).is_err());
        assert!(parse_pointer_modifiers(&["ctrl".into(), "shift".into(), "alt".into(), "ctrl".into()]).is_err());

        // Reject invalid modifier through NativeRequest::validate().
        let bad: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"click","x":10,"y":20,"button":"left","clicks":1,"modifiers":["win"]}}"#,
        )
        .unwrap();
        assert!(bad.validate().is_err());
    }

    #[test]
    fn drag_button_and_restore_cursor_defaults_work() {
        let drag_default: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"drag","x1":1,"y1":2,"x2":10,"y2":20}}"#,
        )
        .unwrap();
        assert!(drag_default.validate().is_ok());
        assert!(matches!(
            drag_default.action,
            NativeAction::Drag { button: None, restore_cursor: true, ref modifiers, .. } if modifiers.is_empty()
        ));

        for btn_str in ["left", "right", "middle"] {
            let raw = format!(
                r#"{{"hwnd":1,"pid":2,"action":{{"kind":"drag","x1":1,"y1":2,"x2":10,"y2":20,"button":"{btn_str}","modifiers":["alt"],"restore_cursor":false}}}}"#
            );
            let req: NativeRequest = serde_json::from_str(&raw).unwrap();
            assert!(req.validate().is_ok(), "{btn_str}");
            let expected_btn = match btn_str {
                "right" => desktop::MouseButton::Right,
                "middle" => desktop::MouseButton::Middle,
                _ => desktop::MouseButton::Left,
            };
            assert!(matches!(
                req.action,
                NativeAction::Drag { button: Some(b), restore_cursor: false, .. } if b == expected_btn
            ));
        }

        let bad_btn = serde_json::from_str::<NativeRequest>(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"drag","x1":1,"y1":2,"x2":10,"y2":20,"button":"x1"}}"#,
        );
        assert!(bad_btn.is_err());

        let click_default: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"click","x":1,"y":2,"button":"left","clicks":1}}"#,
        )
        .unwrap();
        assert!(matches!(click_default.action, NativeAction::Click { restore_cursor: true, .. }));

        let scroll_default: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"scroll","x":1,"y":2,"delta":-1}}"#,
        )
        .unwrap();
        assert!(matches!(scroll_default.action, NativeAction::Scroll { restore_cursor: true, .. }));

        let click_no_restore: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"click","x":1,"y":2,"button":"left","clicks":1,"modifiers":["shift"],"restore_cursor":false}}"#,
        )
        .unwrap();
        assert!(click_no_restore.validate().is_ok());
        assert!(matches!(click_no_restore.action, NativeAction::Click { restore_cursor: false, .. }));
    }

    #[test]
    fn move_relative_defaults_and_uses_relative_flags() {
        assert_eq!(relative_move_flags(), 0x0001);
        let mv_abs: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"move","x":100,"y":200}}"#,
        )
        .unwrap();
        assert!(mv_abs.validate().is_ok());
        assert!(matches!(mv_abs.action, NativeAction::Move { relative: false, .. }));

        let mv_rel: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"move","x":-15,"y":25,"relative":true,"modifiers":["ctrl"]}}"#,
        )
        .unwrap();
        assert!(mv_rel.validate().is_ok());
        assert!(matches!(mv_rel.action, NativeAction::Move { relative: true, x: -15, y: 25, .. }));

        let mv_oob: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"move","x":200000,"y":0,"relative":true}}"#,
        )
        .unwrap();
        assert!(mv_oob.validate().is_err());
    }

    #[test]
    fn paste_text_validates_utf8_bytes_nul_and_restore_sequence() {
        let ok: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"paste_text","text":"hello world"}}"#,
        )
        .unwrap();
        assert!(ok.validate().is_ok());
        assert!(action_requires_target_window(&ok.action));
        assert!(action_requires_foreground(&ok.action));
        assert!(action_uses_paste_text(&ok.action));
        assert!(matches!(ok.action, NativeAction::PasteText { restore_clipboard: true, .. }));

        let no_restore: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"paste_text","text":"hi","restore_clipboard":false}}"#,
        )
        .unwrap();
        assert!(no_restore.validate().is_ok());
        assert!(matches!(no_restore.action, NativeAction::PasteText { restore_clipboard: false, .. }));

        let exact_max = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::PasteText {
                text: "é".repeat(MAX_PASTE_TEXT_BYTES / 2), // 64_000 UTF-8 bytes
                restore_clipboard: true,
            },
        };
        assert!(exact_max.validate().is_ok());

        let over_max = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::PasteText {
                text: "a".repeat(MAX_PASTE_TEXT_BYTES + 1),
                restore_clipboard: true,
            },
        };
        assert!(over_max.validate().is_err());

        let empty = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::PasteText { text: String::new(), restore_clipboard: true },
        };
        assert!(empty.validate().is_err());

        let nul = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::PasteText { text: "ab\0cd".into(), restore_clipboard: true },
        };
        assert!(nul.validate().is_err());

        let unbound = NativeRequest {
            hwnd: 0,
            pid: 0,
            activate: false,
            action: NativeAction::PasteText { text: "hello".into(), restore_clipboard: true },
        };
        assert!(unbound.validate().is_err());

        assert!(should_restore_clipboard(10, 11, 11));
        assert!(!should_restore_clipboard(10, 10, 10));
        assert!(!should_restore_clipboard(10, 11, 12));

        // Direct execution without pre-verified secret check must fail closed.
        let err = dispatch_paste_text(&ok, &AtomicBool::new(false), "hello", true, false);
        assert!(err.is_err());
    }

    #[test]
    fn run_steps_validates_bounds_allowlist_and_disallowed_subkinds() {
        let valid: NativeRequest = serde_json::from_str(
            r#"{"hwnd":1,"pid":2,"action":{"kind":"run_steps","steps":[
                {"kind":"focus"},
                {"kind":"click","x":10,"y":20,"button":"left","clicks":1,"modifiers":["ctrl"],"restore_cursor":false},
                {"kind":"move","x":5,"y":-5,"relative":true},
                {"kind":"drag","x1":1,"y1":2,"x2":30,"y2":40,"button":"middle"},
                {"kind":"draw_strokes","strokes":[{"points":[[1,1],[2,2]]}]},
                {"kind":"scroll","x":10,"y":20,"delta":-2,"horizontal":true,"modifiers":["ctrl"]},
                {"kind":"type","text":"hi","press_enter":false},
                {"kind":"hotkey","keys":"ctrl+s"},
                {"kind":"paste_text","text":"bulk text"},
                {"kind":"wait_ms","ms":50},
                {"kind":"wait_window_event","timeout_ms":200,"poll_ms":50},
                {"kind":"manage","action":"maximize"}
            ]}}"#,
        )
        .unwrap();
        assert!(valid.validate().is_ok());
        assert!(action_requires_target_window(&valid.action));
        assert!(action_requires_foreground(&valid.action));
        assert!(action_uses_paste_text(&valid.action));
        assert!(matches!(valid.action, NativeAction::RunSteps { stop_on_error: true, .. }));

        // Bounds: 0 and 33 rejected, 1 and 32 accepted.
        let empty = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::RunSteps { steps: vec![], stop_on_error: true },
        };
        assert!(empty.validate().is_err());

        let max_ok = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::RunSteps {
                steps: vec![NativeAction::WaitMs { ms: 10 }; MAX_RUN_STEPS],
                stop_on_error: true,
            },
        };
        assert!(max_ok.validate().is_ok());

        let over_max = NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::RunSteps {
                steps: vec![NativeAction::WaitMs { ms: 10 }; MAX_RUN_STEPS + 1],
                stop_on_error: true,
            },
        };
        assert!(over_max.validate().is_err());

        // wait_ms bounds: 0 and 501 rejected, 1 and 500 accepted.
        for (ms, ok) in [(0, false), (1, true), (500, true), (501, false)] {
            let r = NativeRequest {
                hwnd: 0,
                pid: 0,
                activate: false,
                action: NativeAction::WaitMs { ms },
            };
            assert_eq!(r.validate().is_ok(), ok, "wait_ms={ms}");
        }

        // Wait-only run_steps needs no foreground/target window.
        let wait_only = NativeRequest {
            hwnd: 0,
            pid: 0,
            activate: false,
            action: NativeAction::RunSteps {
                steps: vec![NativeAction::WaitMs { ms: 10 }],
                stop_on_error: true,
            },
        };
        assert!(wait_only.validate().is_ok());
        assert!(!action_requires_target_window(&wait_only.action));
        assert!(!action_requires_foreground(&wait_only.action));

        // Explicitly disallowed sub-kinds (including nested run_steps).
        let disallowed = vec![
            NativeAction::Launch { app: "Notepad".into(), approved_dev_admin: false },
            NativeAction::Browser { command: "reload".into(), text: String::new() },
            NativeAction::ClipboardRead {},
            NativeAction::ClipboardWrite { text: "hi".into() },
            NativeAction::ClipboardMeta {},
            NativeAction::Screenshot { mode: None, out_dir: None, max_edge: None, quality: None, region: None },
            NativeAction::OcrWindow { region: None, max_chars: None },
            NativeAction::FindTextOnWindow { query: "ok".into(), region: None, max_matches: None },
            NativeAction::SystemKey { key: "volume_up".into(), presses: 1 },
            NativeAction::SetVolume { percent: 50 },
            NativeAction::SetMute { muted: true },
            NativeAction::AudioState {},
            NativeAction::ScreenInfo {},
            NativeAction::Find { text: "abc".into() },
            NativeAction::MoveToMonitor { monitor: 0 },
            NativeAction::RunSteps { steps: vec![NativeAction::WaitMs { ms: 5 }], stop_on_error: true },
        ];
        for bad_step in disallowed {
            assert!(!is_allowed_run_step(&bad_step), "should disallow {:?}", action_kind_name(&bad_step));
            let r = NativeRequest {
                hwnd: 1,
                pid: 2,
                activate: false,
                action: NativeAction::RunSteps { steps: vec![bad_step], stop_on_error: true },
            };
            assert!(r.validate().is_err());
        }

        // Unbound run_steps with an input step must fail validation.
        let unbound_input = NativeRequest {
            hwnd: 0,
            pid: 0,
            activate: false,
            action: NativeAction::RunSteps {
                steps: vec![NativeAction::Click {
                    x: 1,
                    y: 2,
                    button: "left".into(),
                    clicks: 1,
                    modifiers: Vec::new(),
                    restore_cursor: true,
                }],
                stop_on_error: true,
            },
        };
        assert!(unbound_input.validate().is_err());

        // Execution: wait_only completes, pre-cancelled stops immediately with stopped_reason.
        let res = execute_with_context_and_guards(
            wait_only.clone(),
            &AtomicBool::new(false),
            None,
            &HashSet::new(),
            false,
            None,
        )
        .unwrap();
        assert_eq!(res["steps_completed"], 1);
        assert_eq!(res["total_steps"], 1);
        assert!(res.get("stopped_reason").is_none());

        let cancelled_res = dispatch_run_steps(
            &wait_only,
            &AtomicBool::new(true),
            &[NativeAction::WaitMs { ms: 10 }, NativeAction::WaitMs { ms: 10 }],
            true,
            &HashSet::new(),
            false,
            None,
        )
        .unwrap();
        assert_eq!(cancelled_res["steps_completed"], 0);
        assert_eq!(cancelled_res["total_steps"], 2);
        assert!(
            cancelled_res["stopped_reason"]
                .as_str()
                .is_some_and(|s| s.starts_with("cancelled:"))
        );
    }

    #[test]
    fn run_steps_bounds_total_wait_below_the_request_timeout() {
        let batch = |steps: Vec<NativeAction>| NativeRequest {
            hwnd: 1,
            pid: 2,
            activate: false,
            action: NativeAction::RunSteps { steps, stop_on_error: true },
        };
        assert!(batch(vec![NativeAction::WaitMs { ms: 500 }; 12]).validate().is_ok());
        assert!(batch(vec![NativeAction::WaitMs { ms: 500 }; 13]).validate().is_err());
        let event = NativeAction::WaitWindowEvent { timeout_ms: None, poll_ms: None };
        assert!(batch(vec![event.clone(); 4]).validate().is_ok());
        assert!(batch(vec![event; 5]).validate().is_err());
        let paced = |n: usize| NativeAction::Type { text: "x".repeat(n), press_enter: false, delay_ms: Some(15) };
        assert!(batch(vec![paced(400)]).validate().is_ok());
        assert!(batch(vec![paced(401)]).validate().is_err());
    }

    #[test]
    fn run_steps_checks_the_focused_control_before_every_keyboard_step() {
        let pass = || -> Result<()> { Ok(()) };
        let refuse = || -> Result<()> { bail!("protected_field:Focused control is protected or unavailable.") };
        for action in [
            NativeAction::Type { text: "a".into(), press_enter: false, delay_ms: None },
            NativeAction::Hotkey { keys: "ctrl+s".into() },
            NativeAction::PasteText { text: "a".into(), restore_clipboard: true },
        ] {
            assert!(keyboard_ready(&action, Some(&pass)).is_ok());
            for guard in [None, Some(&refuse as &dyn Fn() -> Result<()>)] {
                let err = keyboard_ready(&action, guard).unwrap_err().to_string();
                assert!(is_fatal_batch_error(&err), "{err}");
            }
        }
        assert!(keyboard_ready(&NativeAction::WaitMs { ms: 1 }, None).is_ok());
    }

    #[test]
    fn parse_lnk_extracts_common_path_suffix_and_env_block() {
        let mut buf = vec![0u8; 76];
        buf[0..4].copy_from_slice(&0x4Cu32.to_le_bytes());
        buf[20..24].copy_from_slice(&0x02u32.to_le_bytes()); // HasLinkInfo
        let info_start = buf.len();
        let base = b"C:\\Windows\\\0";
        let suffix = b"System32\\powershell.exe\0";
        let info_size = 28 + base.len() + suffix.len();
        buf.extend_from_slice(&(info_size as u32).to_le_bytes());
        buf.extend_from_slice(&28u32.to_le_bytes()); // hdr size
        buf.extend_from_slice(&1u32.to_le_bytes()); // flags
        buf.extend_from_slice(&0u32.to_le_bytes()); // vol id off
        buf.extend_from_slice(&28u32.to_le_bytes()); // local base off
        buf.extend_from_slice(&0u32.to_le_bytes()); // net rel off
        buf.extend_from_slice(&((28 + base.len()) as u32).to_le_bytes()); // common suffix off
        buf.extend_from_slice(base);
        buf.extend_from_slice(suffix);
        assert_eq!(buf.len() - info_start, info_size);
        let env_start = buf.len();
        buf.extend_from_slice(&788u32.to_le_bytes());
        buf.extend_from_slice(&0xA000_0001u32.to_le_bytes());
        buf.resize(env_start + 788, 0);
        let target = b"%SystemRoot%\\regedit.exe\0";
        buf[env_start + 8..env_start + 8 + target.len()].copy_from_slice(target);
        let parsed = parse_lnk_targets(&buf).expect("valid lnk");
        assert!(parsed.iter().any(|s| s.contains("powershell.exe")), "{parsed:?}");
        assert!(parsed.iter().any(|s| s.contains("regedit.exe")), "{parsed:?}");
    }
}

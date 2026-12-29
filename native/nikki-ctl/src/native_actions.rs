//! Bounded desktop primitives. Planning and authorization remain in Nikki.
use anyhow::{bail, Result};
use nikki_desktop::{self as desktop, WindowAction};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NativeRequest {
    pub hwnd: isize,
    pub pid: u32,
    pub action: NativeAction,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum NativeAction {
    Focus {},
    Click { x: i32, y: i32, button: String, clicks: u8 },
    Move { x: i32, y: i32 },
    Scroll { x: i32, y: i32, delta: i32 },
    Drag { x1: i32, y1: i32, x2: i32, y2: i32 },
    Type { text: String, press_enter: bool },
    Hotkey { keys: String },
    Manage { action: String },
    ClipboardRead {},
    ClipboardWrite { text: String },
    Screenshot {},
    ScreenInfo {},
    Launch {
        app: String,
        #[serde(default)]
        approved_dev_admin: bool,
    },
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
        match &self.action {
            NativeAction::Click { button, clicks, .. } => {
                if !matches!(button.as_str(), "left" | "right") || !(1..=3).contains(clicks) {
                    bail!("Click requires left/right button and one to three clicks.");
                }
            }
            NativeAction::Scroll { delta, .. } if *delta == 0 || delta.unsigned_abs() > 100 => bail!("Scroll delta must be nonzero and bounded to 100 ticks."),
            NativeAction::Type { text, .. } if text.chars().count() > 4000 || text.contains('\0') => bail!("Text exceeds the limit or contains NUL."),
            NativeAction::ClipboardWrite { text } if text.chars().count() > 4000 || text.contains('\0') => bail!("Clipboard text exceeds the limit or contains NUL."),
            NativeAction::Launch { app, .. } if app.is_empty() || app.len() > 100 || !app.chars().all(|c| c.is_alphanumeric() || matches!(c, ' ' | '-' | '_' | '.')) => bail!("Expected an installed application name, without arguments or paths."),
            NativeAction::Hotkey { keys } if keys.is_empty() || keys.len() > 120 || !keys.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '_' | '-' | ' ')) => bail!("Invalid shortcut."),
            NativeAction::Manage { action } if !matches!(action.as_str(), "minimize" | "maximize" | "restore" | "close" | "snap_left" | "snap_right") => bail!("Unsupported window action."),
            _ => {}
        }
        Ok(())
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

fn is_shell_or_credential_class(class_name: &str) -> bool {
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
        validate_strict_point_target(&PointTargetSnapshot {
            authorized_hwnd: req.hwnd,
            authorized_pid: req.pid,
            authorized_is_valid: crate::is_valid_window(req.hwnd),
            foreground_hwnd: foreground_hwnd(),
            hit_root_hwnd,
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
    let denom_w = (vw.max(2) - 1) as f64;
    let denom_h = (vh.max(2) - 1) as f64;
    let nx = (((x - vx) as f64) * 65535.0 / denom_w)
        .round()
        .clamp(0.0, 65535.0) as i32;
    let ny = (((y - vy) as f64) * 65535.0 / denom_h)
        .round()
        .clamp(0.0, 65535.0) as i32;
    (nx, ny)
}

#[cfg(windows)]
fn dispatch_mouse_click(req: &NativeRequest, cancelled: &AtomicBool, x: i32, y: i32, right: bool, clicks: u8) -> Result<()> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::WindowsAndMessaging::{GetCursorPos, SetCursorPos};

    let btn = if right {
        desktop::MouseButton::Right
    } else {
        desktop::MouseButton::Left
    };
    let mut saved = POINT::default();
    let have_saved = unsafe { GetCursorPos(&mut saved).is_ok() };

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
fn dispatch_mouse_click(_req: &NativeRequest, _cancelled: &AtomicBool, _x: i32, _y: i32, _right: bool, _clicks: u8) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
}

#[cfg(windows)]
fn dispatch_mouse_move(req: &NativeRequest, cancelled: &AtomicBool, x: i32, y: i32) -> Result<()> {
    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x, y)?;
    send_mouse_abs(x, y)?;
    Ok(())
}

#[cfg(not(windows))]
fn dispatch_mouse_move(_req: &NativeRequest, _cancelled: &AtomicBool, _x: i32, _y: i32) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
}

#[cfg(windows)]
fn dispatch_mouse_scroll(req: &NativeRequest, cancelled: &AtomicBool, x: i32, y: i32, delta: i32) -> Result<()> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSEEVENTF_WHEEL, MOUSEINPUT,
    };
    use windows::Win32::UI::WindowsAndMessaging::{GetCursorPos, SetCursorPos};

    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x, y)?;
    let mut saved = POINT::default();
    let have_saved = unsafe { GetCursorPos(&mut saved).is_ok() };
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
                dwFlags: MOUSEEVENTF_WHEEL,
                time: 0,
                dwExtraInfo: 0,
            },
        },
    };
    let sent = unsafe { SendInput(&[input], std::mem::size_of::<INPUT>() as i32) };
    if sent != 1 {
        bail!("SendInput failed for mouse scroll.");
    }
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
fn dispatch_mouse_scroll(_req: &NativeRequest, _cancelled: &AtomicBool, _x: i32, _y: i32, _delta: i32) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
}

#[cfg(windows)]
fn dispatch_mouse_drag(req: &NativeRequest, cancelled: &AtomicBool, x1: i32, y1: i32, x2: i32, y2: i32) -> Result<()> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::WindowsAndMessaging::{GetCursorPos, SetCursorPos};

    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x1, y1)?;
    check_point_in_hwnd(req, x2, y2)?;

    let mut saved = POINT::default();
    let have_saved = unsafe { GetCursorPos(&mut saved).is_ok() };

    send_mouse_abs(x1, y1)?;
    std::thread::sleep(Duration::from_millis(8));
    check(req, cancelled, true)?;
    check_point_in_hwnd(req, x1, y1)?;

    let btn = desktop::MouseButton::Left;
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
fn dispatch_mouse_drag(_req: &NativeRequest, _cancelled: &AtomicBool, _x1: i32, _y1: i32, _x2: i32, _y2: i32) -> Result<()> {
    bail!("not_supported:Pointer dispatch requires Windows.")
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

fn clipboard_sequence_number() -> u32 {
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
        if info_hdr_size >= 36 {
            let local_base_u_off = read_u32_le(bytes, info_start + 28)? as usize;
            if local_base_u_off != 0
                && let Some(s) = read_cstr_utf16(bytes, info_start.checked_add(local_base_u_off)?)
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
    !matches!(
        action,
        NativeAction::Launch { .. }
            | NativeAction::ScreenInfo {}
            | NativeAction::ClipboardRead {}
            | NativeAction::ClipboardWrite { .. }
    )
}

fn action_requires_foreground(action: &NativeAction) -> bool {
    if !action_requires_target_window(action) {
        return false;
    }
    match action {
        NativeAction::Focus {} => false,
        NativeAction::Manage { action } => !matches!(
            action.as_str(),
            "minimize" | "maximize" | "restore" | "snap_left" | "snap_right"
        ),
        _ => true,
    }
}

/// Called only after the async privacy check, on a blocking worker. Input state is
/// released on every error, cancellation, or unwind; successful sends are not
/// represented as verified application effects.
#[allow(dead_code)]
pub fn execute(req: NativeRequest, cancelled: &AtomicBool) -> Result<Value> {
    execute_with_clipboard_owner(req, cancelled, None)
}

/// Executes a validated native action, optionally pinning `ClipboardRead` to an
/// already-verified clipboard owner root HWND when the request itself has no
/// target window (`hwnd == 0, pid == 0`).
pub(crate) fn execute_with_clipboard_owner(
    req: NativeRequest,
    cancelled: &AtomicBool,
    expected_clipboard_owner: Option<isize>,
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
        NativeAction::Click { x, y, button, clicks } => {
            dispatch_mouse_click(&req, cancelled, *x, *y, button == "right", *clicks)?;
        }
        NativeAction::Move { x, y } => {
            dispatch_mouse_move(&req, cancelled, *x, *y)?;
        }
        NativeAction::Scroll { x, y, delta } => {
            dispatch_mouse_scroll(&req, cancelled, *x, *y, *delta)?;
        }
        NativeAction::Drag { x1, y1, x2, y2 } => {
            dispatch_mouse_drag(&req, cancelled, *x1, *y1, *x2, *y2)?;
        }
        NativeAction::Type { text, press_enter } => {
            // Recheck identity/focus between characters so Stop and human focus
            // changes cannot leave a long queued keyboard payload executing.
            for ch in text.chars() {
                check(&req, cancelled, true)?;
                desktop::type_unicode_text(&ch.to_string())?;
            }
            if *press_enter {
                check(&req, cancelled, true)?;
                dispatch_hotkey(&req, cancelled, "enter")?;
            }
        }
        NativeAction::Hotkey { keys } => {
            dispatch_hotkey(&req, cancelled, keys)?;
        }
        NativeAction::Manage { action } => {
            match action.as_str() {
                "snap_left" => snap_window_hwnd(req.hwnd, true)?,
                "snap_right" => snap_window_hwnd(req.hwnd, false)?,
                _ => desktop::manage_window_hwnd(req.hwnd, match action.as_str() {
                    "minimize" => WindowAction::Minimize,
                    "maximize" => WindowAction::Maximize,
                    "restore" => WindowAction::Restore,
                    "close" => WindowAction::Close,
                    _ => unreachable!("validated action"),
                })?,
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
        NativeAction::Screenshot {} => {
            let capture = crate::window_capture::capture(req.hwnd)?;
            check(&req, cancelled, true)?;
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

#[cfg(windows)]
fn verify_manage_window_state(hwnd: isize, pid: u32, action: &str) -> bool {
    use windows::Win32::Foundation::{HWND, RECT};
    use windows::Win32::Graphics::Gdi::{GetMonitorInfoW, MonitorFromWindow, MONITORINFO, MONITOR_DEFAULTTONEAREST};
    use windows::Win32::UI::WindowsAndMessaging::{GetWindowRect, IsIconic, IsZoomed};
    unsafe {
        let h = HWND(hwnd as *mut core::ffi::c_void);
        match action {
            "close" => {
                for _ in 0..10 {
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
            "snap_left" | "snap_right" => {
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
                let work = info.rcWork;
                let half_w = (work.right - work.left) / 2;
                let expected_x = if action == "snap_left" { work.left } else { work.left + half_w };
                let actual_w = rect.right - rect.left;
                (rect.left - expected_x).abs() <= 24 && (actual_w - half_w).abs() <= 32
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

#[cfg(windows)]
fn screen_info() -> Value {
    use windows::Win32::UI::WindowsAndMessaging::{
        GetSystemMetrics, SM_CXSCREEN, SM_CXVIRTUALSCREEN, SM_CYSCREEN, SM_CYVIRTUALSCREEN,
        SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
    };
    unsafe {
        let primary_w = GetSystemMetrics(SM_CXSCREEN);
        let primary_h = GetSystemMetrics(SM_CYSCREEN);
        let left = GetSystemMetrics(SM_XVIRTUALSCREEN);
        let top = GetSystemMetrics(SM_YVIRTUALSCREEN);
        let width = GetSystemMetrics(SM_CXVIRTUALSCREEN);
        let height = GetSystemMetrics(SM_CYVIRTUALSCREEN);
        json!({
            "width": primary_w,
            "height": primary_h,
            "virtual_left": left,
            "virtual_top": top,
            "virtual_width": width,
            "virtual_height": height,
            "verified": true,
        })
    }
}

#[cfg(not(windows))]
fn screen_info() -> Value {
    json!({"width": 0, "height": 0, "verified": false})
}

#[cfg(windows)]
fn snap_window_hwnd(hwnd: isize, left_half: bool) -> Result<()> {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::Graphics::Gdi::{GetMonitorInfoW, MonitorFromWindow, MONITORINFO, MONITOR_DEFAULTTONEAREST};
    use windows::Win32::UI::WindowsAndMessaging::{SetWindowPos, SWP_NOZORDER, SWP_SHOWWINDOW};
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
        let work = info.rcWork;
        let half_w = (work.right - work.left) / 2;
        let height = work.bottom - work.top;
        let x = if left_half { work.left } else { work.left + half_w };
        SetWindowPos(h, HWND::default(), x, work.top, half_w, height, SWP_NOZORDER | SWP_SHOWWINDOW)?;
        Ok(())
    }
}

#[cfg(not(windows))]
fn snap_window_hwnd(_hwnd: isize, _left_half: bool) -> Result<()> {
    bail!("not_supported:Window snapping requires Windows.")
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
        let req = NativeRequest { hwnd: 1, pid: 1, action: NativeAction::Scroll { x: 0, y: 0, delta: i32::MIN } };
        assert!(req.validate().is_err());
        assert!(serde_json::from_value::<NativeRequest>(json!({"hwnd":1,"pid":1,"action":{"kind":"focus","extra":true}})).is_err());
        assert!(serde_json::from_value::<NativeRequest>(json!({"hwnd":true,"pid":1,"action":{"kind":"focus"}})).is_err());
    }

    #[test]
    fn cancellation_precedes_os_access() {
        let req = NativeRequest { hwnd: 1, pid: 1, action: NativeAction::Focus {} };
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
        assert!(action_requires_foreground(&NativeAction::Type { text: "hi".to_string(), press_enter: false }));
        assert!(action_requires_foreground(&NativeAction::Hotkey { keys: "ctrl+a".to_string() }));
        assert!(action_requires_foreground(&NativeAction::Click { x: 1, y: 1, button: "left".to_string(), clicks: 1 }));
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
            assert!(NativeRequest { hwnd: 0, pid: 0, action: action.clone() }.validate().is_ok());
            assert!(NativeRequest { hwnd: 123, pid: 321, action: action.clone() }.validate().is_ok());
            assert!(NativeRequest { hwnd: -1, pid: 0, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: -1, pid: 321, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: 123, pid: 0, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: 0, pid: 321, action: action.clone() }.validate().is_err());
        }
        // Payload validation remains enforced when unbound.
        assert!(NativeRequest {
            hwnd: 0,
            pid: 0,
            action: NativeAction::Launch { app: r"C:\Windows\notepad.exe".into(), approved_dev_admin: false },
        }.validate().is_err());
        assert!(NativeRequest {
            hwnd: 0,
            pid: 0,
            action: NativeAction::ClipboardWrite { text: "bad\0text".into() },
        }.validate().is_err());
    }

    #[test]
    fn g03_target_requiring_actions_still_require_positive_hwnd_and_pid() {
        let target_actions = [
            NativeAction::Focus {},
            NativeAction::Click { x: 1, y: 2, button: "left".into(), clicks: 1 },
            NativeAction::Move { x: 1, y: 2 },
            NativeAction::Scroll { x: 1, y: 2, delta: 1 },
            NativeAction::Drag { x1: 0, y1: 0, x2: 10, y2: 10 },
            NativeAction::Type { text: "hi".into(), press_enter: false },
            NativeAction::Hotkey { keys: "ctrl+s".into() },
            NativeAction::Manage { action: "minimize".into() },
            NativeAction::Screenshot {},
        ];
        for action in &target_actions {
            assert!(action_requires_target_window(action));
            assert!(NativeRequest { hwnd: 0, pid: 0, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: 0, pid: 321, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: 123, pid: 0, action: action.clone() }.validate().is_err());
            assert!(NativeRequest { hwnd: -1, pid: 321, action: action.clone() }.validate().is_err());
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
            let req = NativeRequest { hwnd: 0, pid: 0, action };
            assert!(check(&req, &AtomicBool::new(false), false).is_ok());
            assert!(check(&req, &AtomicBool::new(false), true).is_ok());
            assert!(check(&req, &AtomicBool::new(true), false).unwrap_err().to_string().starts_with("cancelled:"));
        }
        // Defense in depth: target-requiring action with zero HWND/PID fails even if check() is called directly.
        let focus_req = NativeRequest { hwnd: 0, pid: 0, action: NativeAction::Focus {} };
        assert!(check(&focus_req, &AtomicBool::new(false), false).unwrap_err().to_string().starts_with("stale_target:"));
        // Unbound clipboard write never triggers read-back.
        assert!(!should_read_back_clipboard(0, 10, 11, 11, None));
        assert!(!should_read_back_clipboard(0, 10, 11, 11, Some(100)));
    }

    #[test]
    fn g03_execute_screen_info_works_without_hwnd_and_honors_cancel() {
        let req = NativeRequest { hwnd: 0, pid: 0, action: NativeAction::ScreenInfo {} };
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
}

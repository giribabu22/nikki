//! Least-privilege Win32 window focus and lifecycle management.

use crate::error::DesktopError;
use serde::{Deserialize, Serialize};

/// Safe window management actions supported by `nikki-desktop`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WindowAction {
    Minimize,
    Maximize,
    Restore,
    Close,
}

/// Validates that a raw HWND value is positive (non-null, non-negative).
pub fn validate_hwnd(hwnd: isize) -> Result<(), DesktopError> {
    if hwnd <= 0 {
        return Err(DesktopError::InvalidArgs(
            "expected a positive window handle".into(),
        ));
    }
    Ok(())
}

#[cfg(windows)]
mod platform {
    use super::{validate_hwnd, WindowAction};
    use crate::error::DesktopError;
    use windows::Win32::Foundation::{HWND, LPARAM, WPARAM};
    use windows::Win32::System::Threading::{AttachThreadInput, GetCurrentThreadId};
    use windows::Win32::UI::WindowsAndMessaging::{
        BringWindowToTop, GetForegroundWindow, GetWindowThreadProcessId, IsIconic, IsWindow,
        PostMessageW, SetForegroundWindow, SetWindowPos, ShowWindow, HWND_NOTOPMOST, HWND_TOPMOST,
        SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW, SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, WM_CLOSE,
    };

    struct ThreadAttachGuard {
        current_tid: u32,
        target_tid: u32,
    }

    impl ThreadAttachGuard {
        fn attach(target_hwnd: HWND) -> Option<Self> {
            unsafe {
                let current_tid = GetCurrentThreadId();
                let target_tid = GetWindowThreadProcessId(target_hwnd, None);
                if target_tid == 0 || target_tid == current_tid {
                    return None;
                }
                if AttachThreadInput(current_tid, target_tid, true).as_bool() {
                    Some(Self {
                        current_tid,
                        target_tid,
                    })
                } else {
                    None
                }
            }
        }
    }

    impl Drop for ThreadAttachGuard {
        fn drop(&mut self) {
            unsafe {
                let _ = AttachThreadInput(self.current_tid, self.target_tid, false);
            }
        }
    }

    fn as_valid_hwnd(hwnd: isize) -> Result<HWND, DesktopError> {
        validate_hwnd(hwnd)?;
        let handle = HWND(hwnd as *mut core::ffi::c_void);
        if !unsafe { IsWindow(handle) }.as_bool() {
            return Err(DesktopError::NotFound(format!(
                "window handle {hwnd} is no longer valid"
            )));
        }
        Ok(handle)
    }

    /// Least-privilege foreground focus.
    ///
    /// Intentionally does **not** call `AllowSetForegroundWindow(ASFW_ANY)` so
    /// unrelated background processes never gain global foreground-stealing
    /// privileges. Restores minimized windows, temporarily attaches input to
    /// the current foreground thread (always detached via RAII), and falls back
    /// to a brief topmost/notopmost pulse only if Windows still denies focus.
    pub fn focus_window_by_hwnd(hwnd: isize) -> Result<(), DesktopError> {
        let target = as_valid_hwnd(hwnd)?;
        unsafe {
            if IsIconic(target).as_bool() {
                let _ = ShowWindow(target, SW_RESTORE);
            }
            if GetForegroundWindow() == target {
                return Ok(());
            }

            let fg = GetForegroundWindow();
            let _attach_fg = if !fg.0.is_null() {
                ThreadAttachGuard::attach(fg)
            } else {
                None
            };
            let _attach_target = ThreadAttachGuard::attach(target);

            let _ = BringWindowToTop(target);
            let _ = SetForegroundWindow(target);
            if GetForegroundWindow() == target {
                return Ok(());
            }

            // Brief z-order pulse fallback without granting ASFW_ANY.
            let flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW;
            let _ = SetWindowPos(target, HWND_TOPMOST, 0, 0, 0, 0, flags);
            let _ = SetWindowPos(target, HWND_NOTOPMOST, 0, 0, 0, 0, flags);
            let _ = BringWindowToTop(target);
            let _ = SetForegroundWindow(target);
            if GetForegroundWindow() == target {
                Ok(())
            } else {
                Err(DesktopError::Win32(format!(
                    "failed to focus window handle {hwnd}"
                )))
            }
        }
    }

    pub fn manage_window_hwnd(hwnd: isize, action: WindowAction) -> Result<(), DesktopError> {
        let target = as_valid_hwnd(hwnd)?;
        unsafe {
            match action {
                WindowAction::Minimize => {
                    let _ = ShowWindow(target, SW_MINIMIZE);
                }
                WindowAction::Maximize => {
                    let _ = ShowWindow(target, SW_MAXIMIZE);
                }
                WindowAction::Restore => {
                    let _ = ShowWindow(target, SW_RESTORE);
                }
                WindowAction::Close => {
                    PostMessageW(target, WM_CLOSE, WPARAM(0), LPARAM(0)).map_err(|err| {
                        DesktopError::Win32(format!("PostMessageW(WM_CLOSE) failed: {err}"))
                    })?;
                }
            }
        }
        Ok(())
    }
}

#[cfg(not(windows))]
use crate::stub::window as platform;

/// Brings `hwnd` to the foreground using least-privilege Win32 calls.
///
/// Explicitly avoids `AllowSetForegroundWindow(ASFW_ANY)`.
pub fn focus_window_by_hwnd(hwnd: isize) -> Result<(), DesktopError> {
    platform::focus_window_by_hwnd(hwnd)
}

/// Applies a window lifecycle action (`Minimize`, `Maximize`, `Restore`, or polite `WM_CLOSE`).
pub fn manage_window_hwnd(hwnd: isize, action: WindowAction) -> Result<(), DesktopError> {
    platform::manage_window_hwnd(hwnd, action)
}

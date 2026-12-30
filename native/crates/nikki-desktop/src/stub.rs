//! Non-Windows stubs returning [`DesktopError::NotSupported`].

#![cfg_attr(windows, allow(dead_code))]

pub mod input {
    use crate::error::DesktopError;
    use crate::tracker::MouseButton;

    pub fn type_unicode_text(_text: &str) -> Result<(), DesktopError> {
        Err(DesktopError::NotSupported(
            "unicode keyboard injection requires Windows",
        ))
    }

    pub fn send_vk_with_tracker(
        _vk: u16,
        _extended: bool,
        _key_up: bool,
    ) -> Result<(), DesktopError> {
        Err(DesktopError::NotSupported(
            "virtual-key injection requires Windows",
        ))
    }

    pub fn send_mouse_button_with_tracker(
        _button: MouseButton,
        _down: bool,
    ) -> Result<(), DesktopError> {
        Err(DesktopError::NotSupported(
            "mouse button injection requires Windows",
        ))
    }

    pub fn release_raw_key(_vk: u16, _extended: bool) {}

    pub fn release_raw_button(_button: MouseButton) {}
}

pub mod window {
    use crate::error::DesktopError;
    use crate::window::{WinEventFilter, WinEventWaitOutcome, WindowAction};
    use std::sync::atomic::AtomicBool;
    use std::time::Duration;

    pub fn focus_window_by_hwnd(_hwnd: isize) -> Result<(), DesktopError> {
        Err(DesktopError::NotSupported(
            "window focus requires Windows",
        ))
    }

    pub fn manage_window_hwnd(_hwnd: isize, _action: WindowAction) -> Result<(), DesktopError> {
        Err(DesktopError::NotSupported(
            "window management requires Windows",
        ))
    }

    pub struct WinEventWaiter;

    impl WinEventWaiter {
        pub fn start(_filter: WinEventFilter) -> Result<Self, DesktopError> {
            Err(DesktopError::NotSupported(
                "WinEvent hooks require Windows",
            ))
        }

        pub fn wait_event(
            &self,
            _timeout: Duration,
            _cancelled: &AtomicBool,
        ) -> WinEventWaitOutcome {
            WinEventWaitOutcome::Disconnected
        }
    }
}

pub mod clipboard {
    use crate::clipboard::ClipboardContent;
    use crate::error::DesktopError;

    pub fn clipboard_read(_max_chars: usize) -> Result<ClipboardContent, DesktopError> {
        Err(DesktopError::NotSupported("clipboard requires Windows"))
    }

    pub fn clipboard_write_text(_text: &str) -> Result<(), DesktopError> {
        Err(DesktopError::NotSupported("clipboard requires Windows"))
    }

    pub fn clipboard_sequence_number() -> u32 {
        0
    }

    pub fn clipboard_owner_root_hwnd() -> Option<isize> {
        None
    }
}

pub mod apps {
    use crate::apps::InstalledApp;
    use crate::error::DesktopError;

    pub fn discover_apps() -> Vec<InstalledApp> {
        Vec::new()
    }

    pub fn launch_verified_file(_path: &str) -> Result<(), DesktopError> {
        Err(DesktopError::NotSupported(
            "application launching requires Windows",
        ))
    }

    pub fn launch_registered_aumid(_aumid: &str) -> Result<(), DesktopError> {
        Err(DesktopError::NotSupported(
            "application activation requires Windows",
        ))
    }
}

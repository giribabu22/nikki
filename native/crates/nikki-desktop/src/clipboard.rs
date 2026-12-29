//! Direct Win32 `CF_UNICODETEXT` clipboard with RAII guards (zero `arboard` dependency).

use crate::error::DesktopError;
use serde::{Deserialize, Serialize};

/// Default maximum number of Unicode scalar values exposed by [`clipboard_read`].
pub const DEFAULT_MAX_CLIPBOARD_CHARS: usize = 4_000;
/// Hard ceiling on clipboard read/write size to prevent accidental huge allocations.
pub const HARD_MAX_CLIPBOARD_CHARS: usize = 1_000_000;

/// Strict text-only representation of clipboard contents.
///
/// Image, file-list, and binary formats are intentionally never decoded or leaked.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub enum ClipboardContent {
    Text(String),
    NonText,
    Empty,
}

/// Validates clipboard write input against NUL bytes and `max_chars`.
pub fn validate_clipboard_write_text(text: &str, max_chars: usize) -> Result<(), DesktopError> {
    let cap = max_chars.min(HARD_MAX_CLIPBOARD_CHARS);
    if text.contains('\0') {
        return Err(DesktopError::InvalidArgs(
            "clipboard text must not contain NUL characters".into(),
        ));
    }
    let count = text.chars().count();
    if count > cap {
        return Err(DesktopError::InvalidArgs(format!(
            "clipboard text length {count} exceeds limit {cap}"
        )));
    }
    Ok(())
}

/// Encodes `text` as a NUL-terminated UTF-16 buffer for `CF_UNICODETEXT`.
pub fn encode_utf16_nul_terminated(text: &str) -> Result<Vec<u16>, DesktopError> {
    validate_clipboard_write_text(text, HARD_MAX_CLIPBOARD_CHARS)?;
    let mut wide: Vec<u16> = text.encode_utf16().collect();
    wide.push(0);
    Ok(wide)
}

/// Decodes a `CF_UNICODETEXT` UTF-16 slice up to the first NUL and caps to `max_chars`.
pub fn decode_utf16_clipboard_slice(units: &[u16], max_chars: usize) -> ClipboardContent {
    let cap = max_chars.min(HARD_MAX_CLIPBOARD_CHARS);
    let end = units.iter().position(|&u| u == 0).unwrap_or(units.len());
    if end == 0 {
        return ClipboardContent::Empty;
    }
    let decoded = String::from_utf16_lossy(&units[..end]);
    if decoded.is_empty() {
        return ClipboardContent::Empty;
    }
    let capped: String = decoded.chars().take(cap).collect();
    ClipboardContent::Text(capped)
}

#[cfg(windows)]
mod platform {
    use super::{
        decode_utf16_clipboard_slice, encode_utf16_nul_terminated, ClipboardContent,
        HARD_MAX_CLIPBOARD_CHARS,
    };
    use crate::error::DesktopError;
    use std::ptr::copy_nonoverlapping;
    use std::thread;
    use std::time::Duration;
    use windows::Win32::Foundation::{GlobalFree, HANDLE, HGLOBAL, HWND};
    use windows::Win32::System::DataExchange::{
        CloseClipboard, EmptyClipboard, EnumClipboardFormats, GetClipboardData, GetClipboardOwner,
        GetClipboardSequenceNumber, IsClipboardFormatAvailable, OpenClipboard, SetClipboardData,
    };
    use windows::Win32::System::Memory::{
        GlobalAlloc, GlobalLock, GlobalSize, GlobalUnlock, GMEM_MOVEABLE,
    };
    use windows::Win32::UI::WindowsAndMessaging::{GetAncestor, GA_ROOT};

    const CF_UNICODETEXT: u32 = 13;

    struct ClipboardGuard;

    impl Drop for ClipboardGuard {
        fn drop(&mut self) {
            unsafe {
                let _ = CloseClipboard();
            }
        }
    }

    struct GlobalLockGuard {
        handle: HGLOBAL,
    }

    impl Drop for GlobalLockGuard {
        fn drop(&mut self) {
            unsafe {
                let _ = GlobalUnlock(self.handle);
            }
        }
    }

    fn open_clipboard_with_retry() -> Result<ClipboardGuard, DesktopError> {
        let mut last_err = None;
        for attempt in 0..5 {
            match unsafe { OpenClipboard(HWND::default()) } {
                Ok(()) => return Ok(ClipboardGuard),
                Err(err) => {
                    last_err = Some(err);
                    if attempt < 4 {
                        thread::sleep(Duration::from_millis(10));
                    }
                }
            }
        }
        Err(DesktopError::Clipboard(format!(
            "OpenClipboard failed: {}",
            last_err
                .map(|e| e.to_string())
                .unwrap_or_else(|| "clipboard busy".into())
        )))
    }

    pub fn clipboard_read(max_chars: usize) -> Result<ClipboardContent, DesktopError> {
        let cap = max_chars.min(HARD_MAX_CLIPBOARD_CHARS);
        let _guard = open_clipboard_with_retry()?;

        if unsafe { IsClipboardFormatAvailable(CF_UNICODETEXT) }.is_err() {
            let first_format = unsafe { EnumClipboardFormats(0) };
            return Ok(if first_format == 0 {
                ClipboardContent::Empty
            } else {
                ClipboardContent::NonText
            });
        }

        let handle = unsafe { GetClipboardData(CF_UNICODETEXT) }
            .map_err(|err| DesktopError::Clipboard(format!("GetClipboardData failed: {err}")))?;
        let hglobal = HGLOBAL(handle.0);
        let byte_size = unsafe { GlobalSize(hglobal) };
        if byte_size < 2 {
            return Ok(ClipboardContent::Empty);
        }

        let ptr = unsafe { GlobalLock(hglobal) };
        if ptr.is_null() {
            return Err(DesktopError::Clipboard("GlobalLock returned null".into()));
        }
        let _lock_guard = GlobalLockGuard { handle: hglobal };

        let unit_count = byte_size / 2;
        let units = unsafe { std::slice::from_raw_parts(ptr as *const u16, unit_count) };
        Ok(decode_utf16_clipboard_slice(units, cap))
    }

    pub fn clipboard_write_text(text: &str) -> Result<(), DesktopError> {
        let wide = encode_utf16_nul_terminated(text)?;
        let byte_len = wide.len() * std::mem::size_of::<u16>();

        let _guard = open_clipboard_with_retry()?;
        unsafe { EmptyClipboard() }
            .map_err(|err| DesktopError::Clipboard(format!("EmptyClipboard failed: {err}")))?;

        let hglobal = unsafe { GlobalAlloc(GMEM_MOVEABLE, byte_len) }
            .map_err(|err| DesktopError::Clipboard(format!("GlobalAlloc failed: {err}")))?;

        let ptr = unsafe { GlobalLock(hglobal) };
        if ptr.is_null() {
            unsafe {
                let _ = GlobalFree(hglobal);
            }
            return Err(DesktopError::Clipboard("GlobalLock returned null".into()));
        }

        unsafe {
            copy_nonoverlapping(wide.as_ptr(), ptr as *mut u16, wide.len());
            let _ = GlobalUnlock(hglobal);
        }

        // On success, the OS takes ownership of `hglobal` and we must NOT call GlobalFree.
        if let Err(err) = unsafe { SetClipboardData(CF_UNICODETEXT, HANDLE(hglobal.0)) } {
            unsafe {
                let _ = GlobalFree(hglobal);
            }
            return Err(DesktopError::Clipboard(format!(
                "SetClipboardData failed: {err}"
            )));
        }
        Ok(())
    }

    pub fn clipboard_sequence_number() -> u32 {
        unsafe { GetClipboardSequenceNumber() }
    }

    pub fn clipboard_owner_root_hwnd() -> Option<isize> {
        unsafe {
            let owner = GetClipboardOwner().ok()?;
            if owner.0.is_null() {
                return None;
            }
            let root = GetAncestor(owner, GA_ROOT);
            let value = root.0 as isize;
            if value > 0 { Some(value) } else { None }
        }
    }
}

#[cfg(not(windows))]
use crate::stub::clipboard as platform;

/// Reads clipboard Unicode text, capped to `max_chars` (and [`HARD_MAX_CLIPBOARD_CHARS`]).
///
/// Returns [`ClipboardContent::NonText`] when the clipboard holds only non-text formats.
pub fn clipboard_read(max_chars: usize) -> Result<ClipboardContent, DesktopError> {
    platform::clipboard_read(max_chars)
}

/// Writes UTF-16 text (`CF_UNICODETEXT`) to the clipboard.
pub fn clipboard_write_text(text: &str) -> Result<(), DesktopError> {
    platform::clipboard_write_text(text)
}

/// Returns the Win32 clipboard sequence number (0 on non-Windows).
pub fn clipboard_sequence_number() -> u32 {
    platform::clipboard_sequence_number()
}

/// Returns the root window handle currently owning the clipboard, if any.
pub fn clipboard_owner_root_hwnd() -> Option<isize> {
    platform::clipboard_owner_root_hwnd()
}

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

/// Hard cap on number of file paths allowed in clipboard `CF_HDROP` read/write.
pub const MAX_CLIPBOARD_FILES: usize = 64;
/// Hard cap on raw `CF_DIB` image bytes allowed in clipboard read/write (16 MiB).
pub const MAX_CLIPBOARD_IMAGE_BYTES: usize = 16 * 1024 * 1024;
const BLOCKED_CLIPBOARD_EXTS: &[&str] = &[
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".dll", ".scr", ".sys",
];
const PROTECTED_CLIPBOARD_PARTS: &[&str] = &[
    "windows\\", "system32\\", "program files\\", ".ssh\\", ".git\\", "appdata\\",
];

/// Summary of formats present on the clipboard without exposing raw payloads.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct ClipboardFormatSummary {
    pub has_text: bool,
    pub has_image: bool,
    pub has_files: bool,
    pub formats: Vec<u32>,
}

/// Validates file paths for guarded `CF_HDROP` clipboard transfer.
pub fn validate_clipboard_file_paths(paths: &[String], max_files: usize) -> Result<(), DesktopError> {
    let cap = max_files.min(MAX_CLIPBOARD_FILES);
    if paths.is_empty() {
        return Err(DesktopError::InvalidArgs("file clipboard list must not be empty".into()));
    }
    if paths.len() > cap {
        return Err(DesktopError::InvalidArgs(format!(
            "file clipboard count {} exceeds limit {cap}",
            paths.len()
        )));
    }
    for raw in paths {
        let trimmed = raw.trim();
        if trimmed.is_empty() || trimmed.len() > 260 || raw.contains('\0') {
            return Err(DesktopError::InvalidArgs("invalid clipboard file path".into()));
        }
        if trimmed.starts_with(r"\\") || trimmed.starts_with("//") {
            return Err(DesktopError::InvalidArgs(
                "UNC/device paths are blocked for file clipboard".into(),
            ));
        }
        let lower = trimmed.to_ascii_lowercase().replace('/', "\\");
        if PROTECTED_CLIPBOARD_PARTS.iter().any(|p| lower.contains(p)) {
            return Err(DesktopError::InvalidArgs(
                "protected system/config paths are blocked for file clipboard".into(),
            ));
        }
        if BLOCKED_CLIPBOARD_EXTS.iter().any(|ext| lower.ends_with(ext)) {
            return Err(DesktopError::InvalidArgs(
                "executable/script files are blocked for file clipboard".into(),
            ));
        }
    }
    Ok(())
}

/// Encodes validated file paths into a double-NUL-terminated UTF-16 `DROPFILES` path list.
pub fn encode_hdrop_utf16_buffer(paths: &[String]) -> Result<Vec<u16>, DesktopError> {
    validate_clipboard_file_paths(paths, MAX_CLIPBOARD_FILES)?;
    let mut wide = Vec::new();
    for p in paths {
        wide.extend(p.trim().encode_utf16());
        wide.push(0);
    }
    wide.push(0);
    Ok(wide)
}

/// Parses a double-NUL-terminated UTF-16 `DROPFILES` slice into bounded file paths.
pub fn parse_hdrop_utf16_slice(units: &[u16], max_files: usize) -> Vec<String> {
    let cap = max_files.min(MAX_CLIPBOARD_FILES);
    let mut out = Vec::new();
    let mut start = 0usize;
    while start < units.len() && out.len() < cap {
        let Some(rel_end) = units[start..].iter().position(|&u| u == 0) else {
            break;
        };
        if rel_end == 0 {
            break;
        }
        let path = String::from_utf16_lossy(&units[start..start + rel_end]);
        if !path.is_empty() {
            out.push(path);
        }
        start += rel_end + 1;
    }
    out
}

/// Validates a bounded Win32 `CF_DIB` (`BITMAPINFOHEADER` + pixels) byte buffer.
pub fn validate_dib_image_bytes(data: &[u8], max_bytes: usize) -> Result<(i32, i32), DesktopError> {
    let cap = max_bytes.min(MAX_CLIPBOARD_IMAGE_BYTES);
    if data.len() < 40 {
        return Err(DesktopError::InvalidArgs("CF_DIB buffer smaller than BITMAPINFOHEADER (40 bytes)".into()));
    }
    if data.len() > cap {
        return Err(DesktopError::InvalidArgs(format!(
            "CF_DIB buffer size {} exceeds limit {cap}",
            data.len()
        )));
    }
    let header_size = u32::from_le_bytes([data[0], data[1], data[2], data[3]]);
    let width = i32::from_le_bytes([data[4], data[5], data[6], data[7]]);
    let height = i32::from_le_bytes([data[8], data[9], data[10], data[11]]);
    if header_size < 40 || width <= 0 || height == 0 || height == i32::MIN {
        return Err(DesktopError::InvalidArgs("invalid BITMAPINFOHEADER dimensions".into()));
    }
    if i64::from(width) * i64::from(height.unsigned_abs()) > 16_777_216 {
        return Err(DesktopError::InvalidArgs("CF_DIB image dimensions exceed safe ceiling".into()));
    }
    Ok((width, height.abs()))
}

#[cfg(windows)]
fn open_clipboard_raii() -> Result<impl Drop, DesktopError> {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::System::DataExchange::{CloseClipboard, OpenClipboard};

    struct Guard;
    impl Drop for Guard {
        fn drop(&mut self) {
            unsafe {
                let _ = CloseClipboard();
            }
        }
    }
    let mut last_err = None;
    for attempt in 0..5 {
        match unsafe { OpenClipboard(HWND::default()) } {
            Ok(()) => return Ok(Guard),
            Err(err) => {
                last_err = Some(err);
                if attempt < 4 {
                    std::thread::sleep(std::time::Duration::from_millis(10));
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

/// Returns clipboard format availability flags without decoding sensitive payloads.
pub fn clipboard_format_summary() -> Result<ClipboardFormatSummary, DesktopError> {
    #[cfg(windows)]
    unsafe {
        use windows::Win32::System::DataExchange::EnumClipboardFormats;

        const CF_DIB: u32 = 8;
        const CF_UNICODETEXT: u32 = 13;
        const CF_HDROP: u32 = 15;
        const CF_DIBV5: u32 = 17;
        let _guard = open_clipboard_raii()?;
        let mut summary = ClipboardFormatSummary::default();
        let mut fmt = EnumClipboardFormats(0);
        let mut count = 0usize;
        while fmt != 0 && count < 64 {
            summary.formats.push(fmt);
            if fmt == CF_UNICODETEXT {
                summary.has_text = true;
            } else if fmt == CF_DIB || fmt == CF_DIBV5 {
                summary.has_image = true;
            } else if fmt == CF_HDROP {
                summary.has_files = true;
            }
            fmt = EnumClipboardFormats(fmt);
            count += 1;
        }
        Ok(summary)
    }
    #[cfg(not(windows))]
    {
        Err(DesktopError::NotSupported("clipboard requires Windows"))
    }
}

/// Reads bounded file paths from clipboard `CF_HDROP` format (Windows only).
pub fn clipboard_read_files(max_files: usize) -> Result<Vec<String>, DesktopError> {
    #[cfg(windows)]
    unsafe {
        use windows::Win32::Foundation::HGLOBAL;
        use windows::Win32::System::DataExchange::{GetClipboardData, IsClipboardFormatAvailable};
        use windows::Win32::System::Memory::{GlobalLock, GlobalSize, GlobalUnlock};

        const CF_HDROP: u32 = 15;
        let _guard = open_clipboard_raii()?;
        if IsClipboardFormatAvailable(CF_HDROP).is_err() {
            return Ok(Vec::new());
        }
        let handle = GetClipboardData(CF_HDROP)
            .map_err(|e| DesktopError::Clipboard(format!("GetClipboardData(CF_HDROP) failed: {e}")))?;
        let hglobal = HGLOBAL(handle.0);
        let byte_size = GlobalSize(hglobal);
        if byte_size < 22 {
            return Ok(Vec::new());
        }
        let ptr = GlobalLock(hglobal);
        if ptr.is_null() {
            return Err(DesktopError::Clipboard("GlobalLock returned null".into()));
        }
        struct UnlockGuard(HGLOBAL);
        impl Drop for UnlockGuard {
            fn drop(&mut self) {
                unsafe {
                    let _ = GlobalUnlock(self.0);
                }
            }
        }
        let _unlock = UnlockGuard(hglobal);
        let raw = std::slice::from_raw_parts(ptr as *const u8, byte_size);
        let p_files = u32::from_le_bytes([raw[0], raw[1], raw[2], raw[3]]) as usize;
        let is_wide = u32::from_le_bytes([raw[16], raw[17], raw[18], raw[19]]) != 0;
        let out = if is_wide && p_files < raw.len() {
            let tail = &raw[p_files..];
            let units: Vec<u16> = tail
                .chunks_exact(2)
                .map(|c| u16::from_le_bytes([c[0], c[1]]))
                .collect();
            parse_hdrop_utf16_slice(&units, max_files)
        } else {
            Vec::new()
        };
        Ok(out)
    }
    #[cfg(not(windows))]
    {
        let _ = max_files;
        Err(DesktopError::NotSupported("file clipboard requires Windows"))
    }
}

/// Writes validated non-executable file paths to clipboard `CF_HDROP` format (Windows only).
pub fn clipboard_write_files(paths: &[String]) -> Result<(), DesktopError> {
    let wide = encode_hdrop_utf16_buffer(paths)?;
    #[cfg(windows)]
    unsafe {
        use std::ptr::copy_nonoverlapping;
        use windows::Win32::Foundation::{GlobalFree, HANDLE};
        use windows::Win32::System::DataExchange::{EmptyClipboard, SetClipboardData};
        use windows::Win32::System::Memory::{GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE};

        const CF_HDROP: u32 = 15;
        let header_len = 20usize;
        let total = header_len + wide.len() * 2;
        let _guard = open_clipboard_raii()?;
        EmptyClipboard().map_err(|e| DesktopError::Clipboard(format!("EmptyClipboard failed: {e}")))?;
        let hglobal = GlobalAlloc(GMEM_MOVEABLE, total)
            .map_err(|e| DesktopError::Clipboard(format!("GlobalAlloc failed: {e}")))?;
        let ptr = GlobalLock(hglobal);
        if ptr.is_null() {
            let _ = GlobalFree(hglobal);
            return Err(DesktopError::Clipboard("GlobalLock returned null".into()));
        }
        let buf = std::slice::from_raw_parts_mut(ptr as *mut u8, total);
        buf[..header_len].fill(0);
        buf[0..4].copy_from_slice(&(header_len as u32).to_le_bytes()); // pFiles
        buf[16..20].copy_from_slice(&1u32.to_le_bytes()); // fWide = TRUE
        copy_nonoverlapping(wide.as_ptr() as *const u8, buf[header_len..].as_mut_ptr(), wide.len() * 2);
        let _ = GlobalUnlock(hglobal);
        if let Err(err) = SetClipboardData(CF_HDROP, HANDLE(hglobal.0)) {
            let _ = GlobalFree(hglobal);
            return Err(DesktopError::Clipboard(format!("SetClipboardData(CF_HDROP) failed: {err}")));
        }
        Ok(())
    }
    #[cfg(not(windows))]
    {
        let _ = wide;
        Err(DesktopError::NotSupported("file clipboard requires Windows"))
    }
}

/// Reads bounded `CF_DIB` image bytes from the clipboard (Windows only).
pub fn clipboard_read_image_dib(max_bytes: usize) -> Result<Option<Vec<u8>>, DesktopError> {
    let cap = max_bytes.min(MAX_CLIPBOARD_IMAGE_BYTES);
    #[cfg(windows)]
    unsafe {
        use windows::Win32::Foundation::HGLOBAL;
        use windows::Win32::System::DataExchange::{GetClipboardData, IsClipboardFormatAvailable};
        use windows::Win32::System::Memory::{GlobalLock, GlobalSize, GlobalUnlock};

        const CF_DIB: u32 = 8;
        let _guard = open_clipboard_raii()?;
        if IsClipboardFormatAvailable(CF_DIB).is_err() {
            return Ok(None);
        }
        let handle = GetClipboardData(CF_DIB)
            .map_err(|e| DesktopError::Clipboard(format!("GetClipboardData(CF_DIB) failed: {e}")))?;
        let hglobal = HGLOBAL(handle.0);
        let byte_size = GlobalSize(hglobal);
        if byte_size < 40 || byte_size > cap {
            return Err(DesktopError::InvalidArgs(format!("CF_DIB size {byte_size} out of bounds")));
        }
        let ptr = GlobalLock(hglobal);
        if ptr.is_null() {
            return Err(DesktopError::Clipboard("GlobalLock returned null".into()));
        }
        struct UnlockGuard(HGLOBAL);
        impl Drop for UnlockGuard {
            fn drop(&mut self) {
                unsafe {
                    let _ = GlobalUnlock(self.0);
                }
            }
        }
        let _unlock = UnlockGuard(hglobal);
        let data = std::slice::from_raw_parts(ptr as *const u8, byte_size).to_vec();
        validate_dib_image_bytes(&data, cap)?;
        Ok(Some(data))
    }
    #[cfg(not(windows))]
    {
        let _ = cap;
        Err(DesktopError::NotSupported("image clipboard requires Windows"))
    }
}

/// Writes validated `CF_DIB` image bytes to the clipboard (Windows only).
pub fn clipboard_write_image_dib(data: &[u8]) -> Result<(), DesktopError> {
    validate_dib_image_bytes(data, MAX_CLIPBOARD_IMAGE_BYTES)?;
    #[cfg(windows)]
    unsafe {
        use std::ptr::copy_nonoverlapping;
        use windows::Win32::Foundation::{GlobalFree, HANDLE};
        use windows::Win32::System::DataExchange::{EmptyClipboard, SetClipboardData};
        use windows::Win32::System::Memory::{GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE};

        const CF_DIB: u32 = 8;
        let _guard = open_clipboard_raii()?;
        EmptyClipboard().map_err(|e| DesktopError::Clipboard(format!("EmptyClipboard failed: {e}")))?;
        let hglobal = GlobalAlloc(GMEM_MOVEABLE, data.len())
            .map_err(|e| DesktopError::Clipboard(format!("GlobalAlloc failed: {e}")))?;
        let ptr = GlobalLock(hglobal);
        if ptr.is_null() {
            let _ = GlobalFree(hglobal);
            return Err(DesktopError::Clipboard("GlobalLock returned null".into()));
        }
        copy_nonoverlapping(data.as_ptr(), ptr as *mut u8, data.len());
        let _ = GlobalUnlock(hglobal);
        if let Err(err) = SetClipboardData(CF_DIB, HANDLE(hglobal.0)) {
            let _ = GlobalFree(hglobal);
            return Err(DesktopError::Clipboard(format!("SetClipboardData(CF_DIB) failed: {err}")));
        }
        Ok(())
    }
    #[cfg(not(windows))]
    {
        Err(DesktopError::NotSupported("image clipboard requires Windows"))
    }
}

#[cfg(test)]
mod phase5d_clipboard_tests {
    use super::*;

    #[test]
    fn file_clipboard_blocks_executables_unc_and_system_paths() {
        assert!(validate_clipboard_file_paths(&[], MAX_CLIPBOARD_FILES).is_err());
        assert!(validate_clipboard_file_paths(&[r"C:\Users\me\run.exe".into()], MAX_CLIPBOARD_FILES).is_err());
        assert!(validate_clipboard_file_paths(&[r"\\server\share\a.txt".into()], MAX_CLIPBOARD_FILES).is_err());
        assert!(validate_clipboard_file_paths(&[r"C:\Windows\System32\a.txt".into()], MAX_CLIPBOARD_FILES).is_err());
        assert!(validate_clipboard_file_paths(&[r"C:\Users\me\.ssh\id_rsa".into()], MAX_CLIPBOARD_FILES).is_err());
        let ok = vec![r"C:\Users\me\report.xlsx".to_string(), r"C:\Users\me\notes.txt".to_string()];
        let encoded = encode_hdrop_utf16_buffer(&ok).unwrap();
        assert_eq!(parse_hdrop_utf16_slice(&encoded, MAX_CLIPBOARD_FILES), ok);
    }

    #[test]
    fn dib_validation_checks_header_and_dimensions() {
        assert!(validate_dib_image_bytes(&[0u8; 16], MAX_CLIPBOARD_IMAGE_BYTES).is_err());
        let mut buf = vec![0u8; 44];
        buf[0..4].copy_from_slice(&40u32.to_le_bytes());
        buf[4..8].copy_from_slice(&16i32.to_le_bytes());
        buf[8..12].copy_from_slice(&(-16i32).to_le_bytes());
        assert_eq!(validate_dib_image_bytes(&buf, MAX_CLIPBOARD_IMAGE_BYTES).unwrap(), (16, 16));
        buf[4..8].copy_from_slice(&0i32.to_le_bytes());
        assert!(validate_dib_image_bytes(&buf, MAX_CLIPBOARD_IMAGE_BYTES).is_err());
    }
}

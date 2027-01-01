//! Surrogate-aware Unicode typing and tracker-integrated Win32 input dispatch.

use crate::error::DesktopError;
use crate::tracker::MouseButton;

/// Virtual-key code for Enter / Return (`VK_RETURN`).
pub const VK_RETURN: u16 = 0x0D;
/// Virtual-key code for Tab (`VK_TAB`).
pub const VK_TAB: u16 = 0x09;

/// A single logical keystroke encoded from text.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UnicodeKeyEvent {
    /// Dispatched as a virtual-key press/release (`\n` -> `VK_RETURN`, `\t` -> `VK_TAB`).
    VirtualKey { vk: u16, extended: bool },
    /// Dispatched as a `KEYEVENTF_UNICODE` UTF-16 code unit (BMP char or surrogate pair half).
    UnicodeUnit(u16),
}

/// Encodes `text` into surrogate-aware UTF-16 key events.
///
/// - Rejects interior NUL (`'\0'`).
/// - Maps `\r\n`, standalone `\r`, and `\n` to `VK_RETURN`.
/// - Maps `\t` to `VK_TAB`.
/// - Encodes astral-plane characters (e.g., emoji) as two UTF-16 surrogate units.
pub fn encode_unicode_text_events(text: &str) -> Result<Vec<UnicodeKeyEvent>, DesktopError> {
    if text.contains('\0') {
        return Err(DesktopError::InvalidArgs(
            "text must not contain NUL characters".into(),
        ));
    }
    let mut events = Vec::with_capacity(text.len());
    let mut chars = text.chars().peekable();
    let mut utf16_buf = [0u16; 2];

    while let Some(ch) = chars.next() {
        match ch {
            '\r' => {
                if chars.peek() == Some(&'\n') {
                    chars.next();
                }
                events.push(UnicodeKeyEvent::VirtualKey {
                    vk: VK_RETURN,
                    extended: false,
                });
            }
            '\n' => events.push(UnicodeKeyEvent::VirtualKey {
                vk: VK_RETURN,
                extended: false,
            }),
            '\t' => events.push(UnicodeKeyEvent::VirtualKey {
                vk: VK_TAB,
                extended: false,
            }),
            other => {
                let encoded = other.encode_utf16(&mut utf16_buf);
                for &unit in encoded.iter() {
                    events.push(UnicodeKeyEvent::UnicodeUnit(unit));
                }
            }
        }
    }
    Ok(events)
}

/// Returns `true` when `text` contains IME-composed scripts, combining marks, or ZWJ
/// emoji sequences where clipboard paste preserves grapheme integrity better than raw
/// `KEYEVENTF_UNICODE` keystrokes.
pub fn needs_ime_paste(text: &str) -> bool {
    text.chars().any(|ch| {
        let cp = ch as u32;
        cp == 0x200D // Zero-width joiner (compound emoji)
            || cp == 0xFE0F // Emoji variation selector
            || (0x0300..=0x036F).contains(&cp) // Combining diacritical marks
            || (0x0590..=0x06FF).contains(&cp) // Hebrew & Arabic
            || (0x0900..=0x0D7F).contains(&cp) // Indic scripts (Devanagari, Tamil, Telugu, etc.)
            || (0x0E00..=0x0E7F).contains(&cp) // Thai
            || (0x1100..=0x11FF).contains(&cp) // Hangul Jamo
            || (0x3040..=0x30FF).contains(&cp) // Hiragana & Katakana
            || (0x4E00..=0x9FFF).contains(&cp) // CJK Unified Ideographs
            || (0xAC00..=0xD7AF).contains(&cp) // Hangul Syllables
    })
}

#[cfg(windows)]
mod platform {
    use super::{encode_unicode_text_events, UnicodeKeyEvent};
    use crate::error::DesktopError;
    use crate::tracker::{is_extended_vk, track_button_down, track_button_up, track_key_down, track_key_up, MouseButton};
    use std::mem::size_of;
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE, KEYBDINPUT, KEYEVENTF_EXTENDEDKEY,
        KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP,
        MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP,
        MOUSEINPUT, VIRTUAL_KEY,
    };

    fn build_vk_input(vk: u16, extended: bool, key_up: bool) -> INPUT {
        let mut flags = windows::Win32::UI::Input::KeyboardAndMouse::KEYBD_EVENT_FLAGS(0);
        if extended || is_extended_vk(vk) {
            flags |= KEYEVENTF_EXTENDEDKEY;
        }
        if key_up {
            flags |= KEYEVENTF_KEYUP;
        }
        INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: VIRTUAL_KEY(vk),
                    wScan: 0,
                    dwFlags: flags,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        }
    }

    fn build_unicode_input(unit: u16, key_up: bool) -> INPUT {
        let mut flags = KEYEVENTF_UNICODE;
        if key_up {
            flags |= KEYEVENTF_KEYUP;
        }
        INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: VIRTUAL_KEY(0),
                    wScan: unit,
                    dwFlags: flags,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        }
    }

    fn build_button_input(button: MouseButton, down: bool) -> INPUT {
        let flags = match (button, down) {
            (MouseButton::Left, true) => MOUSEEVENTF_LEFTDOWN,
            (MouseButton::Left, false) => MOUSEEVENTF_LEFTUP,
            (MouseButton::Middle, true) => MOUSEEVENTF_MIDDLEDOWN,
            (MouseButton::Middle, false) => MOUSEEVENTF_MIDDLEUP,
            (MouseButton::Right, true) => MOUSEEVENTF_RIGHTDOWN,
            (MouseButton::Right, false) => MOUSEEVENTF_RIGHTUP,
        };
        INPUT {
            r#type: INPUT_MOUSE,
            Anonymous: INPUT_0 {
                mi: MOUSEINPUT {
                    dx: 0,
                    dy: 0,
                    mouseData: 0,
                    dwFlags: flags,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        }
    }

    fn send_inputs(inputs: &[INPUT]) -> Result<(), DesktopError> {
        if inputs.is_empty() {
            return Ok(());
        }
        let sent = unsafe { SendInput(inputs, size_of::<INPUT>() as i32) };
        if sent == 0 {
            return Err(DesktopError::UipiBlocked(
                "SendInput returned 0; input may be blocked by UIPI or a locked desktop.".into(),
            ));
        }
        if sent as usize != inputs.len() {
            return Err(DesktopError::Win32(format!(
                "SendInput dispatched {sent}/{} events",
                inputs.len()
            )));
        }
        Ok(())
    }

    pub fn type_unicode_text(text: &str) -> Result<(), DesktopError> {
        let events = encode_unicode_text_events(text)?;
        let mut idx = 0usize;
        while idx < events.len() {
            match events[idx] {
                UnicodeKeyEvent::VirtualKey { vk, extended } => {
                    send_vk_with_tracker(vk, extended, false)?;
                    let up_res = send_vk_with_tracker(vk, extended, true);
                    up_res?;
                    idx += 1;
                }
                UnicodeKeyEvent::UnicodeUnit(unit) => {
                    // Keep UTF-16 surrogate pairs together in one SendInput call.
                    let is_high_surrogate = (0xD800..=0xDBFF).contains(&unit);
                    if is_high_surrogate && idx + 1 < events.len()
                        && let UnicodeKeyEvent::UnicodeUnit(low) = events[idx + 1]
                    {
                        let pair = [
                            build_unicode_input(unit, false),
                            build_unicode_input(low, false),
                            build_unicode_input(unit, true),
                            build_unicode_input(low, true),
                        ];
                        send_inputs(&pair)?;
                        idx += 2;
                        continue;
                    }
                    let single = [
                        build_unicode_input(unit, false),
                        build_unicode_input(unit, true),
                    ];
                    send_inputs(&single)?;
                    idx += 1;
                }
            }
        }
        Ok(())
    }

    pub fn send_vk_with_tracker(vk: u16, extended: bool, key_up: bool) -> Result<(), DesktopError> {
        let effective_ext = extended || is_extended_vk(vk);
        if !key_up {
            track_key_down(vk, effective_ext);
            let input = [build_vk_input(vk, effective_ext, false)];
            if let Err(err) = send_inputs(&input) {
                track_key_up(vk);
                return Err(err);
            }
            Ok(())
        } else {
            let input = [build_vk_input(vk, effective_ext, true)];
            send_inputs(&input)?;
            track_key_up(vk);
            Ok(())
        }
    }

    pub fn send_mouse_button_with_tracker(button: MouseButton, down: bool) -> Result<(), DesktopError> {
        if down {
            track_button_down(button);
            let input = [build_button_input(button, true)];
            if let Err(err) = send_inputs(&input) {
                track_button_up(button);
                return Err(err);
            }
            Ok(())
        } else {
            let input = [build_button_input(button, false)];
            send_inputs(&input)?;
            track_button_up(button);
            Ok(())
        }
    }

    pub fn release_raw_key(vk: u16, extended: bool) {
        let input = [build_vk_input(vk, extended, true)];
        let _ = unsafe { SendInput(&input, size_of::<INPUT>() as i32) };
    }

    pub fn release_raw_button(button: MouseButton) {
        let input = [build_button_input(button, false)];
        let _ = unsafe { SendInput(&input, size_of::<INPUT>() as i32) };
    }
}

#[cfg(not(windows))]
use crate::stub::input as platform;

/// Types `text` using UTF-16 `KEYEVENTF_UNICODE` events (`\n` -> Enter, `\t` -> Tab).
///
/// Returns [`DesktopError::UipiBlocked`] when Windows `SendInput` returns `0`.
pub fn type_unicode_text(text: &str) -> Result<(), DesktopError> {
    platform::type_unicode_text(text)
}

/// Sends a virtual-key down or up event while keeping the global [`crate::InputTracker`] synchronized.
pub fn send_vk_with_tracker(vk: u16, extended: bool, key_up: bool) -> Result<(), DesktopError> {
    platform::send_vk_with_tracker(vk, extended, key_up)
}

/// Sends a mouse button down or up event while keeping the global [`crate::InputTracker`] synchronized.
pub fn send_mouse_button_with_tracker(button: MouseButton, down: bool) -> Result<(), DesktopError> {
    platform::send_mouse_button_with_tracker(button, down)
}

/// Best-effort silent release of a single virtual key (used by [`crate::SystemInputSink`]).
pub fn release_raw_key(vk: u16, extended: bool) {
    platform::release_raw_key(vk, extended);
}

/// Best-effort silent release of a single mouse button (used by [`crate::SystemInputSink`]).
pub fn release_raw_button(button: MouseButton) {
    platform::release_raw_button(button);
}

/// Best-effort silent release of raw keys and mouse buttons.
pub fn release_raw_inputs(keys: &[(u16, bool)], buttons: &[MouseButton]) {
    for &(vk, extended) in keys {
        release_raw_key(vk, extended);
    }
    for &button in buttons {
        release_raw_button(button);
    }
}

#[cfg(test)]
mod ime_tests {
    use super::needs_ime_paste;

    #[test]
    fn needs_ime_paste_detects_complex_scripts_and_skips_ascii() {
        assert!(!needs_ime_paste("Hello, world! 123"));
        assert!(!needs_ime_paste("café"));
        assert!(needs_ime_paste("नमस्ते"));
        assert!(needs_ime_paste("مرحبا"));
        assert!(needs_ime_paste("日本語"));
        assert!(needs_ime_paste("한국어"));
        assert!(needs_ime_paste("สวัสดี"));
        assert!(needs_ime_paste("👨‍👩‍👧‍👦"));
        assert!(needs_ime_paste("a\u{0301}"));
    }
}

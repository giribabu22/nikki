//! Unified global input tracker with LIFO emergency release and RAII guards.
//!
//! Every synthetic key-down and mouse-button-down across `nikki-desktop` and
//! `nikki-ctl` registers here so `held_inputs_count()` and
//! `emergency_release_all_inputs()` cover 100% of synthetic input.

use serde::{Deserialize, Serialize};
use std::sync::Mutex;

/// Mouse buttons tracked by [`InputTracker`].
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MouseButton {
    Left,
    Middle,
    Right,
}

/// A single currently held synthetic input event.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum TrackedInput {
    Key { vk: u16, extended: bool },
    Button { button: MouseButton },
}

/// Returns `true` if a Windows virtual-key code requires `KEYEVENTF_EXTENDEDKEY`.
pub const fn is_extended_vk(vk: u16) -> bool {
    matches!(
        vk,
        // Page Up/Down, End, Home, Arrow keys
        0x21..=0x28
        // PrintScreen, Insert, Delete
        | 0x2C..=0x2E
        // LWin, RWin, Apps
        | 0x5B..=0x5D
        // Numpad Divide
        | 0x6F
        // NumLock
        | 0x90
        // Right Ctrl, Right Alt (Menu)
        | 0xA3
        | 0xA5
        // Browser & media extended keys
        | 0xA6..=0xB7
    )
}

/// Abstraction over OS input release so [`InputTracker`] is unit-testable without Win32.
pub trait InputSink: Send + Sync {
    /// Emit a key-up event for `vk` (with `KEYEVENTF_EXTENDEDKEY` when `extended` is true).
    fn release_key(&self, vk: u16, extended: bool);

    /// Emit a mouse-button-up event for `button`.
    fn release_button(&self, button: MouseButton);
}

/// Default sink wired to `crate::input` (Win32 `SendInput` on Windows, no-op stub elsewhere).
#[derive(Debug, Clone, Copy, Default)]
pub struct SystemInputSink;

impl InputSink for SystemInputSink {
    fn release_key(&self, vk: u16, extended: bool) {
        crate::input::release_raw_key(vk, extended);
    }

    fn release_button(&self, button: MouseButton) {
        crate::input::release_raw_button(button);
    }
}

#[derive(Debug, Default)]
struct TrackerState {
    /// Insertion-ordered stack of active inputs (last element is most recently pressed).
    held: Vec<TrackedInput>,
}

/// Thread-safe tracker of held synthetic keys and mouse buttons.
///
/// Lock poisoning is recovered intentionally so a panic on one worker thread
/// never prevents emergency input release from another thread.
#[derive(Debug, Default)]
pub struct InputTracker {
    state: Mutex<TrackerState>,
}

impl InputTracker {
    /// Creates an empty tracker.
    pub const fn new() -> Self {
        Self {
            state: Mutex::new(TrackerState { held: Vec::new() }),
        }
    }

    fn lock_recovered(&self) -> std::sync::MutexGuard<'_, TrackerState> {
        self.state.lock().unwrap_or_else(|poison| poison.into_inner())
    }

    /// Records a virtual key press, moving it to the top of the LIFO stack if already held.
    pub fn track_key_down(&self, vk: u16, extended: bool) {
        let mut guard = self.lock_recovered();
        guard
            .held
            .retain(|item| !matches!(item, TrackedInput::Key { vk: existing, .. } if *existing == vk));
        guard.held.push(TrackedInput::Key {
            vk,
            extended: extended || is_extended_vk(vk),
        });
    }

    /// Removes a virtual key from the held set. Returns its recorded extended flag if it was held.
    pub fn track_key_up(&self, vk: u16) -> Option<bool> {
        let mut guard = self.lock_recovered();
        if let Some(pos) = guard
            .held
            .iter()
            .position(|item| matches!(item, TrackedInput::Key { vk: existing, .. } if *existing == vk))
            && let TrackedInput::Key { extended, .. } = guard.held.remove(pos)
        {
            return Some(extended);
        }
        None
    }

    /// Records a mouse button press, moving it to the top of the LIFO stack if already held.
    pub fn track_button_down(&self, button: MouseButton) {
        let mut guard = self.lock_recovered();
        guard
            .held
            .retain(|item| !matches!(item, TrackedInput::Button { button: existing } if *existing == button));
        guard.held.push(TrackedInput::Button { button });
    }

    /// Removes a mouse button from the held set. Returns `true` if it was held.
    pub fn track_button_up(&self, button: MouseButton) -> bool {
        let mut guard = self.lock_recovered();
        if let Some(pos) = guard
            .held
            .iter()
            .position(|item| matches!(item, TrackedInput::Button { button: existing } if *existing == button))
        {
            guard.held.remove(pos);
            return true;
        }
        false
    }

    /// Returns `(held_keys, held_buttons)`.
    pub fn held_inputs_count(&self) -> (usize, usize) {
        let guard = self.lock_recovered();
        let mut keys = 0usize;
        let mut buttons = 0usize;
        for item in &guard.held {
            match item {
                TrackedInput::Key { .. } => keys += 1,
                TrackedInput::Button { .. } => buttons += 1,
            }
        }
        (keys, buttons)
    }

    /// Returns a snapshot of held inputs in press order (oldest first).
    pub fn snapshot_held(&self) -> Vec<TrackedInput> {
        self.lock_recovered().held.clone()
    }

    /// Drains all held inputs in strict LIFO order (most recently pressed first).
    pub fn drain_lifo(&self) -> Vec<TrackedInput> {
        let mut guard = self.lock_recovered();
        let mut drained = std::mem::take(&mut guard.held);
        drained.reverse();
        drained
    }

    /// Drains all held inputs in LIFO order and releases them via `sink` outside the lock.
    ///
    /// Returns `(keys_released, buttons_released)`.
    pub fn emergency_release_with_sink<S: InputSink>(&self, sink: &S) -> (usize, usize) {
        let drained = self.drain_lifo();
        let mut keys = 0usize;
        let mut buttons = 0usize;
        for item in drained {
            match item {
                TrackedInput::Key { vk, extended } => {
                    sink.release_key(vk, extended);
                    keys += 1;
                }
                TrackedInput::Button { button } => {
                    sink.release_button(button);
                    buttons += 1;
                }
            }
        }
        (keys, buttons)
    }
}

/// Process-wide unified input tracker shared by `nikki-desktop` and `nikki-ctl`.
static GLOBAL_TRACKER: InputTracker = InputTracker::new();

/// Returns a reference to the process-wide [`InputTracker`].
pub fn global_tracker() -> &'static InputTracker {
    &GLOBAL_TRACKER
}

/// Records a key press in the global tracker.
pub fn track_key_down(vk: u16, extended: bool) {
    GLOBAL_TRACKER.track_key_down(vk, extended);
}

/// Records a key release in the global tracker.
pub fn track_key_up(vk: u16) -> Option<bool> {
    GLOBAL_TRACKER.track_key_up(vk)
}

/// Records a mouse button press in the global tracker.
pub fn track_button_down(button: MouseButton) {
    GLOBAL_TRACKER.track_button_down(button);
}

/// Records a mouse button release in the global tracker.
pub fn track_button_up(button: MouseButton) -> bool {
    GLOBAL_TRACKER.track_button_up(button)
}

/// Returns `(held_keys, held_buttons)` from the global tracker.
pub fn held_inputs_count() -> (usize, usize) {
    GLOBAL_TRACKER.held_inputs_count()
}

/// Drains all held inputs from the global tracker in LIFO order and sends OS release events.
///
/// Returns `(keys_released, buttons_released)`.
pub fn emergency_release_all_inputs() -> (usize, usize) {
    GLOBAL_TRACKER.emergency_release_with_sink(&SystemInputSink)
}

/// RAII guard that releases a tracked key on drop (including early returns and panic unwinds).
///
/// If an emergency release already drained the key before `Drop` runs, the sink is not
/// invoked a second time.
pub struct KeyGuard<'a, S: InputSink = SystemInputSink> {
    tracker: &'a InputTracker,
    sink: S,
    vk: u16,
    extended: bool,
    armed: bool,
}

impl<'a, S: InputSink> KeyGuard<'a, S> {
    /// Registers `vk` as held in `tracker` and returns a guard that releases it via `sink`.
    pub fn new(tracker: &'a InputTracker, sink: S, vk: u16, extended: bool) -> Self {
        let effective_ext = extended || is_extended_vk(vk);
        tracker.track_key_down(vk, effective_ext);
        Self {
            tracker,
            sink,
            vk,
            extended: effective_ext,
            armed: true,
        }
    }

    /// Disarms the guard without calling the sink (use when the caller already sent key-up).
    pub fn disarm(mut self) {
        self.armed = false;
        self.tracker.track_key_up(self.vk);
    }

    /// Immediately releases the key and consumes the guard.
    pub fn release(mut self) {
        self.armed = false;
        if let Some(ext) = self.tracker.track_key_up(self.vk) {
            self.sink.release_key(self.vk, ext);
        }
    }

    pub fn vk(&self) -> u16 {
        self.vk
    }

    pub fn extended(&self) -> bool {
        self.extended
    }
}

impl KeyGuard<'static, SystemInputSink> {
    /// Registers `vk` on the global tracker using [`SystemInputSink`].
    pub fn global(vk: u16, extended: bool) -> Self {
        Self::new(global_tracker(), SystemInputSink, vk, extended)
    }
}

impl<S: InputSink> Drop for KeyGuard<'_, S> {
    fn drop(&mut self) {
        if self.armed
            && let Some(ext) = self.tracker.track_key_up(self.vk)
        {
            self.sink.release_key(self.vk, ext);
        }
    }
}

/// RAII guard that releases a tracked mouse button on drop (including panic unwinds).
pub struct ButtonGuard<'a, S: InputSink = SystemInputSink> {
    tracker: &'a InputTracker,
    sink: S,
    button: MouseButton,
    armed: bool,
}

impl<'a, S: InputSink> ButtonGuard<'a, S> {
    /// Registers `button` as held in `tracker` and returns a guard that releases it via `sink`.
    pub fn new(tracker: &'a InputTracker, sink: S, button: MouseButton) -> Self {
        tracker.track_button_down(button);
        Self {
            tracker,
            sink,
            button,
            armed: true,
        }
    }

    /// Disarms the guard without calling the sink (use when the caller already sent button-up).
    pub fn disarm(mut self) {
        self.armed = false;
        self.tracker.track_button_up(self.button);
    }

    /// Immediately releases the button and consumes the guard.
    pub fn release(mut self) {
        self.armed = false;
        if self.tracker.track_button_up(self.button) {
            self.sink.release_button(self.button);
        }
    }

    pub fn button(&self) -> MouseButton {
        self.button
    }
}

impl ButtonGuard<'static, SystemInputSink> {
    /// Registers `button` on the global tracker using [`SystemInputSink`].
    pub fn global(button: MouseButton) -> Self {
        Self::new(global_tracker(), SystemInputSink, button)
    }
}

impl<S: InputSink> Drop for ButtonGuard<'_, S> {
    fn drop(&mut self) {
        if self.armed && self.tracker.track_button_up(self.button) {
            self.sink.release_button(self.button);
        }
    }
}

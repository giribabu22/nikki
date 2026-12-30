//! Least-privilege Win32 window focus, lifecycle management, and task-scoped WinEvent waiting.

use crate::error::DesktopError;
use serde::{Deserialize, Serialize};
use std::sync::atomic::AtomicBool;
use std::time::Duration;

/// Win32 `EVENT_SYSTEM_FOREGROUND`.
pub const WIN_EVENT_SYSTEM_FOREGROUND: u32 = 0x0003;
/// Win32 `EVENT_OBJECT_CREATE`.
pub const WIN_EVENT_OBJECT_CREATE: u32 = 0x8000;
/// Win32 `EVENT_OBJECT_DESTROY`.
pub const WIN_EVENT_OBJECT_DESTROY: u32 = 0x8001;
/// Win32 `EVENT_OBJECT_SHOW`.
pub const WIN_EVENT_OBJECT_SHOW: u32 = 0x8002;
/// Win32 `EVENT_OBJECT_FOCUS`.
pub const WIN_EVENT_OBJECT_FOCUS: u32 = 0x8005;
/// Win32 `EVENT_OBJECT_NAMECHANGE`.
pub const WIN_EVENT_OBJECT_NAMECHANGE: u32 = 0x800C;
/// Win32 `OBJID_WINDOW`.
pub const WIN_OBJID_WINDOW: i32 = 0;
/// Win32 `CHILDID_SELF`.
pub const WIN_CHILDID_SELF: i32 = 0;

/// Safe window management actions supported by `nikki-desktop`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WindowAction {
    Minimize,
    Maximize,
    Restore,
    Close,
}

/// High-level WinEvent categories observed by [`WinEventWaiter`].
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WinEventKind {
    Foreground,
    Focus,
    Create,
    Show,
    Destroy,
    NameChange,
}

/// A matched out-of-context WinEvent delivered by [`WinEventWaiter`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WinEventRecord {
    pub kind: WinEventKind,
    pub hwnd: isize,
    pub event_id: u32,
}

/// Result returned by [`WinEventWaiter::wait_event`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WinEventWaitOutcome {
    Event(WinEventRecord),
    Timeout,
    Cancelled,
    Disconnected,
}

/// Task-scoped event filter determining which WinEvent IDs are hooked and matched.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WinEventFilter {
    pub target_hwnd: Option<isize>,
    pub include_foreground: bool,
    pub include_focus: bool,
    pub include_create: bool,
    pub include_show: bool,
    pub include_destroy: bool,
    pub include_name_change: bool,
}

impl WinEventFilter {
    /// Matches any top-level foreground window change (universal across Win32/UWP/Electron/Chromium).
    pub fn for_any_foreground_change() -> Self {
        Self {
            target_hwnd: None,
            include_foreground: true,
            include_focus: false,
            include_create: false,
            include_show: false,
            include_destroy: false,
            include_name_change: false,
        }
    }

    /// Matches any top-level window foreground change, creation, or show (for fast launch detection).
    pub fn for_any_window_appearance() -> Self {
        Self {
            target_hwnd: None,
            include_foreground: true,
            include_focus: false,
            include_create: true,
            include_show: true,
            include_destroy: false,
            include_name_change: false,
        }
    }

    /// Matches foreground, focus, create, destroy, and title/name changes on `hwnd`.
    pub fn for_window(hwnd: isize) -> Self {
        Self {
            target_hwnd: Some(hwnd),
            include_foreground: true,
            include_focus: true,
            include_create: true,
            include_show: false,
            include_destroy: true,
            include_name_change: true,
        }
    }

    /// Returns minimal non-overlapping `(event_min, event_max)` ranges for `SetWinEventHook`.
    pub fn hook_ranges(&self) -> Vec<(u32, u32)> {
        let mut ranges = Vec::with_capacity(4);
        if self.include_foreground {
            ranges.push((WIN_EVENT_SYSTEM_FOREGROUND, WIN_EVENT_SYSTEM_FOREGROUND));
        }
        match (self.include_create, self.include_destroy, self.include_show) {
            (true, true, true) => ranges.push((WIN_EVENT_OBJECT_CREATE, WIN_EVENT_OBJECT_SHOW)),
            (true, true, false) => ranges.push((WIN_EVENT_OBJECT_CREATE, WIN_EVENT_OBJECT_DESTROY)),
            (true, false, true) => {
                ranges.push((WIN_EVENT_OBJECT_CREATE, WIN_EVENT_OBJECT_CREATE));
                ranges.push((WIN_EVENT_OBJECT_SHOW, WIN_EVENT_OBJECT_SHOW));
            }
            (true, false, false) => ranges.push((WIN_EVENT_OBJECT_CREATE, WIN_EVENT_OBJECT_CREATE)),
            (false, true, true) => ranges.push((WIN_EVENT_OBJECT_DESTROY, WIN_EVENT_OBJECT_SHOW)),
            (false, true, false) => ranges.push((WIN_EVENT_OBJECT_DESTROY, WIN_EVENT_OBJECT_DESTROY)),
            (false, false, true) => ranges.push((WIN_EVENT_OBJECT_SHOW, WIN_EVENT_OBJECT_SHOW)),
            (false, false, false) => {}
        }
        if self.include_focus {
            ranges.push((WIN_EVENT_OBJECT_FOCUS, WIN_EVENT_OBJECT_FOCUS));
        }
        if self.include_name_change {
            ranges.push((WIN_EVENT_OBJECT_NAMECHANGE, WIN_EVENT_OBJECT_NAMECHANGE));
        }
        ranges
    }

    /// Classifies a raw WinEvent triple and returns a [`WinEventRecord`] if it matches `self`.
    ///
    /// Window-lifecycle object events (`CREATE`, `DESTROY`, `NAMECHANGE`) are restricted to
    /// `OBJID_WINDOW` / `CHILDID_SELF` so child control churn does not cause spurious wakeups.
    pub fn classify_and_match(
        &self,
        event: u32,
        hwnd: isize,
        id_object: i32,
        id_child: i32,
    ) -> Option<WinEventRecord> {
        if hwnd <= 0 {
            return None;
        }
        let kind = match event {
            WIN_EVENT_SYSTEM_FOREGROUND => WinEventKind::Foreground,
            WIN_EVENT_OBJECT_FOCUS => WinEventKind::Focus,
            WIN_EVENT_OBJECT_CREATE => {
                if id_object != WIN_OBJID_WINDOW || id_child != WIN_CHILDID_SELF {
                    return None;
                }
                WinEventKind::Create
            }
            WIN_EVENT_OBJECT_SHOW => {
                if id_object != WIN_OBJID_WINDOW || id_child != WIN_CHILDID_SELF {
                    return None;
                }
                WinEventKind::Show
            }
            WIN_EVENT_OBJECT_DESTROY => {
                if id_object != WIN_OBJID_WINDOW || id_child != WIN_CHILDID_SELF {
                    return None;
                }
                WinEventKind::Destroy
            }
            WIN_EVENT_OBJECT_NAMECHANGE => {
                if id_object != WIN_OBJID_WINDOW || id_child != WIN_CHILDID_SELF {
                    return None;
                }
                WinEventKind::NameChange
            }
            _ => return None,
        };
        let enabled = match kind {
            WinEventKind::Foreground => self.include_foreground,
            WinEventKind::Focus => self.include_focus,
            WinEventKind::Create => self.include_create,
            WinEventKind::Show => self.include_show,
            WinEventKind::Destroy => self.include_destroy,
            WinEventKind::NameChange => self.include_name_change,
        };
        if !enabled {
            return None;
        }
        if let Some(target) = self.target_hwnd
            && hwnd != target
        {
            return None;
        }
        Some(WinEventRecord {
            kind,
            hwnd,
            event_id: event,
        })
    }
}

/// RAII guard guaranteeing a hook cleanup closure runs exactly once on drop
/// (normal return, timeout, cancellation, or panic unwind).
#[cfg_attr(not(test), allow(dead_code))]
pub(crate) struct HookGuard<F: FnOnce()> {
    cleanup: Option<F>,
}

impl<F: FnOnce()> HookGuard<F> {
    #[cfg_attr(not(test), allow(dead_code))]
    pub(crate) fn new(cleanup: F) -> Self {
        Self {
            cleanup: Some(cleanup),
        }
    }
}

impl<F: FnOnce()> Drop for HookGuard<F> {
    fn drop(&mut self) {
        if let Some(cleanup) = self.cleanup.take() {
            cleanup();
        }
    }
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
    use super::{validate_hwnd, WinEventFilter, WinEventRecord, WinEventWaitOutcome, WindowAction};
    use crate::error::DesktopError;
    use std::cell::RefCell;
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::mpsc::{self, Receiver, RecvTimeoutError, SyncSender};
    use std::sync::Arc;
    use std::thread::{self, JoinHandle};
    use std::time::{Duration, Instant};
    use windows::Win32::Foundation::{HMODULE, HWND, LPARAM, WPARAM};
    use windows::Win32::System::Threading::{AttachThreadInput, GetCurrentThreadId};
    use windows::Win32::UI::Accessibility::{SetWinEventHook, UnhookWinEvent, HWINEVENTHOOK};
    use windows::Win32::UI::WindowsAndMessaging::{
        BringWindowToTop, DispatchMessageW, GetForegroundWindow, GetMessageW,
        GetWindowThreadProcessId, IsIconic, IsWindow, PeekMessageW, PostMessageW,
        PostThreadMessageW, SetForegroundWindow, SetWindowPos, ShowWindow, TranslateMessage,
        HWND_NOTOPMOST, HWND_TOPMOST, MSG, PM_NOREMOVE, SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW,
        SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, WINEVENT_OUTOFCONTEXT, WINEVENT_SKIPOWNPROCESS,
        WM_CLOSE, WM_QUIT,
    };

    const WIN_EVENT_CHANNEL_CAP: usize = 64;
    const CANCEL_POLL_SLICE: Duration = Duration::from_millis(25);

    struct HookCallbackState {
        filter: WinEventFilter,
        stop: Arc<AtomicBool>,
        tx: SyncSender<WinEventRecord>,
    }

    thread_local! {
        // Safe and lock-free: WINEVENT_OUTOFCONTEXT callbacks are guaranteed to run
        // exclusively on the dedicated thread that installed the hook.
        static HOOK_CALLBACK_STATE: RefCell<Option<HookCallbackState>> = const { RefCell::new(None) };
    }

    struct TlsResetGuard;

    impl Drop for TlsResetGuard {
        fn drop(&mut self) {
            HOOK_CALLBACK_STATE.with(|slot| {
                *slot.borrow_mut() = None;
            });
        }
    }

    struct WinEventHooksGuard(Vec<HWINEVENTHOOK>);

    impl Drop for WinEventHooksGuard {
        fn drop(&mut self) {
            // Unhook in reverse installation order on the installing thread.
            while let Some(hook) = self.0.pop() {
                if !hook.is_invalid() {
                    unsafe {
                        let _ = UnhookWinEvent(hook);
                    }
                }
            }
        }
    }

    unsafe extern "system" fn win_event_proc(
        _hook: HWINEVENTHOOK,
        event: u32,
        hwnd: HWND,
        id_object: i32,
        id_child: i32,
        _event_thread: u32,
        _event_time: u32,
    ) {
        let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            HOOK_CALLBACK_STATE.with(|slot| {
                let borrow = slot.borrow();
                let Some(state) = borrow.as_ref() else {
                    return;
                };
                if state.stop.load(Ordering::Acquire) {
                    return;
                }
                if let Some(record) =
                    state
                        .filter
                        .classify_and_match(event, hwnd.0 as isize, id_object, id_child)
                {
                    let _ = state.tx.try_send(record);
                }
            });
        }));
    }

    pub struct WinEventWaiter {
        rx: Receiver<WinEventRecord>,
        stop: Arc<AtomicBool>,
        thread_id: u32,
        join_handle: Option<JoinHandle<()>>,
    }

    impl WinEventWaiter {
        pub fn start(filter: WinEventFilter) -> Result<Self, DesktopError> {
            let ranges = filter.hook_ranges();
            if ranges.is_empty() {
                return Err(DesktopError::InvalidArgs(
                    "WinEventFilter has no enabled events".into(),
                ));
            }

            let stop = Arc::new(AtomicBool::new(false));
            let stop_thread = Arc::clone(&stop);
            let (ready_tx, ready_rx) = mpsc::sync_channel::<Result<u32, DesktopError>>(1);
            let (event_tx, event_rx) = mpsc::sync_channel::<WinEventRecord>(WIN_EVENT_CHANNEL_CAP);

            let handle = thread::Builder::new()
                .name("nikki-winevent".into())
                .spawn(move || {
                    // Force creation of this thread's message queue before publishing `tid`,
                    // preventing PostThreadMessageW(WM_QUIT) races from Drop.
                    let mut init_msg = MSG::default();
                    unsafe {
                        let _ = PeekMessageW(&mut init_msg, HWND::default(), 0, 0, PM_NOREMOVE);
                    }
                    let tid = unsafe { GetCurrentThreadId() };

                    // Declaration order enforces safe drop order:
                    // `_hooks_guard` unhooks FIRST, `_tls_guard` clears TLS SECOND.
                    HOOK_CALLBACK_STATE.with(|slot| {
                        *slot.borrow_mut() = Some(HookCallbackState {
                            filter,
                            stop: Arc::clone(&stop_thread),
                            tx: event_tx,
                        });
                    });
                    let _tls_guard = TlsResetGuard;

                    let flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS;
                    let mut hooks_guard = WinEventHooksGuard(Vec::with_capacity(ranges.len()));
                    for (min_ev, max_ev) in ranges {
                        let hook = unsafe {
                            SetWinEventHook(
                                min_ev,
                                max_ev,
                                HMODULE::default(),
                                Some(win_event_proc),
                                0,
                                0,
                                flags,
                            )
                        };
                        if !hook.is_invalid() {
                            hooks_guard.0.push(hook);
                        }
                    }

                    if hooks_guard.0.is_empty() {
                        let _ = ready_tx.send(Err(DesktopError::Win32(
                            "SetWinEventHook failed to install any hook".into(),
                        )));
                        return;
                    }

                    if ready_tx.send(Ok(tid)).is_err() {
                        return;
                    }

                    while !stop_thread.load(Ordering::Acquire) {
                        let mut msg = MSG::default();
                        let ret = unsafe { GetMessageW(&mut msg, HWND::default(), 0, 0) };
                        if ret.0 <= 0 {
                            break;
                        }
                        if stop_thread.load(Ordering::Acquire) {
                            break;
                        }
                        unsafe {
                            let _ = TranslateMessage(&msg);
                            DispatchMessageW(&msg);
                        }
                    }
                })
                .map_err(|err| {
                    DesktopError::Win32(format!("failed to spawn WinEvent thread: {err}"))
                })?;

            match ready_rx.recv() {
                Ok(Ok(thread_id)) => Ok(Self {
                    rx: event_rx,
                    stop,
                    thread_id,
                    join_handle: Some(handle),
                }),
                Ok(Err(err)) => {
                    let _ = handle.join();
                    Err(err)
                }
                Err(_) => {
                    let _ = handle.join();
                    Err(DesktopError::Win32(
                        "WinEvent hook thread exited during startup".into(),
                    ))
                }
            }
        }

        pub fn wait_event(&self, timeout: Duration, cancelled: &AtomicBool) -> WinEventWaitOutcome {
            let deadline = Instant::now() + timeout;
            loop {
                if cancelled.load(Ordering::Acquire) {
                    return WinEventWaitOutcome::Cancelled;
                }
                if let Ok(record) = self.rx.try_recv() {
                    return WinEventWaitOutcome::Event(record);
                }
                let now = Instant::now();
                if now >= deadline {
                    return WinEventWaitOutcome::Timeout;
                }
                let slice = (deadline - now).min(CANCEL_POLL_SLICE);
                match self.rx.recv_timeout(slice) {
                    Ok(record) => return WinEventWaitOutcome::Event(record),
                    Err(RecvTimeoutError::Timeout) => continue,
                    Err(RecvTimeoutError::Disconnected) => return WinEventWaitOutcome::Disconnected,
                }
            }
        }
    }

    impl Drop for WinEventWaiter {
        fn drop(&mut self) {
            self.stop.store(true, Ordering::Release);
            if self.thread_id != 0 {
                unsafe {
                    let _ = PostThreadMessageW(self.thread_id, WM_QUIT, WPARAM(0), LPARAM(0));
                }
            }
            if let Some(handle) = self.join_handle.take() {
                let _ = handle.join();
            }
        }
    }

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

/// Task-scoped out-of-context WinEvent waiter with RAII `UnhookWinEvent` cleanup.
///
/// Spawns a dedicated message-loop thread using
/// `WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS` and guarantees unhooking
/// and thread join on drop (normal return, timeout, cancellation, or panic).
pub struct WinEventWaiter(platform::WinEventWaiter);

impl WinEventWaiter {
    /// Installs hooks matching `filter` on a dedicated message-loop thread.
    pub fn start(filter: WinEventFilter) -> Result<Self, DesktopError> {
        platform::WinEventWaiter::start(filter).map(Self)
    }

    /// Blocks until a matching WinEvent arrives, `timeout` elapses, `cancelled`
    /// is set, or the hook thread disconnects.
    pub fn wait_event(&self, timeout: Duration, cancelled: &AtomicBool) -> WinEventWaitOutcome {
        self.0.wait_event(timeout, cancelled)
    }
}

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

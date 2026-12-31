//! Clean-room Nikki-owned desktop control engine.
//!
//! Replaces `buadive-cursor`'s input, window, clipboard (`arboard`), and
//! application catalog dependencies with minimal, MIT-licensed Rust.

pub mod apps;
pub mod clipboard;
pub mod error;
pub mod input;
#[cfg(not(windows))]
mod stub;
pub mod tracker;
pub mod window;

pub use apps::{
    dedup_and_sort_apps, is_safe_aumid, is_safe_launch_target, is_safe_launch_target_for,
    match_app_query, normalize_app_name, AppCatalog, AppSource, InstalledApp,
};
pub use clipboard::{
    clipboard_format_summary, clipboard_owner_root_hwnd, clipboard_read,
    clipboard_read_files, clipboard_read_image_dib, clipboard_sequence_number,
    clipboard_write_files, clipboard_write_image_dib, clipboard_write_text,
    decode_utf16_clipboard_slice, encode_hdrop_utf16_buffer, encode_utf16_nul_terminated,
    parse_hdrop_utf16_slice, validate_clipboard_file_paths, validate_clipboard_write_text,
    validate_dib_image_bytes, ClipboardContent, ClipboardFormatSummary,
    DEFAULT_MAX_CLIPBOARD_CHARS, HARD_MAX_CLIPBOARD_CHARS, MAX_CLIPBOARD_FILES,
    MAX_CLIPBOARD_IMAGE_BYTES,
};
pub use error::DesktopError;
pub use input::{
    encode_unicode_text_events, needs_ime_paste, release_raw_button, release_raw_inputs,
    release_raw_key, send_mouse_button_with_tracker, send_vk_with_tracker, type_unicode_text,
    UnicodeKeyEvent, VK_RETURN, VK_TAB,
};
pub use tracker::{
    emergency_release_all_inputs, global_tracker, held_inputs_count, is_extended_vk,
    track_button_down, track_button_up, track_key_down, track_key_up, ButtonGuard, InputSink,
    InputTracker, KeyGuard, MouseButton, SystemInputSink, TrackedInput,
};
pub use window::{
    focus_window_by_hwnd, manage_window_hwnd, validate_hwnd, WinEventFilter, WinEventKind,
    WinEventRecord, WinEventWaitOutcome, WinEventWaiter, WindowAction,
};

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, Mutex};

    #[derive(Clone, Default)]
    struct MockSink {
        events: Arc<Mutex<Vec<String>>>,
    }

    impl MockSink {
        fn take(&self) -> Vec<String> {
            std::mem::take(&mut *self.events.lock().unwrap())
        }
    }

    impl InputSink for MockSink {
        fn release_key(&self, vk: u16, extended: bool) {
            self.events
                .lock()
                .unwrap()
                .push(format!("key_up:{vk:#x}:ext={extended}"));
        }

        fn release_button(&self, button: MouseButton) {
            self.events
                .lock()
                .unwrap()
                .push(format!("btn_up:{button:?}"));
        }
    }

    #[test]
    fn tracker_counts_and_lifo_release_with_extended_vks() {
        let tracker = InputTracker::new();
        let sink = MockSink::default();

        // VK_LCONTROL (0xA2, not extended), Left button, VK_LWIN (0x5B, extended), VK_DELETE (0x2E, extended)
        tracker.track_key_down(0xA2, false);
        tracker.track_button_down(MouseButton::Left);
        tracker.track_key_down(0x5B, false); // auto-promoted to extended
        tracker.track_key_down(0x2E, true);
        tracker.track_button_down(MouseButton::Right);

        assert_eq!(tracker.held_inputs_count(), (3, 2));

        let released = tracker.emergency_release_with_sink(&sink);
        assert_eq!(released, (3, 2));
        assert_eq!(tracker.held_inputs_count(), (0, 0));
        assert_eq!(
            sink.take(),
            vec![
                "btn_up:Right",
                "key_up:0x2e:ext=true",
                "key_up:0x5b:ext=true",
                "btn_up:Left",
                "key_up:0xa2:ext=false",
            ]
        );
    }

    #[test]
    fn tracker_deduplicates_re_pressed_key_and_moves_to_lifo_top() {
        let tracker = InputTracker::new();
        let sink = MockSink::default();

        tracker.track_key_down(0x10, false); // Shift
        tracker.track_key_down(0x41, false); // A
        tracker.track_key_down(0x10, false); // Re-press Shift -> moves to top

        assert_eq!(tracker.held_inputs_count(), (2, 0));
        let released = tracker.emergency_release_with_sink(&sink);
        assert_eq!(released, (2, 0));
        assert_eq!(sink.take(), vec!["key_up:0x10:ext=false", "key_up:0x41:ext=false"]);
    }

    #[test]
    fn tracker_raii_guards_release_on_panic_unwind() {
        let tracker = InputTracker::new();
        let sink = MockSink::default();

        let res = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _k1 = KeyGuard::new(&tracker, sink.clone(), 0x11, false); // Ctrl
            let _b1 = ButtonGuard::new(&tracker, sink.clone(), MouseButton::Left);
            let _k2 = KeyGuard::new(&tracker, sink.clone(), 0x25, false); // Left arrow (extended)
            assert_eq!(tracker.held_inputs_count(), (2, 1));
            panic!("simulated mid-action failure");
        }));

        assert!(res.is_err());
        assert_eq!(tracker.held_inputs_count(), (0, 0));
        // Drop order is LIFO: _k2, _b1, _k1
        assert_eq!(
            sink.take(),
            vec![
                "key_up:0x25:ext=true",
                "btn_up:Left",
                "key_up:0x11:ext=false",
            ]
        );
    }

    #[test]
    fn tracker_raii_guard_skips_double_release_after_emergency_drain() {
        let tracker = InputTracker::new();
        let sink = MockSink::default();

        {
            let _guard = KeyGuard::new(&tracker, sink.clone(), 0x5B, false);
            assert_eq!(tracker.held_inputs_count(), (1, 0));
            let released = tracker.emergency_release_with_sink(&sink);
            assert_eq!(released, (1, 0));
        }

        // Guard drop must not emit a duplicate key-up.
        assert_eq!(sink.take(), vec!["key_up:0x5b:ext=true"]);
        assert_eq!(tracker.held_inputs_count(), (0, 0));
    }

    #[test]
    fn tracker_raii_guard_disarm_does_not_invoke_sink() {
        let tracker = InputTracker::new();
        let sink = MockSink::default();

        let guard = ButtonGuard::new(&tracker, sink.clone(), MouseButton::Middle);
        assert_eq!(tracker.held_inputs_count(), (0, 1));
        guard.disarm();
        assert_eq!(tracker.held_inputs_count(), (0, 0));
        assert!(sink.take().is_empty());
    }

    #[test]
    fn extended_vk_classification() {
        assert!(is_extended_vk(0x5B)); // LWin
        assert!(is_extended_vk(0x5C)); // RWin
        assert!(is_extended_vk(0x2E)); // Delete
        assert!(is_extended_vk(0x25)); // Left
        assert!(is_extended_vk(0xA3)); // RControl
        assert!(is_extended_vk(0xA5)); // RMenu
        assert!(is_extended_vk(0x90)); // NumLock
        assert!(is_extended_vk(0x6F)); // Divide
        assert!(!is_extended_vk(0x41)); // 'A'
        assert!(!is_extended_vk(0xA2)); // LControl
        assert!(!is_extended_vk(0xA4)); // LMenu
        assert!(!is_extended_vk(0x0D)); // Enter
    }

    #[test]
    fn unicode_encoding_handles_ascii_controls_bmp_and_emoji_surrogate_pairs() {
        let events = encode_unicode_text_events("A\r\nB\nC\t\u{00E9}\u{1F600}").unwrap();
        assert_eq!(
            events,
            vec![
                UnicodeKeyEvent::UnicodeUnit(0x0041), // 'A'
                UnicodeKeyEvent::VirtualKey {
                    vk: VK_RETURN,
                    extended: false
                }, // '\r\n' collapsed to one Enter
                UnicodeKeyEvent::UnicodeUnit(0x0042), // 'B'
                UnicodeKeyEvent::VirtualKey {
                    vk: VK_RETURN,
                    extended: false
                }, // '\n'
                UnicodeKeyEvent::UnicodeUnit(0x0043), // 'C'
                UnicodeKeyEvent::VirtualKey {
                    vk: VK_TAB,
                    extended: false
                }, // '\t'
                UnicodeKeyEvent::UnicodeUnit(0x00E9), // 'é' (BMP)
                UnicodeKeyEvent::UnicodeUnit(0xD83D), // high surrogate of '😀'
                UnicodeKeyEvent::UnicodeUnit(0xDE00), // low surrogate of '😀'
            ]
        );
    }

    #[test]
    fn unicode_encoding_rejects_nul() {
        let err = encode_unicode_text_events("hello\0world").unwrap_err();
        assert!(matches!(err, DesktopError::InvalidArgs(_)));
    }

    #[test]
    fn clipboard_validation_and_utf16_decoding() {
        assert!(validate_clipboard_write_text("ok text", 10).is_ok());
        assert!(matches!(
            validate_clipboard_write_text("bad\0text", 10),
            Err(DesktopError::InvalidArgs(_))
        ));
        assert!(matches!(
            validate_clipboard_write_text("too long text", 5),
            Err(DesktopError::InvalidArgs(_))
        ));

        let wide = encode_utf16_nul_terminated("hi \u{1F680}").unwrap();
        assert_eq!(wide.last().copied(), Some(0));
        assert_eq!(
            decode_utf16_clipboard_slice(&wide, 100),
            ClipboardContent::Text("hi \u{1F680}".into())
        );
        // Capping by Unicode scalar values must not split a surrogate pair.
        assert_eq!(
            decode_utf16_clipboard_slice(&wide, 3),
            ClipboardContent::Text("hi ".into())
        );
        assert_eq!(
            decode_utf16_clipboard_slice(&wide, 4),
            ClipboardContent::Text("hi \u{1F680}".into())
        );
        // Stops at first NUL.
        assert_eq!(
            decode_utf16_clipboard_slice(&[b'A' as u16, 0, b'B' as u16], 10),
            ClipboardContent::Text("A".into())
        );
        assert_eq!(
            decode_utf16_clipboard_slice(&[0, b'A' as u16], 10),
            ClipboardContent::Empty
        );
        assert_eq!(
            decode_utf16_clipboard_slice(&[], 10),
            ClipboardContent::Empty
        );
    }

    #[test]
    fn app_catalog_path_safety_rejects_uris_traversal_and_relative_paths() {
        assert!(is_safe_launch_target(
            r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Notepad.lnk"
        ));
        assert!(is_safe_launch_target(
            r"C:\Windows\System32\notepad.exe"
        ));
        assert!(is_safe_launch_target(
            r"\\?\C:\Tools\Editor\app.exe"
        ));

        assert!(!is_safe_launch_target("https://example.com"));
        assert!(!is_safe_launch_target("ms-settings:display"));
        assert!(!is_safe_launch_target("shell:AppsFolder\\Something"));
        assert!(!is_safe_launch_target("file:///C:/Windows/notepad.exe"));
        assert!(!is_safe_launch_target("cmd:/c whoami"));
        assert!(!is_safe_launch_target("notepad.exe"));
        assert!(!is_safe_launch_target(r"C:\Apps\..\Windows\cmd.exe"));
        assert!(!is_safe_launch_target(r"C:\Apps\script.bat"));
        assert!(!is_safe_launch_target(r#"C:\Apps\app.exe "arg""#));
        assert!(!is_safe_launch_target(""));
    }

    #[test]
    fn app_catalog_dedup_matching_and_launch_guards() {
        let catalog = AppCatalog::from_entries(vec![
            InstalledApp {
                name: "Notepad".into(),
                launch_target: r"C:\Windows\System32\notepad.exe".into(),
                source: AppSource::RegistryAppPath,
            },
            InstalledApp {
                name: "notepad".into(),
                launch_target: r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Notepad.lnk"
                    .into(),
                source: AppSource::StartMenuShortcut,
            },
            InstalledApp {
                name: "Visual Studio Code".into(),
                launch_target: r"C:\Users\me\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Visual Studio Code\Visual Studio Code.lnk".into(),
                source: AppSource::StartMenuShortcut,
            },
            InstalledApp {
                name: "Malicious URI".into(),
                launch_target: "ms-windows-store://pdp/?productid=123".into(),
                source: AppSource::StartMenuShortcut,
            },
            InstalledApp {
                name: "Notepad++".into(),
                launch_target: r"C:\Program Files\Notepad++\notepad++.exe".into(),
                source: AppSource::RegistryAppPath,
            },
        ]);

        let all = catalog.all();
        assert_eq!(all.len(), 3);
        // StartMenuShortcut wins over RegistryAppPath on case-insensitive collision.
        let exact = catalog.find("NOTEPAD").unwrap();
        assert_eq!(exact.source, AppSource::StartMenuShortcut);
        assert!(exact.launch_target().ends_with(".lnk"));

        // Exact beats prefix ("Notepad" beats "Notepad++").
        let search = catalog.search(Some("notepad"), 10);
        assert_eq!(search.len(), 2);
        assert_eq!(search[0].name.to_ascii_lowercase(), "notepad");
        assert_eq!(search[1].name, "Notepad++");

        // Word-boundary match works.
        assert_eq!(catalog.find("code").unwrap().name, "Visual Studio Code");

        // Launching an uncataloged path is rejected.
        let spoofed = InstalledApp {
            name: "Evil".into(),
            launch_target: r"C:\Windows\System32\cmd.exe".into(),
            source: AppSource::RegistryAppPath,
        };
        assert!(matches!(
            catalog.launch_entry(&spoofed),
            Err(DesktopError::NotFound(_))
        ));

        // Launching a URI is blocked immediately.
        let uri_entry = InstalledApp {
            name: "Browser".into(),
            launch_target: "https://evil.example".into(),
            source: AppSource::StartMenuShortcut,
        };
        assert!(matches!(
            catalog.launch_entry(&uri_entry),
            Err(DesktopError::Blocked(_))
        ));
    }

    #[test]
    fn validate_hwnd_rejects_null_and_negative() {
        assert!(matches!(validate_hwnd(0), Err(DesktopError::InvalidArgs(_))));
        assert!(matches!(validate_hwnd(-5), Err(DesktopError::InvalidArgs(_))));
        assert!(validate_hwnd(42).is_ok());
    }

    #[test]
    fn aumid_safety_and_registered_app_priority() {
        // Valid Store/UWP AUMIDs
        for ok in [
            "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
            "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            "Microsoft.Paint_8wekyb3d8bbwe!App",
            "windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel",
        ] {
            assert!(is_safe_aumid(ok), "should allow {ok}");
            assert!(is_safe_launch_target_for(AppSource::RegisteredApp, ok));
        }

        // Reject unsafe/non-AUMID strings
        for bad in [
            "",
            "cmd.exe",
            "ms-settings:privacy",
            "shell:AppsFolder\\Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
            "https://evil.example!App",
            "C:\\Windows\\System32\\notepad.exe",
            "pkg!app extra",
            "pkg!app!nested",
            "../evil!App",
            "pkg!app\0",
        ] {
            assert!(!is_safe_aumid(bad), "should reject {bad}");
            assert!(!is_safe_launch_target_for(AppSource::RegisteredApp, bad));
        }

        // Dedup priority: StartMenuShortcut > RegistryAppPath > RegisteredApp.
        let catalog = AppCatalog::from_entries(vec![
            InstalledApp {
                name: "Calculator".into(),
                launch_target: "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App".into(),
                source: AppSource::RegisteredApp,
            },
            InstalledApp {
                name: "Notepad".into(),
                launch_target: "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App".into(),
                source: AppSource::RegisteredApp,
            },
            InstalledApp {
                name: "Notepad".into(),
                launch_target: r"C:\Windows\System32\notepad.exe".into(),
                source: AppSource::RegistryAppPath,
            },
            InstalledApp {
                name: "Bad Store Entry".into(),
                launch_target: "ms-windows-store://pdp/?id=1".into(),
                source: AppSource::RegisteredApp,
            },
        ]);
        assert_eq!(catalog.all().len(), 2);
        assert_eq!(catalog.find("Calculator").unwrap().source, AppSource::RegisteredApp);
        assert_eq!(catalog.find("Notepad").unwrap().source, AppSource::RegistryAppPath);

        // Uncataloged AUMID cannot be launched.
        let spoofed = InstalledApp {
            name: "Calc".into(),
            launch_target: "Microsoft.WindowsCalculator_8wekyb3d8bbwe!Evil".into(),
            source: AppSource::RegisteredApp,
        };
        assert!(matches!(
            catalog.launch_entry(&spoofed),
            Err(DesktopError::NotFound(_))
        ));
    }

    #[test]
    fn win_event_filter_matches_expected_events_and_filters_child_churn() {
        use crate::window::{
            WIN_CHILDID_SELF, WIN_EVENT_OBJECT_CREATE, WIN_EVENT_OBJECT_DESTROY,
            WIN_EVENT_OBJECT_FOCUS, WIN_EVENT_OBJECT_NAMECHANGE, WIN_EVENT_SYSTEM_FOREGROUND,
            WIN_OBJID_WINDOW,
        };
        const WIN_EVENT_OBJECT_LOCATIONCHANGE: u32 = 0x800B;

        let fg = WinEventFilter::for_any_foreground_change();
        assert_eq!(
            fg.hook_ranges(),
            vec![(WIN_EVENT_SYSTEM_FOREGROUND, WIN_EVENT_SYSTEM_FOREGROUND)]
        );
        assert_eq!(
            fg.classify_and_match(WIN_EVENT_SYSTEM_FOREGROUND, 1234, WIN_OBJID_WINDOW, WIN_CHILDID_SELF),
            Some(WinEventRecord {
                kind: WinEventKind::Foreground,
                hwnd: 1234,
                event_id: WIN_EVENT_SYSTEM_FOREGROUND,
            })
        );
        assert!(fg.classify_and_match(WIN_EVENT_SYSTEM_FOREGROUND, 0, 0, 0).is_none());
        assert!(fg.classify_and_match(WIN_EVENT_SYSTEM_FOREGROUND, -1, 0, 0).is_none());
        assert!(fg.classify_and_match(WIN_EVENT_OBJECT_FOCUS, 1234, 0, 0).is_none());
        assert!(fg.classify_and_match(WIN_EVENT_OBJECT_DESTROY, 1234, 0, 0).is_none());

        let win = WinEventFilter::for_window(555);
        assert_eq!(
            win.hook_ranges(),
            vec![
                (WIN_EVENT_SYSTEM_FOREGROUND, WIN_EVENT_SYSTEM_FOREGROUND),
                (WIN_EVENT_OBJECT_CREATE, WIN_EVENT_OBJECT_DESTROY),
                (WIN_EVENT_OBJECT_FOCUS, WIN_EVENT_OBJECT_FOCUS),
                (WIN_EVENT_OBJECT_NAMECHANGE, WIN_EVENT_OBJECT_NAMECHANGE),
            ]
        );
        // Matching target HWND lifecycle & title events.
        assert_eq!(
            win.classify_and_match(WIN_EVENT_OBJECT_DESTROY, 555, WIN_OBJID_WINDOW, WIN_CHILDID_SELF)
                .map(|r| r.kind),
            Some(WinEventKind::Destroy)
        );
        assert_eq!(
            win.classify_and_match(WIN_EVENT_OBJECT_CREATE, 555, WIN_OBJID_WINDOW, WIN_CHILDID_SELF)
                .map(|r| r.kind),
            Some(WinEventKind::Create)
        );
        assert_eq!(
            win.classify_and_match(WIN_EVENT_OBJECT_NAMECHANGE, 555, WIN_OBJID_WINDOW, WIN_CHILDID_SELF)
                .map(|r| r.kind),
            Some(WinEventKind::NameChange)
        );
        // Focus may originate from OBJID_CLIENT (-4) inside the target HWND.
        assert_eq!(
            win.classify_and_match(WIN_EVENT_OBJECT_FOCUS, 555, -4, 0)
                .map(|r| r.kind),
            Some(WinEventKind::Focus)
        );
        // Child control create/destroy/namechange churn is ignored.
        assert!(win.classify_and_match(WIN_EVENT_OBJECT_CREATE, 555, -4, 0).is_none());
        assert!(win.classify_and_match(WIN_EVENT_OBJECT_DESTROY, 555, -4, 1).is_none());
        assert!(win.classify_and_match(WIN_EVENT_OBJECT_NAMECHANGE, 555, 0, 2).is_none());
        // Different HWND or unrelated event ID is ignored.
        assert!(win.classify_and_match(WIN_EVENT_OBJECT_DESTROY, 999, 0, 0).is_none());
        assert!(win.classify_and_match(WIN_EVENT_OBJECT_LOCATIONCHANGE, 555, 0, 0).is_none());
    }

    #[test]
    fn win_event_hook_guard_runs_cleanup_once_on_normal_drop_and_panic() {
        use std::sync::atomic::{AtomicUsize, Ordering};

        let calls = Arc::new(AtomicUsize::new(0));
        {
            let c = Arc::clone(&calls);
            let _guard = crate::window::HookGuard::new(move || {
                c.fetch_add(1, Ordering::SeqCst);
            });
            assert_eq!(calls.load(Ordering::SeqCst), 0);
        }
        assert_eq!(calls.load(Ordering::SeqCst), 1);

        let panic_calls = Arc::new(AtomicUsize::new(0));
        let res = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let c = Arc::clone(&panic_calls);
            let _guard = crate::window::HookGuard::new(move || {
                c.fetch_add(1, Ordering::SeqCst);
            });
            panic!("simulated hook waiter panic");
        }));
        assert!(res.is_err());
        assert_eq!(panic_calls.load(Ordering::SeqCst), 1);
    }

    #[test]
    fn win_event_waiter_rejects_empty_filter_without_spawning() {
        let empty = WinEventFilter {
            target_hwnd: None,
            include_foreground: false,
            include_focus: false,
            include_create: false,
            include_show: false,
            include_destroy: false,
            include_name_change: false,
        };
        assert!(empty.hook_ranges().is_empty());
        let err = WinEventWaiter::start(empty).err().expect("empty filter must fail");
        assert!(matches!(err, DesktopError::InvalidArgs(_) | DesktopError::NotSupported(_)));
        let appear = WinEventFilter::for_any_window_appearance();
        assert!(appear.classify_and_match(crate::window::WIN_EVENT_OBJECT_SHOW, 10, crate::window::WIN_OBJID_WINDOW, crate::window::WIN_CHILDID_SELF).is_some());
        assert!(appear.classify_and_match(crate::window::WIN_EVENT_OBJECT_SHOW, 10, 1, 1).is_none());
    }
}

//! Clean-room Windows UI Automation crate for Nikki.
//!
//! Provides a dedicated `COINIT_MULTITHREADED` COM worker (`UiaEngine`),
//! non-blocking Win32 window enumeration helpers, UIA snapshot/verification
//! types, and pure-Rust verification/pattern guards.

pub mod locate;
pub mod look;
pub mod scene_types;
pub mod types;

#[cfg(windows)]
pub mod windows;

#[cfg(not(windows))]
pub mod stub;

pub use types::{
    DEFAULT_OP_TIMEOUT_MS, DEFAULT_SECRET_KEYWORDS, DESTRUCTIVE_KEYWORDS,
    GridCell, GridInfo, MAX_CENTER_DRIFT_PX, MAX_GRID_COLS, MAX_GRID_ROWS, MAX_RICH_TEXT_CHARS,
    MODAL_SAFE_INVOKE_TIMEOUT_MS, PageSnapshot, PointHit, Rect, ScrollDirection, SetValueOps,
    TargetVerification, TextSelectionSnapshot, UiAction, UiLayer, UiNode, UiSnapshot,
    UiaActionResult, UiaError, WindowInfo, WindowPatternAction, WindowState, execute_set_value,
    is_default_secret_token, normalize_role_tag, run_with_invoke_timeout, validate_grid_coords,
    verify_live_target,
};

pub use locate::{MatchKind, Purpose, clean_label, is_control, is_editable, is_interactive};
pub use look::{LookDiff, NamedChange, TopWindow, UiLook, WindowFacts, count_text, plain_text, same_text};
pub use scene_types::{AppWindows, MatchStatus, Press, Pressed, SceneNode, UiLive, UiMatch, UiScene};

#[cfg(windows)]
pub use windows::{UiaEngine, app_windows, enumerate_visible_windows, root_owner, window_facts, window_info_from_hwnd};

#[cfg(not(windows))]
pub use stub::{UiaEngine, app_windows, enumerate_visible_windows, root_owner, window_facts, window_info_from_hwnd};

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::str::FromStr;
    use std::time::{Duration, Instant};

    #[test]
    fn rect_geometry_basics() {
        let r = Rect {
            left: 10,
            top: 20,
            right: 110,
            bottom: 70,
        };
        assert_eq!(r.width(), 100);
        assert_eq!(r.height(), 50);
        assert_eq!(r.area(), 5_000);
        assert!(!r.is_empty());
        assert_eq!(r.center(), (60, 45));
        assert!(r.contains_point(10, 20));
        assert!(r.contains_point(109, 69));
        assert!(!r.contains_point(110, 45));
        assert!(!r.contains_point(50, 70));

        let overlapping = Rect {
            left: 100,
            top: 60,
            right: 200,
            bottom: 120,
        };
        let touching = Rect {
            left: 110,
            top: 20,
            right: 150,
            bottom: 70,
        };
        assert!(r.intersects(&overlapping));
        assert!(!r.intersects(&touching));

        let empty = Rect {
            left: 50,
            top: 50,
            right: 50,
            bottom: 100,
        };
        assert!(empty.is_empty());
        assert_eq!(empty.width(), 0);
        assert_eq!(empty.area(), 0);
        assert!(!empty.contains_point(50, 60));
        assert!(!empty.intersects(&r));

        let inverted = Rect {
            left: 100,
            top: 100,
            right: 50,
            bottom: 50,
        };
        assert!(inverted.is_empty());
        assert_eq!(inverted.width(), 0);
        assert_eq!(inverted.height(), 0);
        assert_eq!(inverted.area(), 0);
    }

    #[test]
    fn rect_negative_and_extreme_coords() {
        let multi_mon = Rect {
            left: -1920,
            top: -100,
            right: -920,
            bottom: 900,
        };
        assert_eq!(multi_mon.width(), 1000);
        assert_eq!(multi_mon.height(), 1000);
        assert_eq!(multi_mon.center(), (-1420, 400));
        assert!(multi_mon.contains_point(-1000, 0));

        let extreme = Rect {
            left: i32::MAX - 10,
            top: 0,
            right: i32::MAX,
            bottom: 10,
        };
        assert_eq!(extreme.center(), (i32::MAX - 5, 5));
    }

    #[test]
    fn action_and_layer_tags() {
        assert_eq!(UiAction::Invoke.short_tag(), "inv");
        assert_eq!(UiAction::Value.short_tag(), "val");
        assert_eq!(UiAction::Toggle.short_tag(), "tog");
        assert_eq!(UiAction::Select.short_tag(), "sel");
        assert_eq!(UiAction::Expand.short_tag(), "exp");
        assert_eq!(UiAction::Scroll.short_tag(), "scr");

        assert_eq!(UiLayer::Menu.tag(), "menu");
        assert_eq!(UiLayer::Popover.tag(), "popover");
        assert_eq!(UiLayer::Sheet.tag(), "sheet");
        assert_eq!(UiLayer::Dialog.tag(), "dialog");
        assert!(UiLayer::Menu < UiLayer::Dialog);
    }

    #[test]
    fn scroll_direction_parsing() {
        assert_eq!(ScrollDirection::from_str("up").unwrap(), ScrollDirection::Up);
        assert_eq!(
            ScrollDirection::from_str(" DOWN ").unwrap(),
            ScrollDirection::Down
        );
        assert_eq!(
            ScrollDirection::from_str("Left").unwrap(),
            ScrollDirection::Left
        );
        assert_eq!(
            ScrollDirection::from_str("right").unwrap(),
            ScrollDirection::Right
        );
        assert!(ScrollDirection::from_str("diagonal").is_err());
        assert_eq!(ScrollDirection::Down.to_string(), "down");
    }

    #[test]
    fn default_secret_token_detection() {
        assert!(is_default_secret_token("Password"));
        assert!(is_default_secret_token("Enter OTP code"));
        assert!(is_default_secret_token("user_cvv_field"));
        assert!(is_default_secret_token("PIN"));
        assert!(is_default_secret_token("Enter 4-digit pin"));
        assert!(!is_default_secret_token("Shipping address"));
        assert!(!is_default_secret_token("Loading spinner"));
        assert!(!is_default_secret_token("Save changes"));
    }

    fn base_rect() -> Rect {
        Rect {
            left: 100,
            top: 100,
            right: 200,
            bottom: 140,
        }
    }

    #[test]
    fn verify_live_target_matched_and_role_alias() {
        let res = verify_live_target(
            "button",
            "Save",
            base_rect(),
            "btn",
            "save",
            "btnSave",
            Rect {
                left: 130,
                top: 100,
                right: 230,
                bottom: 140,
            },
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert_eq!(res, TargetVerification::Matched { center: (180, 120) });
    }

    #[test]
    fn verify_live_target_rejects_offscreen_empty_disabled() {
        let off = verify_live_target(
            "btn",
            "OK",
            base_rect(),
            "btn",
            "OK",
            "",
            base_rect(),
            true,
            true,
            false,
            is_default_secret_token,
        );
        assert!(matches!(off, TargetVerification::StaleTarget { ref reason } if reason.contains("offscreen")));

        let empty = verify_live_target(
            "btn",
            "OK",
            base_rect(),
            "btn",
            "OK",
            "",
            Rect::default(),
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(empty, TargetVerification::StaleTarget { ref reason } if reason.contains("empty")));

        let dis = verify_live_target(
            "btn",
            "OK",
            base_rect(),
            "btn",
            "OK",
            "",
            base_rect(),
            false,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(dis, TargetVerification::StaleTarget { ref reason } if reason.contains("disabled")));
    }

    #[test]
    fn verify_live_target_rejects_role_morph_and_destructive_label() {
        let morph = verify_live_target(
            "btn",
            "Continue",
            base_rect(),
            "link",
            "Continue",
            "",
            base_rect(),
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(morph, TargetVerification::StaleTarget { ref reason } if reason.contains("role changed")));

        let destructive = verify_live_target(
            "btn",
            "Cancel",
            base_rect(),
            "btn",
            "Delete all files",
            "",
            base_rect(),
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(
            matches!(destructive, TargetVerification::StaleTarget { ref reason } if reason.contains("destructive") && reason.contains("delete"))
        );

        let benign_change = verify_live_target(
            "btn",
            "Next",
            base_rect(),
            "btn",
            "Finish",
            "",
            base_rect(),
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(benign_change, TargetVerification::StaleTarget { ref reason } if reason.contains("label changed")));
    }

    #[test]
    fn verify_live_target_rejects_center_drift_over_64px() {
        // Exact boundary: 64 px horizontal drift is allowed.
        let at_64 = verify_live_target(
            "btn",
            "Go",
            base_rect(),
            "btn",
            "Go",
            "",
            Rect {
                left: 164,
                top: 100,
                right: 264,
                bottom: 140,
            },
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(at_64, TargetVerification::Matched { .. }));

        // 65 px horizontal drift is rejected.
        let at_65 = verify_live_target(
            "btn",
            "Go",
            base_rect(),
            "btn",
            "Go",
            "",
            Rect {
                left: 165,
                top: 100,
                right: 265,
                bottom: 140,
            },
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(at_65, TargetVerification::StaleTarget { ref reason } if reason.contains("drifted")));

        // Diagonal drift: sqrt(50^2 + 50^2) ~= 71 px > 64 px.
        let diagonal = verify_live_target(
            "btn",
            "Go",
            base_rect(),
            "btn",
            "Go",
            "",
            Rect {
                left: 150,
                top: 150,
                right: 250,
                bottom: 190,
            },
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(diagonal, TargetVerification::StaleTarget { ref reason } if reason.contains("drifted")));
    }

    #[test]
    fn verify_live_target_blocks_protected_and_secret_in_name_and_automation_id() {
        let protected_flag = verify_live_target(
            "edit",
            "Field",
            base_rect(),
            "edit",
            "Field",
            "txt1",
            base_rect(),
            true,
            false,
            true,
            is_default_secret_token,
        );
        assert_eq!(
            protected_flag,
            TargetVerification::ProtectedField {
                name: "[protected]".to_string()
            }
        );

        let secret_name = verify_live_target(
            "edit",
            "Search",
            base_rect(),
            "edit",
            "API Token",
            "box1",
            base_rect(),
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(secret_name, TargetVerification::ProtectedField { .. }));

        let secret_aid = verify_live_target(
            "edit",
            "Code",
            base_rect(),
            "edit",
            "Enter value",
            "txtUserPasswd",
            base_rect(),
            true,
            false,
            false,
            is_default_secret_token,
        );
        assert!(matches!(secret_aid, TargetVerification::ProtectedField { .. }));

        // Custom caller predicate also works.
        let custom = verify_live_target(
            "edit",
            "Note",
            base_rect(),
            "edit",
            "Note",
            "custom_vault_id",
            base_rect(),
            true,
            false,
            false,
            |s| s.contains("vault"),
        );
        assert!(matches!(custom, TargetVerification::ProtectedField { .. }));
    }

    struct MockValueOps {
        has_pattern: bool,
        events: RefCell<Vec<String>>,
    }

    impl SetValueOps for MockValueOps {
        type Pattern = ();

        fn try_get_value_pattern(&self) -> Result<Option<Self::Pattern>, UiaError> {
            self.events.borrow_mut().push("get_pattern".to_string());
            if self.has_pattern {
                Ok(Some(()))
            } else {
                Ok(None)
            }
        }

        fn set_focus(&self) -> Result<(), UiaError> {
            self.events.borrow_mut().push("set_focus".to_string());
            Ok(())
        }

        fn set_pattern_value(&self, _pattern: &Self::Pattern, value: &str) -> Result<(), UiaError> {
            self.events
                .borrow_mut()
                .push(format!("set_value:{value}"));
            Ok(())
        }
    }

    #[test]
    fn set_value_does_not_focus_when_pattern_absent() {
        let ops = MockValueOps {
            has_pattern: false,
            events: RefCell::new(Vec::new()),
        };
        let res = execute_set_value(&ops, "hello").unwrap();
        assert!(!res.used_pattern);
        assert_eq!(*ops.events.borrow(), vec!["get_pattern"]);
    }

    #[test]
    fn set_value_acquires_pattern_before_focus_when_present() {
        let ops = MockValueOps {
            has_pattern: true,
            events: RefCell::new(Vec::new()),
        };
        let res = execute_set_value(&ops, "world").unwrap();
        assert!(res.used_pattern);
        assert_eq!(
            *ops.events.borrow(),
            vec!["get_pattern", "set_focus", "set_value:world"]
        );
    }

    #[test]
    fn modal_safe_invoke_times_out_cleanly() {
        let start = Instant::now();
        let res = run_with_invoke_timeout(Duration::from_millis(80), || {
            std::thread::sleep(Duration::from_millis(350));
            Ok(UiaActionResult {
                used_pattern: true,
                message: "late completion".to_string(),
                center: None,
            })
        })
        .unwrap();
        let elapsed = start.elapsed();
        assert!(res.used_pattern);
        assert!(res.message.contains("modal dialog"));
        assert!(elapsed < Duration::from_millis(300));
    }

    #[test]
    fn modal_safe_invoke_returns_fast_result() {
        let res = run_with_invoke_timeout(Duration::from_millis(450), || {
            Ok(UiaActionResult {
                used_pattern: true,
                message: "ok".to_string(),
                center: Some((12, 34)),
            })
        })
        .unwrap();
        assert!(res.used_pattern);
        assert_eq!(res.message, "ok");
        assert_eq!(res.center, Some((12, 34)));
    }
}

//! Shared clean-room types, error model, and pure-Rust verification helpers
//! for Nikki's Windows UI Automation engine.

use serde::{Deserialize, Serialize};
use std::fmt;
use std::str::FromStr;
use std::sync::mpsc::{self, RecvTimeoutError};
use std::time::Duration;
use thiserror::Error;

/// Default timeout for asynchronous `UiaEngine` requests.
pub const DEFAULT_OP_TIMEOUT_MS: u64 = 2_500;

/// Bounded timeout for `InvokePattern::Invoke()` so modal dialogs cannot hang
/// the UIA worker thread.
pub const MODAL_SAFE_INVOKE_TIMEOUT_MS: u64 = 450;

/// Maximum Euclidean center drift (in pixels) allowed during target verification.
pub const MAX_CENTER_DRIFT_PX: i64 = 64;

/// Action label keywords treated as destructive when a target's label changes.
pub const DESTRUCTIVE_KEYWORDS: &[&str] = &[
    "delete", "remove", "erase", "format", "send", "pay", "buy", "submit",
];

/// Default credential/secret substrings checked against `Name` and `AutomationId`.
pub const DEFAULT_SECRET_KEYWORDS: &[&str] = &[
    "password",
    "passwd",
    "pwd",
    "cvv",
    "cvc",
    "otp",
    "one-time",
    "one time",
    "token",
    "secret",
    "security code",
    "ssn",
    "aadhaar",
    "iban",
    "credit card",
];

/// Screen-space integer rectangle (`[left, top, right, bottom)`).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Rect {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

impl Rect {
    /// Returns the non-negative width of the rectangle.
    pub fn width(&self) -> i32 {
        self.right.saturating_sub(self.left).max(0)
    }

    /// Returns the non-negative height of the rectangle.
    pub fn height(&self) -> i32 {
        self.bottom.saturating_sub(self.top).max(0)
    }

    /// Returns `true` when either width or height is zero or negative.
    pub fn is_empty(&self) -> bool {
        self.right <= self.left || self.bottom <= self.top
    }

    /// Returns the integer center point `(cx, cy)` without overflowing `i32`.
    pub fn center(&self) -> (i32, i32) {
        let cx = i64::from(self.left) + (i64::from(self.right) - i64::from(self.left)) / 2;
        let cy = i64::from(self.top) + (i64::from(self.bottom) - i64::from(self.top)) / 2;
        (cx as i32, cy as i32)
    }

    /// Returns the non-negative area as `i64`.
    pub fn area(&self) -> i64 {
        i64::from(self.width()) * i64::from(self.height())
    }

    /// Returns `true` if `(x, y)` lies within `[left, right) x [top, bottom)`.
    pub fn contains_point(&self, x: i32, y: i32) -> bool {
        !self.is_empty() && x >= self.left && x < self.right && y >= self.top && y < self.bottom
    }

    /// Returns `true` if the two non-empty rectangles overlap with positive area.
    pub fn intersects(&self, other: &Rect) -> bool {
        !self.is_empty()
            && !other.is_empty()
            && self.left < other.right
            && self.right > other.left
            && self.top < other.bottom
            && self.bottom > other.top
    }
}

/// Sanitized UIA hit-test result for a screen-space physical coordinate `(x, y)`.
///
/// Intentionally omits raw UI text/names/values so credential fields never leak.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PointHit {
    pub hwnd: isize,
    pub control_type: String,
    pub role: String,
    pub runtime_id: Vec<i32>,
    pub rect: Rect,
    pub is_enabled: bool,
    pub is_protected: bool,
}

/// Top-level window metadata returned by Win32/UIA enumeration.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct WindowInfo {
    pub hwnd: isize,
    pub title: String,
    pub process_name: String,
    pub class_name: String,
    pub rect: Rect,
    pub is_minimized: bool,
    pub is_maximized: bool,
    pub is_foreground: bool,
    #[serde(default)]
    pub is_hung: bool,
}

/// Supported UI Automation interaction patterns.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UiAction {
    Invoke,
    Value,
    Toggle,
    Select,
    Expand,
    Scroll,
}

impl UiAction {
    /// Returns the compact IPC v1 action tag.
    pub fn short_tag(&self) -> &'static str {
        match self {
            UiAction::Invoke => "inv",
            UiAction::Value => "val",
            UiAction::Toggle => "tog",
            UiAction::Select => "sel",
            UiAction::Expand => "exp",
            UiAction::Scroll => "scr",
        }
    }
}

/// Overlay / container layer classification for a UI node.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UiLayer {
    Menu,
    Popover,
    Sheet,
    Dialog,
}

impl UiLayer {
    /// Returns the compact IPC v1 layer tag.
    pub fn tag(&self) -> &'static str {
        match self {
            UiLayer::Menu => "menu",
            UiLayer::Popover => "popover",
            UiLayer::Sheet => "sheet",
            UiLayer::Dialog => "dialog",
        }
    }
}

/// Captured UI Automation element summary.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct UiNode {
    pub id: String,
    pub role: String,
    pub name: String,
    pub automation_id: String,
    pub value: Option<String>,
    pub state: Option<String>,
    pub rect: Rect,
    pub actions: Vec<UiAction>,
    pub has_focus: bool,
    pub is_enabled: bool,
    pub layer: Option<UiLayer>,
    pub is_protected: bool,
    #[serde(skip)]
    pub runtime_id: Vec<i32>,
}

/// Visible controls of the web page shown in a browser window.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PageSnapshot {
    pub url: String,
    pub title: String,
    pub rect: Rect,
    pub nodes: Vec<UiNode>,
    pub truncated: bool,
}

/// Snapshot of a window's UI Automation control tree.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct UiSnapshot {
    pub window: WindowInfo,
    pub open_windows: Vec<WindowInfo>,
    pub nodes: Vec<UiNode>,
    pub captured_ms: u64,
    pub is_sparse: bool,
}

/// Hard row ceiling for UIA Grid/Table pattern addressing.
pub const MAX_GRID_ROWS: i32 = 200;
/// Hard column ceiling for UIA Grid/Table pattern addressing.
pub const MAX_GRID_COLS: i32 = 50;
/// Hard character ceiling for UIA TextEdit/rich-selection reads.
pub const MAX_RICH_TEXT_CHARS: usize = 4_000;

/// Grid/Table dimensions exposed by `GridPattern`.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct GridInfo {
    pub row_count: i32,
    pub column_count: i32,
}

/// Cell contents and header descriptors addressed via `GridPattern`/`TablePattern`.
///
/// Always omits `text` and sets `is_protected: true` when the cell or container is password-guarded.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct GridCell {
    pub row: i32,
    pub column: i32,
    pub text: Option<String>,
    pub row_span: i32,
    pub column_span: i32,
    pub row_headers: Vec<String>,
    pub column_headers: Vec<String>,
    pub is_protected: bool,
}

/// Actions supported by UIA `WindowPattern` / `TransformPattern`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum WindowPatternAction {
    Close,
    Minimize,
    Maximize,
    Restore,
    Move { x: i32, y: i32 },
    Resize { width: i32, height: i32 },
}

/// Window state metadata reported by UIA `WindowPattern`.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct WindowState {
    pub can_maximize: bool,
    pub can_minimize: bool,
    pub is_modal: bool,
    pub is_topmost: bool,
    pub visual_state: String,
    pub interaction_state: String,
}

/// Bounded rich-editor selection snapshot (strictly password-guarded).
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct TextSelectionSnapshot {
    pub text: String,
    pub start_offset: Option<i32>,
    pub end_offset: Option<i32>,
    pub is_protected: bool,
    pub truncated: bool,
}

/// Validates 0-based `(row, column)` grid coordinates against table bounds and hard ceilings.
pub fn validate_grid_coords(
    row: i32,
    column: i32,
    row_count: i32,
    column_count: i32,
) -> Result<(), UiaError> {
    if row < 0 || column < 0 {
        return Err(UiaError::InvalidArg("grid row and column must be non-negative".into()));
    }
    if row >= MAX_GRID_ROWS || column >= MAX_GRID_COLS {
        return Err(UiaError::InvalidArg(format!(
            "grid coordinate ({row}, {column}) exceeds safe cap ({MAX_GRID_ROWS}x{MAX_GRID_COLS})"
        )));
    }
    if row >= row_count || column >= column_count {
        return Err(UiaError::InvalidArg(format!(
            "grid coordinate ({row}, {column}) out of bounds for {row_count}x{column_count} grid"
        )));
    }
    Ok(())
}

/// Result of re-reading live COM properties for a cached target element.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TargetVerification {
    Matched { center: (i32, i32) },
    StaleTarget { reason: String },
    ProtectedField { name: String },
    NotCached,
}

/// Outcome of a UI Automation pattern invocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UiaActionResult {
    pub used_pattern: bool,
    pub message: String,
    pub center: Option<(i32, i32)>,
}

/// Scroll direction for `ScrollPattern::Scroll`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ScrollDirection {
    Up,
    Down,
    Left,
    Right,
}

impl ScrollDirection {
    /// Returns the lowercase protocol name.
    pub fn as_str(&self) -> &'static str {
        match self {
            ScrollDirection::Up => "up",
            ScrollDirection::Down => "down",
            ScrollDirection::Left => "left",
            ScrollDirection::Right => "right",
        }
    }
}

impl fmt::Display for ScrollDirection {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl FromStr for ScrollDirection {
    type Err = UiaError;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_ascii_lowercase().as_str() {
            "up" => Ok(ScrollDirection::Up),
            "down" => Ok(ScrollDirection::Down),
            "left" => Ok(ScrollDirection::Left),
            "right" => Ok(ScrollDirection::Right),
            other => Err(UiaError::Com(format!(
                "invalid scroll direction: '{other}'"
            ))),
        }
    }
}

/// Error type for `nikki-uia` operations.
///
/// Display strings follow the `code:message` convention mapped by `nikki-ctl`.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum UiaError {
    #[error("not_supported:UI Automation requires Windows")]
    NotSupported,
    #[error("timeout:UIA operation timed out after {0}ms")]
    Timeout(u64),
    #[error("uia_error:UIA worker disconnected")]
    Disconnected,
    #[error("stale_target:{0}")]
    StaleTarget(String),
    #[error("protected_field:Refused to access protected credential field")]
    ProtectedField,
    #[error("pattern_unavailable:{0}")]
    PatternUnavailable(String),
    #[error("invalid_args:{0}")]
    InvalidArg(String),
    #[error("uia_error:{0}")]
    Com(String),
}

/// Default secret-token predicate aligned with Nikki's redaction policy.
///
/// Checks credential substrings plus whole-word `"pin"` so words such as
/// `"shipping"` or `"spinner"` are not falsely flagged.
pub fn is_default_secret_token(text: &str) -> bool {
    let low = text.trim().to_ascii_lowercase();
    if low.is_empty() {
        return false;
    }
    if DEFAULT_SECRET_KEYWORDS.iter().any(|kw| low.contains(kw)) {
        return true;
    }
    low.split(|c: char| !c.is_alphanumeric())
        .any(|word| word == "pin")
}

/// Normalizes UIA role names and short tags into canonical short tags.
pub fn normalize_role_tag(raw: &str) -> String {
    match raw.trim().to_ascii_lowercase().as_str() {
        "button" | "btn" => "btn".to_string(),
        "edit" | "input" | "composer" => "edit".to_string(),
        "combobox" | "combo" => "combo".to_string(),
        "hyperlink" | "link" => "link".to_string(),
        "checkbox" | "chk" => "chk".to_string(),
        "radiobutton" | "radio" | "rad" => "rad".to_string(),
        "tabitem" | "tab" => "tab".to_string(),
        "menuitem" | "menu" => "menu".to_string(),
        "listitem" | "treeitem" | "item" => "item".to_string(),
        "document" | "doc" => "doc".to_string(),
        other => other.to_string(),
    }
}

fn contains_destructive_keyword(text: &str) -> Option<&'static str> {
    let low = text.trim().to_ascii_lowercase();
    if low.is_empty() {
        return None;
    }
    for word in low.split(|c: char| !c.is_alphanumeric()) {
        if let Some(&kw) = DESTRUCTIVE_KEYWORDS.iter().find(|&&kw| kw == word) {
            return Some(kw);
        }
    }
    None
}

/// Pure-Rust live target verifier.
///
/// Checks protected/secret status (across `is_protected`, `live_name`,
/// `live_automation_id`, and `expected_name`), offscreen visibility, empty
/// bounding rect, enabled state, role morphing, label changes (highlighting
/// newly introduced destructive action labels), and center drift exceeding 64 px.
#[allow(clippy::too_many_arguments)]
pub fn verify_live_target(
    expected_role: &str,
    expected_name: &str,
    expected_rect: Rect,
    live_role: &str,
    live_name: &str,
    live_automation_id: &str,
    live_rect: Rect,
    live_enabled: bool,
    live_offscreen: bool,
    is_protected: bool,
    is_secret_fn: impl Fn(&str) -> bool,
) -> TargetVerification {
    if is_protected
        || is_secret_fn(live_name)
        || is_secret_fn(live_automation_id)
        || is_secret_fn(expected_name)
    {
        return TargetVerification::ProtectedField {
            name: "[protected]".to_string(),
        };
    }

    if live_offscreen {
        return TargetVerification::StaleTarget {
            reason: "target is offscreen".to_string(),
        };
    }

    if live_rect.is_empty() {
        return TargetVerification::StaleTarget {
            reason: "target bounding rect is empty".to_string(),
        };
    }

    if !live_enabled {
        return TargetVerification::StaleTarget {
            reason: "target is disabled".to_string(),
        };
    }

    let exp_role_trimmed = expected_role.trim();
    if !exp_role_trimmed.is_empty()
        && normalize_role_tag(exp_role_trimmed) != normalize_role_tag(live_role)
    {
        return TargetVerification::StaleTarget {
            reason: format!(
                "role changed from '{}' to '{}'",
                exp_role_trimmed,
                live_role.trim()
            ),
        };
    }

    let exp_name_trimmed = expected_name.trim();
    let live_name_trimmed = live_name.trim();
    if !exp_name_trimmed.is_empty()
        && !exp_name_trimmed.eq_ignore_ascii_case(live_name_trimmed)
    {
        let exp_destructive = contains_destructive_keyword(exp_name_trimmed);
        let live_destructive = contains_destructive_keyword(live_name_trimmed);
        if let Some(kw) = live_destructive
            && exp_destructive != Some(kw)
        {
            return TargetVerification::StaleTarget {
                reason: format!("destructive label change detected ('{kw}')"),
            };
        }
        return TargetVerification::StaleTarget {
            reason: "target label changed".to_string(),
        };
    }

    if !expected_rect.is_empty() {
        let (ex, ey) = expected_rect.center();
        let (lx, ly) = live_rect.center();
        let dx = i64::from(lx) - i64::from(ex);
        let dy = i64::from(ly) - i64::from(ey);
        let dist_sq = dx.saturating_mul(dx).saturating_add(dy.saturating_mul(dy));
        let max_sq = MAX_CENTER_DRIFT_PX * MAX_CENTER_DRIFT_PX;
        if dist_sq > max_sq {
            let approx_px = (dist_sq as f64).sqrt().round() as i64;
            return TargetVerification::StaleTarget {
                reason: format!("target center drifted {approx_px}px (limit {MAX_CENTER_DRIFT_PX}px)"),
            };
        }
    }

    TargetVerification::Matched {
        center: live_rect.center(),
    }
}

/// Abstract operations for `execute_set_value` so the pattern-before-focus
/// invariant can be verified directly in offline unit tests.
pub trait SetValueOps {
    type Pattern;

    /// Attempts to acquire `ValuePattern` without mutating focus.
    fn try_get_value_pattern(&self) -> Result<Option<Self::Pattern>, UiaError>;

    /// Best-effort keyboard focus call executed only after `ValuePattern` is confirmed.
    fn set_focus(&self) -> Result<(), UiaError>;

    /// Writes `value` through the acquired `ValuePattern`.
    fn set_pattern_value(&self, pattern: &Self::Pattern, value: &str) -> Result<(), UiaError>;
}

/// Sets a control's value while guaranteeing `ValuePattern` is acquired BEFORE
/// calling `SetFocus()`. If `ValuePattern` is absent, returns `used_pattern: false`
/// cleanly without changing keyboard focus.
pub fn execute_set_value<T: SetValueOps>(ops: &T, value: &str) -> Result<UiaActionResult, UiaError> {
    let Some(pattern) = ops.try_get_value_pattern()? else {
        return Ok(UiaActionResult {
            used_pattern: false,
            message: "ValuePattern is unavailable on this element.".to_string(),
            center: None,
        });
    };
    let _ = ops.set_focus();
    ops.set_pattern_value(&pattern, value)?;
    Ok(UiaActionResult {
        used_pattern: true,
        message: "Value updated via ValuePattern.".to_string(),
        center: None,
    })
}

/// Runs a potentially blocking invoke operation on a dedicated thread with a
/// bounded timeout so synchronous modal dialogs cannot stall the UIA worker.
pub fn run_with_invoke_timeout<F>(timeout: Duration, f: F) -> Result<UiaActionResult, UiaError>
where
    F: FnOnce() -> Result<UiaActionResult, UiaError> + Send + 'static,
{
    let (tx, rx) = mpsc::channel();
    std::thread::Builder::new()
        .name("nikki-uia-invoke".to_string())
        .spawn(move || {
            let _ = tx.send(f());
        })
        .map_err(|err| UiaError::Com(format!("failed to spawn invoke thread: {err}")))?;

    match rx.recv_timeout(timeout) {
        Ok(res) => res,
        Err(RecvTimeoutError::Timeout) => Ok(UiaActionResult {
            used_pattern: true,
            message: format!(
                "Invoke dispatched (timed out after {}ms; target may have opened a modal dialog).",
                timeout.as_millis()
            ),
            center: None,
        }),
        Err(RecvTimeoutError::Disconnected) => Err(UiaError::Com(
            "invoke worker thread disconnected before replying".to_string(),
        )),
    }
}

#[cfg(test)]
mod phase5d_types_tests {
    use super::*;

    #[test]
    fn validate_grid_coords_enforces_non_negative_and_ceilings() {
        assert!(validate_grid_coords(0, 0, 10, 5).is_ok());
        assert!(validate_grid_coords(-1, 0, 10, 5).is_err());
        assert!(validate_grid_coords(0, -1, 10, 5).is_err());
        assert!(validate_grid_coords(10, 0, 10, 5).is_err());
        assert!(validate_grid_coords(0, 5, 10, 5).is_err());
        assert!(validate_grid_coords(MAX_GRID_ROWS, 0, 500, 100).is_err());
        assert!(validate_grid_coords(0, MAX_GRID_COLS, 500, 100).is_err());
        let err = validate_grid_coords(-1, 0, 10, 5).unwrap_err();
        assert!(err.to_string().starts_with("invalid_args:"));
    }

    #[test]
    fn phase5d_structs_default_safely() {
        let cell = GridCell::default();
        assert!(cell.text.is_none());
        let sel = TextSelectionSnapshot::default();
        assert!(sel.text.is_empty());
        assert!(!sel.truncated);
    }
}

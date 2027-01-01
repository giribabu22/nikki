//! Strict JSON-lines protocol, validation, and sanitization for `nikki-ctl`.
//!
//! Supported operations (protocol version `"1"`, additive):
//!   - `ping`
//!   - `observe`
//!   - `list_windows`
//!   - `query_controls`
//!   - `query_focused`
//!   - `element_from_point`
//!   - `list_browser_tabs`
//!   - `activate_browser_tab`
//!   - `verify_target`
//!   - `invoke_control`
//!   - `set_value`
//!   - `toggle`
//!   - `select`
//!   - `expand`
//!   - `focus`
//!   - `scroll`
//!   - `cv_wait_transition`
//!   - `stop_release_inputs`
//!   - `shutdown`
//!
//! No arbitrary shell commands, no URL shell launch fallback, and no raw UI
//! password/secret field values are emitted on stdout.
//! Note: guarded `native_action` (including bounded `run_steps`), `pointer`,
//! `scene`, `find_control`, `act`, and browser `find_browser`/`read_page`/`page_input`
//! are supported under protocol version `"1"`.

use nikki_browser::BrowserTab;
#[cfg(test)]
pub use nikki_browser::BROWSER_PROCESS_STEMS;
pub use nikki_browser::is_browser_process_exact;
use nikki_uia::{Rect, TargetVerification, UiNode, UiSnapshot, WindowInfo};
use nikki_vision::CvTransitionReport;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashSet;

pub const PROTOCOL_VERSION: &str = "1";
pub const MAX_LINE_BYTES: usize = 65_536;
pub const MAX_ID_LEN: usize = 128;
pub const DEFAULT_TIMEOUT_MS: u64 = 2_500;
pub const MIN_TIMEOUT_MS: u64 = 100;
pub const MAX_TIMEOUT_MS: u64 = 10_000;
pub const DEFAULT_MAX_NODES: usize = 60;
pub const MAX_NODES_CAP: usize = 200;
pub const DEFAULT_WINDOWS_LIMIT: usize = 50;
pub const MAX_WINDOWS_CAP: usize = 100;
pub const DEFAULT_CONTROLS_LIMIT: usize = 30;
pub const MAX_CONTROLS_CAP: usize = 100;
pub const MAX_ROLES_LEN: usize = 12;
pub const MAX_NAME_HINT_LEN: usize = 120;
pub const MAX_TAB_QUERY_LEN: usize = 120;
pub const MAX_TABS_CAP: usize = 100;
pub const MAX_ELEMENT_ID_LEN: usize = 32;
pub const MAX_EXPECTED_ROLE_LEN: usize = 24;
pub const MAX_EXPECTED_NAME_LEN: usize = 80;
pub const MAX_SET_VALUE_LEN: usize = 4_000;
const ALLOWED_SCROLL_DIRECTIONS: &[&str] = &["up", "down", "left", "right"];
pub const DEFAULT_CV_TIMEOUT_MS: u64 = 1_500;
pub const MIN_CV_TIMEOUT_MS: u64 = 100;
pub const MAX_CV_TIMEOUT_MS: u64 = 5_000;
pub const DEFAULT_CV_SETTLE_MS: u64 = 200;
pub const MIN_CV_SETTLE_MS: u64 = 50;
pub const MAX_CV_SETTLE_MS: u64 = 1_000;
pub const MAX_TITLE_CHARS: usize = 120;
const MAX_PROCESS_NAME_CHARS: usize = 64;
const MAX_NODE_NAME_CHARS: usize = 80;
const MAX_AUTOMATION_ID_CHARS: usize = 64;
const MAX_VERIFY_REASON_CHARS: usize = 120;
const MAX_INVOKE_MSG_CHARS: usize = 160;

const ALLOWED_ROLES: &[&str] = &[
    "btn",
    "button",
    "edit",
    "input",
    "composer",
    "combo",
    "combobox",
    "link",
    "hyperlink",
    "chk",
    "checkbox",
    "rad",
    "radio",
    "tab",
    "tabitem",
    "menu",
    "menuitem",
    "item",
    "listitem",
    "doc",
    "document",
    "text",
    "group",
    "slider",
];

const BLOCKED_PROCESS_STEMS: &[&str] = &[
    "consent",
    "logonui",
    "credentialuibroker",
    "lockapp",
];

const ADMIN_BLOCKED_STEMS: &[&str] = &[
    "taskmgr",
    "regedit",
    "mmc",
    "secpol",
    "gpedit",
];

const PASSWORD_MANAGER_STEMS: &[&str] = &[
    "1password",
    "bitwarden",
    "keepass",
    "keepassxc",
    "lastpass",
    "dashlane",
    "enpass",
    "nordpass",
    "roboform",
    "protonpass",
    "keeper",
    "keypass",
];

const PRIVATE_PROCESS_STEMS: &[&str] = &["tor"];

const SECRET_NAME_KEYWORDS: &[&str] = &[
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

const SYSTEM_BLOCKED_TITLES: &[&str] = &[
    "user account control",
    "windows security",
    "windows default lock screen",
    "credential manager",
];

const PRIVATE_WINDOW_TITLES: &[&str] = &[
    "inprivate",
    "incognito",
    "private browsing",
    "private window",
    "tor browser",
    "password manager",
    "proton pass",
    "keeper vault",
    "keeper security",
];

const PRIVATE_BROWSER_MARKERS: &[&str] = &[
    "(private)",
    "[private]",
    "- private",
    "— private",
    "– private",
    "private - brave",
    "private - opera",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Operation {
    Ping,
    Observe {
        hwnd: isize,
        max_nodes: usize,
    },
    ObserveAndCapture {
        hwnd: isize,
        max_nodes: usize,
        mode: Option<String>,
        out_dir: Option<String>,
        max_edge: Option<u32>,
        quality: Option<u8>,
        region: Option<[i32; 4]>,
    },
    ListWindows {
        limit: usize,
    },
    QueryControls {
        hwnd: isize,
        roles: Vec<String>,
        name_hint: Option<String>,
        limit: usize,
    },
    QueryFocused,
    ElementFromPoint {
        x: i32,
        y: i32,
        expected_hwnd: Option<isize>,
    },
    ListBrowserTabs {
        hwnd: isize,
    },
    ActivateBrowserTab {
        hwnd: isize,
        query: String,
    },
    VerifyTarget {
        element_id: String,
        expected_role: String,
        expected_name: String,
        expected_rect: [i32; 4],
    },
    InvokeControl {
        element_id: String,
        expected_role: Option<String>,
        expected_name: Option<String>,
        expected_rect: Option<[i32; 4]>,
    },
    SetValue {
        element_id: String,
        value: String,
        expected_role: Option<String>,
        expected_name: Option<String>,
        expected_rect: Option<[i32; 4]>,
    },
    Toggle {
        element_id: String,
        expected_role: Option<String>,
        expected_name: Option<String>,
        expected_rect: Option<[i32; 4]>,
    },
    Select {
        element_id: String,
        expected_role: Option<String>,
        expected_name: Option<String>,
        expected_rect: Option<[i32; 4]>,
    },
    Expand {
        element_id: String,
        expand: bool,
        expected_role: Option<String>,
        expected_name: Option<String>,
        expected_rect: Option<[i32; 4]>,
    },
    Focus {
        element_id: String,
        expected_role: Option<String>,
        expected_name: Option<String>,
        expected_rect: Option<[i32; 4]>,
    },
    Scroll {
        element_id: String,
        direction: String,
        expected_role: Option<String>,
        expected_name: Option<String>,
        expected_rect: Option<[i32; 4]>,
    },
    CvWaitTransition {
        timeout_ms: u64,
        settle_ms: u64,
    },
    NativeAction(crate::native_actions::NativeRequest),
    Watched(crate::native_actions::NativeRequest),
    Scene(crate::act::SceneRequest),
    FindControl(crate::act::FindRequest),
    Act(crate::act::ActRequest),
    Pointer { event: String, x: i32, y: i32 },
    FindBrowser { browser: String },
    ReadPage { hwnd: isize, max_nodes: usize },
    PageInput {
        element_id: String,
        event: String,
        text: String,
        submit: bool,
        expected_role: String,
        expected_name: String,
        expected_rect: [i32; 4],
    },
    GridInfo {
        element_id: String,
    },
    GridCell {
        element_id: String,
        row: i32,
        column: i32,
    },
    WindowPatternState {
        element_id: String,
    },
    WindowPatternAction {
        element_id: String,
        action: nikki_uia::WindowPatternAction,
    },
    ReadTextSelection {
        element_id: String,
        max_chars: usize,
    },
    ClipboardFormats,
    ClipboardReadFiles {
        max_files: usize,
    },
    ClipboardWriteFiles {
        paths: Vec<String>,
    },
    StopReleaseInputs,
    Shutdown,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ValidRequest {
    pub id: String,
    pub op: Operation,
    pub timeout_ms: u64,
    pub timeout_explicit: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProtocolError {
    pub id: Option<String>,
    pub code: &'static str,
    pub message: String,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawFindBrowser {
    #[serde(default)]
    browser: String,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawPointer {
    event: String,
    #[serde(default)]
    x: i32,
    #[serde(default)]
    y: i32,
}

#[derive(Debug, Deserialize)]
struct RawRequest {
    id: Option<Value>,
    op: Option<Value>,
    #[serde(default)]
    args: Option<Value>,
    #[serde(default)]
    timeout_ms: Option<Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ResponseError {
    pub code: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ResponseEnvelope {
    pub id: Option<String>,
    pub ok: bool,
    pub protocol_version: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub result: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<ResponseError>,
}

impl ResponseEnvelope {
    pub fn ok(id: String, result: Value) -> Self {
        Self {
            id: Some(id),
            ok: true,
            protocol_version: PROTOCOL_VERSION.to_string(),
            result: Some(result),
            error: None,
        }
    }

    pub fn err(id: Option<String>, code: &str, message: impl Into<String>) -> Self {
        Self {
            id,
            ok: false,
            protocol_version: PROTOCOL_VERSION.to_string(),
            result: None,
            error: Some(ResponseError {
                code: code.to_string(),
                message: message.into(),
            }),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SafeWindow {
    pub hwnd: isize,
    pub title: String,
    pub process_name: String,
    pub process: String,
    pub rect: [i32; 4],
    pub is_minimized: bool,
    pub is_maximized: bool,
    pub is_foreground: bool,
    #[serde(default)]
    pub is_hung: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pid: Option<u32>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SafeBrowserTab {
    pub title: String,
    pub is_selected: bool,
    pub hwnd: isize,
    pub process_name: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SafeNode {
    pub id: String,
    pub role: String,
    pub name: String,
    #[serde(skip_serializing_if = "String::is_empty")]
    pub automation_id: String,
    pub rect: [i32; 4],
    pub actions: Vec<String>,
    pub has_focus: bool,
    pub is_enabled: bool,
    pub is_protected: bool,
    pub has_value: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub state: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub layer: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SafeSnapshot {
    pub window: SafeWindow,
    pub nodes: Vec<SafeNode>,
    pub open_windows_count: usize,
    pub captured_ms: u64,
    pub is_sparse: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SafeVerifyResult {
    pub status: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub center: Option<[i32; 2]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SafeCvTransition {
    pub changed: bool,
    pub settled: bool,
    pub onset_ms: Option<u64>,
    pub total_ms: u64,
    pub changed_tiles: usize,
    pub window_switched: bool,
    pub frames_sampled: usize,
}

pub fn truncate_chars(text: &str, max_chars: usize) -> String {
    let cleaned: String = text
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    let trimmed = cleaned.trim();
    if trimmed.chars().count() <= max_chars {
        return trimmed.to_string();
    }
    trimmed.chars().take(max_chars).collect()
}

pub fn process_stem(process_name: &str) -> String {
    let lower = process_name.trim().to_ascii_lowercase();
    lower.strip_suffix(".exe").unwrap_or(&lower).trim().to_string()
}

// Browser process allowlist and exact matcher are re-exported from `nikki_browser`
// so there is a single source of truth across the workspace.

fn matches_password_manager_title(title_low: &str, stem: &str) -> bool {
    if stem == "keeper" {
        return title_low
            .split(|c: char| !c.is_alphanumeric())
            .any(|w| w == "keeper");
    }
    title_low.contains(stem)
}

pub fn is_sensitive_tab_title(title: &str) -> bool {
    let trimmed = title.trim();
    if trimmed.is_empty() {
        return false;
    }
    let title_low = trimmed.to_ascii_lowercase();
    nikki_browser::is_sensitive_tab_title(trimmed)
        || PRIVATE_WINDOW_TITLES.iter().any(|t| title_low.contains(t))
        || PRIVATE_BROWSER_MARKERS.iter().any(|m| title_low.contains(m))
        || PASSWORD_MANAGER_STEMS
            .iter()
            .any(|p| matches_password_manager_title(&title_low, p))
}

pub fn is_private_window(info: &WindowInfo) -> bool {
    let stem = process_stem(&info.process_name);
    if PRIVATE_PROCESS_STEMS.contains(&stem.as_str()) {
        return true;
    }
    let title_low = info.title.trim().to_ascii_lowercase();
    if PRIVATE_WINDOW_TITLES.iter().any(|t| title_low.contains(t)) {
        return true;
    }
    if is_browser_process_exact(&info.process_name)
        && (PRIVATE_BROWSER_MARKERS.iter().any(|m| title_low.contains(m))
            || nikki_browser::is_sensitive_tab_title(&info.title))
    {
        return true;
    }
    false
}

pub fn is_blocked_window(info: &WindowInfo, pid: Option<u32>, exclude_pids: &HashSet<u32>) -> Option<&'static str> {
    if let Some(p) = pid {
        if exclude_pids.contains(&p) || p == std::process::id() {
            return Some("excluded_self_pid");
        }
    } else if cfg!(windows) {
        return Some("unverified_window");
    }
    let stem = process_stem(&info.process_name);
    if BLOCKED_PROCESS_STEMS.contains(&stem.as_str()) {
        return Some("blocked_system_process");
    }
    if ADMIN_BLOCKED_STEMS.contains(&stem.as_str()) {
        return Some("blocked_admin_process");
    }
    if PASSWORD_MANAGER_STEMS.contains(&stem.as_str()) {
        return Some("blocked_password_manager");
    }
    if info.class_name == "Credential Dialog Xaml Host" {
        return Some("blocked_credential_dialog");
    }
    let title_low = info.title.trim().to_ascii_lowercase();
    if SYSTEM_BLOCKED_TITLES.iter().any(|t| title_low.contains(t)) {
        return Some("blocked_system_title");
    }
    if PASSWORD_MANAGER_STEMS
        .iter()
        .any(|t| matches_password_manager_title(&title_low, t))
    {
        return Some("blocked_password_manager");
    }
    if is_private_window(info) {
        return Some("blocked_private_window");
    }
    if stem.is_empty() {
        return Some("unverified_window");
    }
    None
}

pub(crate) fn is_secret_token(text: &str) -> bool {
    let low = text.trim().to_ascii_lowercase();
    if low.is_empty() {
        return false;
    }
    if SECRET_NAME_KEYWORDS.iter().any(|kw| low.contains(kw)) {
        return true;
    }
    // Whole-word check for short "pin" so "shipping"/"spinner" are not false positives.
    low.split(|c: char| !c.is_alphanumeric()).any(|w| w == "pin")
}

pub fn sanitize_window(info: &WindowInfo, pid: Option<u32>) -> SafeWindow {
    let stem = process_stem(&info.process_name);
    SafeWindow {
        hwnd: info.hwnd,
        title: truncate_chars(&info.title, MAX_TITLE_CHARS),
        process_name: truncate_chars(&info.process_name, MAX_PROCESS_NAME_CHARS),
        process: stem,
        rect: rect_to_array(info.rect),
        is_minimized: info.is_minimized,
        is_maximized: info.is_maximized,
        is_foreground: info.is_foreground,
        is_hung: info.is_hung,
        pid,
    }
}

pub fn sanitize_browser_tab(tab: &BrowserTab) -> SafeBrowserTab {
    SafeBrowserTab {
        title: truncate_chars(&tab.title, MAX_TITLE_CHARS),
        is_selected: tab.is_active,
        hwnd: tab.window_hwnd,
        process_name: truncate_chars(&tab.process_name, MAX_PROCESS_NAME_CHARS),
    }
}

pub fn sanitize_node(node: &UiNode) -> SafeNode {
    let is_protected = node.is_protected
        || is_secret_token(&node.name)
        || is_secret_token(&node.automation_id);
    // Never emit raw control values (aligns with Nikki ui_policy.for_model).
    let has_value = node.value.as_ref().is_some_and(|v| !v.is_empty());
    let name = if is_protected {
        "[protected]".to_string()
    } else {
        truncate_chars(&node.name, MAX_NODE_NAME_CHARS)
    };
    SafeNode {
        id: truncate_chars(&node.id, MAX_ELEMENT_ID_LEN),
        role: truncate_chars(&node.role, MAX_EXPECTED_ROLE_LEN),
        name,
        automation_id: if is_protected {
            String::new()
        } else {
            truncate_chars(&node.automation_id, MAX_AUTOMATION_ID_CHARS)
        },
        rect: rect_to_array(node.rect),
        actions: node.actions.iter().map(|a| a.short_tag().to_string()).collect(),
        has_focus: node.has_focus,
        is_enabled: node.is_enabled,
        is_protected,
        has_value,
        state: node.state.as_deref().map(|s| truncate_chars(s, 48)),
        layer: node.layer.map(|l| l.tag().to_string()),
    }
}

pub fn sanitize_snapshot(snap: &UiSnapshot, win_pid: Option<u32>, max_nodes: usize) -> SafeSnapshot {
    let cap = max_nodes.min(MAX_NODES_CAP);
    SafeSnapshot {
        window: sanitize_window(&snap.window, win_pid),
        nodes: snap.nodes.iter().take(cap).map(sanitize_node).collect(),
        open_windows_count: snap.open_windows.len(),
        captured_ms: snap.captured_ms,
        is_sparse: snap.is_sparse,
    }
}

pub fn sanitize_verify_result(result: &TargetVerification) -> SafeVerifyResult {
    match result {
        TargetVerification::Matched { center: (x, y) } => SafeVerifyResult {
            status: "matched".to_string(),
            center: Some([*x, *y]),
            reason: None,
        },
        TargetVerification::StaleTarget { reason } => SafeVerifyResult {
            status: "stale".to_string(),
            center: None,
            reason: Some(truncate_chars(reason, MAX_VERIFY_REASON_CHARS)),
        },
        // Never leak password/credential field names.
        TargetVerification::ProtectedField { name: _ } => SafeVerifyResult {
            status: "protected".to_string(),
            center: None,
            reason: Some("Protected credential field.".to_string()),
        },
        TargetVerification::NotCached => SafeVerifyResult {
            status: "not_cached".to_string(),
            center: None,
            reason: None,
        },
    }
}

pub fn sanitize_invoke_message(msg: &str) -> String {
    truncate_chars(msg, MAX_INVOKE_MSG_CHARS)
}

pub fn sanitize_cv_report(report: &CvTransitionReport) -> SafeCvTransition {
    SafeCvTransition {
        changed: report.changed,
        settled: report.settled,
        onset_ms: report.onset_ms,
        total_ms: report.total_ms,
        changed_tiles: report.changed_tiles,
        window_switched: report.window_switched,
        frames_sampled: report.frames_sampled,
    }
}

pub fn array_to_rect(r: [i32; 4]) -> Rect {
    Rect {
        left: r[0],
        top: r[1],
        right: r[2],
        bottom: r[3],
    }
}

fn rect_to_array(r: Rect) -> [i32; 4] {
    [r.left, r.top, r.right, r.bottom]
}

fn validate_id(raw: Option<Value>) -> Result<String, ProtocolError> {
    let Some(val) = raw else {
        return Err(ProtocolError {
            id: None,
            code: "invalid_request",
            message: "Missing required string field 'id'.".to_string(),
        });
    };
    let Some(s) = val.as_str() else {
        return Err(ProtocolError {
            id: None,
            code: "invalid_request",
            message: "Field 'id' must be a non-empty string.".to_string(),
        });
    };
    let trimmed = s.trim();
    if trimmed.is_empty() || trimmed.len() > MAX_ID_LEN {
        return Err(ProtocolError {
            id: None,
            code: "invalid_request",
            message: format!("Field 'id' length must be between 1 and {MAX_ID_LEN}."),
        });
    }
    if !trimmed.chars().all(|c| c.is_ascii_graphic()) {
        return Err(ProtocolError {
            id: None,
            code: "invalid_request",
            message: "Field 'id' must contain printable ASCII characters only.".to_string(),
        });
    }
    Ok(trimmed.to_string())
}

fn parse_u64_bounded(
    args: &serde_json::Map<String, Value>,
    key: &str,
    default: u64,
    min: u64,
    max: u64,
    id: &str,
) -> Result<u64, ProtocolError> {
    match args.get(key) {
        None | Some(Value::Null) => Ok(default),
        Some(v) => {
            let Some(n) = v.as_u64() else {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: format!("Argument '{key}' must be an unsigned integer."),
                });
            };
            if n < min || n > max {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: format!("Argument '{key}' must be in range {min}..={max}."),
                });
            }
            Ok(n)
        }
    }
}

fn parse_hwnd(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<isize, ProtocolError> {
    match args.get("hwnd") {
        None | Some(Value::Null) => Ok(0),
        Some(v) => {
            let Some(n) = v.as_i64() else {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: "Argument 'hwnd' must be a non-negative integer.".to_string(),
                });
            };
            if n < 0 {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: "Argument 'hwnd' must be >= 0.".to_string(),
                });
            }
            isize::try_from(n).map_err(|_| ProtocolError {
                id: Some(id.to_string()),
                code: "invalid_args",
                message: "Argument 'hwnd' overflows platform pointer size.".to_string(),
            })
        }
    }
}

fn parse_element_id(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<String, ProtocolError> {
    let Some(v) = args.get("element_id") else {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Missing required string argument 'element_id'.".to_string(),
        });
    };
    let Some(s) = v.as_str() else {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'element_id' must be a non-empty string.".to_string(),
        });
    };
    let trimmed = s.trim();
    if trimmed.is_empty() || trimmed.len() > MAX_ELEMENT_ID_LEN {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: format!("Argument 'element_id' length must be between 1 and {MAX_ELEMENT_ID_LEN}."),
        });
    }
    if !trimmed.chars().all(|c| c.is_ascii_graphic()) {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'element_id' must contain printable ASCII characters only.".to_string(),
        });
    }
    Ok(trimmed.to_string())
}

fn parse_expected_role(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<Option<String>, ProtocolError> {
    match args.get("expected_role") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => {
            let trimmed = s.trim();
            if trimmed.chars().count() > MAX_EXPECTED_ROLE_LEN {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: format!("Argument 'expected_role' exceeds {MAX_EXPECTED_ROLE_LEN} characters."),
                });
            }
            if trimmed.is_empty() {
                return Ok(None);
            }
            if !trimmed
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
            {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: "Argument 'expected_role' contains invalid characters.".to_string(),
                });
            }
            Ok(Some(trimmed.to_ascii_lowercase()))
        }
        Some(_) => Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'expected_role' must be a string.".to_string(),
        }),
    }
}

fn parse_expected_name(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<Option<String>, ProtocolError> {
    match args.get("expected_name") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => {
            if s.chars().any(|c| c.is_control()) {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: "Argument 'expected_name' must not contain control characters.".to_string(),
                });
            }
            let trimmed = s.trim();
            if trimmed.chars().count() > MAX_EXPECTED_NAME_LEN {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: format!("Argument 'expected_name' exceeds {MAX_EXPECTED_NAME_LEN} characters."),
                });
            }
            if trimmed.is_empty() {
                Ok(None)
            } else {
                Ok(Some(trimmed.to_string()))
            }
        }
        Some(_) => Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'expected_name' must be a string.".to_string(),
        }),
    }
}

fn parse_expected_rect(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<Option<[i32; 4]>, ProtocolError> {
    match args.get("expected_rect") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Array(items)) => {
            if items.len() != 4 {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: "Argument 'expected_rect' must be a 4-element integer array [left, top, right, bottom].".to_string(),
                });
            }
            let mut coords = [0i32; 4];
            for (i, item) in items.iter().enumerate() {
                let Some(n) = item.as_i64() else {
                    return Err(ProtocolError {
                        id: Some(id.to_string()),
                        code: "invalid_args",
                        message: "Argument 'expected_rect' entries must be integers.".to_string(),
                    });
                };
                coords[i] = i32::try_from(n).map_err(|_| ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: "Argument 'expected_rect' entry overflows i32.".to_string(),
                })?;
            }
            if coords[2] < coords[0] || coords[3] < coords[1] {
                return Err(ProtocolError {
                    id: Some(id.to_string()),
                    code: "invalid_args",
                    message: "Argument 'expected_rect' must satisfy right >= left and bottom >= top.".to_string(),
                });
            }
            Ok(Some(coords))
        }
        Some(_) => Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'expected_rect' must be a 4-element integer array.".to_string(),
        }),
    }
}

fn parse_tab_query(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<String, ProtocolError> {
    let Some(v) = args.get("query") else {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Missing required string argument 'query'.".to_string(),
        });
    };
    let Some(s) = v.as_str() else {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'query' must be a non-empty string.".to_string(),
        });
    };
    if s.chars().any(|c| c.is_control()) {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'query' must not contain control characters.".to_string(),
        });
    }
    let trimmed = s.trim();
    let len = trimmed.chars().count();
    if len == 0 || len > MAX_TAB_QUERY_LEN {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: format!("Argument 'query' length must be between 1 and {MAX_TAB_QUERY_LEN} characters."),
        });
    }
    Ok(trimmed.to_string())
}

fn parse_set_value(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<String, ProtocolError> {
    let Some(v) = args.get("value") else {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Missing required string argument 'value'.".to_string(),
        });
    };
    let Some(s) = v.as_str() else {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'value' must be a string.".to_string(),
        });
    };
    if s.contains('\0') {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'value' must not contain null bytes.".to_string(),
        });
    }
    if s.chars().count() > MAX_SET_VALUE_LEN {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: format!("Argument 'value' exceeds {MAX_SET_VALUE_LEN} characters."),
        });
    }
    Ok(s.to_string())
}

fn parse_expand_flag(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<bool, ProtocolError> {
    match args.get("expand") {
        None | Some(Value::Null) => Ok(true),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'expand' must be a boolean.".to_string(),
        }),
    }
}

fn parse_scroll_direction(
    args: &serde_json::Map<String, Value>,
    id: &str,
) -> Result<String, ProtocolError> {
    let Some(v) = args.get("direction") else {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Missing required string argument 'direction'.".to_string(),
        });
    };
    let Some(s) = v.as_str() else {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'direction' must be a string.".to_string(),
        });
    };
    let norm = s.trim().to_ascii_lowercase();
    if !ALLOWED_SCROLL_DIRECTIONS.contains(&norm.as_str()) {
        return Err(ProtocolError {
            id: Some(id.to_string()),
            code: "invalid_args",
            message: "Argument 'direction' must be one of: up, down, left, right.".to_string(),
        });
    }
    Ok(norm)
}

fn reject_unknown_keys(
    args: &serde_json::Map<String, Value>,
    allowed: &[&str],
    op_name: &str,
    id: &str,
) -> Result<(), ProtocolError> {
    for key in args.keys() {
        if !allowed.contains(&key.as_str()) {
            return Err(ProtocolError {
                id: Some(id.to_string()),
                code: "invalid_args",
                message: format!("Unknown argument '{key}' for operation '{op_name}'."),
            });
        }
    }
    Ok(())
}

fn parse_strict<T: serde::de::DeserializeOwned>(
    args: &serde_json::Map<String, Value>,
    id: &str,
    what: &str,
    check: impl FnOnce(&T) -> Result<(), &'static str>,
) -> Result<T, ProtocolError> {
    let invalid = |message: String| ProtocolError { id: Some(id.to_string()), code: "invalid_args", message };
    let request: T = serde_json::from_value(Value::Object(args.clone())).map_err(|_| invalid(format!("Invalid {what} schema.")))?;
    check(&request).map_err(|message| invalid(message.to_string()))?;
    Ok(request)
}

pub fn parse_request_line(line: &str) -> Result<ValidRequest, ProtocolError> {
    if line.len() > MAX_LINE_BYTES {
        return Err(ProtocolError {
            id: None,
            code: "request_too_large",
            message: format!("Request line exceeds {MAX_LINE_BYTES} bytes."),
        });
    }
    let raw: RawRequest = serde_json::from_str(line).map_err(|e| ProtocolError {
        id: None,
        code: "invalid_json",
        message: format!("Malformed JSON request: {e}"),
    })?;
    let id = validate_id(raw.id)?;

    let (timeout_ms, timeout_explicit) = match raw.timeout_ms {
        None | Some(Value::Null) => (DEFAULT_TIMEOUT_MS, false),
        Some(v) => {
            let Some(n) = v.as_u64() else {
                return Err(ProtocolError {
                    id: Some(id),
                    code: "invalid_args",
                    message: "Field 'timeout_ms' must be an unsigned integer.".to_string(),
                });
            };
            (n.clamp(MIN_TIMEOUT_MS, MAX_TIMEOUT_MS), true)
        }
    };

    let Some(op_str) = raw.op.as_ref().and_then(|v| v.as_str()) else {
        return Err(ProtocolError {
            id: Some(id),
            code: "invalid_request",
            message: "Missing required string field 'op'.".to_string(),
        });
    };

    let empty_map = serde_json::Map::new();
    let args = match raw.args.as_ref() {
        None | Some(Value::Null) => &empty_map,
        Some(Value::Object(m)) => m,
        Some(_) => {
            return Err(ProtocolError {
                id: Some(id),
                code: "invalid_args",
                message: "Field 'args' must be a JSON object.".to_string(),
            });
        }
    };

    let op = match op_str {
        "ping" => {
            reject_unknown_keys(args, &[], "ping", &id)?;
            Operation::Ping
        }
        "stop_release_inputs" => {
            reject_unknown_keys(args, &[], "stop_release_inputs", &id)?;
            Operation::StopReleaseInputs
        }
        "shutdown" => {
            reject_unknown_keys(args, &[], "shutdown", &id)?;
            Operation::Shutdown
        }
        "list_windows" => {
            reject_unknown_keys(args, &["limit"], "list_windows", &id)?;
            let limit =
                parse_u64_bounded(args, "limit", DEFAULT_WINDOWS_LIMIT as u64, 1, MAX_WINDOWS_CAP as u64, &id)?
                    as usize;
            Operation::ListWindows { limit }
        }
        "observe" => {
            reject_unknown_keys(args, &["hwnd", "max_nodes"], "observe", &id)?;
            let hwnd = parse_hwnd(args, &id)?;
            let max_nodes =
                parse_u64_bounded(args, "max_nodes", DEFAULT_MAX_NODES as u64, 1, MAX_NODES_CAP as u64, &id)?
                    as usize;
            Operation::Observe { hwnd, max_nodes }
        }
        "observe_and_capture" => {
            reject_unknown_keys(
                args,
                &["hwnd", "max_nodes", "mode", "out_dir", "max_edge", "quality", "region"],
                "observe_and_capture",
                &id,
            )?;
            let hwnd = parse_hwnd(args, &id)?;
            let max_nodes =
                parse_u64_bounded(args, "max_nodes", DEFAULT_MAX_NODES as u64, 1, MAX_NODES_CAP as u64, &id)?
                    as usize;
            let mode = match args.get("mode") {
                None | Some(Value::Null) => None,
                Some(Value::String(s)) => Some(s.clone()),
                _ => {
                    return Err(ProtocolError {
                        id: Some(id),
                        code: "invalid_args",
                        message: "'mode' must be a string.".into(),
                    })
                }
            };
            let out_dir = match args.get("out_dir") {
                None | Some(Value::Null) => None,
                Some(Value::String(s)) => Some(s.clone()),
                _ => {
                    return Err(ProtocolError {
                        id: Some(id),
                        code: "invalid_args",
                        message: "'out_dir' must be a string.".into(),
                    })
                }
            };
            let max_edge = match args.get("max_edge") {
                None | Some(Value::Null) => None,
                Some(_) => Some(parse_u64_bounded(
                    args,
                    "max_edge",
                    1280,
                    128,
                    4096,
                    &id,
                ).map(|n| n as u32)?),
            };
            let quality = match args.get("quality") {
                None | Some(Value::Null) => None,
                Some(_) => Some(parse_u64_bounded(args, "quality", 75, 30, 95, &id).map(|n| n as u8)?),
            };
            let region = match args.get("region") {
                None | Some(Value::Null) => None,
                Some(Value::Array(items)) if items.len() == 4 => {
                    let mut out = [0i32; 4];
                    for (i, item) in items.iter().enumerate() {
                        let Some(n) = item.as_i64().and_then(|v| i32::try_from(v).ok()) else {
                            return Err(ProtocolError {
                                id: Some(id),
                                code: "invalid_args",
                                message: "'region' entries must be 32-bit integers.".into(),
                            });
                        };
                        out[i] = n;
                    }
                    Some(out)
                }
                _ => {
                    return Err(ProtocolError {
                        id: Some(id),
                        code: "invalid_args",
                        message: "'region' must be a 4-integer array.".into(),
                    })
                }
            };
            Operation::ObserveAndCapture { hwnd, max_nodes, mode, out_dir, max_edge, quality, region }
        }
        "query_controls" => {
            reject_unknown_keys(args, &["hwnd", "roles", "name_hint", "limit"], "query_controls", &id)?;
            let hwnd = parse_hwnd(args, &id)?;
            let limit = parse_u64_bounded(
                args,
                "limit",
                DEFAULT_CONTROLS_LIMIT as u64,
                1,
                MAX_CONTROLS_CAP as u64,
                &id,
            )? as usize;

            let roles = match args.get("roles") {
                None | Some(Value::Null) => Vec::new(),
                Some(Value::Array(items)) => {
                    if items.len() > MAX_ROLES_LEN {
                        return Err(ProtocolError {
                            id: Some(id),
                            code: "invalid_args",
                            message: format!("Argument 'roles' may contain at most {MAX_ROLES_LEN} entries."),
                        });
                    }
                    let mut parsed = Vec::with_capacity(items.len());
                    for item in items {
                        let Some(r) = item.as_str() else {
                            return Err(ProtocolError {
                                id: Some(id),
                                code: "invalid_args",
                                message: "Every entry in 'roles' must be a string.".to_string(),
                            });
                        };
                        let norm = r.trim().to_ascii_lowercase();
                        if !ALLOWED_ROLES.contains(&norm.as_str()) {
                            return Err(ProtocolError {
                                id: Some(id),
                                code: "invalid_args",
                                message: format!("Unsupported control role '{norm}'."),
                            });
                        }
                        parsed.push(norm);
                    }
                    parsed
                }
                Some(_) => {
                    return Err(ProtocolError {
                        id: Some(id),
                        code: "invalid_args",
                        message: "Argument 'roles' must be an array of strings.".to_string(),
                    });
                }
            };

            let name_hint = match args.get("name_hint") {
                None | Some(Value::Null) => None,
                Some(Value::String(s)) => {
                    let trimmed = s.trim();
                    if trimmed.len() > MAX_NAME_HINT_LEN {
                        return Err(ProtocolError {
                            id: Some(id),
                            code: "invalid_args",
                            message: format!("Argument 'name_hint' exceeds {MAX_NAME_HINT_LEN} characters."),
                        });
                    }
                    if trimmed.is_empty() {
                        None
                    } else {
                        Some(trimmed.to_string())
                    }
                }
                Some(_) => {
                    return Err(ProtocolError {
                        id: Some(id),
                        code: "invalid_args",
                        message: "Argument 'name_hint' must be a string.".to_string(),
                    });
                }
            };

            Operation::QueryControls {
                hwnd,
                roles,
                name_hint,
                limit,
            }
        }
        "query_focused" => {
            reject_unknown_keys(args, &[], "query_focused", &id)?;
            Operation::QueryFocused
        }
        "element_from_point" => {
            reject_unknown_keys(args, &["x", "y", "expected_hwnd"], "element_from_point", &id)?;
            let parse_coord = |key: &str| -> Result<i32, ProtocolError> {
                match args.get(key).and_then(Value::as_i64) {
                    Some(v) if (-100_000..=100_000).contains(&v) => Ok(v as i32),
                    _ => Err(ProtocolError {
                        id: Some(id.clone()),
                        code: "invalid_args",
                        message: format!("Argument '{key}' must be an integer within ±100000."),
                    }),
                }
            };
            let x = parse_coord("x")?;
            let y = parse_coord("y")?;
            let expected_hwnd = match args.get("expected_hwnd") {
                None | Some(Value::Null) => None,
                Some(Value::Number(n)) => match n.as_i64() {
                    Some(v) if v > 0 => Some(v as isize),
                    _ => {
                        return Err(ProtocolError {
                            id: Some(id),
                            code: "invalid_args",
                            message: "Argument 'expected_hwnd' must be a positive integer.".to_string(),
                        });
                    }
                },
                Some(_) => {
                    return Err(ProtocolError {
                        id: Some(id),
                        code: "invalid_args",
                        message: "Argument 'expected_hwnd' must be a positive integer.".to_string(),
                    });
                }
            };
            Operation::ElementFromPoint { x, y, expected_hwnd }
        }
        "list_browser_tabs" => {
            reject_unknown_keys(args, &["hwnd"], "list_browser_tabs", &id)?;
            let hwnd = parse_hwnd(args, &id)?;
            Operation::ListBrowserTabs { hwnd }
        }
        "activate_browser_tab" => {
            reject_unknown_keys(args, &["hwnd", "query"], "activate_browser_tab", &id)?;
            let hwnd = parse_hwnd(args, &id)?;
            let query = parse_tab_query(args, &id)?;
            Operation::ActivateBrowserTab { hwnd, query }
        }
        "verify_target" => {
            reject_unknown_keys(
                args,
                &["element_id", "expected_role", "expected_name", "expected_rect"],
                "verify_target",
                &id,
            )?;
            let element_id = parse_element_id(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?.unwrap_or_default();
            let expected_name = parse_expected_name(args, &id)?.unwrap_or_default();
            let expected_rect = parse_expected_rect(args, &id)?.unwrap_or([0, 0, 0, 0]);
            Operation::VerifyTarget {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            }
        }
        "invoke_control" => {
            reject_unknown_keys(
                args,
                &["element_id", "expected_role", "expected_name", "expected_rect"],
                "invoke_control",
                &id,
            )?;
            let element_id = parse_element_id(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?;
            let expected_name = parse_expected_name(args, &id)?;
            let expected_rect = parse_expected_rect(args, &id)?;
            Operation::InvokeControl {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            }
        }
        "set_value" => {
            reject_unknown_keys(
                args,
                &["element_id", "value", "expected_role", "expected_name", "expected_rect"],
                "set_value",
                &id,
            )?;
            let element_id = parse_element_id(args, &id)?;
            let value = parse_set_value(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?;
            let expected_name = parse_expected_name(args, &id)?;
            let expected_rect = parse_expected_rect(args, &id)?;
            Operation::SetValue {
                element_id,
                value,
                expected_role,
                expected_name,
                expected_rect,
            }
        }
        "toggle" => {
            reject_unknown_keys(
                args,
                &["element_id", "expected_role", "expected_name", "expected_rect"],
                "toggle",
                &id,
            )?;
            let element_id = parse_element_id(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?;
            let expected_name = parse_expected_name(args, &id)?;
            let expected_rect = parse_expected_rect(args, &id)?;
            Operation::Toggle {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            }
        }
        "select" => {
            reject_unknown_keys(
                args,
                &["element_id", "expected_role", "expected_name", "expected_rect"],
                "select",
                &id,
            )?;
            let element_id = parse_element_id(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?;
            let expected_name = parse_expected_name(args, &id)?;
            let expected_rect = parse_expected_rect(args, &id)?;
            Operation::Select {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            }
        }
        "expand" => {
            reject_unknown_keys(
                args,
                &["element_id", "expand", "expected_role", "expected_name", "expected_rect"],
                "expand",
                &id,
            )?;
            let element_id = parse_element_id(args, &id)?;
            let expand = parse_expand_flag(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?;
            let expected_name = parse_expected_name(args, &id)?;
            let expected_rect = parse_expected_rect(args, &id)?;
            Operation::Expand {
                element_id,
                expand,
                expected_role,
                expected_name,
                expected_rect,
            }
        }
        "focus" => {
            reject_unknown_keys(
                args,
                &["element_id", "expected_role", "expected_name", "expected_rect"],
                "focus",
                &id,
            )?;
            let element_id = parse_element_id(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?;
            let expected_name = parse_expected_name(args, &id)?;
            let expected_rect = parse_expected_rect(args, &id)?;
            Operation::Focus {
                element_id,
                expected_role,
                expected_name,
                expected_rect,
            }
        }
        "scroll" => {
            reject_unknown_keys(
                args,
                &["element_id", "direction", "expected_role", "expected_name", "expected_rect"],
                "scroll",
                &id,
            )?;
            let element_id = parse_element_id(args, &id)?;
            let direction = parse_scroll_direction(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?;
            let expected_name = parse_expected_name(args, &id)?;
            let expected_rect = parse_expected_rect(args, &id)?;
            Operation::Scroll {
                element_id,
                direction,
                expected_role,
                expected_name,
                expected_rect,
            }
        }
        "cv_wait_transition" => {
            reject_unknown_keys(args, &["timeout_ms", "settle_ms"], "cv_wait_transition", &id)?;
            let cv_timeout_ms = parse_u64_bounded(
                args,
                "timeout_ms",
                DEFAULT_CV_TIMEOUT_MS,
                MIN_CV_TIMEOUT_MS,
                MAX_CV_TIMEOUT_MS,
                &id,
            )?;
            let settle_ms = parse_u64_bounded(
                args,
                "settle_ms",
                DEFAULT_CV_SETTLE_MS,
                MIN_CV_SETTLE_MS,
                MAX_CV_SETTLE_MS,
                &id,
            )?;
            Operation::CvWaitTransition {
                timeout_ms: cv_timeout_ms,
                settle_ms,
            }
        }
        "scene" => Operation::Scene(parse_strict(args, &id, "scene", crate::act::SceneRequest::validate)?),
        "find_control" => Operation::FindControl(parse_strict(args, &id, "find_control", crate::act::FindRequest::validate)?),
        "act" => Operation::Act(parse_strict(args, &id, "act", crate::act::ActRequest::validate)?),
        "native_action" => {
            let mut args = args.clone();
            let watched = match args.remove("evidence") {
                None | Some(Value::Bool(false)) => false,
                Some(Value::Bool(true)) => true,
                Some(_) => {
                    return Err(ProtocolError { id: Some(id), code: "invalid_args", message: "Invalid native action schema.".into() });
                }
            };
            let request: crate::native_actions::NativeRequest = serde_json::from_value(Value::Object(args))
                .map_err(|_| ProtocolError { id: Some(id.clone()), code: "invalid_args", message: "Invalid native action schema.".into() })?;
            request.validate().map_err(|e| ProtocolError { id: Some(id.clone()), code: "invalid_args", message: e.to_string() })?;
            if watched && crate::native_actions::is_input(&request.action) {
                Operation::Watched(request)
            } else {
                Operation::NativeAction(request)
            }
        }
        "find_browser" => {
            let raw: RawFindBrowser = serde_json::from_value(Value::Object(args.clone()))
                .map_err(|_| ProtocolError { id: Some(id.clone()), code: "invalid_args", message: "Invalid find_browser schema.".into() })?;
            let browser = raw.browser.trim().to_ascii_lowercase();
            if browser.len() > 40 || !browser.chars().all(|c| c.is_ascii_alphanumeric()) {
                return Err(ProtocolError { id: Some(id), code: "invalid_args", message: "Invalid browser name.".into() });
            }
            Operation::FindBrowser { browser }
        }
        "read_page" => {
            reject_unknown_keys(args, &["hwnd", "max_nodes"], "read_page", &id)?;
            let hwnd = parse_hwnd(args, &id)?;
            let max_nodes = parse_u64_bounded(args, "max_nodes", 120, 1, MAX_NODES_CAP as u64, &id)? as usize;
            Operation::ReadPage { hwnd, max_nodes }
        }
        "page_input" => {
            reject_unknown_keys(args, &["element_id", "event", "text", "submit", "expected_role", "expected_name", "expected_rect"], "page_input", &id)?;
            let invalid = |message: &str| ProtocolError { id: Some(id.clone()), code: "invalid_args", message: message.to_string() };
            let element_id = parse_element_id(args, &id)?;
            let expected_role = parse_expected_role(args, &id)?.ok_or_else(|| invalid("expected_role is required."))?;
            let expected_name = parse_expected_name(args, &id)?.unwrap_or_default();
            let expected_rect = parse_expected_rect(args, &id)?.ok_or_else(|| invalid("expected_rect is required."))?;
            let event = args.get("event").and_then(Value::as_str).unwrap_or_default().to_string();
            let text = args.get("text").and_then(Value::as_str).unwrap_or_default().to_string();
            let submit = args.get("submit").and_then(Value::as_bool).unwrap_or(false);
            if !matches!(event.as_str(), "click" | "double_click" | "right_click" | "hover" | "type" | "choose") {
                return Err(invalid("Unsupported page event."));
            }
            let types = matches!(event.as_str(), "type" | "choose");
            if (!types && (!text.is_empty() || submit)) || text.chars().count() > 5_000 || text.contains('\0') {
                return Err(invalid("Invalid page text."));
            }
            Operation::PageInput { element_id, event, text, submit, expected_role, expected_name, expected_rect }
        }
        "pointer" => {
            let raw: RawPointer = serde_json::from_value(Value::Object(args.clone()))
                .map_err(|_| ProtocolError { id: Some(id.clone()), code: "invalid_args", message: "Invalid pointer schema.".into() })?;
            if !crate::native_actions::POINTER_EVENTS.contains(&raw.event.as_str()) || raw.y.unsigned_abs() > 100_000 || raw.x.unsigned_abs() > 100_000 {
                return Err(ProtocolError { id: Some(id), code: "invalid_args", message: "Unsupported pointer event.".into() });
            }
            Operation::Pointer { event: raw.event, x: raw.x, y: raw.y }
        }
        "grid_info" => {
            reject_unknown_keys(args, &["element_id"], "grid_info", &id)?;
            let element_id = parse_element_id(args, &id)?;
            Operation::GridInfo { element_id }
        }
        "grid_cell" => {
            reject_unknown_keys(args, &["element_id", "row", "column"], "grid_cell", &id)?;
            let element_id = parse_element_id(args, &id)?;
            let row = parse_u64_bounded(args, "row", 0, 0, (nikki_uia::MAX_GRID_ROWS - 1) as u64, &id)? as i32;
            let column = parse_u64_bounded(args, "column", 0, 0, (nikki_uia::MAX_GRID_COLS - 1) as u64, &id)? as i32;
            Operation::GridCell { element_id, row, column }
        }
        "window_pattern_state" => {
            reject_unknown_keys(args, &["element_id"], "window_pattern_state", &id)?;
            let element_id = parse_element_id(args, &id)?;
            Operation::WindowPatternState { element_id }
        }
        "window_pattern_action" => {
            reject_unknown_keys(args, &["element_id", "action", "x", "y", "width", "height"], "window_pattern_action", &id)?;
            let invalid = |msg: &str| ProtocolError { id: Some(id.clone()), code: "invalid_args", message: msg.to_string() };
            let element_id = parse_element_id(args, &id)?;
            let kind = args
                .get("action")
                .and_then(Value::as_str)
                .map(|s| s.trim().to_ascii_lowercase())
                .unwrap_or_default();
            let action = match kind.as_str() {
                "close" => nikki_uia::WindowPatternAction::Close,
                "minimize" => nikki_uia::WindowPatternAction::Minimize,
                "maximize" => nikki_uia::WindowPatternAction::Maximize,
                "restore" => nikki_uia::WindowPatternAction::Restore,
                "move" => {
                    let x = args.get("x").and_then(Value::as_i64).ok_or_else(|| invalid("window_pattern_action 'move' requires integer 'x'."))?;
                    let y = args.get("y").and_then(Value::as_i64).ok_or_else(|| invalid("window_pattern_action 'move' requires integer 'y'."))?;
                    if x.unsigned_abs() > 32_768 || y.unsigned_abs() > 32_768 {
                        return Err(invalid("window_pattern_action move coordinates out of bounds."));
                    }
                    nikki_uia::WindowPatternAction::Move { x: x as i32, y: y as i32 }
                }
                "resize" => {
                    let w = parse_u64_bounded(args, "width", 0, 1, 16_384, &id)? as i32;
                    let h = parse_u64_bounded(args, "height", 0, 1, 16_384, &id)? as i32;
                    nikki_uia::WindowPatternAction::Resize { width: w, height: h }
                }
                _ => return Err(invalid("window_pattern_action 'action' must be close, minimize, maximize, restore, move, or resize.")),
            };
            Operation::WindowPatternAction { element_id, action }
        }
        "read_text_selection" => {
            reject_unknown_keys(args, &["element_id", "max_chars"], "read_text_selection", &id)?;
            let element_id = parse_element_id(args, &id)?;
            let max_chars = parse_u64_bounded(
                args,
                "max_chars",
                nikki_uia::MAX_RICH_TEXT_CHARS as u64,
                1,
                nikki_uia::MAX_RICH_TEXT_CHARS as u64,
                &id,
            )? as usize;
            Operation::ReadTextSelection { element_id, max_chars }
        }
        "clipboard_formats" => {
            reject_unknown_keys(args, &[], "clipboard_formats", &id)?;
            Operation::ClipboardFormats
        }
        "clipboard_read_files" => {
            reject_unknown_keys(args, &["max_files"], "clipboard_read_files", &id)?;
            let max_files = parse_u64_bounded(
                args,
                "max_files",
                nikki_desktop::MAX_CLIPBOARD_FILES as u64,
                1,
                nikki_desktop::MAX_CLIPBOARD_FILES as u64,
                &id,
            )? as usize;
            Operation::ClipboardReadFiles { max_files }
        }
        "clipboard_write_files" => {
            reject_unknown_keys(args, &["paths"], "clipboard_write_files", &id)?;
            let invalid = |msg: &str| ProtocolError { id: Some(id.clone()), code: "invalid_args", message: msg.to_string() };
            let raw = args.get("paths").and_then(Value::as_array).ok_or_else(|| invalid("clipboard_write_files requires 'paths' array."))?;
            let mut paths = Vec::with_capacity(raw.len());
            for item in raw {
                let s = item.as_str().ok_or_else(|| invalid("clipboard_write_files paths must be strings."))?;
                paths.push(s.to_string());
            }
            nikki_desktop::validate_clipboard_file_paths(&paths, nikki_desktop::MAX_CLIPBOARD_FILES)
                .map_err(|e| invalid(&e.to_string()))?;
            Operation::ClipboardWriteFiles { paths }
        }
        other => {
            return Err(ProtocolError {
                id: Some(id),
                code: "unknown_op",
                message: format!("Operation '{other}' is not supported."),
            });
        }
    };

    Ok(ValidRequest {
        id,
        op,
        timeout_ms,
        timeout_explicit,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use nikki_uia::UiAction;

    #[test]
    fn page_requests_need_an_exact_target() {
        let line = |op: &str, args: &str| format!(r#"{{"id":"p","op":"{op}","args":{args}}}"#);
        assert_eq!(parse_request_line(&line("find_browser", "{}")).unwrap().op, Operation::FindBrowser { browser: String::new() });
        assert!(parse_request_line(&line("find_browser", r#"{"browser":"a b"}"#)).is_err());
        assert!(parse_request_line(&line("read_page", r#"{"hwnd":5}"#)).is_ok());
        assert!(parse_request_line(&line("read_page", r#"{"hwnd":5,"url":"x"}"#)).is_err());
        let full = r#"{"element_id":"e1","event":"click","expected_role":"link","expected_name":"A","expected_rect":[1,2,3,4]}"#;
        assert!(parse_request_line(&line("page_input", full)).is_ok());
        assert!(parse_request_line(&line("page_input", r#"{"element_id":"e1","event":"click"}"#)).is_err());
        assert!(parse_request_line(&line("page_input", &full.replace("click", "eval"))).is_err());
        assert!(parse_request_line(&line("page_input", &full.replace("\"event\"", "\"text\":\"x\",\"event\""))).is_err());
    }

    #[test]
    fn universal_control_requests_are_strict() {
        let line = |op: &str, args: &str| format!(r#"{{"id":"p","op":"{op}","args":{args}}}"#);
        assert!(matches!(parse_request_line(&line("scene", r#"{"hwnd":5,"settle_ms":800}"#)).unwrap().op, Operation::Scene(_)));
        assert!(matches!(parse_request_line(&line("find_control", r#"{"hwnd":5,"text":"Save"}"#)).unwrap().op, Operation::FindControl(_)));
        let act = r#"{"hwnd":5,"pid":6,"element_id":"e1","verb":"click","expected_role":"btn","expected_name":"Save","expected_rect":[1,2,3,4]}"#;
        assert!(matches!(parse_request_line(&line("act", act)).unwrap().op, Operation::Act(_)));
        for (op, args) in [
            ("scene", r#"{"hwnd":-1}"#),
            ("scene", r#"{"max_nodes":9000}"#),
            ("find_control", r#"{"hwnd":5,"text":""}"#),
            ("find_control", r#"{"hwnd":5,"text":"Save","purpose":"run"}"#),
            ("act", r#"{"hwnd":5,"pid":6}"#),
        ] {
            assert_eq!(parse_request_line(&line(op, args)).unwrap_err().code, "invalid_args", "{op} {args}");
        }
        assert!(parse_request_line(&line("act", &act.replace("\"click\"", "\"powershell\""))).is_err());
    }

    #[test]
    fn evidence_is_asked_for_explicitly() {
        let line = |args: &str| format!(r#"{{"id":"p","op":"native_action","args":{args}}}"#);
        let plain = r#"{"hwnd":5,"pid":6,"action":{"kind":"hotkey","keys":"ctrl+s"}}"#;
        assert!(matches!(parse_request_line(&line(plain)).unwrap().op, Operation::NativeAction(_)));
        let watched = plain.replacen('{', r#"{"evidence":true,"#, 1);
        assert!(matches!(parse_request_line(&line(&watched)).unwrap().op, Operation::Watched(_)));
        assert!(parse_request_line(&line(&watched.replace("true", "1"))).is_err());
        let read = r#"{"hwnd":5,"pid":6,"evidence":true,"action":{"kind":"clipboard_read"}}"#;
        assert!(matches!(parse_request_line(&line(read)).unwrap().op, Operation::NativeAction(_)));
    }

    #[test]
    fn pointer_requests_are_bounded() {
        let ok = parse_request_line(r#"{"id":"p","op":"pointer","args":{"event":"move","x":5,"y":6}}"#).unwrap();
        assert_eq!(ok.op, Operation::Pointer { event: "move".into(), x: 5, y: 6 });
        for bad in [r#"{"event":"type"}"#, r#"{"event":"move","x":200000}"#, r#"{"event":"move","hwnd":1}"#] {
            assert!(parse_request_line(&format!(r#"{{"id":"p","op":"pointer","args":{bad}}}"#)).is_err());
        }
    }

    #[test]
    fn parses_valid_requests_and_defaults() {
        let req = parse_request_line(r#"{"id":"r1","op":"observe"}"#).unwrap();
        assert_eq!(req.id, "r1");
        assert_eq!(req.timeout_ms, DEFAULT_TIMEOUT_MS);
        assert!(!req.timeout_explicit);
        assert_eq!(
            req.op,
            Operation::Observe {
                hwnd: 0,
                max_nodes: DEFAULT_MAX_NODES
            }
        );

        let qc = parse_request_line(
            r#"{"id":"q-2","op":"query_controls","args":{"hwnd":123,"roles":["btn","edit"],"name_hint":"Save","limit":10},"timeout_ms":500}"#,
        )
        .unwrap();
        assert_eq!(qc.timeout_ms, 500);
        assert!(qc.timeout_explicit);
        assert_eq!(
            qc.op,
            Operation::QueryControls {
                hwnd: 123,
                roles: vec!["btn".into(), "edit".into()],
                name_hint: Some("Save".into()),
                limit: 10
            }
        );
    }

    #[test]
    fn parses_and_validates_browser_tab_ops() {
        let lt = parse_request_line(r#"{"id":"t1","op":"list_browser_tabs"}"#).unwrap();
        assert_eq!(lt.op, Operation::ListBrowserTabs { hwnd: 0 });

        let lt2 = parse_request_line(r#"{"id":"t2","op":"list_browser_tabs","args":{"hwnd":42}}"#).unwrap();
        assert_eq!(lt2.op, Operation::ListBrowserTabs { hwnd: 42 });

        assert_eq!(
            parse_request_line(r#"{"id":"t3","op":"list_browser_tabs","args":{"hwnd":-1}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"t4","op":"list_browser_tabs","args":{"url":"https://x"}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );

        let at = parse_request_line(
            r#"{"id":"a1","op":"activate_browser_tab","args":{"hwnd":77,"query":"  Docs  "}}"#,
        )
        .unwrap();
        assert_eq!(
            at.op,
            Operation::ActivateBrowserTab {
                hwnd: 77,
                query: "Docs".into(),
            }
        );

        let at_default = parse_request_line(
            r#"{"id":"a2","op":"activate_browser_tab","args":{"query":"Inbox"}}"#,
        )
        .unwrap();
        assert_eq!(
            at_default.op,
            Operation::ActivateBrowserTab {
                hwnd: 0,
                query: "Inbox".into(),
            }
        );

        assert_eq!(
            parse_request_line(r#"{"id":"a3","op":"activate_browser_tab","args":{}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"a4","op":"activate_browser_tab","args":{"query":"   "}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        let long_q = "a".repeat(MAX_TAB_QUERY_LEN + 1);
        assert_eq!(
            parse_request_line(&format!(
                r#"{{"id":"a5","op":"activate_browser_tab","args":{{"query":"{long_q}"}}}}"#
            ))
            .unwrap_err()
            .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"a6","op":"activate_browser_tab","args":{"query":"foo\nbar"}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"a7","op":"activate_browser_tab","args":{"query":"foo","url":"https://x"}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
    }

    #[test]
    fn parses_and_validates_verify_and_invoke_ops() {
        let vt = parse_request_line(
            r#"{"id":"v1","op":"verify_target","args":{"element_id":"e12","expected_role":"BTN","expected_name":"Save","expected_rect":[10,20,100,60]}}"#,
        )
        .unwrap();
        assert_eq!(
            vt.op,
            Operation::VerifyTarget {
                element_id: "e12".into(),
                expected_role: "btn".into(),
                expected_name: "Save".into(),
                expected_rect: [10, 20, 100, 60],
            }
        );

        let vt_min = parse_request_line(
            r#"{"id":"v2","op":"verify_target","args":{"element_id":"q1"}}"#,
        )
        .unwrap();
        assert_eq!(
            vt_min.op,
            Operation::VerifyTarget {
                element_id: "q1".into(),
                expected_role: String::new(),
                expected_name: String::new(),
                expected_rect: [0, 0, 0, 0],
            }
        );

        // Invalid element_id / rect / role / name
        assert_eq!(
            parse_request_line(r#"{"id":"v3","op":"verify_target","args":{}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"v4","op":"verify_target","args":{"element_id":"bad id"}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        let long_eid = "e".repeat(MAX_ELEMENT_ID_LEN + 1);
        assert_eq!(
            parse_request_line(&format!(
                r#"{{"id":"v5","op":"verify_target","args":{{"element_id":"{long_eid}"}}}}"#
            ))
            .unwrap_err()
            .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"v6","op":"verify_target","args":{"element_id":"e1","expected_rect":[1,2,3]}}"#,
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"v7","op":"verify_target","args":{"element_id":"e1","expected_rect":[100,20,10,60]}}"#,
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );
        let long_name = "n".repeat(MAX_EXPECTED_NAME_LEN + 1);
        assert_eq!(
            parse_request_line(&format!(
                r#"{{"id":"v8","op":"verify_target","args":{{"element_id":"e1","expected_name":"{long_name}"}}}}"#
            ))
            .unwrap_err()
            .code,
            "invalid_args"
        );
        let long_role = "r".repeat(MAX_EXPECTED_ROLE_LEN + 1);
        assert_eq!(
            parse_request_line(&format!(
                r#"{{"id":"v9","op":"verify_target","args":{{"element_id":"e1","expected_role":"{long_role}"}}}}"#
            ))
            .unwrap_err()
            .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"v10","op":"verify_target","args":{"element_id":"e1","expected_role":"btn;rm"}}"#,
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );

        let inv_min = parse_request_line(
            r#"{"id":"i1","op":"invoke_control","args":{"element_id":"e5"}}"#,
        )
        .unwrap();
        assert_eq!(
            inv_min.op,
            Operation::InvokeControl {
                element_id: "e5".into(),
                expected_role: None,
                expected_name: None,
                expected_rect: None,
            }
        );

        let inv_exp = parse_request_line(
            r#"{"id":"i2","op":"invoke_control","args":{"element_id":"e5","expected_role":"btn","expected_name":"OK","expected_rect":[0,0,50,30]}}"#,
        )
        .unwrap();
        assert_eq!(
            inv_exp.op,
            Operation::InvokeControl {
                element_id: "e5".into(),
                expected_role: Some("btn".into()),
                expected_name: Some("OK".into()),
                expected_rect: Some([0, 0, 50, 30]),
            }
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"i3","op":"invoke_control","args":{"element_id":"e5","force":true}}"#,
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"i4","op":"invoke_control","args":{"element_id":"e5","expected_rect":[10,50,20,10]}}"#,
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );
    }

    #[test]
    fn parses_and_validates_p3_r1_pattern_ops() {
        let secret = "super-secret-value-42";
        let sv = parse_request_line(&format!(
            r#"{{"id":"sv1","op":"set_value","args":{{"element_id":"e1","value":"{secret}","expected_role":"edit","expected_name":"Notes","expected_rect":[0,0,100,30]}}}}"#
        ))
        .unwrap();
        assert_eq!(
            sv.op,
            Operation::SetValue {
                element_id: "e1".into(),
                value: secret.into(),
                expected_role: Some("edit".into()),
                expected_name: Some("Notes".into()),
                expected_rect: Some([0, 0, 100, 30]),
            }
        );

        // Empty string allowed for explicit clear; oversized / non-string / null byte rejected without leaking value.
        assert!(parse_request_line(
            r#"{"id":"sv2","op":"set_value","args":{"element_id":"e1","value":""}}"#
        )
        .is_ok());
        assert_eq!(
            parse_request_line(r#"{"id":"sv3","op":"set_value","args":{"element_id":"e1"}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        let too_big = format!("SECRET_{}", "x".repeat(MAX_SET_VALUE_LEN));
        let err_big = parse_request_line(&format!(
            r#"{{"id":"sv4","op":"set_value","args":{{"element_id":"e1","value":"{too_big}"}}}}"#
        ))
        .unwrap_err();
        assert_eq!(err_big.code, "invalid_args");
        assert!(!err_big.message.contains("SECRET_"));
        let err_type = parse_request_line(
            r#"{"id":"sv5","op":"set_value","args":{"element_id":"e1","value":12345}}"#,
        )
        .unwrap_err();
        assert_eq!(err_type.code, "invalid_args");
        assert!(!err_type.message.contains("12345"));
        let err_nul = parse_request_line(
            r#"{"id":"sv6","op":"set_value","args":{"element_id":"e1","value":"ab\u0000cd"}}"#,
        )
        .unwrap_err();
        assert_eq!(err_nul.code, "invalid_args");
        assert!(!err_nul.message.contains("abcd"));
        assert_eq!(
            parse_request_line(
                r#"{"id":"sv7","op":"set_value","args":{"element_id":"e1","value":"ok","extra":1}}"#
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );

        // toggle / select / focus
        assert_eq!(
            parse_request_line(r#"{"id":"tg1","op":"toggle","args":{"element_id":"e2"}}"#)
                .unwrap()
                .op,
            Operation::Toggle {
                element_id: "e2".into(),
                expected_role: None,
                expected_name: None,
                expected_rect: None,
            }
        );
        assert_eq!(
            parse_request_line(r#"{"id":"tg2","op":"toggle","args":{"element_id":"e2","bad":true}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"sl1","op":"select","args":{"element_id":"e3"}}"#)
                .unwrap()
                .op,
            Operation::Select {
                element_id: "e3".into(),
                expected_role: None,
                expected_name: None,
                expected_rect: None,
            }
        );
        assert_eq!(
            parse_request_line(r#"{"id":"fc1","op":"focus","args":{"element_id":"e4"}}"#)
                .unwrap()
                .op,
            Operation::Focus {
                element_id: "e4".into(),
                expected_role: None,
                expected_name: None,
                expected_rect: None,
            }
        );

        // expand
        assert_eq!(
            parse_request_line(r#"{"id":"ex1","op":"expand","args":{"element_id":"e5"}}"#)
                .unwrap()
                .op,
            Operation::Expand {
                element_id: "e5".into(),
                expand: true,
                expected_role: None,
                expected_name: None,
                expected_rect: None,
            }
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"ex2","op":"expand","args":{"element_id":"e5","expand":false}}"#
            )
            .unwrap()
            .op,
            Operation::Expand {
                element_id: "e5".into(),
                expand: false,
                expected_role: None,
                expected_name: None,
                expected_rect: None,
            }
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"ex3","op":"expand","args":{"element_id":"e5","expand":"yes"}}"#
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"ex4","op":"expand","args":{"element_id":"e5","expand":1}}"#
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );

        // scroll
        for dir in ["up", "down", "left", "right", " UP "] {
            let sc = parse_request_line(&format!(
                r#"{{"id":"sc1","op":"scroll","args":{{"element_id":"e6","direction":"{dir}"}}}}"#
            ))
            .unwrap();
            assert_eq!(
                sc.op,
                Operation::Scroll {
                    element_id: "e6".into(),
                    direction: dir.trim().to_ascii_lowercase(),
                    expected_role: None,
                    expected_name: None,
                    expected_rect: None,
                }
            );
        }
        assert_eq!(
            parse_request_line(r#"{"id":"sc2","op":"scroll","args":{"element_id":"e6"}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"sc3","op":"scroll","args":{"element_id":"e6","direction":"diagonal"}}"#
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(
                r#"{"id":"sc4","op":"scroll","args":{"element_id":"e6","direction":"up","amount":5}}"#
            )
            .unwrap_err()
            .code,
            "invalid_args"
        );
    }

    #[test]
    fn parses_and_validates_cv_wait_transition() {
        let cv = parse_request_line(r#"{"id":"c1","op":"cv_wait_transition"}"#).unwrap();
        assert_eq!(
            cv.op,
            Operation::CvWaitTransition {
                timeout_ms: DEFAULT_CV_TIMEOUT_MS,
                settle_ms: DEFAULT_CV_SETTLE_MS,
            }
        );

        let cv2 = parse_request_line(
            r#"{"id":"c2","op":"cv_wait_transition","args":{"timeout_ms":100,"settle_ms":50}}"#,
        )
        .unwrap();
        assert_eq!(
            cv2.op,
            Operation::CvWaitTransition {
                timeout_ms: 100,
                settle_ms: 50,
            }
        );

        let cv3 = parse_request_line(
            r#"{"id":"c3","op":"cv_wait_transition","args":{"timeout_ms":5000,"settle_ms":1000}}"#,
        )
        .unwrap();
        assert_eq!(
            cv3.op,
            Operation::CvWaitTransition {
                timeout_ms: 5000,
                settle_ms: 1000,
            }
        );

        assert_eq!(
            parse_request_line(r#"{"id":"c4","op":"cv_wait_transition","args":{"timeout_ms":99}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"c5","op":"cv_wait_transition","args":{"timeout_ms":5001}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"c6","op":"cv_wait_transition","args":{"settle_ms":49}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"c7","op":"cv_wait_transition","args":{"settle_ms":1001}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"c8","op":"cv_wait_transition","args":{"region":[0,0,10,10]}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
    }

    #[test]
    fn rejects_invalid_json_ids_ops_and_args() {
        assert_eq!(parse_request_line("{").unwrap_err().code, "invalid_json");
        assert_eq!(
            parse_request_line(r#"{"op":"ping"}"#).unwrap_err().code,
            "invalid_request"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"bad id","op":"ping"}"#).unwrap_err().code,
            "invalid_request"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"u1","op":"shell_exec","args":{"cmd":"whoami"}}"#)
                .unwrap_err()
                .code,
            "unknown_op"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"u2","op":"run_steps","args":{"steps":[]}}"#)
                .unwrap_err()
                .code,
            "unknown_op"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"u3","op":"switch_tab","args":{"target":"google"}}"#)
                .unwrap_err()
                .code,
            "unknown_op"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"a1","op":"observe","args":{"max_nodes":999}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"a2","op":"observe","args":{"extra":1}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"a3","op":"query_controls","args":{"roles":["exec"]}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"a4","op":"observe","args":{"hwnd":-5}}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        assert_eq!(
            parse_request_line(r#"{"id":"a5","op":"list_windows","args":"nope"}"#)
                .unwrap_err()
                .code,
            "invalid_args"
        );
        let huge = format!(r#"{{"id":"h1","op":"ping","pad":"{}"}}"#, "x".repeat(MAX_LINE_BYTES));
        assert_eq!(parse_request_line(&huge).unwrap_err().code, "request_too_large");
    }

    #[test]
    fn sanitizes_nodes_tabs_verify_and_cv_reports() {
        let node = UiNode {
            id: "e1".into(),
            role: "edit".into(),
            name: "Master Password".into(),
            automation_id: "pwdBox".into(),
            value: Some("super-secret-123".into()),
            rect: Rect { left: 1, top: 2, right: 30, bottom: 40 },
            actions: vec![UiAction::Value],
            has_focus: true,
            is_enabled: true,
            is_protected: true,
            ..Default::default()
        };
        let safe = sanitize_node(&node);
        let json = serde_json::to_string(&safe).unwrap();
        assert!(!json.contains("super-secret-123"));
        assert!(!json.contains("pwdBox"));
        assert_eq!(safe.name, "[protected]");
        assert!(safe.is_protected);
        assert!(safe.has_value);

        let non_pwd = UiNode {
            id: "e2".into(),
            role: "edit".into(),
            name: "Search".into(),
            value: Some("private note text".into()),
            is_enabled: true,
            ..Default::default()
        };
        let safe_non_pwd = sanitize_node(&non_pwd);
        let json2 = serde_json::to_string(&safe_non_pwd).unwrap();
        assert!(!json2.contains("private note text"));
        assert!(safe_non_pwd.has_value);
        assert!(!safe_non_pwd.is_protected);

        let otp = UiNode {
            id: "e3".into(),
            role: "edit".into(),
            name: "Enter OTP code".into(),
            automation_id: "card_cvv_input".into(),
            value: Some("123456".into()),
            is_enabled: true,
            is_protected: false,
            ..Default::default()
        };
        let safe_otp = sanitize_node(&otp);
        let otp_json = serde_json::to_string(&safe_otp).unwrap();
        assert!(safe_otp.is_protected);
        assert_eq!(safe_otp.name, "[protected]");
        assert_eq!(safe_otp.automation_id, "");
        assert!(!otp_json.contains("Enter OTP"));
        assert!(!otp_json.contains("card_cvv_input"));
        assert!(!otp_json.contains("123456"));

        let cvv_only = UiNode {
            id: "e3b".into(),
            role: "edit".into(),
            name: "Security field".into(),
            automation_id: "card_cvv_input".into(),
            is_enabled: true,
            is_protected: false,
            ..Default::default()
        };
        let safe_cvv = sanitize_node(&cvv_only);
        assert!(safe_cvv.is_protected);
        assert_eq!(safe_cvv.name, "[protected]");
        assert_eq!(safe_cvv.automation_id, "");

        let spin = UiNode {
            id: "e4".into(),
            role: "text".into(),
            name: "Shipping status".into(),
            is_enabled: true,
            ..Default::default()
        };
        assert!(!sanitize_node(&spin).is_protected);

        let tab = BrowserTab {
            title: format!("{}extra", "T".repeat(130)),
            is_active: true,
            window_hwnd: 55,
            process_name: "chrome.exe".into(),
            ..Default::default()
        };
        let safe_tab = sanitize_browser_tab(&tab);
        assert_eq!(safe_tab.title.chars().count(), MAX_TITLE_CHARS);
        assert!(safe_tab.is_selected);
        assert_eq!(safe_tab.hwnd, 55);
        assert_eq!(safe_tab.process_name, "chrome.exe");

        let tab_ctrl = BrowserTab {
            title: "Hello\nWorld\tTab".into(),
            is_active: false,
            window_hwnd: 56,
            process_name: "msedge.exe".into(),
            ..Default::default()
        };
        assert_eq!(sanitize_browser_tab(&tab_ctrl).title, "Hello World Tab");

        // verify_target must never leak password field names.
        let v_prot = sanitize_verify_result(&TargetVerification::ProtectedField {
            name: "MySuperSecretBankPassword".into(),
        });
        let v_prot_json = serde_json::to_string(&v_prot).unwrap();
        assert_eq!(v_prot.status, "protected");
        assert!(!v_prot_json.contains("MySuperSecretBankPassword"));

        let v_match = sanitize_verify_result(&TargetVerification::Matched { center: (120, 45) });
        assert_eq!(v_match.status, "matched");
        assert_eq!(v_match.center, Some([120, 45]));
        assert!(v_match.reason.is_none());

        let v_stale = sanitize_verify_result(&TargetVerification::StaleTarget {
            reason: "target moved".into(),
        });
        assert_eq!(v_stale.status, "stale");
        assert_eq!(v_stale.reason.as_deref(), Some("target moved"));

        let v_nc = sanitize_verify_result(&TargetVerification::NotCached);
        assert_eq!(v_nc.status, "not_cached");
        assert!(v_nc.center.is_none());
        assert!(v_nc.reason.is_none());

        let cv_rep = sanitize_cv_report(&CvTransitionReport {
            changed: true,
            settled: true,
            onset_ms: Some(120),
            total_ms: 240,
            changed_tiles: 5,
            dirty_mask: 0x1f,
            global_mad: 4.5,
            window_switched: false,
            frames_sampled: 8,
        });
        let cv_val: Value = serde_json::to_value(&cv_rep).unwrap();
        assert_eq!(cv_val["changed"], true);
        assert_eq!(cv_val["settled"], true);
        assert_eq!(cv_val["onset_ms"], 120);
        assert_eq!(cv_val["total_ms"], 240);
        assert_eq!(cv_val["changed_tiles"], 5);
        assert_eq!(cv_val["window_switched"], false);
        assert_eq!(cv_val["frames_sampled"], 8);
    }

    #[test]
    fn blocks_sensitive_private_and_excluded_windows() {
        let mut excluded = HashSet::new();
        excluded.insert(4242);
        let make = |proc_name: &str, title: &str, class_name: &str| WindowInfo {
            hwnd: 10,
            title: title.into(),
            process_name: proc_name.into(),
            class_name: class_name.into(),
            ..Default::default()
        };
        assert_eq!(
            is_blocked_window(&make("notepad.exe", "hi", "Notepad"), Some(4242), &excluded),
            Some("excluded_self_pid")
        );
        assert_eq!(
            is_blocked_window(&make("consent.exe", "UAC", "Dialog"), Some(99), &excluded),
            Some("blocked_system_process")
        );
        assert_eq!(
            is_blocked_window(&make("taskmgr.exe", "Task Manager", "T"), Some(99), &excluded),
            Some("blocked_admin_process")
        );
        assert_eq!(
            is_blocked_window(&make("KeePassXC.exe", "Vault", "Q"), Some(99), &excluded),
            Some("blocked_password_manager")
        );
        assert_eq!(
            is_blocked_window(
                &make("chrome.exe", "New Tab - Google Chrome (Incognito)", "Chrome_WidgetWin_1"),
                Some(99),
                &excluded
            ),
            Some("blocked_private_window")
        );
        assert_eq!(
            is_blocked_window(
                &make("msedge.exe", "Search - [InPrivate] - Microsoft Edge", "Chrome_WidgetWin_1"),
                Some(99),
                &excluded
            ),
            Some("blocked_private_window")
        );
        assert_eq!(
            is_blocked_window(
                &make("firefox.exe", "Mozilla Firefox — Private Browsing", "MozillaWindowClass"),
                Some(99),
                &excluded
            ),
            Some("blocked_private_window")
        );
        assert_eq!(
            is_blocked_window(
                &make("brave.exe", "New Tab - Brave (Private)", "Chrome_WidgetWin_1"),
                Some(99),
                &excluded
            ),
            Some("blocked_private_window")
        );
        assert_eq!(
            is_blocked_window(&make("notepad.exe", "notes - private.txt", "Notepad"), Some(99), &excluded),
            None
        );
        assert_eq!(
            is_blocked_window(&make("notepad.exe", "Untitled - Notepad", "Notepad"), Some(99), &excluded),
            None
        );
        assert_eq!(
            is_blocked_window(
                &make("chrome.exe", "Docs - Google Chrome", "Chrome_WidgetWin_1"),
                Some(99),
                &excluded
            ),
            None
        );
        // "tor" exact stem / title check must not falsely block "Editor"/"Calculator"/"History"
        assert_eq!(
            is_blocked_window(&make("code.exe", "Editor - History", "Chrome_WidgetWin_1"), Some(99), &excluded),
            None
        );
        assert_eq!(
            is_blocked_window(&make("tor.exe", "Start", "MozillaWindowClass"), Some(99), &excluded),
            Some("blocked_private_window")
        );
        assert_eq!(
            is_blocked_window(&make("firefox.exe", "Tor Browser", "MozillaWindowClass"), Some(99), &excluded),
            Some("blocked_private_window")
        );
        // Missing process identity must fail closed
        assert_eq!(
            is_blocked_window(&make("", "Ordinary Window", "SomeClass"), Some(99), &excluded),
            Some("unverified_window")
        );
        assert_eq!(
            is_blocked_window(
                &make("chromium.exe", "Docs - Private", "Chrome_WidgetWin_1"),
                Some(99),
                &excluded
            ),
            Some("blocked_private_window")
        );
    }

    #[test]
    fn serializes_response_envelopes() {
        let ok = ResponseEnvelope::ok("r1".into(), serde_json::json!({"pong": true}));
        let ok_str = serde_json::to_string(&ok).unwrap();
        let ok_val: Value = serde_json::from_str(&ok_str).unwrap();
        assert_eq!(ok_val["ok"], true);
        assert_eq!(ok_val["id"], "r1");
        assert_eq!(ok_val["protocol_version"], PROTOCOL_VERSION);
        assert!(ok_val.get("error").is_none());

        let err = ResponseEnvelope::err(Some("r2".into()), "timeout", "Timed out");
        let err_str = serde_json::to_string(&err).unwrap();
        let err_val: Value = serde_json::from_str(&err_str).unwrap();
        assert_eq!(err_val["ok"], false);
        assert_eq!(err_val["error"]["code"], "timeout");
        assert!(err_val.get("result").is_none());
    }

    #[test]
    fn exact_browser_allowlist_and_sensitive_tab_filter() {
        assert_eq!(BROWSER_PROCESS_STEMS, nikki_browser::BROWSER_PROCESS_STEMS);
        assert!(is_browser_process_exact("chrome.exe"));
        assert!(is_browser_process_exact("Dia.exe"));
        assert!(is_browser_process_exact("zen.exe"));
        assert!(is_browser_process_exact("helium.exe"));
        assert!(is_browser_process_exact("chromium.exe"));
        assert!(is_browser_process_exact("msedge.exe"));
        assert!(!is_browser_process_exact("obsidian.exe"));
        assert!(!is_browser_process_exact("zenith.exe"));
        assert!(!is_browser_process_exact("helium-helper.exe"));
        assert!(!is_browser_process_exact("msedgewebview2.exe"));
        assert!(!is_browser_process_exact("notepad.exe"));

        assert!(is_sensitive_tab_title("New Tab - InPrivate"));
        assert!(is_sensitive_tab_title("Search (Incognito)"));
        assert!(is_sensitive_tab_title("1Password Vault"));
        assert!(is_sensitive_tab_title("Bitwarden Web Vault"));
        assert!(is_sensitive_tab_title("Docs - Private"));
        assert!(is_sensitive_tab_title("Verify 2FA OTP"));
        assert!(is_sensitive_tab_title("Navegación privada"));
        assert!(!is_sensitive_tab_title("GitHub - nikki"));
        assert!(!is_sensitive_tab_title("Rust Documentation"));
        assert!(!is_sensitive_tab_title("Beekeeper Studio"));

        let beekeeper = WindowInfo {
            hwnd: 42,
            title: "Beekeeper Studio".into(),
            process_name: "beekeeper-studio.exe".into(),
            class_name: "Chrome_WidgetWin_1".into(),
            rect: Rect::default(),
            is_minimized: false,
            is_maximized: false,
            is_foreground: true,
            is_hung: false,
        };
        assert_eq!(is_blocked_window(&beekeeper, Some(9999), &HashSet::new()), None);
        let keeper_vault = WindowInfo {
            title: "Keeper Vault".into(),
            ..beekeeper
        };
        assert_eq!(
            is_blocked_window(&keeper_vault, Some(9999), &HashSet::new()),
            Some("blocked_password_manager")
        );
    }
}

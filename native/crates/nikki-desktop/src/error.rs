//! Typed errors for `nikki-desktop`.

use thiserror::Error;

/// Errors returned by Nikki desktop control primitives.
///
/// Display messages carry IPC v1 error-code prefixes matching
/// `RUST_REPLACEMENT_SPEC.md`.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum DesktopError {
    #[error("not_supported:{0}")]
    NotSupported(&'static str),

    #[error("invalid_args:{0}")]
    InvalidArgs(String),

    #[error("blocked_window:{0}")]
    Blocked(String),

    #[error("target_not_found:{0}")]
    NotFound(String),

    #[error("uipi_blocked:{0}")]
    UipiBlocked(String),

    #[error("clipboard_error:{0}")]
    Clipboard(String),

    #[error("uia_error:{0}")]
    Win32(String),
}

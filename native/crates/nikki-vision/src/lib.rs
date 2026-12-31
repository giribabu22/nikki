//! Pure-Rust visual perception primitives for Nikki.
//!
//! Zero Win32, `tokio`, `image`, or `base64` dependencies — all platform capture
//! stays in `nikki-ctl/src/window_capture.rs`.

pub mod crop;
pub mod fast;
pub mod luma;
pub mod transition;

pub use crop::CropFrameMeta;
pub use fast::{
    CachedWindowFrame, DirtyRegion, EncodingKind, FrameCache, ImageStats, analyze_bgra_content,
    classify_encoding, crop_downscale_bgra_to_rgb, dhash64_from_luma, dhash_distance, dhash_hex,
    dirty_regions_from_mask, fit_within_max_edge, sha256_hex,
};
pub use luma::{
    CV_H, CV_W, FrameDelta, LumaFrame, TILE_COLS, TILE_ROWS, TOTAL_TILES, bgra_to_cv_luma,
    compute_edges, is_blank_or_black_bgra,
};
pub use transition::{CvTransitionReport, TransitionDetector};

use thiserror::Error;

/// Errors produced by `nikki-vision` frame conversion and validation helpers.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum VisionError {
    #[error("cv_error:Invalid BGRA dimensions or buffer length: {0}")]
    InvalidBuffer(String),
    #[error("cv_error:Invalid luma frame length: expected {expected}, got {actual}")]
    InvalidLumaLength { expected: usize, actual: usize },
}

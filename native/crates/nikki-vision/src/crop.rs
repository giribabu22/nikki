//! Coordinate-mapping and account-scoping metadata for cropped/scaled captures.

use serde::{Deserialize, Serialize};

/// Metadata describing how a cropped or downscaled screenshot maps back to virtual screen space.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CropFrameMeta {
    pub frame_id: u64,
    pub account_scope: String,
    pub orig_left: i32,
    pub orig_top: i32,
    pub orig_width: u32,
    pub orig_height: u32,
    pub img_width: u32,
    pub img_height: u32,
    pub dpi_scale_pct: u32,
    pub monotonic_ms: u64,
    pub image_hash: u64,
}

impl CropFrameMeta {
    /// Maps an image-space pixel `(ix, iy)` back to virtual screen coordinates `(sx, sy)`.
    ///
    /// Handles negative multi-monitor origins cleanly and clamps `ix`/`iy` into the image bounds.
    /// Returns `(orig_left, orig_top)` if either image dimension is zero.
    pub fn image_to_screen(&self, ix: i32, iy: i32) -> (i32, i32) {
        if self.img_width == 0 || self.img_height == 0 {
            return (self.orig_left, self.orig_top);
        }
        let cx = i64::from(ix.clamp(0, self.img_width.saturating_sub(1) as i32));
        let cy = i64::from(iy.clamp(0, self.img_height.saturating_sub(1) as i32));
        let ox = (cx * i64::from(self.orig_width)) / i64::from(self.img_width);
        let oy = (cy * i64::from(self.orig_height)) / i64::from(self.img_height);
        (
            (i64::from(self.orig_left) + ox) as i32,
            (i64::from(self.orig_top) + oy) as i32,
        )
    }

    /// Maps a virtual screen coordinate `(sx, sy)` into image-space coordinates `(ix, iy)`.
    ///
    /// Returns `None` if dimensions are zero or `(sx, sy)` falls outside the captured rectangle.
    pub fn screen_to_image(&self, sx: i32, sy: i32) -> Option<(i32, i32)> {
        if self.orig_width == 0
            || self.orig_height == 0
            || self.img_width == 0
            || self.img_height == 0
        {
            return None;
        }
        let rx = i64::from(sx) - i64::from(self.orig_left);
        let ry = i64::from(sy) - i64::from(self.orig_top);
        if rx < 0 || ry < 0 || rx >= i64::from(self.orig_width) || ry >= i64::from(self.orig_height)
        {
            return None;
        }
        let ix = (rx * i64::from(self.img_width)) / i64::from(self.orig_width);
        let iy = (ry * i64::from(self.img_height)) / i64::from(self.orig_height);
        Some((ix as i32, iy as i32))
    }

    /// Returns `true` only when `account_scope` is non-empty and matches exactly.
    pub fn is_valid_for_account(&self, account_scope: &str) -> bool {
        !account_scope.is_empty() && self.account_scope == account_scope
    }

    /// Returns `true` when the frame timestamp is not in the future and within `max_age_ms`.
    pub fn is_fresh(&self, now_ms: u64, max_age_ms: u64) -> bool {
        now_ms >= self.monotonic_ms && now_ms.saturating_sub(self.monotonic_ms) <= max_age_ms
    }
}

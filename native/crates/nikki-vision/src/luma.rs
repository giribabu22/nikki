//! Fixed-grid 96x54 Rec.601 luma + edge-gradient frames and tile-based diffing.

use crate::VisionError;
use serde::{Deserialize, Serialize};

/// Width of the normalized CV frame in pixels.
pub const CV_W: usize = 96;
/// Height of the normalized CV frame in pixels.
pub const CV_H: usize = 54;
/// Number of horizontal tiles in the dirty-tile grid (`12` px per tile).
pub const TILE_COLS: usize = 8;
/// Number of vertical tiles in the dirty-tile grid (`9` px per tile).
pub const TILE_ROWS: usize = 6;
/// Total number of tiles in the dirty-tile grid (`48`, fitting cleanly in `u64`).
pub const TOTAL_TILES: usize = TILE_COLS * TILE_ROWS;

const TILE_W: usize = CV_W / TILE_COLS; // 12
const TILE_H: usize = CV_H / TILE_ROWS; // 9
const FRAME_LEN: usize = CV_W * CV_H; // 5184

// Thresholds from the Nikki clean-room CV contract.
const TILE_LUMA_DIRTY_MAD: f32 = 7.0;
const TILE_EDGE_DIRTY_MAD: f32 = 9.0;
const VISUAL_CHANGE_TILES: usize = 2;
const VISUAL_CHANGE_GLOBAL_MAD: f32 = 3.2;
const VISUAL_CHANGE_EDGE_MAD: f32 = 4.0;
const VISUAL_CHANGE_MAX_TILE_MAD: f32 = 14.0;
const SETTLED_GLOBAL_MAD: f32 = 1.8;
const SETTLED_EDGE_MAD: f32 = 2.2;
const WIDESPREAD_GLOBAL_MAD: f32 = 10.0;
const WIDESPREAD_TILES: usize = TOTAL_TILES / 3; // 16

/// Converts an arbitrary-size top-down BGRA buffer to a `CV_W * CV_H` Rec.601 luma buffer.
///
/// Uses nearest-neighbor sampling and integer Rec.601 weighting `(77*R + 150*G + 29*B) >> 8`.
pub fn bgra_to_cv_luma(width: u32, height: u32, bgra: &[u8]) -> Result<Vec<u8>, VisionError> {
    let w = width as usize;
    let h = height as usize;
    if w == 0 || h == 0 {
        return Err(VisionError::InvalidBuffer(format!(
            "width ({w}) and height ({h}) must be non-zero"
        )));
    }
    let expected_bytes = w
        .checked_mul(h)
        .and_then(|px| px.checked_mul(4))
        .ok_or_else(|| VisionError::InvalidBuffer("dimensions overflow byte length".into()))?;
    if bgra.len() < expected_bytes {
        return Err(VisionError::InvalidBuffer(format!(
            "expected at least {expected_bytes} bytes for {w}x{h} BGRA, got {}",
            bgra.len()
        )));
    }

    let mut luma = vec![0u8; FRAME_LEN];
    for dy in 0..CV_H {
        let sy = (dy * h) / CV_H;
        let src_row = sy * w;
        let dst_row = dy * CV_W;
        for dx in 0..CV_W {
            let sx = (dx * w) / CV_W;
            let idx = (src_row + sx) * 4;
            let b = u32::from(bgra[idx]);
            let g = u32::from(bgra[idx + 1]);
            let r = u32::from(bgra[idx + 2]);
            luma[dst_row + dx] = ((77 * r + 150 * g + 29 * b) >> 8) as u8;
        }
    }
    Ok(luma)
}

/// Returns `true` when a BGRA capture is blank (all-black or completely zeroed/unrendered),
/// typical of hardware-accelerated Electron/GPU/UWP windows under `PrintWindow`.
///
/// Intentional dark-mode windows contain UI text, icons, or borders above near-black luminance
/// and therefore return `false`.
pub fn is_blank_or_black_bgra(width: u32, height: u32, bgra: &[u8]) -> bool {
    let w = width as usize;
    let h = height as usize;
    if w == 0 || h == 0 {
        return true;
    }
    let Some(expected_bytes) = w.checked_mul(h).and_then(|px| px.checked_mul(4)) else {
        return true;
    };
    if bgra.len() < expected_bytes {
        return true;
    }
    let Ok(luma) = bgra_to_cv_luma(width, height, bgra) else {
        return true;
    };
    if luma.is_empty() {
        return true;
    }
    let mut near_black = 0usize;
    let mut zero_alpha = 0usize;
    let mut max_luma = 0u8;
    for &px in &luma {
        if px <= 2 {
            near_black += 1;
        }
        if px > max_luma {
            max_luma = px;
        }
    }
    for dy in 0..CV_H {
        let sy = (dy * h) / CV_H;
        for dx in 0..CV_W {
            let sx = (dx * w) / CV_W;
            let a = bgra[(sy * w + sx) * 4 + 3];
            if a == 0 {
                zero_alpha += 1;
            }
        }
    }
    let total = luma.len();
    let all_zero_alpha = zero_alpha * 100 >= total * 99;
    let mostly_black = near_black * 100 >= total * 99 && max_luma <= 8;
    all_zero_alpha || mostly_black
}

/// Computes a fast Manhattan edge-gradient map for a `CV_W * CV_H` luma buffer.
///
/// Border pixels are `0`. Interior pixels are `(|L[x+1,y] - L[x-1,y]| + |L[x,y+1] - L[x,y-1]|) >> 1`.
pub fn compute_edges(luma: &[u8]) -> Vec<u8> {
    let mut edges = vec![0u8; FRAME_LEN];
    if luma.len() != FRAME_LEN {
        return edges;
    }
    for y in 1..(CV_H - 1) {
        let row = y * CV_W;
        let row_up = (y - 1) * CV_W;
        let row_dn = (y + 1) * CV_W;
        for x in 1..(CV_W - 1) {
            let gx = luma[row + x + 1].abs_diff(luma[row + x - 1]) as u16;
            let gy = luma[row_dn + x].abs_diff(luma[row_up + x]) as u16;
            edges[row + x] = ((gx + gy) >> 1) as u8;
        }
    }
    edges
}

/// A normalized `96x54` grayscale + edge-gradient snapshot bound to a single HWND.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LumaFrame {
    pub hwnd: isize,
    /// Window bounds in screen coordinates: `(left, top, right, bottom)`.
    pub bounds: (i32, i32, i32, i32),
    /// Optional clip region in screen coordinates: `(left, top, right, bottom)`.
    pub region: Option<(i32, i32, i32, i32)>,
    pub luma: Vec<u8>,
    pub edges: Vec<u8>,
}

impl LumaFrame {
    /// Builds a `LumaFrame` by downsampling a BGRA buffer to `CV_W x CV_H`.
    pub fn from_bgra_scaled(
        hwnd: isize,
        bounds: (i32, i32, i32, i32),
        src_w: u32,
        src_h: u32,
        bgra: &[u8],
    ) -> Result<Self, VisionError> {
        let luma = bgra_to_cv_luma(src_w, src_h, bgra)?;
        let edges = compute_edges(&luma);
        Ok(Self {
            hwnd,
            bounds,
            region: None,
            luma,
            edges,
        })
    }

    /// Checked constructor from an already-normalized `CV_W * CV_H` luma buffer.
    pub fn try_from_luma(
        hwnd: isize,
        bounds: (i32, i32, i32, i32),
        luma: Vec<u8>,
    ) -> Result<Self, VisionError> {
        if luma.len() != FRAME_LEN {
            return Err(VisionError::InvalidLumaLength {
                expected: FRAME_LEN,
                actual: luma.len(),
            });
        }
        let edges = compute_edges(&luma);
        Ok(Self {
            hwnd,
            bounds,
            region: None,
            luma,
            edges,
        })
    }

    /// Convenience constructor matching the `nikki-ctl` capture call site.
    ///
    /// # Panics
    /// Panics if `luma.len() != CV_W * CV_H`. Use [`Self::try_from_luma`] for untrusted buffers.
    pub fn from_luma(hwnd: isize, bounds: (i32, i32, i32, i32), luma: Vec<u8>) -> Self {
        assert_eq!(
            luma.len(),
            FRAME_LEN,
            "LumaFrame::from_luma expected {FRAME_LEN} bytes, got {}",
            luma.len()
        );
        let edges = compute_edges(&luma);
        Self {
            hwnd,
            bounds,
            region: None,
            luma,
            edges,
        }
    }

    /// Attaches an optional screen-space tracking region to this frame.
    #[must_use]
    pub fn with_region(mut self, region: Option<(i32, i32, i32, i32)>) -> Self {
        self.region = region;
        self
    }

    /// Computes tile-wise and global luma/edge deltas between `self` and `other`.
    ///
    /// If `self.hwnd != other.hwnd`, returns a `FrameDelta` with `window_switched: true`.
    pub fn diff(&self, other: &LumaFrame) -> FrameDelta {
        if self.hwnd != other.hwnd {
            return FrameDelta {
                window_switched: true,
                ..FrameDelta::default()
            };
        }
        if self.luma.len() != FRAME_LEN
            || other.luma.len() != FRAME_LEN
            || self.edges.len() != FRAME_LEN
            || other.edges.len() != FRAME_LEN
        {
            return FrameDelta {
                window_switched: true,
                ..FrameDelta::default()
            };
        }

        let mut total_luma_sum = 0u64;
        let mut total_edge_sum = 0u64;
        let mut changed_tiles = 0usize;
        let mut dirty_mask = 0u64;
        let mut max_tile_mad = 0.0f32;
        let mut max_tile_edge_mad = 0.0f32;
        let tile_pixels = (TILE_W * TILE_H) as f32;

        for tr in 0..TILE_ROWS {
            let y0 = tr * TILE_H;
            let y1 = y0 + TILE_H;
            for tc in 0..TILE_COLS {
                let x0 = tc * TILE_W;
                let x1 = x0 + TILE_W;
                let mut tile_luma_sum = 0u64;
                let mut tile_edge_sum = 0u64;

                for y in y0..y1 {
                    let row = y * CV_W;
                    for x in x0..x1 {
                        let i = row + x;
                        tile_luma_sum += u64::from(self.luma[i].abs_diff(other.luma[i]));
                        tile_edge_sum += u64::from(self.edges[i].abs_diff(other.edges[i]));
                    }
                }

                total_luma_sum += tile_luma_sum;
                total_edge_sum += tile_edge_sum;

                let tile_mad = tile_luma_sum as f32 / tile_pixels;
                let tile_edge_mad = tile_edge_sum as f32 / tile_pixels;
                if tile_mad > max_tile_mad {
                    max_tile_mad = tile_mad;
                }
                if tile_edge_mad > max_tile_edge_mad {
                    max_tile_edge_mad = tile_edge_mad;
                }
                if tile_mad >= TILE_LUMA_DIRTY_MAD || tile_edge_mad >= TILE_EDGE_DIRTY_MAD {
                    changed_tiles += 1;
                    dirty_mask |= 1u64 << (tr * TILE_COLS + tc);
                }
            }
        }

        let frame_pixels = FRAME_LEN as f32;
        FrameDelta {
            global_mad: total_luma_sum as f32 / frame_pixels,
            edge_mad: total_edge_sum as f32 / frame_pixels,
            changed_tiles,
            dirty_mask,
            max_tile_mad,
            max_tile_edge_mad,
            window_switched: false,
        }
    }

    /// Returns `true` if `self` differs visually from `other` under the default contract.
    pub fn changed_since(&self, other: &LumaFrame) -> bool {
        self.diff(other).is_visual_change()
    }

    /// Returns `true` if `self` differs from `other` above a custom `global_mad` threshold.
    pub fn changed_since_threshold(&self, other: &LumaFrame, threshold: f32) -> bool {
        self.diff(other).significant_change(threshold)
    }
}

/// Summary of visual difference between two `96x54` [`LumaFrame`] snapshots.
#[derive(Debug, Clone, Copy, Default, PartialEq, Serialize, Deserialize)]
pub struct FrameDelta {
    pub global_mad: f32,
    pub edge_mad: f32,
    pub changed_tiles: usize,
    pub dirty_mask: u64,
    pub max_tile_mad: f32,
    pub max_tile_edge_mad: f32,
    pub window_switched: bool,
}

impl FrameDelta {
    /// Total number of tiles in the grid (`48`).
    pub fn total_tiles(&self) -> usize {
        TOTAL_TILES
    }

    /// Fraction of tiles marked dirty (`0.0..=1.0`).
    pub fn changed_fraction(&self) -> f32 {
        self.changed_tiles as f32 / TOTAL_TILES as f32
    }

    /// Returns `true` when the delta represents a meaningful visual change.
    pub fn is_visual_change(&self) -> bool {
        self.window_switched
            || self.changed_tiles >= VISUAL_CHANGE_TILES
            || self.global_mad >= VISUAL_CHANGE_GLOBAL_MAD
            || self.edge_mad >= VISUAL_CHANGE_EDGE_MAD
            || self.max_tile_mad >= VISUAL_CHANGE_MAX_TILE_MAD
    }

    /// Returns `true` when a large portion of the frame changed.
    pub fn is_widespread(&self) -> bool {
        self.window_switched
            || self.changed_tiles >= WIDESPREAD_TILES
            || self.global_mad >= WIDESPREAD_GLOBAL_MAD
    }

    /// Returns `true` when `window_switched` or `global_mad >= threshold`.
    pub fn significant_change(&self, threshold: f32) -> bool {
        self.window_switched || self.global_mad >= threshold
    }

    /// Returns `true` when the frame pair is calm enough to consider settled.
    pub fn is_settled(&self) -> bool {
        !self.window_switched
            && self.changed_tiles == 0
            && self.global_mad < SETTLED_GLOBAL_MAD
            && self.edge_mad < SETTLED_EDGE_MAD
    }

    /// Returns whether tile `(col, row)` is marked dirty in `dirty_mask`.
    pub fn tile_dirty(&self, col: usize, row: usize) -> bool {
        if col >= TILE_COLS || row >= TILE_ROWS {
            return false;
        }
        (self.dirty_mask & (1u64 << (row * TILE_COLS + col))) != 0
    }

    /// Bounding box of dirty tiles in `96x54` CV frame coordinates: `(left, top, right, bottom)`.
    ///
    /// `right` and `bottom` are exclusive. Returns `None` when no tiles are dirty.
    pub fn dirty_bbox_px(&self) -> Option<(usize, usize, usize, usize)> {
        let (min_c, min_r, max_c, max_r) = self.dirty_tile_bounds()?;
        Some((
            min_c * TILE_W,
            min_r * TILE_H,
            (max_c + 1) * TILE_W,
            (max_r + 1) * TILE_H,
        ))
    }

    /// Maps the dirty tile bounding box to screen coordinates, applying padding and optional clipping.
    ///
    /// `frame_bounds` and `clip_region` are `(left, top, right, bottom)`.
    /// Returns `None` if no tiles are dirty, `frame_bounds` is empty, or the clipped box is empty.
    pub fn dirty_bbox_screen(
        &self,
        frame_bounds: (i32, i32, i32, i32),
        pad_px: i32,
        clip_region: Option<(i32, i32, i32, i32)>,
    ) -> Option<(i32, i32, i32, i32)> {
        let (fl, ft, fr, fb) = frame_bounds;
        let fw = i64::from(fr) - i64::from(fl);
        let fh = i64::from(fb) - i64::from(ft);
        if fw <= 0 || fh <= 0 {
            return None;
        }
        let (min_c, min_r, max_c, max_r) = self.dirty_tile_bounds()?;
        let pad = i64::from(pad_px.max(0));

        let mut left = i64::from(fl) + (min_c as i64 * fw) / TILE_COLS as i64 - pad;
        let mut top = i64::from(ft) + (min_r as i64 * fh) / TILE_ROWS as i64 - pad;
        let mut right = i64::from(fl) + ((max_c + 1) as i64 * fw + TILE_COLS as i64 - 1) / TILE_COLS as i64 + pad;
        let mut bottom = i64::from(ft) + ((max_r + 1) as i64 * fh + TILE_ROWS as i64 - 1) / TILE_ROWS as i64 + pad;

        // Clamp to frame bounds first.
        left = left.max(i64::from(fl));
        top = top.max(i64::from(ft));
        right = right.min(i64::from(fr));
        bottom = bottom.min(i64::from(fb));

        if let Some((cl, ct, cr, cb)) = clip_region {
            left = left.max(i64::from(cl));
            top = top.max(i64::from(ct));
            right = right.min(i64::from(cr));
            bottom = bottom.min(i64::from(cb));
        }

        if right <= left || bottom <= top {
            return None;
        }
        Some((left as i32, top as i32, right as i32, bottom as i32))
    }

    fn dirty_tile_bounds(&self) -> Option<(usize, usize, usize, usize)> {
        if self.dirty_mask == 0 {
            return None;
        }
        let mut min_c = TILE_COLS;
        let mut min_r = TILE_ROWS;
        let mut max_c = 0usize;
        let mut max_r = 0usize;
        let mut found = false;

        for r in 0..TILE_ROWS {
            for c in 0..TILE_COLS {
                if self.tile_dirty(c, r) {
                    found = true;
                    min_c = min_c.min(c);
                    min_r = min_r.min(r);
                    max_c = max_c.max(c);
                    max_r = max_r.max(r);
                }
            }
        }
        found.then_some((min_c, min_r, max_c, max_r))
    }
}

#[cfg(test)]
mod blank_frame_tests {
    use super::is_blank_or_black_bgra;

    #[test]
    fn detects_black_zero_alpha_and_invalid_frames_without_false_positive_on_dark_ui() {
        assert!(is_blank_or_black_bgra(0, 10, &[]));
        assert!(is_blank_or_black_bgra(4, 4, &[0u8; 8]));

        // Pure opaque black (alpha=255, RGB=0) -> blank/black
        let mut black = vec![0u8; 16 * 16 * 4];
        for px in black.chunks_exact_mut(4) {
            px[3] = 255;
        }
        assert!(is_blank_or_black_bgra(16, 16, &black));

        // Zero-alpha transparent frame even with non-zero RGB -> blank
        let mut zero_alpha = vec![200u8; 16 * 16 * 4];
        for px in zero_alpha.chunks_exact_mut(4) {
            px[3] = 0;
        }
        assert!(is_blank_or_black_bgra(16, 16, &zero_alpha));

        // Dark-mode window with >1% bright chrome/text pixels -> NOT blank
        let mut dark_ui = black.clone();
        for i in 0..8 {
            let off = i * 4;
            dark_ui[off] = 180;
            dark_ui[off + 1] = 180;
            dark_ui[off + 2] = 180;
            dark_ui[off + 3] = 255;
        }
        assert!(!is_blank_or_black_bgra(16, 16, &dark_ui));
    }
}

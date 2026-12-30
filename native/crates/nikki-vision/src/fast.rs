//! Pure-Rust DSA and fast image-compression helpers tuned for local LLMs / OCR.
//!
//! Includes:
//! - Zero-intermediate-buffer integer area-box BGRA->RGB crop & downscale
//! - 64-bit perceptual difference hash (`dhash64`) & Hamming distance
//! - Fixed-capacity LRU `FrameCache` keyed by HWND for instant unchanged-frame detection
//! - Bitboard flood-fill clustering of `u64` dirty-tile masks into compact ROI rects
//! - Stack-bitset (512-byte) content classifier choosing PNG vs JPEG compression
//! - Zero-dependency FIPS 180-4 SHA-256 hex digest

use crate::luma::{CV_H, CV_W, LumaFrame, TILE_COLS, TILE_ROWS};
use crate::VisionError;
use serde::{Deserialize, Serialize};
use std::collections::VecDeque;

/// Recommended lossless/lossy encoding chosen by [`classify_encoding`].
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EncodingKind {
    Png,
    Jpeg,
}

/// Fast content statistics from a strided BGRA sample.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct ImageStats {
    pub sampled_pixels: usize,
    /// Fraction of adjacent sampled pairs with identical 12-bit quantized color (`0.0..=1.0`).
    pub flatness_ratio: f32,
    /// Number of distinct 4-4-4 RGB buckets seen (out of `4096`) via a stack bitset.
    pub unique_buckets: usize,
    /// Fraction of sampled pixels that sit on a sharp local color transition (`0.0..=1.0`).
    pub sharp_edge_ratio: f32,
}

/// Compact dirty-region rectangle produced by bitboard connected-component clustering.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct DirtyRegion {
    /// Window-relative coordinates `[left, top, right, bottom]` (`right`/`bottom` exclusive).
    pub rect: [i32; 4],
    /// Number of dirty tiles in this connected component.
    pub tiles: usize,
}

/// Cached per-window perception metadata for fast unchanged-frame deduplication.
#[derive(Debug, Clone)]
pub struct CachedWindowFrame {
    pub hwnd: isize,
    pub width: u32,
    pub height: u32,
    pub dhash: u64,
    pub luma: LumaFrame,
    pub sha256: String,
    pub encoding: EncodingKind,
}

/// Bounded LRU frame cache keyed by `hwnd` (O(capacity) scan with tiny fixed cap <= 32).
///
/// Using a compact `VecDeque` instead of a `HashMap` avoids hashing overhead and keeps
/// every cached entry contiguous in cache lines for the small window working sets (`8..=32`)
/// typical of interactive desktop automation.
#[derive(Debug, Clone)]
pub struct FrameCache {
    cap: usize,
    entries: VecDeque<CachedWindowFrame>,
}

impl FrameCache {
    /// Creates a new cache holding at most `cap` windows (clamped to `1..=64`).
    pub fn new(cap: usize) -> Self {
        Self {
            cap: cap.clamp(1, 64),
            entries: VecDeque::with_capacity(cap.clamp(1, 64)),
        }
    }

    /// Looks up the most recent cached frame for `hwnd` without reordering.
    pub fn peek(&self, hwnd: isize) -> Option<&CachedWindowFrame> {
        self.entries.iter().find(|e| e.hwnd == hwnd)
    }

    /// Inserts or updates a window entry, promoting it to the MRU front, and returns the
    /// previous entry for that `hwnd` if one existed.
    pub fn replace(&mut self, entry: CachedWindowFrame) -> Option<CachedWindowFrame> {
        let prev = self
            .entries
            .iter()
            .position(|e| e.hwnd == entry.hwnd)
            .and_then(|idx| self.entries.remove(idx));
        if self.entries.len() >= self.cap {
            self.entries.pop_back();
        }
        self.entries.push_front(entry);
        prev
    }

    /// Removes all cached state for `hwnd`.
    pub fn evict(&mut self, hwnd: isize) {
        self.entries.retain(|e| e.hwnd != hwnd);
    }

    /// Number of windows currently cached.
    pub fn len(&self) -> usize {
        self.entries.len()
    }

    /// Returns `true` when the cache is empty.
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }
}

/// Computes a 64-bit perceptual difference hash (`dHash`) from a `CV_W x CV_H` luma frame.
///
/// Samples a `9x8` grid with integer box averaging and emits 1 bit per horizontal comparison
/// (`left < right`). Identical screens yield Hamming distance `0`; cursor blinks or sub-pixel
/// font hints usually yield `0..=2`.
pub fn dhash64_from_luma(luma: &[u8]) -> u64 {
    if luma.len() != CV_W * CV_H {
        return 0;
    }
    let mut grid = [0u32; 8 * 9];
    for gy in 0..8usize {
        let y0 = (gy * CV_H) / 8;
        let y1 = (((gy + 1) * CV_H) / 8).max(y0 + 1);
        for gx in 0..9usize {
            let x0 = (gx * CV_W) / 9;
            let x1 = (((gx + 1) * CV_W) / 9).max(x0 + 1);
            let mut sum = 0u32;
            let mut count = 0u32;
            for y in y0..y1 {
                let row = y * CV_W;
                for x in x0..x1 {
                    sum += u32::from(luma[row + x]);
                    count += 1;
                }
            }
            grid[gy * 9 + gx] = sum / count.max(1);
        }
    }

    let mut hash = 0u64;
    let mut bit = 0u32;
    for gy in 0..8usize {
        let row = gy * 9;
        for gx in 0..8usize {
            if grid[row + gx] < grid[row + gx + 1] {
                hash |= 1u64 << bit;
            }
            bit += 1;
        }
    }
    hash
}

/// Hamming distance between two 64-bit perceptual hashes (`0..=64`).
#[inline]
pub fn dhash_distance(a: u64, b: u64) -> u32 {
    (a ^ b).count_ones()
}

/// Formats a 64-bit perceptual hash as fixed 16-char lowercase hex.
pub fn dhash_hex(hash: u64) -> String {
    format!("{hash:016x}")
}

/// Fast content classifier over a BGRA buffer using a 512-byte stack bitset (`[u64; 64]`).
///
/// Zero heap allocations. Samples up to ~512 evenly spaced pixels (plus right-neighbor pairs)
/// to distinguish crisp flat UI/text/Paint windows (`EncodingKind::Png`) from photographic,
/// gradient, or video frames (`EncodingKind::Jpeg`).
pub fn analyze_bgra_content(width: u32, height: u32, bgra: &[u8]) -> ImageStats {
    let w = width as usize;
    let h = height as usize;
    if w == 0 || h == 0 || bgra.len() < w.saturating_mul(h).saturating_mul(4) {
        return ImageStats::default();
    }

    // 4096-bit stack bitset for 4-4-4 RGB color buckets (zero heap allocation).
    let mut buckets = [0u64; 64];
    let mut unique_buckets = 0usize;
    let mut sampled_pixels = 0usize;
    let mut flat_pairs = 0usize;
    let mut sharp_pairs = 0usize;

    let rows = h.min(24);
    let cols = w.min(24);

    for ry in 0..rows {
        let y = (ry * h) / rows;
        let row_off = y * w;
        for cx in 0..cols {
            let x = (cx * w) / cols;
            let idx = (row_off + x) * 4;
            let b = bgra[idx];
            let g = bgra[idx + 1];
            let r = bgra[idx + 2];
            let key = (usize::from(r >> 4) << 8) | (usize::from(g >> 4) << 4) | usize::from(b >> 4);
            let word = &mut buckets[key >> 6];
            let mask = 1u64 << (key & 63);
            if (*word & mask) == 0 {
                *word |= mask;
                unique_buckets += 1;
            }
            sampled_pixels += 1;

            if x + 1 < w {
                let nidx = idx + 4;
                let nb = bgra[nidx];
                let ng = bgra[nidx + 1];
                let nr = bgra[nidx + 2];
                let diff = u32::from(r.abs_diff(nr))
                    + u32::from(g.abs_diff(ng))
                    + u32::from(b.abs_diff(nb));
                if diff <= 6 {
                    flat_pairs += 1;
                } else if diff >= 96 {
                    sharp_pairs += 1;
                }
            }
        }
    }

    let denom = sampled_pixels.max(1) as f32;
    ImageStats {
        sampled_pixels,
        flatness_ratio: flat_pairs as f32 / denom,
        unique_buckets,
        sharp_edge_ratio: sharp_pairs as f32 / denom,
    }
}

/// Chooses PNG for flat/UI/text/Paint windows (crisp OCR + smaller) and JPEG for rich photos.
pub fn classify_encoding(stats: ImageStats) -> EncodingKind {
    if stats.sampled_pixels == 0 {
        return EncodingKind::Png;
    }
    // Flat UI/Paint/code screens have either lots of solid runs or a compact color palette.
    if stats.flatness_ratio >= 0.58
        || stats.unique_buckets <= 96
        || (stats.unique_buckets <= 192 && stats.sharp_edge_ratio >= 0.08)
    {
        EncodingKind::Png
    } else {
        EncodingKind::Jpeg
    }
}

/// Computes target `(dst_w, dst_h)` keeping aspect ratio within `max_edge`.
/// Never upscales. Always returns dimensions `>= 1`.
pub fn fit_within_max_edge(src_w: u32, src_h: u32, max_edge: u32) -> (u32, u32) {
    let sw = src_w.max(1);
    let sh = src_h.max(1);
    let cap = max_edge.max(1);
    let longest = sw.max(sh);
    if longest <= cap {
        return (sw, sh);
    }
    if sw >= sh {
        let dh = ((u64::from(sh) * u64::from(cap) + u64::from(sw) / 2) / u64::from(sw)).max(1) as u32;
        (cap, dh)
    } else {
        let dw = ((u64::from(sw) * u64::from(cap) + u64::from(sh) / 2) / u64::from(sh)).max(1) as u32;
        (dw, cap)
    }
}

/// Converts and optionally crops + area-box downscales a BGRA buffer directly into packed RGB.
///
/// Key speedup vs `bgra -> full RgbImage -> DynamicImage::thumbnail`:
/// - Never allocates a full-resolution intermediate RGB buffer (saves ~8 MB on 1080p, ~33 MB on 4K).
/// - Crops `region` (`[left, top, right, bottom]` in window-relative coords) before touching pixels.
/// - Uses integer area averaging when shrinking so text stays legible for OCR / local VLMs.
pub fn crop_downscale_bgra_to_rgb(
    src_w: u32,
    src_h: u32,
    bgra: &[u8],
    region: Option<[i32; 4]>,
    max_edge: Option<u32>,
) -> Result<(u32, u32, Vec<u8>), VisionError> {
    let sw = src_w as usize;
    let sh = src_h as usize;
    if sw == 0 || sh == 0 {
        return Err(VisionError::InvalidBuffer(format!(
            "width ({sw}) and height ({sh}) must be non-zero"
        )));
    }
    let expected = sw
        .checked_mul(sh)
        .and_then(|n| n.checked_mul(4))
        .ok_or_else(|| VisionError::InvalidBuffer("dimensions overflow byte length".into()))?;
    if bgra.len() < expected {
        return Err(VisionError::InvalidBuffer(format!(
            "expected at least {expected} bytes for {sw}x{sh} BGRA, got {}",
            bgra.len()
        )));
    }

    let (cl, ct, cr, cb) = match region {
        Some([l, t, r, b]) => {
            let left = l.clamp(0, src_w as i32) as usize;
            let top = t.clamp(0, src_h as i32) as usize;
            let right = r.clamp(0, src_w as i32) as usize;
            let bottom = b.clamp(0, src_h as i32) as usize;
            if right <= left || bottom <= top {
                return Err(VisionError::InvalidBuffer(
                    "crop region is empty or outside capture bounds".into(),
                ));
            }
            (left, top, right, bottom)
        }
        None => (0, 0, sw, sh),
    };

    let crop_w = cr - cl;
    let crop_h = cb - ct;
    let (dst_w, dst_h) = match max_edge {
        Some(cap) => {
            let (dw, dh) = fit_within_max_edge(crop_w as u32, crop_h as u32, cap);
            (dw as usize, dh as usize)
        }
        None => (crop_w, crop_h),
    };

    let mut rgb = Vec::with_capacity(dst_w * dst_h * 3);

    // Fast path: 1:1 crop/full conversion (no downscaling).
    if dst_w == crop_w && dst_h == crop_h {
        for y in ct..cb {
            let row_start = (y * sw + cl) * 4;
            let row_end = row_start + crop_w * 4;
            let row = &bgra[row_start..row_end];
            for px in row.as_chunks::<4>().0 {
                rgb.push(px[2]);
                rgb.push(px[1]);
                rgb.push(px[0]);
            }
        }
        return Ok((dst_w as u32, dst_h as u32, rgb));
    }

    // Area-box integer downscaler: each output pixel averages the exact source footprint
    // [sx0..sx1) x [sy0..sy1) (always >= 1x1). Zero floating-point math in inner loop.
    for dy in 0..dst_h {
        let sy0 = ct + (dy * crop_h) / dst_h;
        let sy1 = (ct + ((dy + 1) * crop_h) / dst_h).max(sy0 + 1).min(cb);
        for dx in 0..dst_w {
            let sx0 = cl + (dx * crop_w) / dst_w;
            let sx1 = (cl + ((dx + 1) * crop_w) / dst_w).max(sx0 + 1).min(cr);
            let mut sum_r = 0u32;
            let mut sum_g = 0u32;
            let mut sum_b = 0u32;
            let mut count = 0u32;
            for sy in sy0..sy1 {
                let row_off = sy * sw;
                for sx in sx0..sx1 {
                    let i = (row_off + sx) * 4;
                    sum_b += u32::from(bgra[i]);
                    sum_g += u32::from(bgra[i + 1]);
                    sum_r += u32::from(bgra[i + 2]);
                    count += 1;
                }
            }
            let half = count / 2;
            rgb.push(((sum_r + half) / count) as u8);
            rgb.push(((sum_g + half) / count) as u8);
            rgb.push(((sum_b + half) / count) as u8);
        }
    }

    Ok((dst_w as u32, dst_h as u32, rgb))
}

/// Clusters a `48`-bit (`8x6`) dirty-tile bitmask into compact window-relative ROI rects
/// using bitboard BFS (`trailing_zeros()` pop loop, `O(popcount)` time).
///
/// Results are sorted largest-tile-count first and capped at `max_regions`.
pub fn dirty_regions_from_mask(
    mut mask: u64,
    frame_w: u32,
    frame_h: u32,
    pad_px: i32,
    max_regions: usize,
) -> Vec<DirtyRegion> {
    const ALL_TILES_MASK: u64 = (1u64 << (TILE_COLS * TILE_ROWS)) - 1;
    mask &= ALL_TILES_MASK;
    if mask == 0 || frame_w == 0 || frame_h == 0 || max_regions == 0 {
        return Vec::new();
    }

    let fw = i64::from(frame_w);
    let fh = i64::from(frame_h);
    let pad = i64::from(pad_px.max(0));
    let mut regions = Vec::new();

    while mask != 0 {
        let seed = mask.trailing_zeros() as usize;
        let mut queue = [0usize; TILE_COLS * TILE_ROWS];
        let mut head = 0usize;
        let mut tail = 0usize;
        queue[tail] = seed;
        tail += 1;
        mask &= !(1u64 << seed);

        let mut min_c = TILE_COLS;
        let mut min_r = TILE_ROWS;
        let mut max_c = 0usize;
        let mut max_r = 0usize;
        let mut count = 0usize;

        while head < tail {
            let idx = queue[head];
            head += 1;
            let r = idx / TILE_COLS;
            let c = idx % TILE_COLS;
            min_c = min_c.min(c);
            min_r = min_r.min(r);
            max_c = max_c.max(c);
            max_r = max_r.max(r);
            count += 1;

            // 8-connected neighbors so diagonal UI updates stay in one compact ROI.
            let r_lo = r.saturating_sub(1);
            let r_hi = (r + 1).min(TILE_ROWS - 1);
            let c_lo = c.saturating_sub(1);
            let c_hi = (c + 1).min(TILE_COLS - 1);
            for nr in r_lo..=r_hi {
                for nc in c_lo..=c_hi {
                    let nidx = nr * TILE_COLS + nc;
                    let nbit = 1u64 << nidx;
                    if (mask & nbit) != 0 {
                        mask &= !nbit;
                        queue[tail] = nidx;
                        tail += 1;
                    }
                }
            }
        }

        let left = ((min_c as i64 * fw) / TILE_COLS as i64 - pad).max(0) as i32;
        let top = ((min_r as i64 * fh) / TILE_ROWS as i64 - pad).max(0) as i32;
        let right = (((max_c + 1) as i64 * fw + TILE_COLS as i64 - 1) / TILE_COLS as i64 + pad)
            .min(fw) as i32;
        let bottom = (((max_r + 1) as i64 * fh + TILE_ROWS as i64 - 1) / TILE_ROWS as i64 + pad)
            .min(fh) as i32;
        if right > left && bottom > top {
            regions.push(DirtyRegion {
                rect: [left, top, right, bottom],
                tiles: count,
            });
        }
    }

    regions.sort_by(|a, b| b.tiles.cmp(&a.tiles).then_with(|| a.rect.cmp(&b.rect)));
    regions.truncate(max_regions);
    regions
}

/// Pure-Rust FIPS 180-4 SHA-256 digest returned as 64 lowercase hex chars.
pub fn sha256_hex(data: &[u8]) -> String {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2,
    ];

    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
        0x5be0cd19,
    ];

    let bit_len = (data.len() as u64).wrapping_mul(8);
    let mut padded = Vec::with_capacity((data.len() + 9).div_ceil(64) * 64);
    padded.extend_from_slice(data);
    padded.push(0x80);
    while padded.len() % 64 != 56 {
        padded.push(0);
    }
    padded.extend_from_slice(&bit_len.to_be_bytes());

    let mut w = [0u32; 64];
    for chunk in padded.as_chunks::<64>().0 {
        for (i, word) in chunk.as_chunks::<4>().0.iter().enumerate() {
            w[i] = u32::from_be_bytes(*word);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }

        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh] = h;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);

            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }

        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }

    let mut out = String::with_capacity(64);
    for word in h {
        use std::fmt::Write;
        let _ = write!(&mut out, "{word:08x}");
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha256_matches_nist_vectors() {
        assert_eq!(
            sha256_hex(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn dhash_distinguishes_gradients_and_tracks_similarity() {
        let mut asc = vec![0u8; CV_W * CV_H];
        let mut desc = vec![0u8; CV_W * CV_H];
        for y in 0..CV_H {
            for x in 0..CV_W {
                asc[y * CV_W + x] = (x * 2) as u8;
                desc[y * CV_W + x] = (200 - x * 2) as u8;
            }
        }
        let ha = dhash64_from_luma(&asc);
        let hd = dhash64_from_luma(&desc);
        assert_eq!(dhash_distance(ha, ha), 0);
        assert!(dhash_distance(ha, hd) >= 48);
        assert_eq!(dhash_hex(ha).len(), 16);
    }

    #[test]
    fn crop_downscale_avoids_intermediate_and_averages_area() {
        // 4x4 BGRA with distinct quadrants: TL=red, TR=green, BL=blue, BR=white.
        let mut bgra = Vec::with_capacity(4 * 4 * 4);
        for y in 0..4 {
            for x in 0..4 {
                let (r, g, b) = match (x < 2, y < 2) {
                    (true, true) => (255u8, 0u8, 0u8),
                    (false, true) => (0u8, 255u8, 0u8),
                    (true, false) => (0u8, 0u8, 255u8),
                    (false, false) => (255u8, 255u8, 255u8),
                };
                bgra.extend_from_slice(&[b, g, r, 255]);
            }
        }
        let (w, h, rgb) = crop_downscale_bgra_to_rgb(4, 4, &bgra, None, Some(2)).unwrap();
        assert_eq!((w, h), (2, 2));
        assert_eq!(
            rgb,
            vec![255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255]
        );

        let (cw, ch, cropped) =
            crop_downscale_bgra_to_rgb(4, 4, &bgra, Some([2, 0, 4, 2]), None).unwrap();
        assert_eq!((cw, ch), (2, 2));
        assert_eq!(cropped, [0, 255, 0].repeat(4));

        assert!(crop_downscale_bgra_to_rgb(4, 4, &bgra, Some([3, 3, 2, 2]), None).is_err());
    }

    #[test]
    fn content_classifier_picks_png_for_ui_and_jpeg_for_photo() {
        let flat_bgra = vec![240u8; 64 * 64 * 4];
        let flat_stats = analyze_bgra_content(64, 64, &flat_bgra);
        assert_eq!(classify_encoding(flat_stats), EncodingKind::Png);

        let mut photo = Vec::with_capacity(64 * 64 * 4);
        let mut seed = 0x1234_5678u32;
        for _ in 0..(64 * 64) {
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            let b = (seed >> 24) as u8;
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            let g = (seed >> 24) as u8;
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            let r = (seed >> 24) as u8;
            photo.extend_from_slice(&[b, g, r, 255]);
        }
        let photo_stats = analyze_bgra_content(64, 64, &photo);
        assert_eq!(classify_encoding(photo_stats), EncodingKind::Jpeg);
    }

    #[test]
    fn dirty_regions_clusters_separate_components() {
        // Two separate clusters: top-left (0,0)-(1,0) and bottom-right (7,5).
        let mask = (1u64 << 0) | (1u64 << 1) | (1u64 << (5 * TILE_COLS + 7));
        let regions = dirty_regions_from_mask(mask, 800, 600, 0, 4);
        assert_eq!(regions.len(), 2);
        assert_eq!(regions[0].tiles, 2);
        assert_eq!(regions[0].rect, [0, 0, 200, 100]);
        assert_eq!(regions[1].tiles, 1);
        assert_eq!(regions[1].rect, [700, 500, 800, 600]);
    }

    #[test]
    fn frame_cache_evicts_lru_and_updates_mru() {
        let mut cache = FrameCache::new(2);
        let mk = |hwnd: isize| CachedWindowFrame {
            hwnd,
            width: 100,
            height: 100,
            dhash: hwnd as u64,
            luma: LumaFrame::from_luma(hwnd, (0, 0, 100, 100), vec![0; CV_W * CV_H]),
            sha256: String::new(),
            encoding: EncodingKind::Png,
        };
        assert!(cache.replace(mk(1)).is_none());
        assert!(cache.replace(mk(2)).is_none());
        // Touch 1 so 2 becomes LRU.
        assert!(cache.replace(mk(1)).is_some());
        assert!(cache.replace(mk(3)).is_none());
        assert_eq!(cache.len(), 2);
        assert!(cache.peek(1).is_some());
        assert!(cache.peek(3).is_some());
        assert!(cache.peek(2).is_none());
    }
}

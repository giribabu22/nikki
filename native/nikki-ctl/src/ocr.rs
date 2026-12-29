//! Offline WinRT OCR (`Windows.Media.Ocr`) over `PrintWindow`-only captures.
//!
//! Zero external crates required — uses the built-in Windows 10/11 OCR engine.
//! Always invoked after the caller verifies the target window is non-blocked
//! and passes unbounded `UIA_IsPasswordPropertyId` pre/post scans.

use anyhow::{bail, Result};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::time::Instant;

pub const DEFAULT_MAX_OCR_CHARS: usize = 1_200;
pub const HARD_MAX_OCR_CHARS: usize = 4_000;
pub const DEFAULT_MAX_OCR_MATCHES: usize = 10;
pub const HARD_MAX_OCR_MATCHES: usize = 25;
pub const MAX_OCR_QUERY_CHARS: usize = 120;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct OcrWord {
    pub text: String,
    /// Window-relative bounding box `[left, top, right, bottom]`.
    pub rect: [i32; 4],
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct OcrLine {
    pub text: String,
    pub words: Vec<OcrWord>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct OcrMatch {
    pub text: String,
    /// Window-relative bounding box `[left, top, right, bottom]`.
    pub rect: [i32; 4],
    /// Window-relative center `[cx, cy]`.
    pub center: [i32; 2],
    pub score: u32,
}

/// Validates an optional window-relative OCR crop rectangle `[left, top, right, bottom]`.
pub fn validate_region(region: Option<[i32; 4]>) -> Result<()> {
    if let Some([l, t, r, b]) = region
        && (l < 0 || t < 0 || r <= l || b <= t || r > 32_768 || b > 32_768)
    {
        bail!("invalid_args:OCR region must be a valid non-empty window rect.");
    }
    Ok(())
}

/// Crops a top-down BGRA buffer to `region` without allocating when `region` is `None`.
pub fn crop_bgra(
    src_w: u32,
    src_h: u32,
    bgra: &[u8],
    region: Option<[i32; 4]>,
) -> Result<(u32, u32, i32, i32, Vec<u8>)> {
    let sw = src_w as usize;
    let sh = src_h as usize;
    if sw == 0 || sh == 0 || bgra.len() < sw.saturating_mul(sh).saturating_mul(4) {
        bail!("capture_failed:Invalid BGRA buffer for OCR.");
    }
    let Some([l, t, r, b]) = region else {
        return Ok((src_w, src_h, 0, 0, bgra.to_vec()));
    };
    let left = l.clamp(0, src_w as i32) as usize;
    let top = t.clamp(0, src_h as i32) as usize;
    let right = r.clamp(0, src_w as i32) as usize;
    let bottom = b.clamp(0, src_h as i32) as usize;
    if right <= left || bottom <= top {
        bail!("invalid_args:OCR crop region is empty or outside window bounds.");
    }
    let cw = right - left;
    let ch = bottom - top;
    let mut out = Vec::with_capacity(cw * ch * 4);
    for y in top..bottom {
        let start = (y * sw + left) * 4;
        out.extend_from_slice(&bgra[start..start + cw * 4]);
    }
    Ok((cw as u32, ch as u32, left as i32, top as i32, out))
}

fn truncate_chars(text: &str, max_chars: usize) -> String {
    if text.chars().count() <= max_chars {
        return text.to_string();
    }
    text.chars().take(max_chars).collect()
}

fn union_rect(words: &[OcrWord]) -> [i32; 4] {
    let mut l = i32::MAX;
    let mut t = i32::MAX;
    let mut r = i32::MIN;
    let mut b = i32::MIN;
    for w in words {
        l = l.min(w.rect[0]);
        t = t.min(w.rect[1]);
        r = r.max(w.rect[2]);
        b = b.max(w.rect[3]);
    }
    [l, t, r, b]
}

/// Matches a case-insensitive query against OCR lines (single-word and multi-word spans).
/// Results are sorted highest score first, then top-to-bottom, left-to-right.
pub fn match_ocr_lines(lines: &[OcrLine], query: &str, max_matches: usize) -> Vec<OcrMatch> {
    let needle = query.trim().to_lowercase();
    if needle.is_empty() || max_matches == 0 {
        return Vec::new();
    }
    let needle_tokens: Vec<&str> = needle.split_whitespace().collect();
    let mut matches = Vec::new();

    for line in lines {
        if line.words.is_empty() {
            continue;
        }
        // Single-word exact/substring matches.
        if needle_tokens.len() == 1 {
            for word in &line.words {
                let low = word.text.trim().to_lowercase();
                let score = if low == needle {
                    100
                } else if low.starts_with(&needle) {
                    85
                } else if low.contains(&needle) {
                    70
                } else {
                    0
                };
                if score > 0 {
                    let [l, t, r, b] = word.rect;
                    matches.push(OcrMatch {
                        text: word.text.clone(),
                        rect: word.rect,
                        center: [(l + r) / 2, (t + b) / 2],
                        score,
                    });
                }
            }
            continue;
        }

        // Multi-word sliding window across words in the same line.
        let win = needle_tokens.len();
        if line.words.len() < win {
            continue;
        }
        for start in 0..=(line.words.len() - win) {
            let slice = &line.words[start..start + win];
            let joined = slice
                .iter()
                .map(|w| w.text.trim().to_lowercase())
                .collect::<Vec<_>>()
                .join(" ");
            let score = if joined == needle {
                100
            } else if joined.contains(&needle) {
                80
            } else {
                0
            };
            if score > 0 {
                let rect = union_rect(slice);
                matches.push(OcrMatch {
                    text: slice.iter().map(|w| w.text.as_str()).collect::<Vec<_>>().join(" "),
                    rect,
                    center: [(rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2],
                    score,
                });
            }
        }
    }

    matches.sort_by(|a, b| {
        b.score
            .cmp(&a.score)
            .then_with(|| a.rect[1].cmp(&b.rect[1]))
            .then_with(|| a.rect[0].cmp(&b.rect[0]))
    });
    matches.truncate(max_matches);
    matches
}

#[cfg(windows)]
fn recognize_bgra(width: u32, height: u32, offset_x: i32, offset_y: i32, bgra: &[u8]) -> Result<Vec<OcrLine>> {
    use windows::Graphics::Imaging::{BitmapPixelFormat, SoftwareBitmap};
    use windows::Media::Ocr::OcrEngine;
    use windows::Security::Cryptography::CryptographicBuffer;

    let engine = OcrEngine::TryCreateFromUserProfileLanguages()
        .map_err(|e| anyhow::anyhow!("not_supported:Windows OCR engine unavailable: {e}"))?;
    let buffer = CryptographicBuffer::CreateFromByteArray(bgra)
        .map_err(|e| anyhow::anyhow!("ocr_error:Failed to wrap image buffer: {e}"))?;
    let bitmap = SoftwareBitmap::CreateCopyFromBuffer(
        &buffer,
        BitmapPixelFormat::Bgra8,
        width as i32,
        height as i32,
    )
    .map_err(|e| anyhow::anyhow!("ocr_error:Failed to create SoftwareBitmap: {e}"))?;
    let result = engine
        .RecognizeAsync(&bitmap)
        .map_err(|e| anyhow::anyhow!("ocr_error:OCR RecognizeAsync failed: {e}"))?
        .get()
        .map_err(|e| anyhow::anyhow!("ocr_error:OCR recognition failed: {e}"))?;

    let mut lines = Vec::new();
    let ocr_lines = result.Lines()?;
    for i in 0..ocr_lines.Size()? {
        let line = ocr_lines.GetAt(i)?;
        let line_text = line.Text()?.to_string();
        let ocr_words = line.Words()?;
        let mut words = Vec::with_capacity(ocr_words.Size()? as usize);
        for j in 0..ocr_words.Size()? {
            let word = ocr_words.GetAt(j)?;
            let rect = word.BoundingRect()?;
            let l = offset_x + rect.X.round() as i32;
            let t = offset_y + rect.Y.round() as i32;
            let r = l + rect.Width.round().max(1.0) as i32;
            let b = t + rect.Height.round().max(1.0) as i32;
            words.push(OcrWord {
                text: word.Text()?.to_string(),
                rect: [l, t, r, b],
            });
        }
        lines.push(OcrLine { text: line_text, words });
    }
    Ok(lines)
}

#[cfg(not(windows))]
fn recognize_bgra(_width: u32, _height: u32, _offset_x: i32, _offset_y: i32, _bgra: &[u8]) -> Result<Vec<OcrLine>> {
    bail!("not_supported:Windows OCR requires Windows.")
}

pub fn ocr_window(hwnd: isize, region: Option<[i32; 4]>, max_chars: usize) -> Result<Value> {
    validate_region(region)?;
    let cap = max_chars.clamp(1, HARD_MAX_OCR_CHARS);
    let t0 = Instant::now();
    let (src_w, src_h, bgra) = crate::window_capture::capture_window_bgra(hwnd)?;
    let (w, h, ox, oy, cropped) = crop_bgra(src_w, src_h, &bgra, region)?;
    let lines = recognize_bgra(w, h, ox, oy, &cropped)?;
    let elapsed_ms = t0.elapsed().as_millis() as u64;

    let joined = lines
        .iter()
        .map(|l| l.text.as_str())
        .collect::<Vec<_>>()
        .join("\n");
    let text = truncate_chars(&joined, cap);
    let line_count = lines.len();
    let word_count: usize = lines.iter().map(|l| l.words.len()).sum();

    Ok(json!({
        "hwnd": hwnd,
        "text": text,
        "line_count": line_count,
        "word_count": word_count,
        "width": w,
        "height": h,
        "ocr_ms": elapsed_ms,
        "verified": true,
    }))
}

pub fn find_text_on_window(
    hwnd: isize,
    query: &str,
    region: Option<[i32; 4]>,
    max_matches: usize,
) -> Result<Value> {
    validate_region(region)?;
    let q = query.trim();
    if q.is_empty() || q.chars().count() > MAX_OCR_QUERY_CHARS || q.chars().any(char::is_control) {
        bail!("invalid_args:OCR query must be non-empty plain text.");
    }
    let cap = max_matches.clamp(1, HARD_MAX_OCR_MATCHES);
    let t0 = Instant::now();
    let (src_w, src_h, bgra) = crate::window_capture::capture_window_bgra(hwnd)?;
    let (w, h, ox, oy, cropped) = crop_bgra(src_w, src_h, &bgra, region)?;
    let lines = recognize_bgra(w, h, ox, oy, &cropped)?;
    let matches = match_ocr_lines(&lines, q, cap);
    let elapsed_ms = t0.elapsed().as_millis() as u64;

    Ok(json!({
        "hwnd": hwnd,
        "count": matches.len(),
        "matches": matches,
        "width": w,
        "height": h,
        "ocr_ms": elapsed_ms,
        "verified": true,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn crop_bgra_extracts_exact_region_and_offsets() {
        let mut bgra = Vec::with_capacity(4 * 4 * 4);
        for y in 0..4u8 {
            for x in 0..4u8 {
                bgra.extend_from_slice(&[x, y, 0, 255]);
            }
        }
        let (cw, ch, ox, oy, out) = crop_bgra(4, 4, &bgra, Some([1, 2, 3, 4])).unwrap();
        assert_eq!((cw, ch, ox, oy), (2, 2, 1, 2));
        assert_eq!(out.len(), 16);
        assert_eq!(&out[0..4], &[1, 2, 0, 255]);
        assert_eq!(&out[12..16], &[2, 3, 0, 255]);
    }

    #[test]
    fn match_ocr_lines_ranks_exact_single_and_multi_word_spans() {
        let lines = vec![
            OcrLine {
                text: "Save As dialog".into(),
                words: vec![
                    OcrWord { text: "Save".into(), rect: [10, 20, 50, 40] },
                    OcrWord { text: "As".into(), rect: [55, 20, 75, 40] },
                    OcrWord { text: "dialog".into(), rect: [80, 20, 140, 40] },
                ],
            },
            OcrLine {
                text: "Unsaved changes".into(),
                words: vec![
                    OcrWord { text: "Unsaved".into(), rect: [10, 80, 90, 100] },
                ],
            },
        ];

        let single = match_ocr_lines(&lines, "save", 5);
        assert_eq!(single.len(), 2);
        assert_eq!(single[0].text, "Save");
        assert_eq!(single[0].score, 100);
        assert_eq!(single[0].center, [30, 30]);
        assert_eq!(single[1].text, "Unsaved");
        assert_eq!(single[1].score, 70);

        let multi = match_ocr_lines(&lines, "save as", 5);
        assert_eq!(multi.len(), 1);
        assert_eq!(multi[0].text, "Save As");
        assert_eq!(multi[0].rect, [10, 20, 75, 40]);
        assert_eq!(multi[0].center, [42, 30]);
    }

    #[test]
    fn match_ocr_lines_handles_unicode_case_folding() {
        let lines = vec![
            OcrLine {
                text: "Café ÜBUNG Привет".into(),
                words: vec![
                    OcrWord { text: "Café".into(), rect: [0, 0, 40, 20] },
                    OcrWord { text: "ÜBUNG".into(), rect: [45, 0, 100, 20] },
                    OcrWord { text: "Привет".into(), rect: [105, 0, 170, 20] },
                ],
            },
            OcrLine {
                text: "café übung привет".into(),
                words: vec![
                    OcrWord { text: "café".into(), rect: [0, 30, 40, 50] },
                    OcrWord { text: "übung".into(), rect: [45, 30, 100, 50] },
                    OcrWord { text: "привет".into(), rect: [105, 30, 170, 50] },
                ],
            },
        ];

        let cafe = match_ocr_lines(&lines, "café", 5);
        assert_eq!(cafe.len(), 2);
        assert_eq!(cafe[0].score, 100);
        assert_eq!(cafe[1].score, 100);
        assert_eq!(cafe[0].text, "Café");
        assert_eq!(cafe[1].text, "café");

        let cafe_upper = match_ocr_lines(&lines, "CAFÉ", 5);
        assert_eq!(cafe_upper.len(), 2);

        let uebung = match_ocr_lines(&lines, "übung", 5);
        assert_eq!(uebung.len(), 2);
        assert_eq!(uebung[0].text, "ÜBUNG");
        assert_eq!(uebung[1].text, "übung");

        let privet = match_ocr_lines(&lines, "привет", 5);
        assert_eq!(privet.len(), 2);
        assert_eq!(privet[0].text, "Привет");
        assert_eq!(privet[1].text, "привет");

        let privet_upper = match_ocr_lines(&lines, "ПРИВЕТ", 5);
        assert_eq!(privet_upper.len(), 2);

        let multi = match_ocr_lines(&lines, "café übung", 5);
        assert_eq!(multi.len(), 2);
        assert_eq!(multi[0].text, "Café ÜBUNG");
        assert_eq!(multi[0].score, 100);
    }

    #[test]
    fn validate_region_rejects_bad_rects() {
        assert!(validate_region(None).is_ok());
        assert!(validate_region(Some([0, 0, 640, 480])).is_ok());
        assert!(validate_region(Some([-1, 0, 100, 100])).is_err());
        assert!(validate_region(Some([100, 50, 100, 100])).is_err());
    }
}

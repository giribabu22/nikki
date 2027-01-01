//! Window-only capture: never fall back to a desktop BitBlt on PrintWindow failure.
use anyhow::{bail, Result};
use base64::Engine;
use image::codecs::jpeg::JpegEncoder;
use image::codecs::png::{CompressionType, FilterType as PngFilterType, PngEncoder};
use image::{ColorType, ImageEncoder};
use nikki_vision::{
    analyze_bgra_content, classify_encoding, crop_downscale_bgra_to_rgb, dhash64_from_luma,
    dhash_distance, dhash_hex, dirty_regions_from_mask, sha256_hex, CachedWindowFrame,
    CvTransitionReport, EncodingKind, FrameCache, LumaFrame,
};
use serde_json::{json, Value};
use std::io::Write;
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const MAX_INLINE_B64_BYTES: usize = 48_000;
const FRAME_CACHE_CAPACITY: usize = 16;
const MAX_DIRTY_REGIONS: usize = 4;

static FRAME_CACHE: OnceLock<Mutex<FrameCache>> = OnceLock::new();
static FILE_SEQ: AtomicU64 = AtomicU64::new(1);

fn frame_cache() -> &'static Mutex<FrameCache> {
    FRAME_CACHE.get_or_init(|| Mutex::new(FrameCache::new(FRAME_CACHE_CAPACITY)))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CaptureMode {
    InlineJpeg,
    FullPngFile,
    FullJpegFile,
    AutoFile,
}

impl CaptureMode {
    pub fn parse(raw: Option<&str>) -> Result<Self> {
        match raw.map(str::trim).filter(|s| !s.is_empty()) {
            None | Some("inline_jpeg") => Ok(Self::InlineJpeg),
            Some("full_png_file") => Ok(Self::FullPngFile),
            Some("full_jpeg_file") => Ok(Self::FullJpegFile),
            Some("auto_file") => Ok(Self::AutoFile),
            Some(_) => bail!("invalid_args:Unsupported screenshot mode."),
        }
    }

    pub fn is_file(self) -> bool {
        !matches!(self, Self::InlineJpeg)
    }
}

#[derive(Debug, Clone, Default)]
pub struct ScreenshotOptions {
    pub mode: Option<String>,
    pub out_dir: Option<String>,
    pub max_edge: Option<u32>,
    pub quality: Option<u8>,
    pub region: Option<[i32; 4]>,
}

impl ScreenshotOptions {
    pub fn validate(&self) -> Result<CaptureMode> {
        let mode = CaptureMode::parse(self.mode.as_deref())?;
        if let Some(edge) = self.max_edge
            && !(128..=4096).contains(&edge)
        {
            bail!("invalid_args:Screenshot max_edge must be in 128..=4096.");
        }
        if let Some(q) = self.quality
            && !(30..=95).contains(&q)
        {
            bail!("invalid_args:Screenshot quality must be in 30..=95.");
        }
        if let Some([l, t, r, b]) = self.region
            && (l < 0 || t < 0 || r <= l || b <= t || r > 32_768 || b > 32_768)
        {
            bail!("invalid_args:Screenshot region must be a valid non-empty window rect.");
        }
        if mode.is_file() {
            let dir = self
                .out_dir
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .ok_or_else(|| anyhow::anyhow!("invalid_args:File screenshot mode requires out_dir."))?;
            validate_out_dir(dir)?;
        } else if self.out_dir.is_some() {
            bail!("invalid_args:inline_jpeg screenshot mode does not accept out_dir.");
        }
        Ok(mode)
    }
}

/// Validates a caller-supplied output directory for file-mode screenshots.
/// Rejects relative paths, `..` traversal, UNC/device prefixes, and symlinks/reparse points.
pub fn validate_out_dir(raw: &str) -> Result<PathBuf> {
    if raw.is_empty() || raw.len() > 260 || raw.contains('\0') {
        bail!("invalid_args:Invalid screenshot output directory.");
    }
    if raw.starts_with(r"\\") || raw.starts_with("//") {
        bail!("invalid_args:Network or device paths are not allowed for screenshots.");
    }
    let path = Path::new(raw);
    if !path.is_absolute() {
        bail!("invalid_args:Screenshot output directory must be absolute.");
    }
    for comp in path.components() {
        if matches!(comp, Component::ParentDir) {
            bail!("invalid_args:Screenshot output directory must not contain '..'.");
        }
    }
    let mut prefix = PathBuf::new();
    for comp in path.components() {
        prefix.push(comp.as_os_str());
        if matches!(comp, Component::Prefix(_)) {
            continue;
        }
        let meta = std::fs::symlink_metadata(&prefix)
            .map_err(|_| anyhow::anyhow!("invalid_args:Screenshot output directory does not exist."))?;
        if meta.file_type().is_symlink() {
            bail!("invalid_args:Screenshot output directory must not be a symlink.");
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0400;
            if (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
                bail!("invalid_args:Screenshot output directory must not be a reparse point.");
            }
        }
        if !meta.is_dir() {
            bail!("invalid_args:Screenshot output path is not a directory.");
        }
    }
    Ok(path.to_path_buf())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TransitionGuard {
    Continue,
    Cancelled,
    WindowSwitched,
    BlockedOrChanged,
}

/// Backend selected for a window-only capture attempt.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CaptureBackend {
    PrintWindowFull,
    PrintWindowLegacy,
    BlankFallbackNeeded,
}

impl CaptureBackend {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::PrintWindowFull => "print_window_full",
            Self::PrintWindowLegacy => "print_window_legacy",
            Self::BlankFallbackNeeded => "blank_fallback_needed",
        }
    }
}

#[cfg(windows)]
pub(crate) fn capture_window_bgra_with_backend(
    hwnd: isize,
) -> Result<(u32, u32, Vec<u8>, CaptureBackend, bool)> {
    use windows::Win32::Foundation::{HANDLE, HWND, RECT};
    use windows::Win32::Graphics::Gdi::*;
    use windows::Win32::Storage::Xps::{PrintWindow, PRINT_WINDOW_FLAGS};
    use windows::Win32::UI::WindowsAndMessaging::GetWindowRect;

    struct Surface { dc: HDC, bitmap: HBITMAP, previous: HGDIOBJ }
    impl Drop for Surface {
        fn drop(&mut self) { unsafe {
            if !self.previous.is_invalid() { SelectObject(self.dc, self.previous); }
            if !self.bitmap.is_invalid() { let _ = DeleteObject(self.bitmap); }
            let _ = DeleteDC(self.dc);
        }}
    }
    unsafe {
        let window = HWND(hwnd as *mut core::ffi::c_void);
        let mut rect = RECT::default();
        GetWindowRect(window, &mut rect)?;
        let width = rect.right - rect.left;
        let height = rect.bottom - rect.top;
        if width <= 0 || height <= 0 || i64::from(width) * i64::from(height) > 16_777_216 {
            bail!("capture_failed:Invalid or excessive capture dimensions.");
        }
        let dc = CreateCompatibleDC(None);
        if dc.is_invalid() { bail!("capture_failed:Cannot allocate capture surface."); }
        let mut surface = Surface { dc, bitmap: HBITMAP::default(), previous: HGDIOBJ::default() };
        let mut info = BITMAPINFO::default();
        info.bmiHeader.biSize = std::mem::size_of::<BITMAPINFOHEADER>() as u32;
        info.bmiHeader.biWidth = width;
        info.bmiHeader.biHeight = -height;
        info.bmiHeader.biPlanes = 1;
        info.bmiHeader.biBitCount = 32;
        info.bmiHeader.biCompression = BI_RGB.0;
        let mut pixels = std::ptr::null_mut();
        surface.bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &mut pixels, HANDLE::default(), 0)?;
        surface.previous = SelectObject(dc, surface.bitmap);
        if pixels.is_null() || surface.previous.is_invalid() { bail!("capture_failed:Invalid capture surface."); }
        let byte_len = width as usize * height as usize * 4;

        let full_ok = PrintWindow(window, dc, PRINT_WINDOW_FLAGS(2)).as_bool();
        let full_bytes = std::slice::from_raw_parts(pixels as *const u8, byte_len).to_vec();
        if full_ok && !nikki_vision::is_blank_or_black_bgra(width as u32, height as u32, &full_bytes) {
            return Ok((width as u32, height as u32, full_bytes, CaptureBackend::PrintWindowFull, false));
        }

        // Legacy GDI fallback for windows that render black/blank under PW_RENDERFULLCONTENT.
        // Never falls back to a desktop BitBlt.
        std::ptr::write_bytes(pixels as *mut u8, 0, byte_len);
        let legacy_ok = PrintWindow(window, dc, PRINT_WINDOW_FLAGS(0)).as_bool();
        let legacy_bytes = std::slice::from_raw_parts(pixels as *const u8, byte_len).to_vec();
        if legacy_ok && !nikki_vision::is_blank_or_black_bgra(width as u32, height as u32, &legacy_bytes) {
            return Ok((width as u32, height as u32, legacy_bytes, CaptureBackend::PrintWindowLegacy, false));
        }
        if !full_ok && !legacy_ok {
            bail!("capture_failed:Application refused window-only capture.");
        }
        let best = if full_ok { full_bytes } else { legacy_bytes };
        let blank = nikki_vision::is_blank_or_black_bgra(width as u32, height as u32, &best);
        let backend = if blank {
            CaptureBackend::BlankFallbackNeeded
        } else if full_ok {
            CaptureBackend::PrintWindowFull
        } else {
            CaptureBackend::PrintWindowLegacy
        };
        Ok((width as u32, height as u32, best, backend, blank))
    }
}

#[cfg(windows)]
pub(crate) fn capture_window_bgra(hwnd: isize) -> Result<(u32, u32, Vec<u8>)> {
    let (w, h, bytes, _, _) = capture_window_bgra_with_backend(hwnd)?;
    Ok((w, h, bytes))
}

#[cfg(not(windows))]
pub(crate) fn capture_window_bgra_with_backend(
    _hwnd: isize,
) -> Result<(u32, u32, Vec<u8>, CaptureBackend, bool)> {
    bail!("not_supported:Window capture requires Windows.")
}

#[cfg(not(windows))]
pub(crate) fn capture_window_bgra(_hwnd: isize) -> Result<(u32, u32, Vec<u8>)> {
    bail!("not_supported:Window capture requires Windows.")
}

fn encode_fast_png(width: u32, height: u32, rgb: &[u8]) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity((width as usize * height as usize).min(262_144));
    let encoder = PngEncoder::new_with_quality(&mut out, CompressionType::Fast, PngFilterType::Sub);
    encoder.write_image(rgb, width, height, ColorType::Rgb8.into())?;
    Ok(out)
}

fn encode_jpeg(width: u32, height: u32, rgb: &[u8], quality: u8) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity((width as usize * height as usize / 4).max(4_096));
    let mut encoder = JpegEncoder::new_with_quality(&mut out, quality.clamp(30, 95));
    encoder.encode(rgb, width, height, ColorType::Rgb8.into())?;
    Ok(out)
}

/// Encodes an inline JPEG fitting inside `MAX_INLINE_B64_BYTES` using a crisp adaptive ladder.
/// Simple UI windows often fit at `640px` q70 instead of the old hardcoded `426x240` q65.
fn encode_inline_adaptive_jpeg(
    src_w: u32,
    src_h: u32,
    bgra: &[u8],
    region: Option<[i32; 4]>,
    requested_max_edge: Option<u32>,
    requested_quality: Option<u8>,
) -> Result<(u32, u32, Vec<u8>, String)> {
    let q_hi = requested_quality.unwrap_or(70);
    let ladder: [(u32, u8); 4] = match requested_max_edge {
        Some(edge) => [
            (edge, q_hi),
            (edge.min(512), q_hi.min(64)),
            (edge.min(426), q_hi.min(58)),
            (edge.min(360), q_hi.min(50)),
        ],
        None => [(640, q_hi), (512, q_hi.min(64)), (426, q_hi.min(60)), (360, q_hi.min(50))],
    };

    for (max_edge, quality) in ladder {
        let (w, h, rgb) = crop_downscale_bgra_to_rgb(src_w, src_h, bgra, region, Some(max_edge))?;
        let jpeg = encode_jpeg(w, h, &rgb, quality)?;
        let encoded = base64::engine::general_purpose::STANDARD.encode(&jpeg);
        if encoded.len() <= MAX_INLINE_B64_BYTES {
            return Ok((w, h, jpeg, encoded));
        }
    }
    bail!("response_too_large:Screenshot exceeds bounded IPC payload.")
}

fn write_unique_capture_file(dir: &Path, ext: &str, bytes: &[u8]) -> Result<PathBuf> {
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_millis() as u64);
    for _ in 0..8 {
        let seq = FILE_SEQ.fetch_add(1, Ordering::Relaxed);
        let path = dir.join(format!("nikki-shot-{stamp}-{seq}.{ext}"));
        match std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&path)
        {
            Ok(mut file) => {
                file.write_all(bytes)?;
                file.flush()?;
                return Ok(path);
            }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e.into()),
        }
    }
    bail!("capture_failed:Could not allocate unique screenshot file.")
}

/// Computes cache diff metadata against the previous cached frame for `hwnd`.
fn update_frame_cache(
    hwnd: isize,
    orig_w: u32,
    orig_h: u32,
    bgra: &[u8],
    sha256: &str,
    encoding: EncodingKind,
) -> (String, bool, usize, Vec<nikki_vision::DirtyRegion>) {
    let Ok(luma) = LumaFrame::from_bgra_scaled(hwnd, (0, 0, orig_w as i32, orig_h as i32), orig_w, orig_h, bgra)
    else {
        return (String::new(), false, 0, Vec::new());
    };
    let dhash = dhash64_from_luma(&luma.luma);
    let dhash_str = dhash_hex(dhash);

    let mut guard = frame_cache().lock().unwrap_or_else(|e| e.into_inner());
    let prev = guard.replace(CachedWindowFrame {
        hwnd,
        width: orig_w,
        height: orig_h,
        dhash,
        luma: luma.clone(),
        sha256: sha256.to_string(),
        encoding,
    });
    drop(guard);

    let Some(prev) = prev else {
        return (dhash_str, false, 0, Vec::new());
    };
    if prev.width != orig_w || prev.height != orig_h {
        return (dhash_str, false, 0, Vec::new());
    }
    let delta = luma.diff(&prev.luma);
    let same_hash = prev.sha256 == sha256 || (dhash_distance(prev.dhash, dhash) == 0 && delta.changed_tiles == 0);
    let regions = if delta.dirty_mask != 0 {
        dirty_regions_from_mask(delta.dirty_mask, orig_w, orig_h, 12, MAX_DIRTY_REGIONS)
    } else {
        Vec::new()
    };
    (dhash_str, same_hash, delta.changed_tiles, regions)
}

#[allow(dead_code)]
pub fn capture(hwnd: isize) -> Result<Value> {
    capture_with_options(hwnd, &ScreenshotOptions::default())
}

pub fn capture_with_options(hwnd: isize, opts: &ScreenshotOptions) -> Result<Value> {
    let mode = opts.validate()?;
    let t_cap = Instant::now();
    let (orig_w, orig_h, bgra, backend, is_blank_frame) = capture_window_bgra_with_backend(hwnd)?;
    let capture_ms = t_cap.elapsed().as_millis() as u64;
    let t_enc = Instant::now();

    if !mode.is_file() {
        let (w, h, jpeg, encoded) = encode_inline_adaptive_jpeg(
            orig_w,
            orig_h,
            &bgra,
            opts.region,
            opts.max_edge,
            opts.quality,
        )?;
        let encode_ms = t_enc.elapsed().as_millis() as u64;
        let sha256 = sha256_hex(&jpeg);
        let (dhash, unchanged, dirty_tiles, dirty_regions) =
            update_frame_cache(hwnd, orig_w, orig_h, &bgra, &sha256, EncodingKind::Jpeg);
        return Ok(json!({
            "screenshot_b64": encoded,
            "mime_type": "image/jpeg",
            "encoding": "jpeg",
            "bytes": jpeg.len(),
            "width": w,
            "height": h,
            "orig_width": orig_w,
            "orig_height": orig_h,
            "hwnd": hwnd,
            "sha256": sha256,
            "dhash": dhash,
            "unchanged": unchanged,
            "dirty_tiles": dirty_tiles,
            "dirty_regions": dirty_regions,
            "capture_ms": capture_ms,
            "encode_ms": encode_ms,
            "capture_backend": backend.as_str(),
            "is_blank_frame": is_blank_frame,
        }));
    }

    let out_dir = validate_out_dir(opts.out_dir.as_deref().unwrap_or_default())?;
    let encoding = match mode {
        CaptureMode::FullPngFile => EncodingKind::Png,
        CaptureMode::FullJpegFile => EncodingKind::Jpeg,
        CaptureMode::AutoFile => classify_encoding(analyze_bgra_content(orig_w, orig_h, &bgra)),
        CaptureMode::InlineJpeg => unreachable!(),
    };
    let (w, h, rgb) = crop_downscale_bgra_to_rgb(orig_w, orig_h, &bgra, opts.region, opts.max_edge)?;
    let (bytes, mime, ext, enc_label) = match encoding {
        EncodingKind::Png => (encode_fast_png(w, h, &rgb)?, "image/png", "png", "png"),
        EncodingKind::Jpeg => (
            encode_jpeg(w, h, &rgb, opts.quality.unwrap_or(82))?,
            "image/jpeg",
            "jpg",
            "jpeg",
        ),
    };
    let encode_ms = t_enc.elapsed().as_millis() as u64;
    let sha256 = sha256_hex(&bytes);
    let path = write_unique_capture_file(&out_dir, ext, &bytes)?;
    let (dhash, unchanged, dirty_tiles, dirty_regions) =
        update_frame_cache(hwnd, orig_w, orig_h, &bgra, &sha256, encoding);

    Ok(json!({
        "path": path.to_string_lossy(),
        "mime_type": mime,
        "encoding": enc_label,
        "bytes": bytes.len(),
        "width": w,
        "height": h,
        "orig_width": orig_w,
        "orig_height": orig_h,
        "hwnd": hwnd,
        "sha256": sha256,
        "dhash": dhash,
        "unchanged": unchanged,
        "dirty_tiles": dirty_tiles,
        "dirty_regions": dirty_regions,
        "capture_ms": capture_ms,
        "encode_ms": encode_ms,
        "capture_backend": backend.as_str(),
        "is_blank_frame": is_blank_frame,
    }))
}

fn bgra_to_cv_luma(width: u32, height: u32, bgra: &[u8]) -> Result<Vec<u8>> {
    nikki_vision::bgra_to_cv_luma(width, height, bgra)
        .map_err(|e| anyhow::anyhow!("capture_failed:{e}"))
}

/// Captures a `PrintWindow`-only 96x54 luma frame bound strictly to `hwnd`.
/// Never falls back to desktop `GetDC(None)` / `BitBlt` / `StretchBlt`.
pub fn capture_luma_frame(hwnd: isize) -> Result<LumaFrame> {
    let (width, height, bgra) = capture_window_bgra(hwnd)?;
    let luma = bgra_to_cv_luma(width, height, &bgra)?;
    Ok(LumaFrame::from_luma(hwnd, (0, 0, width as i32, height as i32), luma))
}

/// Bounded, cancellable, window-only CV transition wait loop.
/// Invokes `guard()` before sleeping, before each capture, and immediately after each capture.
/// Aborts cleanly on cancel, focus switch, PID change, or window turning blocked/private.
#[allow(clippy::too_many_arguments)]
pub fn wait_for_transition_guarded<G, C, S>(
    baseline: &LumaFrame,
    target_hwnd: isize,
    timeout_ms: u64,
    settle_ms: u64,
    poll_ms: u64,
    guard: G,
    mut capture_next: C,
    mut sleep_fn: S,
) -> Result<CvTransitionReport>
where
    G: Fn() -> TransitionGuard,
    C: FnMut() -> Result<LumaFrame>,
    S: FnMut(Duration),
{
    let started = Instant::now();
    let poll = Duration::from_millis(poll_ms.clamp(16, 200));
    let onset_limit = Duration::from_millis(timeout_ms);
    let total_limit = Duration::from_millis(timeout_ms.saturating_add(settle_ms));

    let mut prev = baseline.clone();
    let mut onset_ms: Option<u64> = None;
    let mut best_tiles = 0usize;
    let mut combined_dirty_mask = 0u64;
    let mut best_mad = 0.0f32;
    let mut frames_sampled = 0usize;
    let mut quiet_ticks = 0usize;

    let check_guard = |frames_sampled: usize| -> Result<Option<CvTransitionReport>> {
        match guard() {
            TransitionGuard::Continue => Ok(None),
            TransitionGuard::Cancelled => bail!("cancelled:Operation cancelled."),
            TransitionGuard::WindowSwitched => Ok(Some(CvTransitionReport {
                changed: false,
                settled: false,
                onset_ms: None,
                total_ms: started.elapsed().as_millis() as u64,
                changed_tiles: 0,
                dirty_mask: 0,
                global_mad: 0.0,
                window_switched: true,
                frames_sampled,
            })),
            TransitionGuard::BlockedOrChanged => {
                bail!("blocked_window:Target window became invalid, changed PID, or turned protected.")
            }
        }
    };

    loop {
        if let Some(report) = check_guard(frames_sampled)? {
            return Ok(report);
        }
        sleep_fn(poll);
        if let Some(report) = check_guard(frames_sampled)? {
            return Ok(report);
        }

        let cur = capture_next()?;
        if let Some(report) = check_guard(frames_sampled)? {
            return Ok(report);
        }
        if cur.hwnd != target_hwnd {
            return Ok(CvTransitionReport {
                changed: false,
                settled: false,
                onset_ms: None,
                total_ms: started.elapsed().as_millis() as u64,
                changed_tiles: 0,
                dirty_mask: 0,
                global_mad: 0.0,
                window_switched: true,
                frames_sampled,
            });
        }
        frames_sampled += 1;

        let elapsed = started.elapsed();
        let vs_base = cur.diff(baseline);
        let vs_prev = cur.diff(&prev);
        if vs_base.changed_tiles > best_tiles {
            best_tiles = vs_base.changed_tiles;
        }
        combined_dirty_mask |= vs_base.dirty_mask;
        if vs_base.global_mad > best_mad {
            best_mad = vs_base.global_mad;
        }

        if onset_ms.is_none() {
            if vs_base.is_visual_change() {
                onset_ms = Some(elapsed.as_millis() as u64);
                quiet_ticks = 0;
            } else if elapsed >= onset_limit {
                return Ok(CvTransitionReport {
                    changed: false,
                    settled: true,
                    onset_ms: None,
                    total_ms: elapsed.as_millis() as u64,
                    changed_tiles: best_tiles,
                    dirty_mask: combined_dirty_mask,
                    global_mad: best_mad,
                    window_switched: false,
                    frames_sampled,
                });
            }
        } else {
            if vs_prev.is_settled() {
                quiet_ticks += 1;
                if quiet_ticks >= 1 {
                    return Ok(CvTransitionReport {
                        changed: true,
                        settled: true,
                        onset_ms,
                        total_ms: elapsed.as_millis() as u64,
                        changed_tiles: best_tiles,
                        dirty_mask: combined_dirty_mask,
                        global_mad: best_mad,
                        window_switched: false,
                        frames_sampled,
                    });
                }
            } else {
                quiet_ticks = 0;
            }
            if elapsed >= total_limit {
                return Ok(CvTransitionReport {
                    changed: true,
                    settled: false,
                    onset_ms,
                    total_ms: elapsed.as_millis() as u64,
                    changed_tiles: best_tiles,
                    dirty_mask: combined_dirty_mask,
                    global_mad: best_mad,
                    window_switched: false,
                    frames_sampled,
                });
            }
        }

        prev = cur;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use nikki_vision::{CV_H, CV_W};
    use std::cell::Cell;

    fn solid_frame(hwnd: isize, val: u8) -> LumaFrame {
        LumaFrame::from_luma(hwnd, (0, 0, 96, 54), vec![val; CV_W * CV_H])
    }

    #[test]
    fn screenshot_options_validation_enforces_safe_paths_and_bounds() {
        assert_eq!(ScreenshotOptions::default().validate().unwrap(), CaptureMode::InlineJpeg);
        assert!(ScreenshotOptions { mode: Some("bogus".into()), ..Default::default() }.validate().is_err());
        assert!(ScreenshotOptions { mode: Some("full_png_file".into()), ..Default::default() }.validate().is_err());
        assert!(ScreenshotOptions { max_edge: Some(64), ..Default::default() }.validate().is_err());
        assert!(ScreenshotOptions { quality: Some(99), ..Default::default() }.validate().is_err());
        assert!(ScreenshotOptions { region: Some([50, 50, 20, 80]), ..Default::default() }.validate().is_err());
        assert!(validate_out_dir("relative/dir").is_err());
        assert!(validate_out_dir(r"C:\tmp\..\Windows").is_err());
        assert!(validate_out_dir(r"\\server\share\dir").is_err());

        let tmp = std::env::temp_dir();
        assert!(ScreenshotOptions {
            mode: Some("auto_file".into()),
            out_dir: Some(tmp.to_string_lossy().into_owned()),
            max_edge: Some(1280),
            quality: Some(80),
            region: Some([0, 0, 640, 480]),
        }.validate().is_ok());
    }

    #[test]
    fn inline_adaptive_jpeg_fits_budget_and_fast_png_decodes() {
        let mut bgra = Vec::with_capacity(800 * 600 * 4);
        for y in 0..600u32 {
            for x in 0..800u32 {
                let is_box = (100..300).contains(&x) && (100..250).contains(&y);
                let (r, g, b) = if is_box { (20u8, 120u8, 220u8) } else { (245u8, 245u8, 245u8) };
                bgra.extend_from_slice(&[b, g, r, 255]);
            }
        }
        let (w, h, jpeg, b64) = encode_inline_adaptive_jpeg(800, 600, &bgra, None, None, None).unwrap();
        assert!(b64.len() <= MAX_INLINE_B64_BYTES);
        assert!(w >= 512 && h > 240, "expected crisper adaptive UI capture, got {w}x{h}");
        assert!(!jpeg.is_empty());

        let (pw, ph, rgb) = crop_downscale_bgra_to_rgb(800, 600, &bgra, None, None).unwrap();
        let png = encode_fast_png(pw, ph, &rgb).unwrap();
        assert!(png.starts_with(&[137, 80, 78, 71, 13, 10, 26, 10]));
        assert!(png.len() < 20_000, "flat UI PNG should compress tightly, got {} bytes", png.len());
    }

    #[test]
    fn guarded_wait_aborts_immediately_on_cancel_focus_switch_and_blocked() {
        let base = solid_frame(42, 20);
        let calls = Cell::new(0usize);
        let err = wait_for_transition_guarded(
            &base,
            42,
            1000,
            200,
            33,
            || TransitionGuard::Cancelled,
            || {
                calls.set(calls.get() + 1);
                Ok(solid_frame(42, 200))
            },
            |_| {},
        )
        .unwrap_err();
        assert!(err.to_string().starts_with("cancelled:"));
        assert_eq!(calls.get(), 0, "must not capture after cancel");

        let report = wait_for_transition_guarded(
            &base,
            42,
            1000,
            200,
            33,
            || TransitionGuard::WindowSwitched,
            || {
                calls.set(calls.get() + 1);
                Ok(solid_frame(42, 200))
            },
            |_| {},
        )
        .unwrap();
        assert!(report.window_switched);
        assert!(!report.changed);
        assert_eq!(calls.get(), 0, "must not capture after focus switch");

        let err_blocked = wait_for_transition_guarded(
            &base,
            42,
            1000,
            200,
            33,
            || TransitionGuard::BlockedOrChanged,
            || {
                calls.set(calls.get() + 1);
                Ok(solid_frame(42, 200))
            },
            |_| {},
        )
        .unwrap_err();
        assert!(err_blocked.to_string().starts_with("blocked_window:"));
        assert_eq!(calls.get(), 0, "must not capture blocked window");
    }

    #[test]
    fn guarded_wait_aborts_on_mid_loop_guard_trip_or_hwnd_mismatch() {
        let base = solid_frame(42, 20);
        let tick = Cell::new(0usize);
        let report = wait_for_transition_guarded(
            &base,
            42,
            1000,
            200,
            33,
            || {
                let n = tick.get();
                tick.set(n + 1);
                if n >= 4 {
                    TransitionGuard::WindowSwitched
                } else {
                    TransitionGuard::Continue
                }
            },
            || Ok(solid_frame(42, 20)),
            |_| {},
        )
        .unwrap();
        assert!(report.window_switched);
        assert_eq!(report.frames_sampled, 1);

        let mismatch = wait_for_transition_guarded(
            &base,
            42,
            1000,
            200,
            33,
            || TransitionGuard::Continue,
            || Ok(solid_frame(99, 250)),
            |_| {},
        )
        .unwrap();
        assert!(mismatch.window_switched);
        assert!(!mismatch.changed);
        assert_eq!(mismatch.frames_sampled, 0);
    }

    #[test]
    fn guarded_wait_detects_change_and_settle() {
        let base = solid_frame(42, 20);
        let mut popup = vec![20u8; CV_W * CV_H];
        for y in 10..28 {
            for x in 24..48 {
                popup[y * CV_W + x] = 220;
            }
        }
        let changed = LumaFrame::from_luma(42, (0, 0, 96, 54), popup);
        let step = Cell::new(0usize);
        let report = wait_for_transition_guarded(
            &base,
            42,
            1000,
            200,
            33,
            || TransitionGuard::Continue,
            || {
                let s = step.get();
                step.set(s + 1);
                Ok(changed.clone())
            },
            |_| {},
        )
        .unwrap();
        assert!(report.changed);
        assert!(report.settled);
        assert!(!report.window_switched);
        assert!(report.changed_tiles >= 2);
        assert_eq!(report.frames_sampled, 2);
    }

    #[test]
    fn bgra_to_cv_luma_downsamples_and_rejects_bad_buffers() {
        assert!(bgra_to_cv_luma(0, 10, &[]).is_err());
        assert!(bgra_to_cv_luma(10, 10, &[0u8; 4]).is_err());
        let bgra = vec![255u8; 4 * 4 * 4];
        let luma = bgra_to_cv_luma(4, 4, &bgra).unwrap();
        assert_eq!(luma.len(), CV_W * CV_H);
        assert!(luma.iter().all(|&p| p == 255));
    }

    #[test]
    fn capture_backend_labels_are_stable() {
        assert_eq!(CaptureBackend::PrintWindowFull.as_str(), "print_window_full");
        assert_eq!(CaptureBackend::PrintWindowLegacy.as_str(), "print_window_legacy");
        assert_eq!(CaptureBackend::BlankFallbackNeeded.as_str(), "blank_fallback_needed");
    }
}

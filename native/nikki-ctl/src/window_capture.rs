//! Window-only capture: never fall back to a desktop BitBlt on PrintWindow failure.
use anyhow::{bail, Result};
use base64::Engine;
use nikki_vision::{CvTransitionReport, LumaFrame};
use serde_json::{json, Value};
use std::time::{Duration, Instant};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TransitionGuard {
    Continue,
    Cancelled,
    WindowSwitched,
    BlockedOrChanged,
}

#[cfg(windows)]
fn capture_window_bgra(hwnd: isize) -> Result<(u32, u32, Vec<u8>)> {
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
        if !PrintWindow(window, dc, PRINT_WINDOW_FLAGS(2)).as_bool() {
            bail!("capture_failed:Application refused window-only capture.");
        }
        let bytes = std::slice::from_raw_parts(pixels as *const u8, width as usize * height as usize * 4);
        Ok((width as u32, height as u32, bytes.to_vec()))
    }
}

#[cfg(not(windows))]
fn capture_window_bgra(_hwnd: isize) -> Result<(u32, u32, Vec<u8>)> {
    bail!("not_supported:Window capture requires Windows.")
}

pub fn capture(hwnd: isize) -> Result<Value> {
    let (width, height, bytes) = capture_window_bgra(hwnd)?;
    let rgb: Vec<u8> = bytes.as_chunks::<4>().0.iter().flat_map(|p| [p[2], p[1], p[0]]).collect();
    let image = image::RgbImage::from_raw(width, height, rgb)
        .ok_or_else(|| anyhow::anyhow!("capture_failed:Invalid image buffer."))?;
    let small = image::DynamicImage::ImageRgb8(image).thumbnail(426, 240);
    let mut jpeg = Vec::new();
    image::codecs::jpeg::JpegEncoder::new_with_quality(&mut jpeg, 65).encode_image(&small)?;
    let encoded = base64::engine::general_purpose::STANDARD.encode(&jpeg);
    if encoded.len() > 48_000 { bail!("response_too_large:Screenshot exceeds bounded IPC payload."); }
    Ok(json!({"screenshot_b64": encoded, "mime_type": "image/jpeg", "bytes": jpeg.len(),
        "width": small.width(), "height": small.height(), "hwnd": hwnd}))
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
}

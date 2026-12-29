//! Pure-Rust CV transition report and settle-detection state machine.

use crate::luma::{LumaFrame, TOTAL_TILES};
use serde::{Deserialize, Serialize};

/// Outcome of a bounded CV transition watch, matching `nikki-ctl` IPC v1 sanitization.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CvTransitionReport {
    pub changed: bool,
    pub settled: bool,
    pub onset_ms: Option<u64>,
    pub total_ms: u64,
    pub changed_tiles: usize,
    pub dirty_mask: u64,
    pub global_mad: f32,
    pub window_switched: bool,
    pub frames_sampled: usize,
}

impl CvTransitionReport {
    /// Builds a terminal report indicating the foreground/target HWND changed mid-watch.
    pub fn window_switched(total_ms: u64, frames_sampled: usize) -> Self {
        Self {
            changed: false,
            settled: false,
            onset_ms: None,
            total_ms,
            changed_tiles: 0,
            dirty_mask: 0,
            global_mad: 0.0,
            window_switched: true,
            frames_sampled,
        }
    }

    /// Fraction of grid tiles observed dirty during the transition (`0.0..=1.0`).
    pub fn changed_fraction(&self) -> f32 {
        self.changed_tiles as f32 / TOTAL_TILES as f32
    }
}

/// Pure-Rust state machine that tracks visual onset and settling across sampled [`LumaFrame`]s.
///
/// Decoupled from `Instant::now()`, `thread::sleep`, and Win32 capture so every branch
/// (no-change timeout, change-then-settle, oscillation timeout, HWND switch) is deterministically
/// unit-testable.
#[derive(Debug, Clone)]
pub struct TransitionDetector {
    baseline: LumaFrame,
    prev: LumaFrame,
    target_hwnd: isize,
    timeout_ms: u64,
    settle_ms: u64,
    settle_ticks_required: usize,
    onset_ms: Option<u64>,
    best_tiles: usize,
    combined_dirty_mask: u64,
    best_mad: f32,
    frames_sampled: usize,
    quiet_ticks: usize,
    finished: bool,
}

impl TransitionDetector {
    /// Creates a new detector anchored at `baseline` for `target_hwnd`.
    pub fn new(baseline: LumaFrame, target_hwnd: isize, timeout_ms: u64, settle_ms: u64) -> Self {
        let prev = baseline.clone();
        Self {
            baseline,
            prev,
            target_hwnd,
            timeout_ms,
            settle_ms,
            settle_ticks_required: 1,
            onset_ms: None,
            best_tiles: 0,
            combined_dirty_mask: 0,
            best_mad: 0.0,
            frames_sampled: 0,
            quiet_ticks: 0,
            finished: false,
        }
    }

    /// Overrides the number of consecutive quiet frames required to report `settled = true`.
    #[must_use]
    pub fn with_settle_ticks(mut self, ticks: usize) -> Self {
        self.settle_ticks_required = ticks.max(1);
        self
    }

    /// Returns `true` once a terminal [`CvTransitionReport`] has been emitted.
    pub fn is_finished(&self) -> bool {
        self.finished
    }

    /// Number of valid target-window frames evaluated so far.
    pub fn frames_sampled(&self) -> usize {
        self.frames_sampled
    }

    /// Feeds the next captured frame captured at `elapsed_ms` since watch start.
    ///
    /// Returns `Some(report)` when a terminal state is reached (window switch, no-change
    /// timeout, change settled, or settle timeout while oscillating). Returns `None` if polling
    /// should continue or if the detector has already finished.
    pub fn observe(&mut self, frame: &LumaFrame, elapsed_ms: u64) -> Option<CvTransitionReport> {
        if self.finished {
            return None;
        }
        if frame.hwnd != self.target_hwnd {
            self.finished = true;
            return Some(CvTransitionReport::window_switched(
                elapsed_ms,
                self.frames_sampled,
            ));
        }

        self.frames_sampled += 1;

        let vs_base = frame.diff(&self.baseline);
        let vs_prev = frame.diff(&self.prev);
        if vs_base.changed_tiles > self.best_tiles {
            self.best_tiles = vs_base.changed_tiles;
        }
        self.combined_dirty_mask |= vs_base.dirty_mask;
        if vs_base.global_mad > self.best_mad {
            self.best_mad = vs_base.global_mad;
        }

        let total_limit = self.timeout_ms.saturating_add(self.settle_ms);
        if self.onset_ms.is_none() {
            if vs_base.is_visual_change() {
                self.onset_ms = Some(elapsed_ms);
                self.quiet_ticks = 0;
            } else if elapsed_ms >= self.timeout_ms {
                self.finished = true;
                return Some(CvTransitionReport {
                    changed: false,
                    settled: true,
                    onset_ms: None,
                    total_ms: elapsed_ms,
                    changed_tiles: self.best_tiles,
                    dirty_mask: self.combined_dirty_mask,
                    global_mad: self.best_mad,
                    window_switched: false,
                    frames_sampled: self.frames_sampled,
                });
            }
        } else {
            if vs_prev.is_settled() {
                self.quiet_ticks += 1;
                if self.quiet_ticks >= self.settle_ticks_required {
                    self.finished = true;
                    return Some(CvTransitionReport {
                        changed: true,
                        settled: true,
                        onset_ms: self.onset_ms,
                        total_ms: elapsed_ms,
                        changed_tiles: self.best_tiles,
                        dirty_mask: self.combined_dirty_mask,
                        global_mad: self.best_mad,
                        window_switched: false,
                        frames_sampled: self.frames_sampled,
                    });
                }
            } else {
                self.quiet_ticks = 0;
            }
            if elapsed_ms >= total_limit {
                self.finished = true;
                return Some(CvTransitionReport {
                    changed: true,
                    settled: false,
                    onset_ms: self.onset_ms,
                    total_ms: elapsed_ms,
                    changed_tiles: self.best_tiles,
                    dirty_mask: self.combined_dirty_mask,
                    global_mad: self.best_mad,
                    window_switched: false,
                    frames_sampled: self.frames_sampled,
                });
            }
        }

        self.prev = frame.clone();
        None
    }

    /// Terminates the detector immediately as `window_switched`.
    pub fn finish_window_switched(&mut self, elapsed_ms: u64) -> CvTransitionReport {
        self.finished = true;
        CvTransitionReport::window_switched(elapsed_ms, self.frames_sampled)
    }
}

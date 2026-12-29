use nikki_vision::{
    CV_H, CV_W, CropFrameMeta, CvTransitionReport, FrameDelta, LumaFrame, TILE_COLS, TILE_ROWS,
    TOTAL_TILES, TransitionDetector, VisionError, bgra_to_cv_luma, compute_edges,
};

fn solid_frame(hwnd: isize, val: u8) -> LumaFrame {
    LumaFrame::from_luma(hwnd, (0, 0, CV_W as i32, CV_H as i32), vec![val; CV_W * CV_H])
}

fn fill_rect(luma: &mut [u8], x0: usize, y0: usize, x1: usize, y1: usize, val: u8) {
    for y in y0..y1 {
        for x in x0..x1 {
            luma[y * CV_W + x] = val;
        }
    }
}

#[test]
fn bgra_to_luma_rec601_and_downscaling() {
    // 2x2 BGRA image: top-left red, top-right green, bottom-left blue, bottom-right white.
    let bgra = vec![
        0, 0, 255, 255, // Red   -> (77*255) >> 8 = 76
        0, 255, 0, 255, // Green -> (150*255) >> 8 = 149
        255, 0, 0, 255, // Blue  -> (29*255) >> 8 = 28
        255, 255, 255, 255, // White -> (256*255) >> 8 = 255
    ];
    let frame = LumaFrame::from_bgra_scaled(7, (10, 20, 110, 74), 2, 2, &bgra).unwrap();
    assert_eq!(frame.hwnd, 7);
    assert_eq!(frame.bounds, (10, 20, 110, 74));
    assert_eq!(frame.luma.len(), CV_W * CV_H);
    assert_eq!(frame.edges.len(), CV_W * CV_H);

    assert_eq!(frame.luma[0], 76); // (0, 0) -> src (0, 0) red
    assert_eq!(frame.luma[CV_W - 1], 149); // (95, 0) -> src (1, 0) green
    assert_eq!(frame.luma[(CV_H - 1) * CV_W], 28); // (0, 53) -> src (0, 1) blue
    assert_eq!(frame.luma[CV_H * CV_W - 1], 255); // (95, 53) -> src (1, 1) white

    // Flat buffer produces all-zero edges.
    let flat = bgra_to_cv_luma(4, 4, &[128u8; 4 * 4 * 4]).unwrap();
    assert!(flat.iter().all(|&p| p == 128));
    assert!(compute_edges(&flat).iter().all(|&e| e == 0));
}

#[test]
fn bgra_and_luma_reject_invalid_buffers() {
    assert!(matches!(
        bgra_to_cv_luma(0, 10, &[]),
        Err(VisionError::InvalidBuffer(_))
    ));
    assert!(matches!(
        bgra_to_cv_luma(10, 0, &[]),
        Err(VisionError::InvalidBuffer(_))
    ));
    assert!(matches!(
        bgra_to_cv_luma(10, 10, &[0u8; 399]),
        Err(VisionError::InvalidBuffer(_))
    ));
    assert!(matches!(
        bgra_to_cv_luma(u32::MAX, u32::MAX, &[]),
        Err(VisionError::InvalidBuffer(_))
    ));
    assert!(matches!(
        LumaFrame::from_bgra_scaled(1, (0, 0, 10, 10), 2, 2, &[0u8; 4]),
        Err(VisionError::InvalidBuffer(_))
    ));
    assert!(matches!(
        LumaFrame::try_from_luma(1, (0, 0, 10, 10), vec![0u8; 10]),
        Err(VisionError::InvalidLumaLength {
            expected: 5184,
            actual: 10
        })
    ));
}

#[test]
fn identical_frames_have_zero_delta_and_are_settled() {
    let a = solid_frame(42, 64);
    let b = solid_frame(42, 64);
    let delta = a.diff(&b);

    assert_eq!(delta.global_mad, 0.0);
    assert_eq!(delta.edge_mad, 0.0);
    assert_eq!(delta.max_tile_mad, 0.0);
    assert_eq!(delta.changed_tiles, 0);
    assert_eq!(delta.dirty_mask, 0);
    assert_eq!(delta.total_tiles(), TOTAL_TILES);
    assert_eq!(delta.changed_fraction(), 0.0);
    assert!(!delta.window_switched);
    assert!(delta.is_settled());
    assert!(!delta.is_visual_change());
    assert!(!delta.is_widespread());
    assert_eq!(delta.dirty_bbox_px(), None);
    assert_eq!(delta.dirty_bbox_screen((0, 0, 1920, 1080), 4, None), None);
    assert!(!a.changed_since(&b));
}

#[test]
fn single_tile_localized_ui_change_detected_with_exact_bbox() {
    let base = solid_frame(10, 30);
    let mut pixels = vec![30u8; CV_W * CV_H];
    // Place a localized 10x7 control inside tile (col=3, row=2): [36..48) x [18..27).
    // Insetting 1px avoids central-difference edge halo spilling into neighboring tiles.
    fill_rect(&mut pixels, 37, 19, 47, 26, 210);
    let next = LumaFrame::from_luma(10, (0, 0, CV_W as i32, CV_H as i32), pixels);

    let delta = next.diff(&base);
    assert!(!delta.window_switched);
    assert_eq!(delta.changed_tiles, 1);
    assert!(delta.tile_dirty(3, 2));
    assert!(!delta.tile_dirty(2, 2));
    assert!(!delta.tile_dirty(3, 3));
    assert!(!delta.tile_dirty(99, 0));
    assert!(delta.max_tile_mad >= 116.0);
    assert!(delta.is_visual_change());
    assert!(!delta.is_widespread());
    assert!(!delta.is_settled());
    assert!((delta.changed_fraction() - (1.0 / TOTAL_TILES as f32)).abs() < 1e-6);

    assert_eq!(delta.dirty_bbox_px(), Some((36, 18, 48, 27)));
    assert_eq!(
        delta.dirty_bbox_screen((100, 200, 1060, 740), 0, None),
        Some((100 + 360, 200 + 180, 100 + 480, 200 + 270))
    );
    // Clip region excluding the changed tile suppresses dirty bbox.
    assert_eq!(
        delta.dirty_bbox_screen((0, 0, 960, 540), 0, Some((0, 0, 200, 100))),
        None
    );
    // Padding is clamped to frame bounds; clipping intersects the padded box.
    assert_eq!(
        delta.dirty_bbox_screen((0, 0, 960, 540), 10, Some((355, 175, 420, 280))),
        Some((355, 175, 420, 280))
    );
    assert!(next.changed_since(&base));
    // 70 * 180 / 5184 = 2.43 global MAD
    assert!(next.changed_since_threshold(&base, 2.0));
    assert!(!next.changed_since_threshold(&base, 3.0));
}

#[test]
fn full_screen_change_marks_all_tiles_dirty() {
    let base = solid_frame(5, 10);
    let next = solid_frame(5, 250);
    let delta = next.diff(&base);

    assert_eq!(delta.changed_tiles, TOTAL_TILES);
    assert_eq!(delta.dirty_mask.count_ones() as usize, TOTAL_TILES);
    assert_eq!(delta.changed_fraction(), 1.0);
    assert!((delta.global_mad - 240.0).abs() < 1e-4);
    assert!(delta.is_visual_change());
    assert!(delta.is_widespread());
    assert!(!delta.is_settled());
    assert_eq!(delta.dirty_bbox_px(), Some((0, 0, CV_W, CV_H)));

    for r in 0..TILE_ROWS {
        for c in 0..TILE_COLS {
            assert!(delta.tile_dirty(c, r));
        }
    }
}

#[test]
fn hwnd_mismatch_sets_window_switched() {
    let a = solid_frame(1, 100);
    let b = solid_frame(2, 100);
    let delta = a.diff(&b);

    assert!(delta.window_switched);
    assert!(delta.is_visual_change());
    assert!(delta.is_widespread());
    assert!(!delta.is_settled());
    assert!(delta.significant_change(999.0));
}

#[test]
fn dirty_bbox_screen_handles_negative_multi_monitor_bounds_and_empty_bounds() {
    let base = solid_frame(3, 0);
    let mut pixels = vec![0u8; CV_W * CV_H];
    fill_rect(&mut pixels, 1, 1, 11, 8, 255); // interior of tile (0, 0)
    let next = LumaFrame::from_luma(3, (-1920, -1080, 0, 0), pixels);
    let delta = next.diff(&base);

    assert_eq!(delta.changed_tiles, 1);
    assert_eq!(delta.dirty_bbox_screen((0, 0, 0, 0), 0, None), None);
    assert_eq!(
        delta.dirty_bbox_screen((-1920, -1080, 0, 0), 0, None),
        Some((-1920, -1080, -1680, -900))
    );
    // Padding near top-left clamps to frame origin (-1920, -1080).
    assert_eq!(
        delta.dirty_bbox_screen((-1920, -1080, 0, 0), 50, None),
        Some((-1920, -1080, -1630, -850))
    );
}

#[test]
fn transition_detector_no_change_timeout() {
    let base = solid_frame(42, 20);
    let mut det = TransitionDetector::new(base.clone(), 42, 200, 100);

    assert!(det.observe(&base, 50).is_none());
    assert!(det.observe(&base, 120).is_none());
    let report = det.observe(&base, 200).expect("timeout should emit report");

    assert!(!report.changed);
    assert!(report.settled);
    assert_eq!(report.onset_ms, None);
    assert_eq!(report.total_ms, 200);
    assert_eq!(report.changed_tiles, 0);
    assert_eq!(report.dirty_mask, 0);
    assert!(!report.window_switched);
    assert_eq!(report.frames_sampled, 3);
    assert!(det.is_finished());
    assert!(det.observe(&base, 250).is_none());
}

#[test]
fn transition_detector_change_then_settle_and_multi_tick_settle() {
    let base = solid_frame(42, 20);
    let mut popup_px = vec![20u8; CV_W * CV_H];
    fill_rect(&mut popup_px, 24, 10, 48, 28, 220);
    let popup = LumaFrame::from_luma(42, (0, 0, CV_W as i32, CV_H as i32), popup_px);

    let mut det = TransitionDetector::new(base.clone(), 42, 500, 200).with_settle_ticks(2);
    assert!(det.observe(&base, 33).is_none());
    assert!(det.observe(&popup, 66).is_none()); // onset detected
    assert!(det.observe(&popup, 99).is_none()); // quiet tick 1 of 2
    let report = det
        .observe(&popup, 132)
        .expect("second quiet tick should settle");

    assert!(report.changed);
    assert!(report.settled);
    assert_eq!(report.onset_ms, Some(66));
    assert_eq!(report.total_ms, 132);
    assert!(report.changed_tiles >= 2);
    assert!(report.dirty_mask != 0);
    assert!(report.global_mad > 0.0);
    assert!(report.changed_fraction() > 0.0);
    assert!(!report.window_switched);
    assert_eq!(report.frames_sampled, 4);
}

#[test]
fn transition_detector_oscillating_frame_times_out_unsettled() {
    let base = solid_frame(42, 20);
    let high = solid_frame(42, 220);
    let mut det = TransitionDetector::new(base.clone(), 42, 100, 150);

    assert!(det.observe(&high, 30).is_none()); // onset at 30
    assert!(det.observe(&base, 90).is_none()); // oscillates back
    assert!(det.observe(&high, 160).is_none()); // oscillates high
    let report = det
        .observe(&base, 250)
        .expect("should finish unsettled at timeout+settle");

    assert!(report.changed);
    assert!(!report.settled);
    assert_eq!(report.onset_ms, Some(30));
    assert_eq!(report.total_ms, 250);
    assert_eq!(report.changed_tiles, TOTAL_TILES);
    assert!(!report.window_switched);
    assert_eq!(report.frames_sampled, 4);
}

#[test]
fn transition_detector_aborts_on_hwnd_switch() {
    let base = solid_frame(42, 20);
    let other = solid_frame(99, 250);
    let mut det = TransitionDetector::new(base.clone(), 42, 500, 200);

    assert!(det.observe(&base, 33).is_none());
    let report = det.observe(&other, 66).expect("hwnd switch must abort");
    assert!(report.window_switched);
    assert!(!report.changed);
    assert!(!report.settled);
    assert_eq!(report.onset_ms, None);
    assert_eq!(report.frames_sampled, 1);

    let mut det2 = TransitionDetector::new(base, 42, 500, 200);
    let switched = det2.finish_window_switched(15);
    assert!(switched.window_switched);
    assert_eq!(switched.total_ms, 15);
    assert!(det2.is_finished());
}

#[test]
fn crop_frame_meta_mapping_account_and_freshness() {
    let meta = CropFrameMeta {
        frame_id: 11,
        account_scope: "user:alpha".to_string(),
        orig_left: -1280,
        orig_top: -200,
        orig_width: 1280,
        orig_height: 720,
        img_width: 640,
        img_height: 360,
        dpi_scale_pct: 125,
        monotonic_ms: 1_000,
        image_hash: 0xDEAD_BEEF,
    };

    assert_eq!(meta.image_to_screen(0, 0), (-1280, -200));
    assert_eq!(meta.image_to_screen(320, 180), (-640, 160));
    assert_eq!(meta.image_to_screen(-50, 9999), (-1280, 518));
    assert_eq!(meta.screen_to_image(-640, 160), Some((320, 180)));
    assert_eq!(meta.screen_to_image(-1281, 0), None);
    assert_eq!(meta.screen_to_image(0, 0), None);

    assert!(meta.is_valid_for_account("user:alpha"));
    assert!(!meta.is_valid_for_account("user:beta"));
    assert!(!meta.is_valid_for_account(""));

    assert!(meta.is_fresh(1_500, 500));
    assert!(!meta.is_fresh(1_501, 500));
    assert!(!meta.is_fresh(999, 500));

    let zero = CropFrameMeta {
        img_width: 0,
        img_height: 0,
        ..meta.clone()
    };
    assert_eq!(zero.image_to_screen(10, 10), (-1280, -200));
    assert_eq!(zero.screen_to_image(-640, 160), None);
}

#[test]
fn edge_only_pattern_change_is_detected() {
    let base = solid_frame(8, 100);
    let mut checker_px = vec![100u8; CV_W * CV_H];
    // 2x2 checkerboard inside tile (col=2, row=2): x in [24..36), y in [18..27).
    // Luma swing is +/-6 (tile_luma_mad == 6.0 < 7.0), while central-difference edge
    // gradient jumps to ~12.0 (>= 9.0), so the tile must still be marked dirty!
    for y in 18..27 {
        for x in 24..36 {
            let parity = ((x / 2) + (y / 2)) % 2;
            checker_px[y * CV_W + x] = if parity == 0 { 94 } else { 106 };
        }
    }
    let next = LumaFrame::from_luma(8, (0, 0, CV_W as i32, CV_H as i32), checker_px);
    let delta = next.diff(&base);
    assert_eq!(delta.changed_tiles, 1);
    assert!(delta.tile_dirty(2, 2));
    assert!(delta.max_tile_mad < 7.0, "expected luma MAD < 7.0, got {}", delta.max_tile_mad);
    assert!(
        delta.max_tile_edge_mad >= 9.0,
        "expected edge MAD >= 9.0, got {}",
        delta.max_tile_edge_mad
    );
}

#[test]
fn core_types_implement_serde_traits() {
    fn assert_serde<T: serde::Serialize + serde::de::DeserializeOwned>() {}
    assert_serde::<CvTransitionReport>();
    assert_serde::<FrameDelta>();
    assert_serde::<CropFrameMeta>();
}

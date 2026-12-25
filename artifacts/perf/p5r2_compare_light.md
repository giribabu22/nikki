Before: light-before-n3 (2026-12-22T23:06:53+00:00, 689e0881)
After: light-after-n3 (2026-12-22T23:06:53+00:00, 689e0881)

| Metric | Before | After | Change | Change % |
|---|---|---|---|---|
| live.brain_status_s | 1.398 | 1.112 | -0.286 | -20.5% |
| live.first_output_s | 0.24 | 0.192 | -0.048 | -20.0% |
| live.first_speech_s † | 16.474 | 12.539 | -3.94 | -23.9% |
| live.main_cpu_pct.idle_max | 7.811 | 7.725 | -0.086 | -1.1% |
| live.main_cpu_pct.idle_mean | 2.575 | 2.115 | -0.46 | -17.9% |
| live.main_cpu_pct.idle_p95 | 7.774 | 4.758 | -3.02 | -38.8% |
| live.main_cpu_pct.startup_mean | 59.037 | 57.068 | -1.97 | -3.3% |
| live.main_rss_mb.idle_mean | 827.571 | 759.235 | -68.3 | -8.3% |
| live.main_rss_mb.peak | 828.309 | 759.262 | -69 | -8.3% |
| live.main_threads.idle_max | 60 | 60 | +0 | +0.0% |
| live.main_threads.startup_max | 28 | 33 | +5 | +17.9% |
| live.main_uss_mb.idle_mean | 725.666 | 659.587 | -66.1 | -9.1% |
| live.mcp_loaded_by_ready | 1 | 0 | -1 | -100.0% |
| live.mcp_loaded_during_run | 1 | 0 | -1 | -100.0% |
| live.mic_calibrated_s | 13.75 | 9.203 | -4.55 | -33.1% |
| live.ollama_runner_rss_mb.idle_mean † | 11.082 | 11.082 | +0 | +0.0% |
| live.ready_s | 11.819 | 7.047 | -4.77 | -40.4% |
| live.sys_available_mb.idle_min | 9717.89 | 9812.61 | +94.7 | +1.0% |
| live.tree_cpu_pct.idle_mean | 2.575 | 2.115 | -0.46 | -17.9% |
| live.tree_rss_mb.idle_mean | 831.817 | 763.481 | -68.3 | -8.2% |
| live.ui_lag.post_ready_max_s | 0.013 | 0.013 | +0 | +0.0% |
| live.ui_lag.post_ready_p95_s | 0.001 | 0.001 | +0 | +0.0% |
| live.ui_lag.startup_max_s | 9.297 | 5.133 | -4.16 | -44.8% |
| live.voice_prewarm_s | 12.774 | 8.129 | -4.64 | -36.4% |
| live.vram_used_mib.idle_mean † | 0 | 0 | +0 | n/a |
| live.vram_used_mib.peak † | 0 | 0 | +0 | n/a |
| live.window_init_s | 10.983 | 6.349 | -4.63 | -42.2% |
| live.window_shown_s | 11.788 | 7.023 | -4.77 | -40.4% |

† GPU-dependent and provisional: the GPU was throttled or not verified unthrottled.
Only in one file: live.mcp_first_import_on_main, live.mcp_first_import_s

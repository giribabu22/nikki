Before: user-before-n3 (2026-12-22T23:06:52+00:00, 689e0881)
After: user-after-n3 (2026-12-22T23:06:53+00:00, 689e0881)

| Metric | Before | After | Change | Change % |
|---|---|---|---|---|
| live.brain_status_s | 1.465 | 1.502 | +0.037 | +2.5% |
| live.first_output_s | 0.215 | 0.223 | +0.008 | +3.7% |
| live.first_speech_s † | 39.584 | 37.636 | -1.95 | -4.9% |
| live.local_api_s | 11.793 | 4.831 | -6.96 | -59.0% |
| live.local_brain_launch_s | 2.394 | 2.473 | +0.079 | +3.3% |
| live.local_brain_ready_s † | 24.681 | 28.193 | +3.51 | +14.2% |
| live.local_llm_rss_mb.idle_mean † | 678.07 | 662.972 | -15.1 | -2.2% |
| live.main_cpu_pct.idle_max | 27.005 | 40.637 | +13.6 | +50.5% |
| live.main_cpu_pct.idle_mean | 4.777 | 5.789 | +1.01 | +21.2% |
| live.main_cpu_pct.idle_p95 | 11.023 | 17.187 | +6.16 | +55.9% |
| live.main_cpu_pct.startup_mean | 143.408 | 159.61 | +16.2 | +11.3% |
| live.main_rss_mb.idle_mean | 1047.86 | 1055.74 | +7.88 | +0.8% |
| live.main_rss_mb.peak | 1078.38 | 1076.3 | -2.08 | -0.2% |
| live.main_threads.idle_max | 97 | 94 | -3 | -3.1% |
| live.main_threads.startup_max | 40 | 40 | +0 | +0.0% |
| live.main_uss_mb.idle_mean | 914.45 | 922.298 | +7.85 | +0.9% |
| live.mcp_first_import_on_main | 1 | 0 | -1 | -100.0% |
| live.mcp_first_import_s | 5.29 | 21.482 | +16.2 | +306.1% |
| live.mcp_loaded_by_ready | 1 | 1 | +0 | +0.0% |
| live.mcp_loaded_during_run | 1 | 1 | +0 | +0.0% |
| live.mic_calibrated_s | 37.52 | 35.392 | -2.13 | -5.7% |
| live.ollama_runner_rss_mb.idle_mean † | 703.113 | 703.074 | -0.039 | -0.0% |
| live.ready_s | 35.116 | 32.875 | -2.24 | -6.4% |
| live.sys_available_mb.idle_min | 7677.32 | 7981.68 | +304 | +4.0% |
| live.tree_cpu_pct.idle_mean | 5.239 | 5.85 | +0.611 | +11.7% |
| live.tree_rss_mb.idle_mean | 1743.42 | 1723.39 | -20 | -1.1% |
| live.ui_lag.post_ready_max_s | 0.051 | 0.21 | +0.159 | +311.8% |
| live.ui_lag.post_ready_p95_s | 0.004 | 0.004 | +0 | +0.0% |
| live.ui_lag.startup_max_s | 15.315 | 9.813 | -5.5 | -35.9% |
| live.voice_prewarm_s | 35.507 | 33.314 | -2.19 | -6.2% |
| live.vram_used_mib.idle_mean † | 6337 | 6337 | +0 | +0.0% |
| live.vram_used_mib.peak † | 6337 | 6337 | +0 | +0.0% |
| live.window_init_s | 17.979 | 11.327 | -6.65 | -37.0% |
| live.window_shown_s | 19.324 | 13.808 | -5.52 | -28.5% |

† GPU-dependent and provisional: the GPU was throttled or not verified unthrottled.

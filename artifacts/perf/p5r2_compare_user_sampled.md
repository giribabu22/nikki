Before: user-before-sampled (2026-12-22T22:42:16+00:00, 689e0881)
After: user-after-sampled (2026-12-22T22:39:32+00:00, 689e0881)

| Metric | Before | After | Change | Change % |
|---|---|---|---|---|
| live.brain_status_s | 1.734 | 1.377 | -0.357 | -20.6% |
| live.first_output_s | 0.208 | 0.215 | +0.007 | +3.4% |
| live.first_speech_s † | 35.368 | 36.579 | +1.21 | +3.4% |
| live.local_api_s | 10.274 | 5.712 | -4.56 | -44.4% |
| live.local_brain_launch_s | 2.658 | 2.501 | -0.157 | -5.9% |
| live.local_brain_ready_s † | 22.352 | 26.427 | +4.07 | +18.2% |
| live.local_llm_rss_mb.idle_mean † | 668.078 | 668.845 | +0.767 | +0.1% |
| live.main_cpu_pct.idle_max | 20.053 | 29.591 | +9.54 | +47.6% |
| live.main_cpu_pct.idle_mean | 4.468 | 4.284 | -0.184 | -4.1% |
| live.main_cpu_pct.idle_p95 | 12.659 | 12.45 | -0.209 | -1.7% |
| live.main_cpu_pct.startup_mean | 143.064 | 165.461 | +22.4 | +15.7% |
| live.main_rss_mb.idle_mean | 952.455 | 1024.06 | +71.6 | +7.5% |
| live.main_rss_mb.peak | 1003.3 | 1047.25 | +43.9 | +4.4% |
| live.main_thread_health_probe_s | 0.9 | 0 | -0.9 | -100.0% |
| live.main_threads.idle_max | 96 | 93 | -3 | -3.1% |
| live.main_threads.startup_max | 50 | 48 | -2 | -4.0% |
| live.main_uss_mb.idle_mean | 830.055 | 891.508 | +61.5 | +7.4% |
| live.mcp_first_import_on_main | 1 | 0 | -1 | -100.0% |
| live.mcp_first_import_s | 5.188 | 22.554 | +17.4 | +334.7% |
| live.mcp_loaded_by_ready | 1 | 1 | +0 | +0.0% |
| live.mcp_loaded_during_run | 1 | 1 | +0 | +0.0% |
| live.mic_calibrated_s | 32.646 | 34.457 | +1.81 | +5.5% |
| live.ollama_runner_rss_mb.idle_mean † | 703.45 | 703.097 | -0.353 | -0.1% |
| live.ready_s | 30.036 | 32.039 | +2 | +6.7% |
| live.sys_available_mb.idle_min | 7982.82 | 7986.75 | +3.93 | +0.0% |
| live.tree_cpu_pct.idle_mean | 4.56 | 4.345 | -0.215 | -4.7% |
| live.tree_rss_mb.idle_mean | 1632.54 | 1704.91 | +72.4 | +4.4% |
| live.ui_lag.post_ready_max_s | 0.005 | 0.055 | +0.05 | +1000.0% |
| live.ui_lag.post_ready_p95_s | 0.001 | 0.004 | +0.003 | +300.0% |
| live.ui_lag.startup_max_s | 14.272 | 10.563 | -3.71 | -26.0% |
| live.voice_prewarm_s | 30.51 | 32.498 | +1.99 | +6.5% |
| live.vram_used_mib.idle_mean † | 6337 | 6337 | +0 | +0.0% |
| live.vram_used_mib.peak † | 6337 | 6337 | +0 | +0.0% |
| live.window_init_s | 17.197 | 11.978 | -5.22 | -30.3% |
| live.window_shown_s | 18.572 | 14.771 | -3.8 | -20.5% |

† GPU-dependent and provisional: the GPU was throttled or not verified unthrottled.

# P5-R9: Camera discovery cache and presence lifecycle

P5-R9 camera-reprobe remediation (**P5-F16**) and focused verification are
complete. Broader event-driven UI/hook polling consolidation (**P5-F12**)
remains documented as a follow-up.

## Changes

| File | Result |
|---|---|
| `nikki/perception/camera.py` | Added thread-safe `DEFAULT_CAMERA_CACHE_TTL_S = 60.0` cache (`_CACHE_LOCK`, `_PROBE_LOCK` coalescing, generation counter, `clear_camera_cache()`). `list_available_cameras(max_index=2, *, refresh=False, ttl_s=...)` checks `camera_access` permission before reading cache, caches empty `[]` results (no thrashing on camera-less PCs), serves narrower `max_index <= cached` shallow copies, and prevents stale repopulation after `clear_camera_cache()`. Added `_safe_release(cam)` in both `open_camera()` and `_probe_available_cameras()`. |
| `nikki/perception/presence.py` | `_detect_face_once()` checks cached `list_available_cameras()` before acquiring `camera_turn` or creating `cv2.CascadeClassifier`, passes cached `target_index`/`backend` hints to `open_camera()`, and `PresenceMonitor.start()/stop()` checks `is_alive()` and resets `present = False`. |
| `tests/test_camera_cache_r9.py` | 10 new tests covering TTL hits, mutation isolation, narrower `max_index` reuse, `refresh=True`/`clear_camera_cache()`, expiry, empty-list caching, permission revocation, concurrent coalescing, stale-write protection, `release()` exception recovery, and presence skipping probes on camera-less PCs. |

## Verification

- Verified in P5-R7/R9/R10 combined pytest: **212 passed in 32.21s** (including `test_camera_cache_r9`, `test_camera`, `test_camera_performance`, `test_presence`, and `test_hub_low_ram`).
- Ruff and `git diff --check`: clean (exit 0).

## Limits and follow-ups

- Freshly unplugged cameras take up to 60 s (`DEFAULT_CAMERA_CACHE_TTL_S`) to disappear from the cache; `open_camera()` still falls back if a cached hint fails to open.
- Long-run soak tests, idle thread/CPU profiling, and P5-F12 hook/repaint consolidation remain outside this pass.

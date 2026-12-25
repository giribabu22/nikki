# P5-R10: Bounded HTTP pool, read-only resource inventory, and settings registration

P5-R10 foundation deliverables (**P5-F15**, **P5-F18**) and Phase 5 settings
registration are complete. No packages were installed/removed and no models or
files were deleted.

## Changes

| File | Result |
|---|---|
| `nikki/core/http_pool.py` | New thread-safe bounded `requests.Session` pool (`OrderedDict` + `threading.Lock`, `DEFAULT_MAX_SESSIONS = 8`, `HTTPAdapter(pool_connections=4, pool_maxsize=4)`), `get_session(key)`, `close_session(key)`, `close_all()`, `pool_size()`, LRU eviction outside lock, and `atexit.register(close_all)`. |
| `scripts/resource_inventory.py` | New strictly read-only CLI (`--format json\|text`, `--no-venv`, `--max-files`). Measures venv and known Nikki/Ollama/HuggingFace/Playwright cache directories (skipping symlinks, handling unreadable dirs) and checks large packages via `importlib.metadata` only (never imports heavy modules). |
| `nikki/core/settings.py` | Registered all 11 new Phase 5 settings: `NIKKI_ROUTER_NUM_CTX`, `NIKKI_ROUTER_KEEP_ALIVE`, `NIKKI_LLM_TURN_DEADLINE_S`, `NIKKI_ROUTER_SHORTLIST`, `NIKKI_ROUTER_SHORTLIST_LIMIT`, `NIKKI_PLANNER_SHORTLIST`, `NIKKI_PLANNER_SHORTLIST_LIMIT`, `NIKKI_STT_CPU_THREADS`, `NIKKI_STT_IDLE_UNLOAD_S`, `NIKKI_TTS_CPU_THREADS`, `NIKKI_TTS_IDLE_UNLOAD_S`. |
| `tests/test_http_pool_and_inventory.py` | 6 new tests covering session reuse, adapter bounds, LRU eviction, concurrent access, cleanup, read-only temp-dir inventory accuracy, unreadable-dir resilience, and truncation. |

## Read-only disk inventory snapshot

Captured with `.venv\Scripts\python.exe scripts/resource_inventory.py --format text`
(nothing modified or deleted):

| Item | Size (MB) | Files | Path |
|---|---:|---:|---|
| `ollama_models` | 30,987.40 | 79 | `C:\Users\durga\.ollama\models` |
| `huggingface_hub` | 3,342.84 | 57 | `C:\Users\durga\.cache\huggingface\hub` |
| `playwright_browsers` | 3,323.17 | 2,575 | `C:\Users\durga\AppData\Local\ms-playwright` |
| `venv` | 2,375.31 | 41,818 | `C:\Users\durga\Desktop\my-world\nikki\.venv` |
| `nikki_models` (contains `nikki_kokoro` — do not double-count) | 337.36 | 2 | `C:\Users\durga\Desktop\my-world\nikki\data\models` |

Installed large/optional packages (16): `opencv-contrib-python==4.10.0.84`,
`mediapipe==0.10.18`, `faster-whisper==1.2.1`, `ctranslate2==4.9.0`,
`onnxruntime==1.31.1`, `litert-lm-api==0.19.0`, `playwright==1.65.2`,
`PySide6==6.8.1`, `fastapi==0.141.1`, `uvicorn==0.52.3`, `mcp==2.3.0`,
`huggingface-hub==1.27.0`, `tokenizers==0.22.2`, `espeakng-loader==0.2.4`,
`phonemizer==3.6.0`, `numpy==1.26.4`. Not installed: `torch`, `torchaudio`,
`kokoro-onnx`, `omnivoice`, `ultralytics`, `opencv-python`.

## Verification

- Verified in P5-R7/R9/R10 combined pytest: **212 passed in 32.21s** (including `test_http_pool_and_inventory` and `test_settings`).
- Ruff and `git diff --check`: clean (exit 0).

## Limits and follow-ups

- `http_pool.get_session()` is implemented and tested as a reusable primitive; migrating individual `requests.post`/`get` sites in `llm.py`/`local_brain.py`/`request_router.py`/`ollama_manager.py` and splitting `pyproject.toml` optional extras (**P5-F17**) remain follow-ups.
- Any disk/model cleanup requires an explicit owner-approved list.

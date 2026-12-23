# P5-R7: Voice lifecycle hardening (Kokoro and Whisper)

P5-R7 implementation and focused verification are complete. The Lightweight
SAPI default was **not** changed (reserved owner decision), no packages were
installed/removed, and no models were downloaded or deleted.

Addresses **P5-F10** and **P5-F11** in [the performance audit](P5-R1_PERFORMANCE_AUDIT.md).

## Changes

| File | Result |
|---|---|
| `nikki/interaction/tts.py` | Added `kokoro_cpu_threads()` (profile-aware cap: `low=2`, else `4`, `NIKKI_TTS_CPU_THREADS` capped at 16) and `_build_kokoro_session()` (`allow_spinning=0`, `inter_op_num_threads=1`, `CPUExecutionProvider`), applied transiently under `_kokoro_load_lock` with `try/finally` restore. Added `_should_prewarm_kokoro()` (skips eager `generate("Hi.")` on `low` unless `NIKKI_TTS_BACKEND=kokoro`). Added `idle_unload_s()` (`NIKKI_TTS_IDLE_UNLOAD_S` → `NIKKI_VOICE_UNLOAD_MINUTES` → profile default `300/1200/0 s`) and safe `unload_kokoro(idle_s=None, *, force=False) -> bool` (never unloads mid-synthesis even when `force=True`). |
| `nikki/interaction/stt.py` | Added `whisper_cpu_threads()` (`NIKKI_STT_CPU_THREADS` capped at 16) and `_whisper_init_kwargs()` passing `cpu_threads` on CPU only when supported by the `WhisperModel` signature. Added `idle_unload_s()` (`NIKKI_STT_IDLE_UNLOAD_S` → profile default `300/900/0 s`) and safe `unload_whisper(idle_s=None, *, force=False) -> bool` (never unloads mid-transcription even when `force=True`). Multilingual decoding (`language`, `vad_filter=True`, `condition_on_previous_text=False`, default `beam_size`) preserved. |
| `tests/test_voice_lifecycle_r7.py` | New tests for thread caps/env overrides, ONNX session options, Whisper CPU-only `cpu_threads`, idle timeout resolution, safe idle vs. active unload, `low` profile Kokoro prewarm skip, missing-backend resilience, and multilingual decode option preservation (`en`, `hi`, `te`). |
| `nikki/core/settings.py` | Registered `NIKKI_TTS_IDLE_UNLOAD_S`, `NIKKI_TTS_CPU_THREADS`, `NIKKI_STT_IDLE_UNLOAD_S`, and `NIKKI_STT_CPU_THREADS`. |

## Verification

- Part of the combined P5-R7/R9/R10 verifier run: **212 passed in 32.21s** (all 11 voice files passed, including `test_voice_lifecycle_r7`, `test_stt`, `test_stt_clarification`, `test_barge_in_handoff`, `test_kokoro_voice`, `test_light_voice`, and `test_tts_*`).
- Ruff and `git diff --check`: clean (exit 0).

## Limits and follow-ups

- `nikki/interaction/kokoro_voice.py` was not edited; direct `kokoro_voice.load()` callers outside `tts._load_kokoro()` do not yet get the bounded `intra_op_num_threads` session option.
- Live Telugu/Hindi/English WER, RTF, first-audio, and memory deltas were not benchmarked in this pass.
- Switching Lightweight default TTS from Kokoro to Windows SAPI remains an owner decision.

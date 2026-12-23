import gc
import json
import os
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(r"C:\Users\durga\Desktop\my-world\nikki")
scratch = Path(tempfile.mkdtemp(prefix="p6r6-voice-"))
(scratch / "data").mkdir()
os.environ["NIKKI_DATA_DIR"] = str(scratch / "data")
os.environ["NIKKI_STT_BACKEND"] = "whisper"
os.environ["NIKKI_STT_DEVICE"] = "cpu"
os.environ["NIKKI_TTS_BACKEND"] = "kokoro"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["NIKKI_SILENT_MODE"] = "true"
sys.path.insert(0, str(REPO))
import psutil  # noqa: E402

from nikki.core import config, keystore  # noqa: E402

assert Path(config.DATA_DIR).resolve() == (scratch / "data").resolve()
keystore.ENV_PATH = scratch / ".env"
config.WRITABLE_ROOT = scratch
proc = psutil.Process()


def mem():
    m = proc.memory_full_info()
    return {"rss_mb": round(m.rss / 2**20, 1), "private_mb": round(getattr(m, "private", m.uss) / 2**20, 1)}


def cpu_window(fn):
    c0 = proc.cpu_times(); t0 = time.perf_counter()
    out = fn()
    dt = time.perf_counter() - t0; c1 = proc.cpu_times()
    busy = (c1.user - c0.user) + (c1.system - c0.system)
    return out, round(dt, 3), round(100 * busy / dt / psutil.cpu_count(), 1)


res = {"host_logical_cpus": psutil.cpu_count(), "baseline": mem()}
from nikki.interaction import kokoro_voice, stt, tts  # noqa: E402

kokoro_voice.MODEL_DIR = REPO / "data" / "models" / "kokoro"
res["after_import"] = mem()
res["kokoro_files_present"] = kokoro_voice.files_present()
res["devices"] = {}
try:
    import sounddevice as sd
    devs = sd.query_devices()
    res["devices"]["outputs"] = sum(1 for d in devs if d["max_output_channels"] > 0)
    res["devices"]["inputs"] = sum(1 for d in devs if d["max_input_channels"] > 0)
    res["devices"]["default"] = list(sd.default.device)
except Exception as exc:
    res["devices"]["error"] = f"{type(exc).__name__}: {exc}"
try:
    res["devices"]["stt_list_microphones"] = len(stt.list_microphones())
except Exception as exc:
    res["devices"]["stt_list_microphones_error"] = f"{type(exc).__name__}: {exc}"

model, load_s, load_cpu = cpu_window(tts._load_kokoro)
res["kokoro_load"] = {"seconds": load_s, "cpu_pct_of_host": load_cpu, **mem()}
lines = ["Good morning. Your stand-up meeting starts in ten minutes.",
         "I set a reminder to stretch at four thirty.",
         "The build finished with two failing tests in the memory module."]
synth = []
audio_for_stt = None
for text in lines:
    out, dt, cpu = cpu_window(lambda t=text: model.generate(t))
    samples = sum(len(a) for a in out)
    audio_s = samples / 24000
    synth.append({"chars": len(text), "seconds": dt, "audio_s": round(audio_s, 2), "rtf": round(dt / audio_s, 3), "cpu_pct_of_host": cpu})
    if audio_for_stt is None:
        import numpy as np
        audio_for_stt = (np.concatenate(out), text)
res["kokoro_synthesis"] = synth
res["kokoro_peak"] = mem()
res["kokoro_unloaded"] = tts.unload_kokoro(force=True)
del model
gc.collect()
time.sleep(1.0)
res["after_kokoro_unload"] = mem()

import numpy as np  # noqa: E402

wave24, said = audio_for_stt
idx = np.arange(0, len(wave24), 1.5)
wave16 = np.interp(idx, np.arange(len(wave24)), wave24).astype(np.float32)
res["stt_model"] = config.STT_MODEL
wm, wload_s, wload_cpu = cpu_window(stt._load_whisper)
res["whisper_load"] = {"seconds": wload_s, "cpu_pct_of_host": wload_cpu, "loaded": wm is not None, **mem()}
if wm is not None:
    passes = []
    for _ in range(2):
        (text, lp), dt, cpu = cpu_window(lambda: stt._whisper_pass(wm, wave16, "en"))
        passes.append({"seconds": dt, "cpu_pct_of_host": cpu, "text": text})
    res["whisper_transcribe"] = {"audio_s": round(len(wave16) / 16000, 2), "reference": said, "passes": passes}
    res["whisper_peak"] = mem()
    del wm
    res["whisper_unloaded"] = stt.unload_whisper(force=True)
    gc.collect()
    time.sleep(1.0)
    res["after_whisper_unload"] = mem()
res["idle_unload_defaults_s"] = {"tts": tts.idle_unload_s(), "stt": stt.idle_unload_s()}
print(json.dumps(res, indent=1))

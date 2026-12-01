"""Nikki's default voice -- Kokoro-82M, a small neural TTS model (Apache-2.0)
run through ONNX Runtime on the CPU, with no torch and no GPU.

Why it replaced OmniVoice as the default (measured on the dev laptop,
2026-11-26, same sentence): OmniVoice needs torch + CUDA (7 GB installed,
6.2 GB of weights), peaks at 2.9 GB of RAM plus 2.1 GB of VRAM, takes
20-50 s to import, and on a PC without an NVIDIA card takes ~57 s to say a
4-second line. Kokoro is ~340 MB of files, ~0.5 GB of RAM, loads in ~1 s and
says the same line in 1-1.7 s on the CPU. OmniVoice stays available
(NIKKI_TTS_BACKEND=omnivoice) for its designed, cloned voices.

KokoroVoice stands in for the OmniVoice model in tts.py's worker exactly
like light_voice.LightVoice does: generate() returns a list holding one
float32 array at 24 kHz, so playback, mouth sync, interruption, barge-in and
the robot effect are the one existing pipeline.

Each avatar keeps its own voice: Kokoro ships ~50 preset voices as style
vectors, and a voice here is one preset or a weighted blend of several
("af_heart:70,af_sky:30"), optionally shifted in pitch. The per-mood pitch
instruct OmniVoice understood ("high pitch"/"low pitch") becomes a small
pitch shift: synthesize slower, then resample faster, so the length is
unchanged and only the pitch moves.

Text -> phonemes is espeak-ng, driven through the `phonemizer` package with
the espeak-ng library from `espeakng-loader` -- the same front end
kokoro-onnx uses. Both are GPL-3.0 and are imported only here, only when
the voice loads. The model itself is run directly with onnxruntime (the
inference steps follow kokoro-onnx, MIT) rather than through the kokoro-onnx
package, whose numpy>=2 pin conflicts with mediapipe's numpy<2.

The model files download once into DATA_DIR/models/kokoro and are checked
against pinned SHA-256 sums before use.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from nikki.core import resources
from nikki.core.config import DATA_DIR

SAMPLE_RATE = 24000
MAX_PHONEMES = 510  # the model's context, in phonemes (tokens minus the two pads)
MODEL_DIR = DATA_DIR / "models" / "kokoro"
VOCAB_FILE = Path(__file__).resolve().parents[1] / "assets" / "voice" / "kokoro_vocab.json"
_RELEASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
_PACKAGES = ("onnxruntime", "phonemizer", "espeakng_loader")

# Pauses put back between batches of a long line (the model's own trailing
# silence is trimmed off each batch), like kokoro-onnx's defaults.
_SENTENCE_PAUSE_S = 0.25
_CLAUSE_PAUSE_S = 0.1
_SPEED_RANGE = (0.5, 2.0)  # what the model was trained to accept
# OmniVoice's per-mood pitch words, as pitch factors (~1 semitone).
_INSTRUCT_PITCH = {"high pitch": 1.06, "low pitch": 0.94}


@dataclass(frozen=True)
class ModelFile:
    name: str
    sha256: str
    size_mb: int

    @property
    def url(self) -> str:
        return _RELEASE_URL + self.name


# fp32 is the default: on CPU it ran 4x faster than the int8 file (0.98 s vs
# 4.0 s for a 3.5 s line) for ~200 MB more RAM. NIKKI_KOKORO_MODEL=int8
# trades that speed for a smaller download and footprint.
MODEL_FILES = {
    "fp32": ModelFile("kokoro-v1.0.onnx", "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5", 311),
    "int8": ModelFile("kokoro-v1.0.int8.onnx", "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb", 88),
}
VOICES_FILE = ModelFile("voices-v1.0.bin", "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d", 27)

DEFAULT_VOICE = "af_heart"


class KokoroUnavailable(RuntimeError):
    """The packages or model files aren't there, or the model won't load."""


# -- Is it here, is it wanted -----------------------------------------------

def installed() -> bool:
    """Are the packages Kokoro needs installed? Checked without importing
    them (find_spec only), so asking is free."""
    try:
        return all(importlib.util.find_spec(name) is not None for name in _PACKAGES)
    except (ImportError, ValueError):
        return False


def wanted() -> bool:
    """Should she speak with Kokoro? NIKKI_TTS_BACKEND=kokoro says yes,
    light/omnivoice say no; unset (auto) means yes wherever it's installed,
    except on a tiny machine (under ~6 GB), where Windows' built-in voice
    costs nothing and half a GB does."""
    backend = os.getenv("NIKKI_TTS_BACKEND", "").strip().lower()
    if backend in ("light", "omnivoice"):
        return False
    if not installed():
        return False
    if backend == "kokoro":
        return True
    return not resources.tiny_machine()


def variant() -> str:
    """Which model file: "fp32" (default) or "int8" (NIKKI_KOKORO_MODEL)."""
    raw = os.getenv("NIKKI_KOKORO_MODEL", "").strip().lower()
    return raw if raw in MODEL_FILES else "fp32"


def model_path(which: str | None = None, model_dir: Path | None = None) -> Path:
    return (model_dir or MODEL_DIR) / MODEL_FILES[which or variant()].name


def voices_path(model_dir: Path | None = None) -> Path:
    return (model_dir or MODEL_DIR) / VOICES_FILE.name


def files_present(which: str | None = None, model_dir: Path | None = None) -> bool:
    return model_path(which, model_dir).is_file() and voices_path(model_dir).is_file()


def download_size_mb(which: str | None = None) -> int:
    return MODEL_FILES[which or variant()].size_mb + VOICES_FILE.size_mb


# -- Getting the files --------------------------------------------------------

def _http_chunks(url: str) -> Iterable[bytes]:
    import requests

    with requests.get(url, stream=True, timeout=30) as response:
        response.raise_for_status()
        yield from response.iter_content(chunk_size=1 << 20)


def download(
    progress_cb: Callable[[int, str], None] | None = None,
    which: str | None = None,
    model_dir: Path | None = None,
    fetch: Callable[[str], Iterable[bytes]] = _http_chunks,
) -> None:
    """Fetch whichever model files are missing, each verified against its
    pinned SHA-256 before it replaces anything. A file that fails the check
    is deleted and KokoroUnavailable raised; nothing half-written is kept."""
    target_dir = model_dir or MODEL_DIR
    wanted_files = [MODEL_FILES[which or variant()], VOICES_FILE]
    missing = [f for f in wanted_files if not (target_dir / f.name).is_file()]
    if not missing:
        return
    target_dir.mkdir(parents=True, exist_ok=True)
    total = sum(f.size_mb for f in missing) * 2**20
    done = 0
    for spec in missing:
        final = target_dir / spec.name
        partial = final.with_suffix(final.suffix + ".part")
        digest = hashlib.sha256()
        try:
            with open(partial, "wb") as out:
                for chunk in fetch(spec.url):
                    out.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if progress_cb is not None:
                        pct = min(99, int(100 * done / max(total, 1)))
                        progress_cb(pct, f"Downloading Nikki's voice ({done // 2**20} of {total // 2**20} MB)")
        except Exception as exc:
            partial.unlink(missing_ok=True)
            raise KokoroUnavailable(f"couldn't download {spec.name}: {exc}") from exc
        if digest.hexdigest() != spec.sha256:
            partial.unlink(missing_ok=True)
            raise KokoroUnavailable(f"{spec.name} failed its checksum; not using it")
        os.replace(partial, final)
    if progress_cb is not None:
        progress_cb(100, "Nikki's voice is downloaded")


# -- Voices ---------------------------------------------------------------------

@dataclass(frozen=True)
class KokoroStyle:
    """A ready voice: the style table (one row per phoneme count), the
    espeak language its phonemes are made in, and a base pitch factor."""

    table: np.ndarray
    lang: str
    pitch: float = 1.0


def parse_voice(spec: str) -> list[tuple[str, float]]:
    """ "af_heart" -> [("af_heart", 1.0)]; "af_heart:70,af_sky:30" ->
    weights normalized to sum to 1. Raises ValueError on a malformed spec."""
    parts: list[tuple[str, float]] = []
    for piece in (spec or "").split(","):
        piece = piece.strip()
        if not piece:
            continue
        name, _, weight = piece.partition(":")
        value = float(weight) if weight.strip() else 1.0
        if value <= 0:
            raise ValueError(f"voice weight must be positive: {piece!r}")
        parts.append((name.strip(), value))
    if not parts:
        raise ValueError(f"empty voice spec: {spec!r}")
    total = sum(w for _, w in parts)
    return [(name, w / total) for name, w in parts]


def lang_for(voice_name: str) -> str:
    """Kokoro voice names start with a language letter: b = British English;
    everything else here is spoken as American English."""
    return "en-gb" if voice_name[:1] == "b" else "en-us"


# -- Text pieces ----------------------------------------------------------------

_SENTENCE_MARKS = ".!?" + chr(0x2026)  # ... and the one-character ellipsis
_BOUNDARIES = ("(?<=[" + re.escape(_SENTENCE_MARKS) + r"])\s+", r"(?<=[,;:])\s+", r"\s+")


def split_phonemes(phonemes: str, limit: int = MAX_PHONEMES) -> list[str]:
    """Cut a phoneme string into batches of at most `limit`, at the least
    disruptive place available: sentence ends, then clauses, then words,
    and only as a last resort mid-word. Every batch is non-empty."""
    phonemes = " ".join(phonemes.split())
    if not phonemes:
        return []
    if len(phonemes) <= limit:
        return [phonemes]
    for pattern in _BOUNDARIES:
        pieces = [p for p in re.split(pattern, phonemes) if p]
        if len(pieces) > 1:
            break
    else:
        return [phonemes[i:i + limit] for i in range(0, len(phonemes), limit)]
    batches: list[str] = []
    current = ""
    for piece in pieces:
        for part in split_phonemes(piece, limit):
            candidate = f"{current} {part}" if current else part
            if len(candidate) <= limit:
                current = candidate
            else:
                batches.append(current)
                current = part
    if current:
        batches.append(current)
    return batches


def _pause_after(batch: str) -> float:
    mark = batch.rstrip()[-1:]
    if mark in _SENTENCE_MARKS:
        return _SENTENCE_PAUSE_S
    if mark in ",;:":
        return _CLAUSE_PAUSE_S
    return 0.0


def trim_silence(audio: np.ndarray, top_db: float = 60.0, frame: int = 2048, hop: int = 512) -> np.ndarray:
    """Drop leading/trailing stretches quieter than `top_db` below the
    loudest frame (librosa.effects.trim's rule, in plain numpy)."""
    if len(audio) < frame:
        return audio
    frames = np.lib.stride_tricks.sliding_window_view(audio, frame)[::hop]
    rms = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
    ref = float(rms.max())
    if ref <= 0.0:
        return audio[:0]
    loud = np.nonzero(20.0 * np.log10(np.maximum(rms, 1e-10) / ref) > -top_db)[0]
    if len(loud) == 0:
        return audio[:0]
    return audio[loud[0] * hop: min(len(audio), loud[-1] * hop + frame)]


def shift_pitch(audio: np.ndarray, factor: float) -> np.ndarray:
    """Resample so the audio plays `factor` times faster (pitch up by
    `factor`, length divided by it). Paired with synthesizing at speed /
    factor, the length comes out unchanged and only the pitch moves."""
    if factor == 1.0 or len(audio) < 2:
        return audio
    new_len = max(1, int(round(len(audio) / factor)))
    positions = np.linspace(0.0, len(audio) - 1, new_len)
    return np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)


# -- The model ------------------------------------------------------------------

_INPUT_DTYPES = {
    "tensor(float)": np.float32,
    "tensor(float16)": np.float16,
    "tensor(double)": np.float64,
    "tensor(int32)": np.int32,
    "tensor(int64)": np.int64,
}


def _load_vocab(path: Path = VOCAB_FILE) -> dict[str, int]:
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)["vocab"]


def _onnx_session(path: Path):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    # Don't keep the worker threads spinning on the CPU after a line is
    # done: a desktop companion is idle almost all the time.
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opts.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])


class _EspeakPhonemizer:
    """espeak-ng through phonemizer, one backend per language, built on
    first use. espeak keeps process-global state, hence the lock."""

    def __init__(self) -> None:
        self._backends: dict[str, object] = {}
        self._lock = threading.Lock()
        self._ready = False

    def _setup(self) -> None:
        import espeakng_loader
        from phonemizer.backend.espeak.wrapper import EspeakWrapper

        EspeakWrapper.set_library(espeakng_loader.get_library_path())
        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        self._ready = True

    def __call__(self, text: str, lang: str) -> str:
        with self._lock:
            if not self._ready:
                self._setup()
            backend = self._backends.get(lang)
            if backend is None:
                from phonemizer.backend import EspeakBackend
                from phonemizer.logger import get_logger

                backend = EspeakBackend(
                    lang, preserve_punctuation=True, with_stress=True, logger=get_logger(verbosity="quiet")
                )
                self._backends[lang] = backend
            return backend.phonemize([text], strip=True)[0]


class KokoroVoice:
    """The OmniVoice model's light stand-in. One instance per voice worker;
    generate() is serialized by a lock, so the model downloader's warm-up
    can't interleave with a line being spoken."""

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        which: str | None = None,
        model_dir: Path | None = None,
        session=None,
        voices: dict[str, np.ndarray] | None = None,
        phonemize: Callable[[str, str], str] | None = None,
        vocab: dict[str, int] | None = None,
    ) -> None:
        if sample_rate != SAMPLE_RATE:
            raise ValueError(f"Kokoro speaks at {SAMPLE_RATE} Hz, not {sample_rate}")
        self.sample_rate = sample_rate
        if session is None or voices is None:
            if not files_present(which, model_dir):
                raise KokoroUnavailable("the Kokoro model files aren't downloaded")
            try:
                session = session if session is not None else _onnx_session(model_path(which, model_dir))
                if voices is None:
                    with np.load(voices_path(model_dir)) as bundle:
                        voices = {name: bundle[name] for name in bundle.files}
            except Exception as exc:
                raise KokoroUnavailable(f"the Kokoro model wouldn't load ({type(exc).__name__}: {exc})") from exc
        self._session = session
        self._voices = voices
        self._phonemize = phonemize or _EspeakPhonemizer()
        self._vocab = vocab or _load_vocab()
        inputs = {i.name: _INPUT_DTYPES.get(i.type, np.float32) for i in session.get_inputs()}
        self._tokens_input = "input_ids" if "input_ids" in inputs else "tokens"
        self._dtypes = inputs
        self._lock = threading.Lock()
        self._styles: dict[tuple[str, float], KokoroStyle] = {}

    def voice_names(self) -> list[str]:
        return sorted(self._voices)

    def style(self, spec: str = DEFAULT_VOICE, pitch: float = 1.0) -> KokoroStyle:
        """The voice for `spec` (a preset or a blend), cached. An unknown
        preset name falls back to the default voice rather than failing."""
        key = (spec, float(pitch))
        if key not in self._styles:
            try:
                parts = [(n, w) for n, w in parse_voice(spec) if n in self._voices]
            except ValueError:
                parts = []
            if not parts:
                parts = [(DEFAULT_VOICE if DEFAULT_VOICE in self._voices else self.voice_names()[0], 1.0)]
            total = sum(w for _, w in parts)
            table = sum((self._voices[n].astype(np.float32) * (w / total) for n, w in parts), start=np.float32(0))
            self._styles[key] = KokoroStyle(np.asarray(table, dtype=np.float32), lang_for(parts[0][0]), float(pitch))
        return self._styles[key]

    def _tokens(self, phonemes: str) -> list[int]:
        return [i for i in map(self._vocab.get, phonemes) if i is not None]

    def _infer(self, tokens: list[int], style: KokoroStyle, speed: float) -> np.ndarray:
        row = style.table[min(len(tokens), len(style.table)) - 1]
        feed = {
            self._tokens_input: np.array([[0, *tokens, 0]], dtype=self._dtypes.get(self._tokens_input, np.int64)),
            "style": np.asarray(row, dtype=self._dtypes.get("style", np.float32)),
            "speed": np.array([speed], dtype=self._dtypes.get("speed", np.float32)),
        }
        return np.asarray(self._session.run(None, feed)[0], dtype=np.float32).ravel()

    def generate(
        self,
        text: str,
        speed: float = 1.0,
        voice_clone_prompt: KokoroStyle | None = None,
        instruct: str | None = None,
        **_omnivoice_only,
    ) -> list[np.ndarray]:
        """Synthesize `text` into memory: [float32 samples at 24 kHz].
        `voice_clone_prompt` is the KokoroStyle tts.py picked for the avatar
        (default voice if None); `instruct` may carry OmniVoice's per-mood
        "high pitch"/"low pitch"; num_step is accepted and ignored."""
        style = voice_clone_prompt if isinstance(voice_clone_prompt, KokoroStyle) else self.style()
        pitch = style.pitch
        for words, factor in _INSTRUCT_PITCH.items():
            if instruct and words in instruct:
                pitch *= factor
        model_speed = min(max(float(speed) / pitch, _SPEED_RANGE[0]), _SPEED_RANGE[1])
        with self._lock:
            phonemes = "".join(p for p in self._phonemize(text, style.lang) if p in self._vocab)
            parts: list[np.ndarray] = []
            batches = split_phonemes(phonemes)
            for index, batch in enumerate(batches):
                tokens = self._tokens(batch)
                if not tokens:
                    continue
                audio = trim_silence(self._infer(tokens, style, model_speed))
                parts.append(audio)
                if index < len(batches) - 1:
                    pause = _pause_after(batch)
                    if pause:
                        parts.append(np.zeros(int(pause * SAMPLE_RATE), dtype=np.float32))
        if not parts:
            return [np.zeros(0, dtype=np.float32)]
        return [shift_pitch(np.concatenate(parts), pitch)]


def load(progress_cb: Callable[[int, str], None] | None = None, which: str | None = None) -> KokoroVoice:
    """The voice, downloading its files first if they're missing (once,
    ~340 MB). Raises KokoroUnavailable if it can't be had."""
    if not installed():
        raise KokoroUnavailable("onnxruntime, phonemizer or espeakng-loader isn't installed")
    if not files_present(which):
        download(progress_cb, which)
    return KokoroVoice(which=which)

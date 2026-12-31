"""Read-only shadow-mode logger for Nikki's CPU dialogue-act classifier.

Controlled strictly by NIKKI_DIALOGUE_CLASSIFIER=off|shadow (default: "off").
- When "off" (or any value other than "shadow"), does NOTHING: zero model loading,
  zero disk I/O, zero latency, zero RAM.
- When "shadow", runs the SHA-256-verified CPU artifact using Nikki's existing
  cached all-MiniLM-L6-v2 ONNX embedder + 10 deterministic context features, logs
  structured telemetry (without raw user text), and NEVER influences routing,
  permissions, safety fast paths, or replies.
- Any load/hash/inference failure fails closed to "abstain" and is swallowed safely.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from pathlib import Path
from typing import Any

from nikki.core import debug_log, settings
from nikki.core.config import DATA_DIR

_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_ARTIFACT = _ROOT / "artifacts" / "dialogue_classifier" / "dc-v1-en"
_SHADOW_LOG_FILE = DATA_DIR / "dialogue_classifier_shadow.jsonl"

_QUESTION_STARTS = {
    "what", "why", "how", "when", "where", "who", "whom", "whose", "which",
    "is", "are", "was", "were", "do", "does", "did", "can", "could", "should", "would",
}
_NEGATION_WORDS = {"no", "not", "don't", "dont", "never", "stop", "cancel", "nah", "nope"}
_CORRECTION_CUES = ("no i meant", "sorry i meant", "wait no", "actually", "i mean", "not that")
_INCOMPLETE_TAILS = {"to", "the", "a", "an", "for", "of", "in", "on", "if", "my", "you", "is", "about", "that"}

_lock = threading.Lock()
_cached_key: str | None = None
_cached_bundle: dict[str, Any] | None = None
_cached_manifest: dict[str, Any] | None = None
_load_error: str | None = None


def mode() -> str:
    """Only 'shadow' activates logging; 'off' (default) and any other value stay off."""
    val = settings.get_str("NIKKI_DIALOGUE_CLASSIFIER").strip().lower()
    return "shadow" if val == "shadow" else "off"


def enabled() -> bool:
    return mode() == "shadow"


def artifact_dir() -> Path:
    custom = settings.get_str("NIKKI_DIALOGUE_CLASSIFIER_ARTIFACT").strip()
    return Path(custom) if custom else _DEFAULT_ARTIFACT


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (text or "").lower())).strip()


def _detect_script_code(text: str) -> int:
    for ch in text:
        cp = ord(ch)
        if 0x0C00 <= cp <= 0x0C7F:
            return 1
        if 0x0900 <= cp <= 0x097F:
            return 2
    return 0


def extract_context_features(utterance: str, context: list[dict[str, Any]]) -> list[float]:
    """Matches scripts/dialogue_classifier.py FEATURE_VERSION='minilm_l6_v2_plus_ctx10_v1'."""
    utt = (utterance or "").strip()
    low = utt.lower()
    tokens = _norm_text(low).split()
    has_ctx = 1.0 if context else 0.0
    last_is_q = 1.0 if (
        context
        and context[-1].get("role") in ("nikki", "assistant")
        and "?" in str(context[-1].get("text", ""))
    ) else 0.0
    wc = min(len(tokens), 25) / 25.0
    starts_q = 1.0 if (tokens and tokens[0] in _QUESTION_STARTS) else 0.0
    has_neg = 1.0 if any(t in _NEGATION_WORDS for t in re.findall(r"[a-z]+(?:'[a-z]+)?", low)) else 0.0
    has_corr = 1.0 if any(cue in low for cue in _CORRECTION_CUES) else 0.0
    has_inc = 1.0 if (tokens and len(tokens) <= 6 and tokens[-1] in _INCOMPLETE_TAILS and not utt.endswith("?")) else 0.0
    script = float(_detect_script_code(utt))
    return [has_ctx, last_is_q, wc, starts_q, has_neg, has_corr, has_inc, script, 0.0, 0.0]


_PROB_SUM_TOLERANCE = 1e-3


def _is_unit_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0.0 <= value <= 1.0
    )


def predict_with_abstention(
    classes: list[str],
    prob_row: list[float],
    *,
    threshold: float = 0.55,
    min_margin: float = 0.10,
    chat_threshold: float = 0.75,
    action_threshold: float | None = None,
) -> tuple[str, dict[str, float]]:
    if not classes or len(classes) != len(prob_row):
        return "abstain", {}
    if not all(_is_unit_number(t) for t in (threshold, min_margin, chat_threshold)):
        return "abstain", {}
    if action_threshold is not None and not _is_unit_number(action_threshold):
        return "abstain", {}
    clean: list[float] = []
    for p in prob_row:
        if not _is_unit_number(p):
            return "abstain", {}
        clean.append(float(p))
    if abs(sum(clean) - 1.0) > _PROB_SUM_TOLERANCE:
        return "abstain", {}
    scored = sorted(zip(classes, clean), key=lambda kv: -kv[1])
    top_label, top_prob = scored[0]
    margin = top_prob - (scored[1][1] if len(scored) > 1 else 0.0)
    prob_map = {c: round(p, 6) for c, p in zip(classes, clean)}
    if top_label == "chat":
        required = chat_threshold
    elif top_label == "action":
        if action_threshold is None:
            return "abstain", prob_map
        required = float(action_threshold)
    else:
        required = threshold
    if top_prob < required or margin < min_margin or margin <= 0.0:
        return "abstain", prob_map
    return top_label, prob_map


def _context_from_conv(conv: Any) -> list[dict[str, Any]]:
    if conv is None:
        return []
    try:
        if hasattr(conv, "build_history"):
            hist = conv.build_history() or []
            return [
                {"role": str(m.get("role", "")), "text": str(m.get("content", ""))}
                for m in hist[-4:]
                if isinstance(m, dict) and m.get("content")
            ]
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.dialogue_classifier_shadow:160", _nikki_exc)
        return []
    return []


def _load_bundle_locked(art_dir: Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    global _cached_key, _cached_bundle, _cached_manifest, _load_error
    key = str(art_dir.resolve())
    if _cached_key == key:
        return _cached_bundle, _cached_manifest, _load_error
    _cached_key = key
    _cached_bundle = None
    _cached_manifest = None
    _load_error = None
    try:
        import joblib

        manifest_path = art_dir / "MANIFEST.json"
        model_path = art_dir / "model.joblib"
        if not manifest_path.exists() or not model_path.exists():
            raise FileNotFoundError(f"missing MANIFEST.json or model.joblib in {art_dir}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected = (manifest.get("artifact_sha256") or {}).get("model.joblib")
        if not expected or _sha256_file(model_path) != expected:
            raise ValueError(f"artifact SHA-256 verification failed for {model_path}")
        bundle = joblib.load(model_path)
        _cached_bundle = bundle
        _cached_manifest = manifest
    except Exception as exc:
        _load_error = str(exc)
    return _cached_bundle, _cached_manifest, _load_error


def _reset_cache_for_tests() -> None:
    global _cached_key, _cached_bundle, _cached_manifest, _load_error
    with _lock:
        _cached_key = None
        _cached_bundle = None
        _cached_manifest = None
        _load_error = None


def observe(spoken_text: str, conv: Any = None, *, source: str = "voice") -> dict[str, Any] | None:
    """Run read-only shadow classification and log telemetry. Never raises or alters control flow."""
    if mode() != "shadow":
        return None
    t0 = time.perf_counter()
    utt = (spoken_text or "").strip()
    ctx = _context_from_conv(conv)
    text_hash = hashlib.sha256(utt.lower().encode("utf-8")).hexdigest()[:12]
    event: dict[str, Any] = {
        "ts": round(time.time(), 3),
        "mode": "shadow",
        "source": source,
        "text_sha256_12": text_hash,
        "utt_words": len(utt.split()),
        "has_context": bool(ctx),
        "label": "abstain",
        "probs": {},
        "model_version": None,
        "error": None,
    }
    try:
        import numpy as np

        with _lock:
            bundle, manifest, err = _load_bundle_locked(artifact_dir())
        if bundle is None or manifest is None:
            raise RuntimeError(err or "shadow classifier artifact unavailable")
        event["model_version"] = manifest.get("model_version")
        classes = list(bundle["classes"])
        thr = bundle["thresholds"]
        if bundle.get("model_family") == "tfidf_lr":
            proba = bundle["model"].predict_proba([utt.lower()[:1000]])[0]
        else:
            from nikki.mind import embed_model

            emb = embed_model.embed_text(utt).astype(np.float32)
            ctx_feats = np.asarray(extract_context_features(utt, ctx), dtype=np.float32)
            X = np.hstack([emb, ctx_feats]).reshape(1, -1)
            proba = bundle["model"].predict_proba(X)[0]
        label, prob_map = predict_with_abstention(
            classes,
            [float(x) for x in proba],
            threshold=float(thr["threshold"]),
            min_margin=float(thr["min_margin"]),
            chat_threshold=float(thr["chat_threshold"]),
            action_threshold=thr.get("action_threshold"),
        )
        event["label"] = label
        event["probs"] = prob_map
    except Exception as exc:
        event["label"] = "abstain"
        event["error"] = str(exc)

    event["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
    try:
        debug_log.log(
            "dialogue_classifier_shadow",
            model=event["model_version"],
            label=event["label"],
            latency_ms=event["latency_ms"],
            source=source,
            has_context=event["has_context"],
            err=event["error"],
        )
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.dialogue_classifier_shadow:266", _nikki_exc)
    try:
        _SHADOW_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with _SHADOW_LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.dialogue_classifier_shadow:272", _nikki_exc)
    return event

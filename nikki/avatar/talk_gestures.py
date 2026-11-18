"""A talking body (E2 of docs/NIKKI_EMBODIMENT_PLAN.md): her hands move with
what she says.

While a line plays, a few upper-body gestures land on its words, layered on
whatever clip she's in (the blended model's arm/forearm pivots, see
scripts/blend_3d_models.py POSTURE), so her legs stay planted:

  beat   one forearm lifts briefly on a stressed word or a phrase start
         (alternating hands) -- the most common speech gesture there is
  open   both arms open, forearms up: explaining, a question, "let me..."
  self   her right hand comes to her chest: "I", "me", "my"
  shrug  shoulders up, arms open: "maybe", "not sure", "I guess"

Spacing: at most one gesture start every MIN_GAP_S, so she punctuates
rather than flails. Energy: her feeling sets the size -- big and quick when
excited, small and close when shy or sad -- scaled by its intensity.

The plan is built once per line from the performance's word timings
(performance.NikkiPerformance) and evaluated each tick against the time
the listener has heard (ui_avatar_3d.py), so gestures stay on the words
even when the voice starts late. When she is cut off, playback stops and
evaluate() isn't called: the scene eases her arms back down.

Pure: no Qt, no clock of its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MIN_GAP_S = 1.5  # between gesture starts
MIN_LINE_S = 0.8  # shorter lines (an "okay") get no gesture
LEAD_S = 0.12  # a gesture starts a touch before its word, as people do

# kind -> (duration s, {property: degrees at full amplitude}); "side" picks
# L/R for one-handed kinds.
SHAPES: dict[str, tuple[float, dict[str, float]]] = {
    "beat": (0.55, {"gestureFwd": 12.0, "gestureLift": 40.0}),
    "open": (0.95, {"gestureOpen": 14.0, "gestureLiftL": 35.0, "gestureLiftR": 35.0,
                    "gestureFwdL": 10.0, "gestureFwdR": 10.0}),
    "self": (0.9, {"gestureFwdR": 22.0, "gestureInR": 6.0, "gestureLiftR": 85.0}),
    "shrug": (0.85, {"gestureShrug": 12.0, "gestureOpen": 12.0, "gestureLiftL": 30.0, "gestureLiftR": 30.0}),
}
PROPS = ("gestureFwdL", "gestureFwdR", "gestureLiftL", "gestureLiftR",
         "gestureInL", "gestureInR", "gestureOpen", "gestureShrug")

# Her feeling -> how big her gestures are.
ENERGY: dict[str, float] = {
    "excited": 1.3, "playful": 1.15, "silly": 1.15, "happy": 1.0, "proud": 1.0,
    "surprised": 1.1, "shocked": 1.1, "curious": 0.9, "grateful": 0.85, "empathetic": 0.75,
    "content": 0.8, "neutral": 0.8, "thoughtful": 0.7, "confused": 0.8, "grumpy": 0.7,
    "nervous": 0.55, "sad": 0.5, "sleepy": 0.4,
}

_SELF = {"i", "i'm", "im", "me", "my", "myself", "i've", "i'll", "i'd", "mine"}
_UNSURE = re.compile(r"\b(maybe|perhaps|not sure|i guess|i think|probably|might be|who knows|hard to say)\b")
_EXPLAIN = re.compile(r"\b(because|let me|here's|here is|the thing is|so basically|for example|you see|how about|what if)\b")
_EMPHASIS = {"really", "very", "so", "totally", "love", "amazing", "great", "never", "always",
             "all", "every", "best", "huge", "definitely", "absolutely", "important"}


@dataclass(frozen=True)
class Gesture:
    start_s: float
    kind: str
    side: str  # "L" / "R" / "" (both)
    amplitude: float  # 0-1.5

    @property
    def end_s(self) -> float:
        return self.start_s + SHAPES[self.kind][0]


def _clean(word: str) -> str:
    return re.sub(r"[^a-z']", "", word.lower())


def plan(words, duration_s: float, mood: str | None = None, intensity: float | None = None) -> list[Gesture]:
    """Gestures for one line. `words` are performance.WordTiming-like
    objects (word, start_s, end_s)."""
    if duration_s < MIN_LINE_S or not words:
        return []
    level = 0.5 if intensity is None else min(max(float(intensity), 0.0), 1.0)
    energy = ENERGY.get((mood or "").lower(), 0.8) * (0.6 + 0.4 * level)
    text = " ".join(w.word for w in words).lower()
    unsure = _UNSURE.search(text)
    explain = _EXPLAIN.search(text)
    # where an "open" goes: at the explaining phrase, or a question's start
    explain_offset = explain.start() if explain else (0 if text.rstrip().endswith("?") else None)
    # map a character offset in `text` to the word index it falls in
    starts, pos = [], 0
    for w in words:
        starts.append(pos)
        pos += len(w.word) + 1

    def word_at(offset: int) -> int:
        return max(i for i, s in enumerate(starts) if s <= offset)

    candidates: list[tuple[float, int, str, str]] = []  # (time, priority, kind, side)
    if unsure:
        candidates.append((words[word_at(unsure.start())].start_s, 0, "shrug", ""))
    if explain_offset is not None:
        candidates.append((words[word_at(explain_offset)].start_s, 1, "open", ""))
    self_done = False
    phrase_start = True
    for i, w in enumerate(words):
        token = _clean(w.word)
        if token in _SELF and not self_done:
            candidates.append((w.start_s, 1, "self", "R"))
            self_done = True
        elif phrase_start or token in _EMPHASIS or (len(token) >= 7 and i > 0):
            candidates.append((w.start_s, 2 if phrase_start or token in _EMPHASIS else 3, "beat", ""))
        phrase_start = bool(re.search(r"[,.;:!?]$", w.word))

    out: list[Gesture] = []
    hand = "R"
    for t, _prio, kind, side in sorted(candidates, key=lambda c: (c[1], c[0])):
        t = max(0.0, t - LEAD_S)
        if t + SHAPES[kind][0] > duration_s + 0.3:
            continue  # would still be moving after she stops talking
        if any(abs(t - g.start_s) < MIN_GAP_S for g in out):
            continue
        if kind == "beat":
            side, hand = hand, ("L" if hand == "R" else "R")
        out.append(Gesture(round(t, 3), kind, side, round(min(energy, 1.5), 3)))
    return sorted(out, key=lambda g: g.start_s)


def _envelope(phase: float) -> float:
    """0 -> 1 -> 0 over a gesture: a quick rise (30%), a hold, an eased fall."""
    if phase <= 0.0 or phase >= 1.0:
        return 0.0
    if phase < 0.3:
        x = phase / 0.3
        return 1 - (1 - x) ** 2
    if phase < 0.55:
        return 1.0
    x = (phase - 0.55) / 0.45
    return 1 - x * x * (3 - 2 * x)


def evaluate(gestures: list[Gesture], t: float) -> dict[str, float]:
    """Scene properties at time `t` (seconds into the line as heard)."""
    out = dict.fromkeys(PROPS, 0.0)
    for g in gestures:
        dur, shape = SHAPES[g.kind]
        level = _envelope((t - g.start_s) / dur) * g.amplitude
        if level <= 0.0:
            continue
        for prop, deg in shape.items():
            name = prop + g.side if prop in ("gestureFwd", "gestureLift") else prop
            out[name] += deg * level
    return {k: round(v, 1) for k, v in out.items()}

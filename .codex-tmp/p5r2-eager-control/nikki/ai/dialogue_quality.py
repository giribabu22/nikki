"""Communication Quality & Anti-Repetition Intelligence (Phase 11 & Advanced Dialogue System).

This module provides the `CommunicationQualityEvaluator` engine (and backward-compatible
`DialogueHistory` wrapper) to eliminate repetitive patterns in Nikki's speech across turns:

1. Sentence Opener Tracking:
   Detects recurring verbal tics and openers ("Oh", "Well", "Hey", "Sure thing",
   "Awesome", "I understand", etc.) and flags or auto-strips them when overused.

2. Closing Sentence & Boilerplate Assistance Offer Detection:
   Detects and strips repetitive boilerplate sign-offs ("Let me know if you need anything!",
   "Hope this helps!", "How about you?", "What do you think?").

3. N-gram & Vocabulary Repetition Scoring:
   Tracks word frequencies, bigrams, and trigrams across recent assistant turns to compute
   a comprehensive repetition penalty score (0.0 to 1.0).

4. Dynamic Prompt Guidance:
   Generates targeted anti-repetition guidance strings ready to inject into the LLM system
   prompt, specifying forbidden openers and banned boilerplate phrases.

5. Candidate Evaluation & Auto-Refinement:
   `evaluate_and_refine(candidate_text)` analyzes candidate responses and can automatically
   strip repetitive leading tics and redundant trailing boilerplate while ensuring grammatical
   integrity.

6. Backward Compatibility:
   Maintains `DialogueHistory`, `pick_fresh()`, and `callback_line()` exactly as existing
   modules and tests require.
"""
from __future__ import annotations

import random
import re
import threading
import time
from dataclasses import dataclass, field

_DEFAULT_WINDOW_S = 1800.0
_DEFAULT_HISTORY_TURNS = 20
_REPETITION_THRESHOLD = 0.35

MULTI_WORD_OPENERS: tuple[str, ...] = (
    "sure thing",
    "sure enough",
    "of course",
    "i understand",
    "i see",
    "you know",
    "by the way",
    "to be honest",
    "honestly speaking",
    "in fact",
    "no problem",
    "no worries",
    "sounds good",
    "as you know",
    "as always",
    "here's the thing",
    "look here",
    "good to know",
    "that's right",
    "great question",
    "fair enough",
)

SINGLE_WORD_OPENERS: frozenset[str] = frozenset({
    "oh", "ooh", "well", "hey", "hi", "hello", "sure", "awesome", "great",
    "cool", "definitely", "absolutely", "certainly", "look", "listen",
    "so", "alright", "right", "actually", "honestly", "anyway", "anyways",
    "yeah", "yes", "yep", "hmm", "mm", "okay", "ok", "whoa", "nice",
    "ah", "aha", "arre", "haan", "yaar", "acha", "basically", "literally",
})

_HARD_BOILERPLATE_CLOSER_PATTERNS: tuple[re.Pattern, ...] = (
    re.compile(
        r"\b(?:let me know|feel free to ask|reach out) (?:if|when) "
        r"(?:you (?:need|have)|there(?:'s| is))\b.*[.!?]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:let me know if|if you need) (?:anything|any help|more details|more info)\b.*[.!?]*$",
        re.IGNORECASE,
    ),
    re.compile(r"\bhope (?:this|that) helps\b.*[.!?]*$", re.IGNORECASE),
    re.compile(
        r"\b(?:is there )?anything else (?:i can|to) (?:help|assist|do)\b.*[.!?]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bi(?:'m| am) (?:always )?(?:right )?here (?:if|whenever) you need\b.*[.!?]*$",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:always )?happy to (?:help|assist)(?: you)?\b.*[.!?]*$", re.IGNORECASE),
    re.compile(r"\bjust (?:let me know|say the word|give me a shout)\b.*[.!?]*$", re.IGNORECASE),
)

_QUESTION_CLOSER_PATTERNS: tuple[re.Pattern, ...] = (
    re.compile(r"\b(?:how about you|what about you|how about yourself)\b[?]*$", re.IGNORECASE),
    re.compile(r"\b(?:what do you think|what are your thoughts|any thoughts)\b[?]*$", re.IGNORECASE),
    re.compile(r"\bhow(?:'s| is) your day(?: going| been)?\b[?]*$", re.IGNORECASE),
)

BOILERPLATE_CLOSER_PATTERNS: tuple[re.Pattern, ...] = _HARD_BOILERPLATE_CLOSER_PATTERNS + _QUESTION_CLOSER_PATTERNS

_ABBREVIATIONS = frozenset({"mr", "mrs", "ms", "dr", "st", "vs", "e.g", "i.e", "approx", "etc"})
_STAGE_DIRECTION_RE = re.compile(r"\*[^*\n]{1,60}\*")
_GAP_PREFIX_RE = re.compile(r"^\[[^\]]*\]\s*")
_STOPWORDS = frozenset(
    "the and for you your are was were with that this have has had not but what when where who how why "
    "can could would should will just like about from they them their there then than its it's i'm i've "
    "don't did does into out get got really very some any all much more been our yeah okay nikki said say "
    "to of in on at a an is it".split()
)

_CALLBACK_TEMPLATES = {
    "likes": "Speaking of which, I remember you like {value}.",
    "dislikes": "I still remember you're not a fan of {value}.",
    "works_with": "How's {value} going, by the way?",
    "prefers": "Still team {value}, right?",
    "note": "You mentioned {value} once -- still true?",
}


def _clean_text(text: str) -> str:
    """Strip stage directions and bracket markers for text analysis."""
    cleaned = _GAP_PREFIX_RE.sub("", text)
    cleaned = _STAGE_DIRECTION_RE.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _split_sentences(text: str) -> list[str]:
    """Split into natural sentences while respecting abbreviations."""
    raw = _clean_text(text)
    if not raw:
        return []
    parts = re.split(r'([.!?]+(?:\s+|$))', raw)
    sentences = []
    current = ""
    for part in parts:
        if not part:
            continue
        current += part
        if re.search(r'[.!?]+(?:\s+|$)', part):
            s_clean = current.strip()
            words = s_clean.split()
            last_word = words[-1].rstrip(".!?").lower() if words else ""
            if last_word in _ABBREVIATIONS:
                continue
            if s_clean:
                sentences.append(s_clean)
            current = ""
    if current.strip():
        sentences.append(current.strip())
    return sentences or [raw]


def _extract_opener(sentence: str) -> str | None:
    """Extract an opener phrase (multi-word or single-word) from a sentence."""
    clean = _clean_text(sentence).lower()
    clean = clean.lstrip("\"'“”‘’`([{ ")
    if not clean:
        return None

    for opener in sorted(MULTI_WORD_OPENERS, key=len, reverse=True):
        if clean.startswith(opener):
            end_idx = len(opener)
            if end_idx == len(clean) or not clean[end_idx].isalnum():
                return opener.title()

    words = re.findall(r"[a-z']+", clean)
    if words and words[0] in SINGLE_WORD_OPENERS:
        return words[0].title()

    return None


def _is_boilerplate_closer(sentence: str) -> bool:
    """Return True if sentence matches recognized boilerplate closers."""
    clean = _clean_text(sentence).strip()
    if not clean:
        return False
    return any(pat.search(clean) for pat in BOILERPLATE_CLOSER_PATTERNS)


def _is_hard_boilerplate_closer(sentence: str) -> bool:
    """Return True for customer-service/assistance tropes that should always be stripped."""
    clean = _clean_text(sentence).strip()
    if not clean:
        return False
    return any(pat.search(clean) for pat in _HARD_BOILERPLATE_CLOSER_PATTERNS)


def _extract_tokens(text: str) -> list[str]:
    """Tokenize words, ignoring punctuation."""
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) >= 2]


def _extract_ngrams(tokens: list[str], n: int) -> set[tuple[str, ...]]:
    """Extract distinct n-grams of length n from tokens."""
    if len(tokens) < n:
        return set()
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


@dataclass(frozen=True)
class TurnRecord:
    text: str
    role: str
    timestamp: float
    opener: str | None
    closer: str | None
    tokens: tuple[str, ...]
    bigrams: frozenset[tuple[str, str]]
    trigrams: frozenset[tuple[str, str, str]]


@dataclass
class EvaluationResult:
    score: float
    is_repetitive: bool
    issues: list[str] = field(default_factory=list)
    repeated_openers: list[str] = field(default_factory=list)
    repeated_closers: list[str] = field(default_factory=list)
    overlapping_ngrams: list[str] = field(default_factory=list)
    refined_text: str = ""


class CommunicationQualityEvaluator:
    """Comprehensive communication quality evaluator and anti-repetition engine."""

    def __init__(
        self,
        window_turns: int = _DEFAULT_HISTORY_TURNS,
        window_s: float = _DEFAULT_WINDOW_S,
        repetition_threshold: float = _REPETITION_THRESHOLD,
    ) -> None:
        self.window_turns = window_turns
        self.window_s = window_s
        self.repetition_threshold = repetition_threshold
        self._lock = threading.Lock()
        self._history: list[TurnRecord] = []
        self._said_at: dict[str, float] = {}
        self._seeded_from_conv = False

    def seed_from_conversation(self, conv, max_turns: int = 12) -> None:
        """Seed recent user and assistant turns from ConversationContext once."""
        if conv is None:
            return
        with self._lock:
            if self._seeded_from_conv or self._history:
                return
            self._seeded_from_conv = True
            raw_turns = getattr(conv, "turns", None)
            if raw_turns is None:
                raw_turns = getattr(conv, "_turns", None)
            turns = list(raw_turns or [])[-max_turns:]
        for turn in turns:
            role = getattr(turn, "role", None)
            text = getattr(turn, "text", None)
            ts = getattr(turn, "ts", None)
            if role in ("user", "assistant") and text:
                self.record(text, role=role, now=ts if isinstance(ts, (int, float)) else None)

    def record(self, line: str, role: str = "assistant", now: float | None = None) -> None:
        """Record a line into quality history."""
        if not line or not line.strip():
            return
        t = now if now is not None else time.time()
        text = line.strip()

        with self._lock:
            self._said_at[text] = t

            sentences = _split_sentences(text)
            opener = _extract_opener(sentences[0]) if sentences else None
            closer = sentences[-1] if (sentences and _is_boilerplate_closer(sentences[-1])) else None
            tokens = tuple(_extract_tokens(text))
            bigrams = frozenset(_extract_ngrams(list(tokens), 2))
            trigrams = frozenset(_extract_ngrams(list(tokens), 3))

            self._history.append(
                TurnRecord(
                    text=text,
                    role=role,
                    timestamp=t,
                    opener=opener,
                    closer=closer,
                    tokens=tokens,
                    bigrams=bigrams,
                    trigrams=trigrams,
                )
            )
            if len(self._history) > self.window_turns * 3:
                self._history = self._history[-self.window_turns * 2:]

    def clear(self) -> None:
        """Clear all history."""
        with self._lock:
            self._history.clear()
            self._said_at.clear()

    def _recent_assistant_turns(self, window_turns: int | None = None, now: float | None = None) -> list[TurnRecord]:
        """Return assistant turns within the active window."""
        limit = window_turns or self.window_turns
        cutoff = (now if now is not None else time.time()) - self.window_s
        with self._lock:
            turns = [t for t in self._history if t.role == "assistant" and t.timestamp >= cutoff]
            return turns[-limit:]

    def get_recent_openers(self, window_turns: int = 6, now: float | None = None) -> list[str]:
        """List openers from recent assistant turns (in order of appearance)."""
        turns = self._recent_assistant_turns(window_turns, now)
        return [t.opener for t in turns if t.opener]

    def get_repeated_openers(self, min_count: int = 2, window_turns: int = 6, now: float | None = None) -> list[str]:
        """Openers that have appeared min_count or more times in recent assistant turns."""
        openers = self.get_recent_openers(window_turns, now)
        counts: dict[str, int] = {}
        for op in openers:
            counts[op] = counts.get(op, 0) + 1
        return sorted([op for op, cnt in counts.items() if cnt >= min_count])

    def get_recent_closers(self, window_turns: int = 6, now: float | None = None) -> list[str]:
        """List boilerplate closers from recent assistant turns."""
        turns = self._recent_assistant_turns(window_turns, now)
        return [t.closer for t in turns if t.closer]

    def get_recent_ngrams(self, n: int = 2, window_turns: int = 6, now: float | None = None) -> set[tuple[str, ...]]:
        """Set of distinct n-grams across recent assistant turns."""
        turns = self._recent_assistant_turns(window_turns, now)
        res: set[tuple[str, ...]] = set()
        for t in turns:
            res.update(t.bigrams if n == 2 else t.trigrams)
        return res

    def evaluate(self, candidate_text: str, now: float | None = None) -> EvaluationResult:
        """Evaluate a candidate text for repetition against recent history."""
        cleaned = candidate_text.strip()
        if not cleaned:
            return EvaluationResult(score=0.0, is_repetitive=False, refined_text="")

        if self.recently_said(cleaned, self.window_s, now):
            return EvaluationResult(
                score=1.0,
                is_repetitive=True,
                issues=["exact_duplicate"],
                refined_text=cleaned,
            )

        turns = self._recent_assistant_turns(window_turns=self.window_turns, now=now)
        if not turns:
            return EvaluationResult(score=0.0, is_repetitive=False, refined_text=cleaned)

        sentences = _split_sentences(cleaned)
        candidate_opener = _extract_opener(sentences[0]) if sentences else None
        candidate_closer = sentences[-1] if (sentences and _is_boilerplate_closer(sentences[-1])) else None
        candidate_tokens = _extract_tokens(cleaned)
        candidate_bigrams = _extract_ngrams(candidate_tokens, 2)
        candidate_trigrams = _extract_ngrams(candidate_tokens, 3)

        score = 0.0
        issues = []
        rep_openers = []
        rep_closers = []
        overlapping_ngrams_list = []

        if candidate_opener:
            recent_openers = [t.opener for t in turns if t.opener]
            opener_count = recent_openers.count(candidate_opener)
            if opener_count >= 2:
                score += 0.35
                issues.append("repeated_opener")
                rep_openers.append(candidate_opener)
            elif opener_count == 1:
                score += 0.15

        if candidate_closer:
            recent_closers = [t.closer for t in turns if t.closer]
            closer_count = sum(
                1
                for c in recent_closers
                if c and (c.lower() in candidate_closer.lower() or candidate_closer.lower() in c.lower())
            )
            if closer_count >= 1:
                score += 0.35
                issues.append("repeated_closer")
                rep_closers.append(candidate_closer)
            elif _is_hard_boilerplate_closer(candidate_closer):
                score += 0.25
                issues.append("boilerplate_closer")
                rep_closers.append(candidate_closer)

        recent_bigrams = set().union(*(t.bigrams for t in turns))
        recent_trigrams = set().union(*(t.trigrams for t in turns))

        overlap_bigrams = candidate_bigrams & recent_bigrams
        overlap_trigrams = candidate_trigrams & recent_trigrams

        content_overlap_trigrams = [
            tg for tg in overlap_trigrams if not all(w in _STOPWORDS for w in tg)
        ]
        if candidate_trigrams and content_overlap_trigrams:
            ratio = len(content_overlap_trigrams) / len(candidate_trigrams)
            score += min(0.35, ratio * 0.5)
            issues.append("shared_trigrams")
            overlapping_ngrams_list.extend(" ".join(tg) for tg in content_overlap_trigrams[:3])
        elif candidate_bigrams and overlap_bigrams:
            content_overlap_bigrams = [
                bg for bg in overlap_bigrams if not all(w in _STOPWORDS for w in bg)
            ]
            if content_overlap_bigrams:
                ratio = len(content_overlap_bigrams) / len(candidate_bigrams)
                score += min(0.25, ratio * 0.35)
                overlapping_ngrams_list.extend(" ".join(bg) for bg in content_overlap_bigrams[:3])

        final_score = min(1.0, max(0.0, round(score, 3)))
        is_rep = final_score >= self.repetition_threshold

        return EvaluationResult(
            score=final_score,
            is_repetitive=is_rep,
            issues=issues,
            repeated_openers=rep_openers,
            repeated_closers=rep_closers,
            overlapping_ngrams=overlapping_ngrams_list,
            refined_text=cleaned,
        )

    @staticmethod
    def strip_opener(sentence: str, opener: str) -> str | None:
        """Strip `opener` from `sentence`; returns remaining capitalized text or None."""
        first_clean = _clean_text(sentence)
        pattern = re.compile(r"^[\"']?" + re.escape(opener) + r"[,:;!\s]*", re.IGNORECASE)
        m = pattern.match(first_clean)
        if not m:
            return sentence
        remainder = first_clean[m.end():].strip()
        if remainder:
            return remainder[0].upper() + remainder[1:]
        return None

    def evaluate_and_refine(
        self, candidate_text: str, auto_strip: bool = True, now: float | None = None
    ) -> tuple[str, EvaluationResult]:
        """Detect and eliminate repetitive openers and boilerplate closers."""
        eval_res = self.evaluate(candidate_text, now=now)
        if not auto_strip or not candidate_text.strip():
            eval_res.refined_text = candidate_text
            return candidate_text, eval_res

        sentences = _split_sentences(candidate_text)
        if not sentences:
            return candidate_text, eval_res

        modified = False

        if eval_res.repeated_openers and sentences:
            stripped = self.strip_opener(sentences[0], eval_res.repeated_openers[0])
            if stripped is None:
                if len(sentences) > 1:
                    sentences.pop(0)
                    modified = True
            elif stripped != sentences[0]:
                sentences[0] = stripped
                modified = True

        if eval_res.repeated_closers and len(sentences) > 1:
            last_sent = sentences[-1]
            if _is_boilerplate_closer(last_sent):
                sentences.pop()
                modified = True

        refined = " ".join(sentences).strip()
        if not refined:
            refined = candidate_text

        if modified:
            new_eval = self.evaluate(refined, now=now)
            new_eval.refined_text = refined
            return refined, new_eval

        eval_res.refined_text = candidate_text
        return candidate_text, eval_res

    def build_prompt_guidance(self, window_turns: int = 5, now: float | None = None) -> str:
        """Generate targeted anti-repetition guidance string for LLM system prompt."""
        rep_openers = self.get_repeated_openers(min_count=2, window_turns=window_turns, now=now)
        recent_closers = self.get_recent_closers(window_turns=window_turns, now=now)

        parts: list[str] = []
        if rep_openers:
            quoted = ", ".join(f"'{op}'" for op in rep_openers[:4])
            parts.append(
                f"You have frequently started recent replies with {quoted}. "
                "Do NOT open your response with any of these words; "
                "start directly with your answer or an alternate structure."
            )

        if recent_closers:
            parts.append(
                "Do NOT end with repetitive boilerplate sign-offs or assistance offers "
                "(e.g. 'Let me know if you need anything!', 'Hope this helps!', 'What do you think?'). "
                "End your thought naturally and decisively."
            )

        turns = self._recent_assistant_turns(window_turns=window_turns, now=now)
        ngram_counts: dict[tuple[str, ...], int] = {}
        for t in turns:
            for ng in t.trigrams:
                if not all(w in _STOPWORDS for w in ng):
                    ngram_counts[ng] = ngram_counts.get(ng, 0) + 1
            for ng in t.bigrams:
                if not all(w in _STOPWORDS for w in ng):
                    ngram_counts[ng] = ngram_counts.get(ng, 0) + 1
        repeated_ngrams = [
            " ".join(ng)
            for ng, cnt in sorted(ngram_counts.items(), key=lambda kv: (-len(kv[0]), -kv[1], kv[0]))
            if cnt >= 2
        ][:4]
        if repeated_ngrams:
            quoted_ng = ", ".join(f"'{ng}'" for ng in repeated_ngrams)
            parts.append(f"Avoid reusing repeated phrasing like {quoted_ng}.")

        if not parts:
            openers = self.get_recent_openers(window_turns=3, now=now)
            if openers:
                quoted = ", ".join(f"'{op}'" for op in set(openers[:3]))
                parts.append(f"Vary how you start; avoid opening with {quoted}.")

        return " ".join(parts)

    def recently_said(self, line: str, window_s: float = _DEFAULT_WINDOW_S, now: float | None = None) -> bool:
        """Check if `line` was spoken within `window_s`."""
        t = now if now is not None else time.time()
        with self._lock:
            last = self._said_at.get(line)
        return last is not None and (t - last) < window_s

    def pick_fresh(
        self,
        pool: list[str],
        window_s: float = _DEFAULT_WINDOW_S,
        now: float | None = None,
        rng: random.Random | None = None,
    ) -> str:
        """Pick a fresh line from pool avoiding recently spoken lines."""
        rng = rng or random
        fresh = [line for line in pool if not self.recently_said(line, window_s, now)]
        chosen = rng.choice(fresh) if fresh else rng.choice(pool)
        self.record(chosen, now=now)
        return chosen


DialogueHistory = CommunicationQualityEvaluator


def callback_line(facts: list[dict], rng: random.Random | None = None) -> str | None:
    """A personal callback line built from one of semantic_memory.py's
    facts, or None when there aren't any yet -- never invents content."""
    if not facts:
        return None
    rng = rng or random
    fact = rng.choice(facts)
    template = _CALLBACK_TEMPLATES.get(fact.get("predicate", ""), _CALLBACK_TEMPLATES["note"])
    value = fact.get("value")
    if not value:
        return None
    return template.format(value=value)

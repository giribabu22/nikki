"""What Nikki can do, for the language models, read from the intent registry
and the verified phrases in nikki/core/intent_examples.py so a new ability is
known to the models as soon as it is registered.

summary() is the short overview the conversation model gets, relevant() the
abilities that fit one message, skill_tool() the router's use_skill tool over
those, and describe() one ability in a line for the tool-choice check.

Fitting is by meaning when the local sentence model (nikki/mind/embed_model.py,
MiniLM on the CPU) is cached: the message, nudged by the previous user turn, is
compared with each ability's description and example. Without it, shared words
decide, as before."""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Optional

_WORD_RE = re.compile(r"[a-z0-9]+")
_TOP_K = 8
_PER_CATEGORY = 3
SEMANTIC_OFFER = 0.30
SEMANTIC_SURE = 0.45
_CONTEXT_WEIGHT = 0.3
NOTE_START = " What you can do on this PC, by area:"
NOTE_END = " Only claim abilities listed here."
_vectors: tuple[int, "object"] | None = None
_warming = False
_lock = threading.Lock()
_cache: tuple[int, list["Ability"]] = (-1, [])


@dataclass(frozen=True)
class Ability:
    name: str
    category: str
    description: str
    example: str
    risk: str
    examples: tuple = ()

    def line(self) -> str:
        said = f" (say: '{self.example}')" if self.example else ""
        return f"{self.name}: {self.description.rstrip('.')}{said}"


def _not_abilities() -> frozenset[str]:
    try:
        from nikki.automation import commands

        return frozenset(commands._CHAT_INTENTS) | frozenset(commands._ANSWER_INTENTS)
    except Exception:
        return frozenset()


def abilities() -> list[Ability]:
    global _cache
    from nikki.core.intent_examples import EXAMPLES
    from nikki.core.intents import REGISTRY

    intents = getattr(REGISTRY, "_intents", {})
    with _lock:
        if _cache[0] == len(intents):
            return _cache[1]
    skip = _not_abilities()
    found = []
    for name, intent in sorted(intents.items()):
        if name in skip:
            continue
        examples = EXAMPLES.get(name) or []
        description = " ".join(str(intent.description or name.replace("_", " ").lower()).split())
        risk = getattr(getattr(intent, "risk", None), "name", "LOW")
        found.append(Ability(name, str(intent.category or "General"), description, examples[0] if examples else "", risk,
                             tuple(examples)))
    with _lock:
        _cache = (len(intents), found)
    return found


_vocabulary: tuple[int, frozenset] | None = None


def vocabulary() -> frozenset[str]:
    """The words people use to ask for Nikki's abilities (from their tested
    phrases), for choosing between a recognizer's guesses."""
    global _vocabulary
    found = abilities()
    if _vocabulary is not None and _vocabulary[0] == len(found):
        return _vocabulary[1]
    words = frozenset(w for a in found for text in (a.description, *a.examples) for w in _words(text))
    _vocabulary = (len(found), words)
    return words


def get(name: str) -> Optional[Ability]:
    wanted = (name or "").strip().upper()
    return next((a for a in abilities() if a.name == wanted), None)


def describe(name: str) -> str:
    found = get(name)
    return found.description if found else ""


def summary(per_category: int = _PER_CATEGORY) -> str:
    """Each area Nikki covers with a few ways to ask, so the conversation
    model can say truthfully what she can and cannot do."""
    groups: dict[str, list[str]] = {}
    for ability in abilities():
        if ability.example and len(groups.setdefault(ability.category, [])) < per_category:
            groups[ability.category].append(ability.example)
    parts = [f"{category} ('{', '.join(examples)}')" for category, examples in sorted(groups.items()) if examples]
    return "; ".join(parts)


def _stop_words() -> frozenset[str]:
    from nikki.ai import topic

    return topic._STOP


def _words(text: str) -> set[str]:
    stop = _stop_words()
    return {w for w in _WORD_RE.findall((text or "").lower()) if len(w) > 1 and w not in stop}


def _ability_texts(ability: Ability) -> list[str]:
    return [ability.description, *ability.examples] if ability.examples else [ability.description]


def _build_vectors() -> None:
    global _vectors, _warming
    try:
        from nikki.mind import embed_model

        if embed_model._mode() == "off" or not embed_model.install():
            return
        import numpy as np

        found = abilities()
        rows, owner = [], []
        for index, ability in enumerate(found):
            for text in _ability_texts(ability):
                rows.append(embed_model.embed_text(text))
                owner.append(index)
        with _lock:
            _vectors = (len(found), (np.vstack(rows), np.asarray(owner)))
    except Exception:
        pass
    finally:
        _warming = False


def warm(block: bool = False) -> None:
    """Load the sentence model and embed every ability, off the reply path."""
    global _warming
    with _lock:
        if _vectors is not None or _warming:
            return
        _warming = True
    if block:
        _build_vectors()
    else:
        threading.Thread(target=_build_vectors, name="nikki-abilities-embed", daemon=True).start()


def semantic_ready() -> bool:
    return _vectors is not None and _vectors[0] == len(abilities())


def _query_vector(text: str, context: str = ""):
    import numpy as np

    from nikki.mind import embed_model

    vec = embed_model.embed_text(text)
    if context and context.strip().lower() != text.strip().lower():
        vec = vec + _CONTEXT_WEIGHT * embed_model.embed_text(context)
        vec = vec / max(float(np.linalg.norm(vec)), 1e-9)
    return vec


def scored(text: str, context: str = "") -> list[tuple[float, Ability]]:
    """Every ability with how well it fits the message by meaning, best
    first; empty when the sentence model isn't loaded yet."""
    if not semantic_ready() or not (text or "").strip():
        warm()
        return []
    import numpy as np

    found = abilities()
    matrix, owner = _vectors[1]
    best = np.full(len(found), -1.0)
    np.maximum.at(best, owner, matrix @ _query_vector(text, context))
    return sorted(zip((float(s) for s in best), found), key=lambda pair: (-pair[0], pair[1].name))


def confidence(text: str, name: str, context: str = "") -> Optional[float]:
    """How well ability `name` fits the message by meaning, None when that
    can't be measured."""
    for score, ability in scored(text, context):
        if ability.name == name:
            return score
    return None


def relevant(text: str, k: int = _TOP_K, context: str = "") -> list[Ability]:
    """The abilities that fit the message, best first: by meaning above
    SEMANTIC_OFFER when the sentence model is loaded, else by the words they
    share with it; none when nothing fits."""
    ranked = scored(text, context)
    if not ranked:
        return _lexical(text, k)
    picked = [ability for score, ability in ranked[:k] if score >= SEMANTIC_OFFER]
    for ability in _lexical(text, k):
        if len(picked) >= k:
            break
        if ability not in picked:
            picked.append(ability)
    return picked


def _lexical(text: str, k: int) -> list[Ability]:
    said = _words(text)
    if not said:
        return []
    scored = []
    for ability in abilities():
        score = 2 * len(said & _words(ability.example)) + 2 * len(said & _words(ability.name.replace("_", " ")))
        score += len(said & _words(ability.description)) + len(said & _words(ability.category))
        if score:
            scored.append((score, ability))
    scored.sort(key=lambda pair: (-pair[0], pair[1].name))
    return [ability for _score, ability in scored[:k]]


def skill_tool(text: str, k: int = _TOP_K, context: str = "") -> Optional[dict]:
    """The router's use_skill tool, offering the abilities that fit this
    message, or None when none do."""
    found = relevant(text, k, context)
    if not found:
        return None
    listed = "\n".join(f"- {ability.line()}" for ability in found)
    return {
        "type": "function",
        "function": {
            "name": "use_skill",
            "description": (
                "Use one of these other Nikki abilities when the user asks for it and no other tool fits:\n"
                f"{listed}"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "skill": {"type": "string", "enum": [ability.name for ability in found],
                              "description": "The ability's name"},
                    "command": {"type": "string",
                                "description": "The user's request, worded like the ability's example"},
                },
                "required": ["skill", "command"],
            },
        },
    }


def chat_note(text: str) -> str:
    """What the conversation model is told about her abilities: the overview,
    plus the ones that fit this message when there are any."""
    note = f"{NOTE_START} {summary()}."
    fitting = relevant(text, 4)
    if fitting:
        note += " Abilities that fit this message: " + "; ".join(a.line() for a in fitting) + "."
    return note + NOTE_END


def lite_note(text: str) -> str:
    """The same for a tiny model: the areas by name and at most two fitting
    abilities in plain words."""
    areas = sorted({a.category for a in abilities()})
    note = f" You can help on this PC with: {', '.join(areas).lower()}."
    fitting = relevant(text, 2)
    if fitting:
        note += " For this message you could: " + "; ".join(a.description.rstrip(".").lower() for a in fitting) + "."
    return note + " Only claim these."


def lighten(system: str, text: str) -> str:
    """`system` with the full abilities note swapped for the lite one."""
    start = system.find(NOTE_START)
    end = system.find(NOTE_END, start) if start >= 0 else -1
    if start < 0 or end < 0:
        return system
    return system[:start] + lite_note(text) + system[end + len(NOTE_END):]

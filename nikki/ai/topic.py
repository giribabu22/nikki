from __future__ import annotations

import re
from collections import Counter

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#.\-']*")
_CUE_RE = re.compile(
    r"\b(?:about|on|regarding|history of|story of|explain|learn|research)\s+(?:the\s+|how\s+)?([A-Za-z][\w+#.\-]*)",
    re.IGNORECASE,
)
_STOP = frozenset("""
a an the and or but if so to of in on at by for from with about into over under up down out off as is are was were be
been being am do does did doing done have has had having i me my mine we us our you your yours he him his she her they
them their it its this that these those there here what which who whom whose when where why how all any some no not
yes yeah yep okay ok hey hi hello please thanks thank just like really actually very also too then than now right
well oh um uh hmm can could would should will shall may might must let lets let's want wanna need tell say said
saying ask asking asked know think mean see look go going get got make made give take come talk talking chat
something anything everything nothing thing things stuff way kind sort lot bit one ones more most much many
story stories history complete whole full start started starting begin began work works working worked
architecture today tomorrow time nikki please maybe sure good great nice cool fine
""".split())


def _words(text: str) -> list[str]:
    return [w.strip(".'-") for w in _WORD_RE.findall(text or "") if w.strip(".'-")]


def _is_name_like(word: str) -> bool:
    return word.isupper() and len(word) >= 2 or word[:1].isupper() and not word.isupper()


def current(user_texts: list[str]) -> str:
    texts = [t for t in (user_texts or []) if t and t.strip()]
    if not texts:
        return ""
    counts: Counter[str] = Counter()
    spelled: dict[str, str] = {}
    last_seen: dict[str, int] = {}
    for idx, text in enumerate(texts):
        seen_here: set[str] = set()
        for pos, word in enumerate(_words(text)):
            low = word.lower()
            if low in _STOP or len(low) < 2 or low in seen_here:
                continue
            seen_here.add(low)
            counts[low] += 1
            last_seen[low] = idx
            if _is_name_like(word) and (pos > 0 or word.isupper()):
                spelled[low] = word
            else:
                spelled.setdefault(low, word)
    repeated = [w for w, c in counts.items() if c >= 2]
    if repeated:
        best = max(repeated, key=lambda w: (counts[w], _is_name_like(spelled[w]), last_seen[w]))
        return spelled[best]
    for text in reversed(texts):
        for found in _CUE_RE.finditer(text):
            word = found.group(1).strip(".'-")
            if word.lower() not in _STOP and _is_name_like(word):
                return word
    return ""

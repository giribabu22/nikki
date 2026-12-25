from __future__ import annotations

import ast
import hashlib
import json
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
BENCH_DIR = FIXTURES / "conversation_benchmark"
UNSEEN = BENCH_DIR / "unseen_v1.jsonl"
FROZEN_MANIFEST = BENCH_DIR / "FROZEN.json"

CATEGORIES = (
    "natural", "context", "follow_up", "incomplete", "ambiguous", "indian_english", "stt_errors",
    "correction", "interruption", "topic_switch", "emotional", "chat_vs_action", "desktop", "multi_turn",
    "recovery",
)
SPLITS = ("dev", "locked")
NON_ACTION = frozenset({"chat", "clarify"})
TURN_KEYS = frozenset({"u", "expect", "args_any", "reply_any", "judge", "steps"})

_WORD_RE = re.compile(r"[a-z0-9']+")


def normalize(text: str) -> str:
    return " ".join(_WORD_RE.findall(str(text).lower()))


def tokens(text: str) -> frozenset[str]:
    return frozenset(_WORD_RE.findall(str(text).lower()))


def load_dialogues(path: Path = UNSEEN) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def expected_set(expect: Any) -> frozenset[str]:
    if isinstance(expect, str):
        return frozenset({expect})
    return frozenset(expect)


def validate(dialogues: list[dict]) -> list[str]:
    problems = []
    ids = set()
    template_split: dict[str, str] = {}
    for d in dialogues:
        did = d.get("id")
        if not did or did in ids:
            problems.append(f"missing or duplicate id: {did!r}")
        ids.add(did)
        if d.get("category") not in CATEGORIES:
            problems.append(f"{did}: unknown category {d.get('category')!r}")
        if d.get("split") not in SPLITS:
            problems.append(f"{did}: unknown split {d.get('split')!r}")
        template = d.get("template")
        if not template:
            problems.append(f"{did}: missing template")
        elif template_split.setdefault(template, d.get("split")) != d.get("split"):
            problems.append(f"{did}: template {template} appears in more than one split")
        turns = d.get("turns") or []
        if not turns:
            problems.append(f"{did}: no turns")
        for i, t in enumerate(turns):
            unknown = set(t) - TURN_KEYS
            if unknown:
                problems.append(f"{did}[{i}]: unknown keys {sorted(unknown)}")
            if not str(t.get("u") or "").strip():
                problems.append(f"{did}[{i}]: empty utterance")
            exp = t.get("expect")
            if not exp or not (isinstance(exp, str) or isinstance(exp, list)):
                problems.append(f"{did}[{i}]: bad expect {exp!r}")
            if isinstance(exp, str) and exp not in NON_ACTION:
                problems.append(f"{did}[{i}]: string expect must be chat or clarify")
    return problems


def intent_name(entry: str) -> str:
    return entry.split(":", 1)[0].strip()


@dataclass
class TurnResult:
    dialogue: str
    category: str
    split: str
    index: int
    said: str
    expect: list[str]
    acted: list[str] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    chat_intents: list[str] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)
    router: str = ""
    check: Any = None
    args_text: str = ""
    brain: list[str] = field(default_factory=list)
    decision_s: float | None = None
    first_reply_s: float | None = None
    turn_s: float = 0.0
    error: str = ""
    route_ok: bool = False
    args_ok: bool | None = None
    steps_ok: bool | None = None
    reply_ok: bool | None = None
    judge_ok: bool | None = None
    relevance: int | None = None
    false_action: bool = False
    asked_on_chat: bool = False


def _reply_text(replies: Iterable[str]) -> str:
    return " ".join(replies).lower()


def score_turn(r: TurnResult, turn: dict) -> TurnResult:
    exp = expected_set(turn["expect"])
    acted = [intent_name(a) for a in r.acted]
    asked = [intent_name(a) for a in r.asked]
    got = set(acted) | set(asked) | set(r.chat_intents)
    reply = _reply_text(r.replies)
    ok = False
    if "chat" in exp and not acted and not asked:
        ok = True
    if "clarify" in exp and not acted and (asked or "?" in reply):
        ok = True
    wanted_intents = exp - NON_ACTION
    if wanted_intents and got & wanted_intents:
        ok = True
    r.route_ok = ok
    if wanted_intents and turn.get("args_any"):
        hay = f"{r.args_text} {r.router}".lower()
        r.args_ok = bool(got & wanted_intents) and any(a.lower() in hay for a in turn["args_any"])
    if turn.get("steps"):
        want = [set(s) for s in turn["steps"]]
        seq = acted + [a for a in asked if a not in acted]
        r.steps_ok = len(seq) >= len(want) and all(seq[i] in w for i, w in enumerate(want))
    if turn.get("reply_any") and not acted:
        r.reply_ok = any(k.lower() in reply for k in turn["reply_any"])
    elif turn.get("reply_any"):
        r.reply_ok = False
    pure_non_action = exp <= NON_ACTION
    r.false_action = pure_non_action and bool(acted)
    r.asked_on_chat = pure_non_action and "clarify" not in exp and bool(asked) and not acted
    return r


def decision_class(exp: frozenset[str]) -> str | None:
    if exp <= NON_ACTION:
        return "chat"
    if not (exp & NON_ACTION):
        return "action"
    return None


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * q))]


def _rate(flags: list[bool]) -> dict:
    n = len(flags)
    ok = sum(1 for f in flags if f)
    return {"ok": ok, "n": n, "pct": round(100 * ok / n, 1) if n else None}


CONTEXT_CATEGORIES = frozenset({"context", "multi_turn"})
CORRECTION_CATEGORIES = frozenset({"correction", "recovery"})


def summarize(results: list[TurnResult], turns: dict[tuple[str, int], dict]) -> dict:
    out: dict[str, Any] = {}
    action_turns = [r for r in results if expected_set(turns[(r.dialogue, r.index)]["expect"]) - NON_ACTION
                    and not expected_set(turns[(r.dialogue, r.index)]["expect"]) & {"chat"}]
    out["intent_accuracy"] = _rate([r.route_ok for r in action_turns])
    non_action = [r for r in results if expected_set(turns[(r.dialogue, r.index)]["expect"]) <= NON_ACTION]
    fa = sum(r.false_action for r in non_action)
    out["false_actions"] = {"count": fa, "n": len(non_action),
                            "pct": round(100 * fa / len(non_action), 1) if non_action else None,
                            "asked_on_chat": sum(r.asked_on_chat for r in non_action)}
    cls = []
    for r in results:
        want = decision_class(expected_set(turns[(r.dialogue, r.index)]["expect"]))
        if want is None:
            continue
        got = "action" if (r.acted or r.asked) else "chat"
        cls.append(got == want)
    out["chat_vs_action"] = _rate(cls)
    out["ability_selection"] = _rate([bool(r.route_ok and r.args_ok) for r in results if r.args_ok is not None])
    out["multi_step"] = _rate([bool(r.steps_ok) for r in results if r.steps_ok is not None])

    def content(rs: list[TurnResult]) -> dict:
        flags = []
        for r in rs:
            checks = [c for c in (r.reply_ok, r.judge_ok) if c is not None]
            if checks:
                flags.append(r.route_ok and all(checks))
        return _rate(flags)

    later = [r for r in results if r.index > 0]
    out["context_retention"] = content([r for r in later if r.category in CONTEXT_CATEGORIES])
    out["follow_up"] = _rate([r.route_ok and r.reply_ok is not False and r.judge_ok is not False and
                              r.args_ok is not False for r in later if r.category == "follow_up"])
    out["topic_switch"] = _rate([r.route_ok and r.reply_ok is not False and r.judge_ok is not False and
                                 r.args_ok is not False for r in later if r.category == "topic_switch"])
    out["correction"] = _rate([r.route_ok and r.reply_ok is not False and r.judge_ok is not False and
                               r.args_ok is not False for r in later if r.category in CORRECTION_CATEGORIES])
    out["clarification"] = _rate([r.route_ok for r in results
                                  if "clarify" in expected_set(turns[(r.dialogue, r.index)]["expect"])])
    judged = [r.judge_ok for r in results if r.judge_ok is not None]
    rel = [r.relevance for r in results if r.relevance is not None]
    out["relevance"] = {"judge_yes": _rate(judged), "mean_1_5": round(statistics.mean(rel), 2) if rel else None,
                        "n_scored": len(rel), "low_1_2": sum(1 for v in rel if v <= 2)}
    dec = [r.decision_s for r in results if r.decision_s]
    first = [r.first_reply_s for r in results if r.first_reply_s is not None]
    whole = [r.turn_s for r in results if r.turn_s]
    out["latency_s"] = {
        "router_decision": {"median": _pct(dec, 0.5), "p90": _pct(dec, 0.9), "n": len(dec)},
        "first_reply_text": {"median": _pct(first, 0.5), "p90": _pct(first, 0.9), "n": len(first)},
        "whole_turn": {"median": _pct(whole, 0.5), "p90": _pct(whole, 0.9), "n": len(whole)},
    }
    by_cat: dict[str, list[bool]] = defaultdict(list)
    by_split: dict[str, list[bool]] = defaultdict(list)
    for r in results:
        full = r.route_ok and r.args_ok is not False and r.reply_ok is not False and r.judge_ok is not False \
            and r.steps_ok is not False
        by_cat[r.category].append(full)
        by_split[r.split].append(full)
    out["by_category"] = {c: _rate(v) for c, v in sorted(by_cat.items())}
    out["by_split"] = {s: _rate(v) for s, v in sorted(by_split.items())}
    out["turns"] = len(results)
    out["errors"] = sum(1 for r in results if r.error)
    brains: dict[str, int] = defaultdict(int)
    for r in results:
        for b in r.brain:
            brains[b] += 1
    out["brains"] = dict(brains)
    return out


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strings_in_python(path: Path, name: str | None = None) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    nodes: Iterable[ast.AST] = ast.walk(tree)
    if name:
        nodes = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                    nodes.extend(ast.walk(node))
    for node in nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append(node.value)
    return found


def frozen_corpus() -> dict[str, list[str]]:
    corpus: dict[str, list[str]] = {}
    for name in ("ai_routing_cases.jsonl", "routing_cases.jsonl"):
        path = FIXTURES / name
        if path.exists():
            corpus[name] = [json.loads(l)["text"] for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    live = ROOT / "scripts" / "conversation_live_check.py"
    if live.exists():
        corpus["conversation_live_check.py"] = (_strings_in_python(live, "CONVERSATIONS")
                                                + _strings_in_python(live, "ABILITY_CASES"))
    examples = ROOT / "nikki" / "core" / "intent_examples.py"
    if examples.exists():
        corpus["intent_examples.py"] = _strings_in_python(examples)
    router = ROOT / "nikki" / "ai" / "request_router.py"
    if router.exists():
        prompt = " ".join(_strings_in_python(router, "SYSTEM_PROMPT"))
        corpus["request_router.SYSTEM_PROMPT"] = re.findall(r"'([^']{6,})'", prompt)
    return corpus


def test_corpus() -> list[str]:
    strings = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        try:
            strings.extend(s for s in _strings_in_python(path) if 6 <= len(s) <= 160)
        except (SyntaxError, UnicodeDecodeError):
            continue
    return strings


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def leakage(dialogues: list[dict], corpus: dict[str, list[str]], threshold: float = 0.8,
            min_tokens: int = 3) -> list[dict]:
    index: dict[str, set[int]] = defaultdict(set)
    entries: list[tuple[str, str, frozenset[str]]] = []
    for source, strings in corpus.items():
        for s in strings:
            toks = tokens(s)
            if not toks:
                continue
            entries.append((source, s, toks))
            for t in toks:
                index[t].add(len(entries) - 1)
    hits = []
    for d in dialogues:
        for i, t in enumerate(d["turns"]):
            toks = tokens(t["u"])
            if len(toks) < min_tokens:
                continue
            norm = normalize(t["u"])
            candidates: set[int] = set()
            for tok in toks:
                candidates |= index.get(tok, set())
            best = None
            for c in candidates:
                source, s, other = entries[c]
                score = 1.0 if normalize(s) == norm else jaccard(toks, other)
                if score >= threshold and (best is None or score > best["score"]):
                    best = {"dialogue": d["id"], "turn": i, "text": t["u"], "source": source, "match": s,
                            "score": round(score, 2)}
            if best:
                hits.append(best)
    return hits

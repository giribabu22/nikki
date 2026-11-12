"""Check a real day of Nikki's behaviour, and replay it through today's code.

Every behaviour bug fixed on 2026-11-12 was found by reading the session
journal (data/journal/<date>.jsonl) by hand: "Oh, python!" (her own window),
"you stepped away" for a two-second lock, the same code reply copied a week
later, "I didn't hear anything" after a third of the taps. This does that
reading automatically, in two parts:

- audit(): what she actually did that day -- repeated lines, raw process
  names spoken, lock flicker, face-check failures, unheard taps, activity
  churn, replies copied from earlier days, pretend actions.
- replay(): the same recorded inputs (app switches, screen locks, what the
  user said) fed through today's decision code, so a fix can be checked
  against the day that showed the problem, and a regression shows up.

Pure over a list of journal entries (dicts with ts/kind/summary/data);
scripts/replay_day.py is the command-line front end.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

PROBLEM = "problem"
NOTE = "note"

_REPEAT_LIMIT = 4  # the same line this often in one day is a habit, not a remark
_LOCK_FLICKER_S = 30.0
_UNHEARD_RATIO = 0.25
_GOAL_CHANGES_PER_HOUR = 15
_COPY_MIN_CHARS = 40
_RAW_NAME_RE = re.compile(r"^(?:Oh, (?P<a>[a-z][\w.]*)!|Working in (?P<b>[a-z][\w.]*) now\?)$")
_PRETEND_RE = re.compile(r"\b(?:You played|I played|Here's the code|I see (?:rock|paper|scissors)\b.*\bYou won)", re.I)


@dataclass
class Finding:
    check: str
    severity: str
    message: str
    examples: list[str] = field(default_factory=list)


def load_day(path: Path) -> list[dict]:
    entries = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and "ts" in entry:
            entries.append(entry)
    return sorted(entries, key=lambda e: e["ts"])


def _said(entries) -> list[dict]:
    return [e for e in entries if e.get("kind") == "nikki_said"]


def _user(entries) -> list[dict]:
    return [e for e in entries if e.get("kind") == "user_said"]


_REPLY_WINDOW_S = 90.0


def _replies(entries) -> list[str]:
    """Her lines that answered the user (spoken within _REPLY_WINDOW_S of
    something they said): the model's words, unlike fixed lines such as the
    startup greeting, which repeat by design."""
    out, last_user = [], None
    for e in entries:
        if e.get("kind") == "user_said":
            last_user = e["ts"]
        elif e.get("kind") == "nikki_said" and last_user is not None and e["ts"] - last_user <= _REPLY_WINDOW_S:
            out.append(e["summary"])
    return out


def _locks(entries) -> list[tuple[float, bool]]:
    return [
        (e["ts"], bool(e["data"].get("locked")))
        for e in entries
        if e.get("kind") == "segment" and e.get("data", {}).get("event") == "session_locked"
    ]


def _short_lock_pairs(locks: list[tuple[float, bool]], limit_s: float) -> list[float]:
    """Durations of locks that were undone within limit_s."""
    out = []
    for (t0, locked), (t1, unlocked) in zip(locks, locks[1:]):
        if locked and not unlocked and t1 - t0 < limit_s:
            out.append(t1 - t0)
    return out


# -- audit: what she did ---------------------------------------------------------


def audit(entries: list[dict], earlier_replies: set[str] | None = None) -> list[Finding]:
    from nikki.ai import context as context_module

    said = _said(entries)
    user = _user(entries)
    texts = [e["summary"] for e in said]
    findings: list[Finding] = []

    repeated = [(line, n) for line, n in Counter(texts).most_common() if n >= _REPEAT_LIMIT]
    if repeated:
        findings.append(Finding("repeated_lines", PROBLEM, f"{len(repeated)} line(s) said {_REPEAT_LIMIT}+ times",
                                [f"{n}x {line}" for line, n in repeated[:5]]))

    raw = []
    for line in texts:
        m = _RAW_NAME_RE.match(line)
        name = m and (m.group("a") or m.group("b"))
        if name and context_module.display_name(name) is None:
            raw.append(line)
    if raw:
        findings.append(Finding("raw_app_names", PROBLEM, f"{len(raw)} remark(s) spoke a raw process name",
                                sorted(set(raw))[:5]))

    flicker = _short_lock_pairs(_locks(entries), _LOCK_FLICKER_S)
    if len(flicker) >= 2:
        findings.append(Finding("lock_flicker", PROBLEM, f"{len(flicker)} lock(s) undone within {_LOCK_FLICKER_S:.0f} s",
                                [f"{d:.1f} s" for d in flicker[:5]]))

    face_fails = sum(1 for t in texts if "recognize your face" in t or "can't see your face" in t)
    if face_fails >= 2:
        findings.append(Finding("face_check", PROBLEM, f"the face check failed {face_fails} times"))

    unheard = sum(1 for t in texts if t.startswith("I didn't hear anything"))
    attempts = unheard + len(user)
    if unheard >= 2 and attempts and unheard / attempts > _UNHEARD_RATIO:
        findings.append(Finding("unheard_taps", PROBLEM, f"{unheard} of {attempts} listens heard nothing"))

    goals = [e for e in entries if e.get("kind") == "goal"]
    if len(goals) >= 2:
        hours = max((goals[-1]["ts"] - goals[0]["ts"]) / 3600.0, 1.0)
        rate = len(goals) / hours
        if rate > _GOAL_CHANGES_PER_HOUR:
            findings.append(Finding("activity_churn", PROBLEM, f"{rate:.0f} activity changes per hour"))

    if earlier_replies:
        copied = sorted({t for t in _replies(entries) if len(t) >= _COPY_MIN_CHARS and t in earlier_replies})
        if copied:
            findings.append(Finding("copied_replies", PROBLEM, f"{len(copied)} line(s) repeated word for word from an earlier day",
                                    copied[:3]))

    pretend = [t for t in texts if _PRETEND_RE.search(t)]
    if pretend:
        findings.append(Finding("pretend_actions", PROBLEM, f"{len(pretend)} line(s) acted out something she didn't do",
                                pretend[:3]))

    unprompted = sum(1 for e in said if (e.get("data") or {}).get("priority") in ("ambient", "reacting"))
    findings.append(Finding("balance", NOTE, f"{len(texts)} lines from her ({unprompted} unprompted), {len(user)} from you"))
    return findings


# -- replay: what today's code would do with the same inputs ---------------------


def replay(entries: list[dict]) -> list[Finding]:
    findings = [_replay_app_remarks(entries), _replay_locks(entries)]
    routes = _replay_user_lines(entries)
    if routes is not None:
        findings.append(routes)
    return [f for f in findings if f is not None]


def _replay_app_remarks(entries) -> Finding | None:
    """Every recorded app switch through today's remark gates, at full
    curiosity and a roll that always passes -- the most she could say."""
    from nikki.ai import character_brain, context as context_module
    from nikki.ui import ui_reactions

    switches = [
        (e["ts"], e["data"].get("app"))
        for e in entries
        if e.get("kind") == "context" and (e.get("data") or {}).get("event") == "app_focused"
    ]
    if not switches:
        return None
    seen: dict[str, float] = {}
    last_remark = float("-inf")
    remarks = []
    for ts, app in switches:
        recently = bool(app) and ts - seen.get(app, float("-inf")) < ui_reactions._APP_NOVELTY_S
        if app:
            seen[app] = ts
        signals = character_brain.BrainSignals(
            status="idle", dragging=False, focus_mode="normal", app=app, affection_level="friend",
            curiosity=100.0, last_reaction_at=last_remark, cooldown_s=ui_reactions._APP_REACTION_COOLDOWN_S,
            now=ts, roll=0.0, app_seen_recently=recently,
        )
        if character_brain.decide_app_focus(signals) is not None and context_module.reaction_for(app):
            last_remark = ts
            remarks.append(app)
    then = sum(
        1 for e in _said(entries)
        if (e.get("data") or {}).get("priority") == "ambient" and _looks_like_app_remark(e["summary"])
    )
    return Finding("app_remarks", NOTE, f"app remarks: {then} that day, at most {len(remarks)} with today's code "
                                        f"({len(switches)} switches)", sorted(set(a for a in remarks if a))[:6])


def _looks_like_app_remark(line: str) -> bool:
    from nikki.ai import context as context_module

    pool = {l for _kw, lines in context_module.APP_REACTIONS for l in lines} | set(context_module._CODING_LINES)
    pool |= {"Nice, that's some code!"}  # retired line, still in old journals
    return line in pool or bool(_RAW_NAME_RE.match(line))


def _replay_locks(entries) -> Finding | None:
    from nikki.companion import session_watch

    locks = _locks(entries)
    if not locks:
        return None
    then = sum(1 for _t, locked in locks if locked)
    short = _short_lock_pairs(locks, session_watch.LOCK_GRACE_S)
    return Finding("lock_reactions", NOTE, f"'stepped away' reactions: {then} that day, {then - len(short)} with today's code")


def _replay_user_lines(entries) -> Finding | None:
    """Where each thing the user said would go now: a command, the AI chat,
    or (when the AI can't be reached) her own small talk."""
    from datetime import datetime

    from nikki.ai import smalltalk
    from nikki.automation import commands
    from nikki.core.intents import REGISTRY

    user = _user(entries)
    if not user:
        return None
    rows = []
    for e in user:
        text = e["summary"]
        lowered = text.lower().strip()
        if commands._is_conversation(lowered):
            route = "chat"
        else:
            match = REGISTRY.match(lowered)
            route = match[0].name if match else "chat"
        casual = smalltalk.reply(text, datetime.fromtimestamp(e["ts"]).hour)
        fallback = f" / offline: {casual}" if casual and route == "chat" else ""
        rows.append(f"{text!r} -> {route}{fallback}")
    return Finding("user_lines", NOTE, f"{len(user)} things you said, routed by today's code", rows)


def earlier_replies(journal_dir: Path, before: str) -> set[str]:
    """Her long replies from every journal day before `before` (YYYY-MM-DD)."""
    out: set[str] = set()
    for path in sorted(Path(journal_dir).glob("*.jsonl")):
        if path.stem >= before:
            continue
        out.update(t for t in _replies(load_day(path)) if len(t) >= _COPY_MIN_CHARS)
    return out


def report(day: str, audited: list[Finding], replayed: list[Finding]) -> str:
    lines = [f"Nikki on {day}", "", "What she did:"]
    problems = [f for f in audited if f.severity == PROBLEM]
    if not problems:
        lines.append("  no problems found")
    for f in audited:
        mark = "!!" if f.severity == PROBLEM else "--"
        lines.append(f"  {mark} {f.message}")
        lines.extend(f"       {x}" for x in f.examples)
    lines += ["", "Replayed through today's code:"]
    for f in replayed:
        lines.append(f"  -- {f.message}")
        lines.extend(f"       {x}" for x in f.examples)
    return "\n".join(lines)

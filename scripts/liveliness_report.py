"""How alive does she look? (E0 of docs/NIKKI_EMBODIMENT_PLAN.md)

Joins one day's body log (data/body/, what her body played) with the
session journal (data/journal/, what she said and felt) and prints the
numbers the embodiment phases are judged by:

  vocabulary   actions that have no clip of their own (share one with others)
  variety      distinct actions / clips per awake hour
  idle share   share of awake time spent in the plain idle clip
  longest idle the longest unbroken idle stretch while awake
  talking body share of her spoken lines with any body movement
  feel->body   delay from a feeling changing to her body changing

    python scripts/liveliness_report.py              # today
    python scripts/liveliness_report.py 2026-11-19   # a given day
    python scripts/liveliness_report.py --static     # vocabulary only (no session needed)
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from nikki.avatar import avatar_3d, body_log  # noqa: E402
from nikki.core.config import DATA_DIR  # noqa: E402

ASLEEP_MODES = {"asleep"}
IDLE_CLIPS = {"idle", "Idle", "listen"}
FEEL_WINDOW_S = 10.0  # a body change later than this doesn't count as a response


def vocabulary(model: str) -> dict:
    """Pet actions whose clip is shared with other actions (no clip of
    their own) -- static, from avatar_3d._ACTIONS."""
    actions = avatar_3d._ACTIONS[model]
    by_clip: dict[str, list[str]] = defaultdict(list)
    for action, clip in actions.items():
        by_clip[clip].append(action)
    shared = {clip: sorted(a) for clip, a in by_clip.items() if len(a) > 1}
    n_shared = sum(len(a) for a in shared.values()) - len(shared)  # one per clip is its "owner"
    return {"actions": len(actions), "clips": len(by_clip), "aliased": n_shared, "shared": shared}


def _journal(day: date) -> list[dict]:
    path = DATA_DIR / "journal" / f"{day.isoformat()}.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def session_metrics(body: list[dict], journal: list[dict], end_ts: float | None = None) -> dict:
    """Numbers over one day's records. `body` entries are changes, so each
    lasts until the next one (the last until `end_ts`, default +1 s)."""
    if not body:
        return {}
    body = sorted(body, key=lambda e: e["ts"])
    end_ts = end_ts if end_ts is not None else body[-1]["ts"] + 1.0
    spans = []
    for i, e in enumerate(body):
        nxt = body[i + 1]["ts"] if i + 1 < len(body) else end_ts
        spans.append((e, e["ts"], max(0.0, nxt - e["ts"])))
    awake = [(e, t, d) for e, t, d in spans if e.get("mode") not in ASLEEP_MODES]
    awake_s = sum(d for _e, _t, d in awake)
    hours = max(awake_s / 3600.0, 1e-9)
    idle_s = sum(d for e, _t, d in awake if e.get("clip") in IDLE_CLIPS and not e.get("talking"))

    # longest stretch of consecutive idle spans while awake
    longest = run = 0.0
    for e, _t, d in awake:
        if e.get("clip") in IDLE_CLIPS:
            run += d
            longest = max(longest, run)
        else:
            run = 0.0

    # body changes = a different action or clip (not mood/talking flips)
    changes = [body[i]["ts"] for i in range(1, len(body))
               if (body[i]["action"], body[i]["clip"]) != (body[i - 1]["action"], body[i - 1]["clip"])]

    said = [j["ts"] for j in journal if j.get("kind") == "nikki_said"]
    # a line "has body" when her clip is something other than idle, or her
    # hands are gesturing (talk_gestures.py), at any point while it plays
    talk_spans = [(t, t + d, e) for e, t, d in spans if e.get("talking")]
    lines_with_body = 0
    for s in said:
        live = [e for t0, t1, e in talk_spans if t1 >= s - 0.5 and t0 <= s + 15.0]
        if any(e.get("clip") not in IDLE_CLIPS or e.get("gesturing") for e in live):
            lines_with_body += 1

    feels = [j["ts"] for j in journal if j.get("kind") == "feeling"]
    delays = []
    for f in feels:
        nxt = next((c for c in changes if c >= f), None)
        if nxt is not None and nxt - f <= FEEL_WINDOW_S:
            delays.append(nxt - f)

    return {
        "awake_min": round(awake_s / 60.0, 1),
        "distinct_actions_per_h": round(len({e["action"] for e, _t, _d in awake}) / hours, 1),
        "distinct_clips_per_h": round(len({e["clip"] for e, _t, _d in awake}) / hours, 1),
        "body_changes_per_h": round(len(changes) / hours, 1),
        "idle_share": round(idle_s / awake_s, 3) if awake_s else 0.0,
        "longest_idle_s": round(longest, 1),
        "lines": len(said),
        "lines_with_body_share": round(lines_with_body / len(said), 3) if said else None,
        "feelings": len(feels),
        "feel_to_body_responded": f"{len(delays)}/{len(feels)}",
        "feel_to_body_median_s": round(sorted(delays)[len(delays) // 2], 2) if delays else None,
        "top_clips_min": _clip_minutes(awake),
    }


def _clip_minutes(awake: list[tuple]) -> dict[str, float]:
    minutes: Counter = Counter()
    for e, _t, d in awake:
        minutes[e["clip"]] += d / 60.0
    return {c: round(m, 1) for c, m in minutes.most_common(6)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("day", nargs="?", default=date.today().isoformat())
    ap.add_argument("--model", default=avatar_3d.DEFAULT_MODEL)
    ap.add_argument("--static", action="store_true")
    args = ap.parse_args()

    v = vocabulary(args.model)
    print(f"== vocabulary ({args.model})")
    print(f"   {v['actions']} actions, {v['clips']} clips, {v['aliased']} actions borrow another's clip")
    for clip, acts in sorted(v["shared"].items(), key=lambda kv: -len(kv[1])):
        print(f"   {clip:12s} <- {', '.join(acts)}")
    if args.static:
        return 0

    day = date.fromisoformat(args.day)
    body = body_log.load(day)
    if not body:
        print(f"\n(no body log for {day}: run Nikki in 3D mode with this version to record one)")
        return 0
    m = session_metrics(body, _journal(day))
    print(f"\n== session {day}")
    for k, val in m.items():
        print(f"   {k:24s} {val}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

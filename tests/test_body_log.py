import importlib.util
import json
from datetime import date, datetime
from pathlib import Path

from nikki.avatar import body_log

_SPEC = importlib.util.spec_from_file_location(
    "liveliness_report", Path(__file__).resolve().parent.parent / "scripts" / "liveliness_report.py")
report = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(report)


def _tick(log, ts, action="idle", clip="idle", mood="content", talking=False, mode="present"):
    return log.tick(action=action, clip=clip, mood=mood, talking=talking, model="michelle", mode=mode, now=ts)


def test_writes_only_on_change(tmp_path):
    log = body_log.BodyLog(tmp_path)
    t = datetime(2026, 11, 19, 10, 0).timestamp()
    assert _tick(log, t)
    assert not _tick(log, t + 0.1)  # same state every tick: nothing written
    assert _tick(log, t + 1, action="wave", clip="wave")
    assert _tick(log, t + 2, talking=True)
    rows = body_log.load(date(2026, 11, 19), tmp_path)
    assert [r["action"] for r in rows] == ["idle", "wave", "idle"]
    assert set(rows[0]) == {"ts", "action", "clip", "mood", "talking", "mode", "model", "gesturing"}  # names only


def test_old_days_pruned_and_forget_all(tmp_path):
    (tmp_path / "2026-11-01.jsonl").write_text("{}\n", encoding="utf-8")
    log = body_log.BodyLog(tmp_path)
    _tick(log, datetime(2026, 11, 19, 10, 0).timestamp())
    assert not (tmp_path / "2026-11-01.jsonl").exists()
    assert log.forget_all() == 1
    assert list(tmp_path.glob("*.jsonl")) == []


def test_vocabulary_counts_shared_clips():
    v = report.vocabulary("michelle")
    assert v["actions"] > v["clips"]
    assert "ball" in v["shared"].get("happy", []) or "jump" in v["shared"].get("sim_jump", [])


def test_session_metrics():
    t0 = 1_000_000.0
    body = [
        {"ts": t0, "action": "idle", "clip": "idle", "mood": "content", "talking": False, "mode": "present"},
        {"ts": t0 + 60, "action": "idle", "clip": "idle", "mood": "happy", "talking": True, "mode": "conversing"},
        {"ts": t0 + 63, "action": "wave", "clip": "wave", "mood": "happy", "talking": True, "mode": "conversing"},
        {"ts": t0 + 65, "action": "idle", "clip": "idle", "mood": "happy", "talking": False, "mode": "present"},
        {"ts": t0 + 120, "action": "sit", "clip": "sit_sleep", "mood": "sleepy", "talking": False, "mode": "asleep"},
    ]
    journal = [
        {"ts": t0 + 60.2, "kind": "nikki_said"},  # waved during this line
        {"ts": t0 + 59.0, "kind": "feeling"},  # body changed 4 s later (wave)
        {"ts": t0 + 100.0, "kind": "nikki_said"},  # no talking span: no body
    ]
    m = report.session_metrics(body, journal, end_ts=t0 + 180)
    assert m["awake_min"] == 2.0  # the asleep span is excluded
    assert m["lines"] == 2 and m["lines_with_body_share"] == 0.5
    assert m["feel_to_body_responded"] == "1/1" and m["feel_to_body_median_s"] == 4.0
    assert m["longest_idle_s"] == 63.0  # idle (60 s) + idle while talking (3 s)
    assert 0 < m["idle_share"] < 1


def test_a_gestured_line_counts_as_moving():
    t0 = 2_000_000.0
    body = [
        {"ts": t0, "action": "idle", "clip": "idle", "talking": True, "mode": "conversing", "gesturing": False},
        {"ts": t0 + 1, "action": "idle", "clip": "idle", "talking": True, "mode": "conversing", "gesturing": True},
        {"ts": t0 + 2, "action": "idle", "clip": "idle", "talking": False, "mode": "conversing", "gesturing": False},
    ]
    m = report.session_metrics(body, [{"ts": t0 + 0.1, "kind": "nikki_said"}], end_ts=t0 + 10)
    assert m["lines_with_body_share"] == 1.0

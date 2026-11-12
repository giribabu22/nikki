"""Upgrade 6: checking a real day and replaying it through today's code.
The "bad day" below is modeled on the 2026-11-11/12 journals that showed
every behaviour bug fixed that day; the replay half is the regression
check that today's code no longer does those things."""
import json

from nikki.core import day_replay

T0 = 1_794_400_000.0


def _e(dt, kind, summary, **data):
    return {"ts": T0 + dt, "kind": kind, "summary": summary, "data": data}


def _say(dt, text, priority="ambient"):
    return _e(dt, "nikki_said", text, event="nikki_said", priority=priority)


def _focus(dt, app):
    return _e(dt, "context", f"focused {app}", event="app_focused", app=app)


def _lock(dt, locked):
    return _e(dt, "segment", "screen locked" if locked else "screen unlocked", event="session_locked", locked=locked)


def _bad_day():
    entries = []
    for i in range(6):  # bouncing VS Code <-> Nikki's own window, remarked on each time
        entries += [_focus(i * 70, "vs code"), _say(i * 70 + 1, "Coding time!"), _focus(i * 70 + 30, "python"),
                    _say(i * 70 + 31, "Oh, python!")]
    entries += [_lock(500, True), _lock(502, False), _lock(600, True), _lock(601, False)]
    entries += [_say(700, "I couldn't recognize your face.", None), _say(720, "I couldn't recognize your face.", None)]
    entries += [_say(800, "I didn't hear anything.", None), _say(900, "I didn't hear anything.", None)]
    entries += [_e(1000, "user_said", "nothing yaar I am feeling boring", event="user_said"),
                _say(1005, "Okay! Let's update sutradhara. Here's the code: js topicList.push(devops)", None)]
    entries += [_e(1100 + i * 60, "goal", "goal: X", event="goal_changed") for i in range(40)]
    return sorted(entries, key=lambda e: e["ts"])


def _checks(findings):
    return {f.check for f in findings if f.severity == day_replay.PROBLEM}


def test_the_bad_day_is_caught():
    earlier = {"Okay! Let's update sutradhara. Here's the code: js topicList.push(devops)"}
    found = _checks(day_replay.audit(_bad_day(), earlier))
    assert found == {
        "repeated_lines", "raw_app_names", "lock_flicker", "face_check", "unheard_taps",
        "activity_churn", "copied_replies", "pretend_actions",
    }


def test_a_quiet_good_day_has_no_problems():
    day = [
        _focus(0, "vs code"), _say(1, "Coding time!"),
        _e(60, "user_said", "what's the weather", event="user_said"), _say(62, "It's sunny, 28 degrees.", None),
        _lock(3000, True), _lock(4800, False),
    ]
    assert _checks(day_replay.audit(day, {"Something she said last week, long enough to count."})) == set()


def test_fixed_lines_repeating_across_days_are_not_copies():
    greeting = "Hi! I'm here -- tap me whenever you want to talk."
    day = [_say(0, greeting, None)]
    assert "copied_replies" not in _checks(day_replay.audit(day, {greeting}))


def test_replaying_the_bad_day_through_todays_code():
    replayed = {f.check: f for f in day_replay.replay(_bad_day())}
    # Her own window ("python") is never named, and VS Code once, not six times.
    assert "at most 1 with today's code" in replayed["app_remarks"].message
    # Two-second locks no longer read as leaving the desk.
    assert replayed["lock_reactions"].message.endswith("0 with today's code")
    # "I'm bored" goes to the chat, with her own answer if the AI is down.
    rows = replayed["user_lines"].examples
    assert rows[0].startswith("'nothing yaar I am feeling boring' -> chat / offline: Bored")


def test_load_day_and_report(tmp_path):
    path = tmp_path / "2026-11-12.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in _bad_day()) + "\nnot json\n", encoding="utf-8")
    entries = day_replay.load_day(path)
    assert len(entries) == len(_bad_day())
    text = day_replay.report("2026-11-12", day_replay.audit(entries), day_replay.replay(entries))
    assert "Nikki on 2026-11-12" in text and "!!" in text and "Replayed through today's code" in text


def test_earlier_replies_come_from_earlier_days_only(tmp_path):
    reply = "A long reply she gave to something the user said."
    for day in ("2026-11-10", "2026-11-12"):
        (tmp_path / f"{day}.jsonl").write_text("\n".join(json.dumps(e) for e in [
            _e(0, "user_said", "hi", event="user_said"), _say(5, reply, None),
        ]), encoding="utf-8")
    assert day_replay.earlier_replies(tmp_path, "2026-11-12") == {reply}
    assert day_replay.earlier_replies(tmp_path, "2026-11-10") == set()

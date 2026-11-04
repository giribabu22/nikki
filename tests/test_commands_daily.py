"""Tests for the daily-help voice commands added to commands.py: recurring
reminders, app-triggered reminders, snooze, brief me / recap my day, and
"took a break" -- routed through the real ReminderStore/Needs but with
tts/history/meetings/daily stubbed so nothing touches real files or speaks
out loud."""
from datetime import datetime, timedelta
from types import SimpleNamespace

from nikki.automation import commands
from nikki.companion import meetings
from nikki.core import guard
from nikki.interaction import tts
from nikki.perception import presence
from nikki.ai.needs import Needs
from nikki.ai.personality import Personality
from nikki.companion.reminders import ReminderStore


class _Recorder:
    def __init__(self):
        self.lines: list[str] = []

    def __call__(self, text, **kwargs):
        # kwargs carries the Performance Controller's mood/body/priority/
        # intensity on the emotive lines -- not what these tests assert on.
        self.lines.append(text)


def test_sanitize_project_name_replaces_spaces_with_underscores():
    assert commands._sanitize_project_name("my cool app") == "my_cool_app"


def test_sanitize_project_name_strips_path_traversal_segments():
    # Regression: a spoken/AI-derived name reaching PROJECTS_DIR
    # unsanitized was a path-traversal risk -- "../../Windows/Temp/x"
    # must collapse to a single safe path segment, never escape
    # PROJECTS_DIR when joined into a path.
    assert commands._sanitize_project_name("../../Windows/Temp/x") == "Windows_Temp_x"


def test_sanitize_project_name_strips_backslashes_too():
    assert commands._sanitize_project_name("..\\..\\evil") == "evil"


def test_sanitize_project_name_falls_back_to_a_generic_name_when_empty():
    assert commands._sanitize_project_name("..") == "project"
    assert commands._sanitize_project_name("   ") == "project"
    assert commands._sanitize_project_name("/") == "project"


def test_sanitize_project_name_result_never_contains_a_path_separator():
    for name in ("../../etc/passwd", "a/b\\c", "..", "normal name", ""):
        result = commands._sanitize_project_name(name)
        assert "/" not in result
        assert "\\" not in result
        assert ".." not in result.split("_")


def _state(tmp_path):
    return SimpleNamespace(
        muted=False,
        bus=None,
        reminders=ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json"),
        needs=Needs(path=tmp_path / "needs.json"),
        session=SimpleNamespace(reset_called=False, reset=lambda: None),
        affection=SimpleNamespace(unlocked_for=lambda tier: True, record=lambda event: None),
        personality=Personality(path=tmp_path / "personality.json", seed=1),
        focus_until=None,
        guard_mode=False,
    )


def _patch_common(monkeypatch, tmp_path):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = _Recorder()
    monkeypatch.setattr(tts, "say", said)
    monkeypatch.setattr(commands, "tts", tts)
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(guard, "GUARD_LOG_FILE", tmp_path / "guard_log.json")
    monkeypatch.setattr(commands.daily, "TALLY_FILE", tmp_path / "tally.json")
    return said


def test_recurring_reminder_command(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("remind me every day to check standup", None, state)
    assert any("standup" in line for line in said.lines)
    pending = state.reminders._load()
    assert pending[0]["repeat_seconds"] == timedelta(days=1).total_seconds()


def test_app_triggered_reminder_command(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("remind me when I open vs code to commit my changes", None, state)
    assert any("vs code" in line for line in said.lines)
    assert state.reminders.check_app_trigger("vs code") == ["commit my changes"]


def test_plain_reminder_still_works_after_new_branches(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("remind me in 10 minutes to stretch", None, state)
    assert any("stretch" in line for line in said.lines)
    assert len(state.reminders.pending()) == 1


def test_snooze_command(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    state.reminders.add("stretch", timedelta(minutes=-1))  # already due
    state.reminders.due()  # fire it so there's something to snooze
    commands.handle("snooze for 5 minutes", None, state)
    assert any("stretch" in line for line in said.lines)


def test_brief_me_command(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    monkeypatch.setattr(commands.daily, "HOME_LOCATION", "")
    monkeypatch.setattr(commands.daily.psutil, "sensors_battery", lambda: None)
    state = _state(tmp_path)
    commands.handle("brief me", None, state)
    assert any("morning" in line.lower() for line in said.lines)


def test_recap_my_day_command(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("recap my day", None, state)
    assert any("wrapping up" in line.lower() for line in said.lines)


def test_list_reminders_command_reports_pending(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    state.reminders.add("stretch", timedelta(minutes=10))
    commands.handle("what are my reminders", None, state)
    assert any("stretch" in line for line in said.lines)


def test_list_reminders_command_reports_none_pending(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("my reminders", None, state)
    assert any("don't have any reminders" in line for line in said.lines)


def test_cancel_reminder_command(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    state.reminders.add("stretch", timedelta(minutes=10))
    commands.handle("cancel my reminder about stretch", None, state)
    assert any("cancelled" in line.lower() for line in said.lines)
    assert state.reminders.pending() == []


def test_cancel_reminder_command_no_match(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("delete my reminder about nonexistent", None, state)
    assert any("couldn't find" in line.lower() for line in said.lines)


def test_reaction_time_threshold_scales_with_competitive_trait(monkeypatch, tmp_path):
    """Personality.competitive_threshold_factor() was a previously-reserved
    knob; this pins down that commands.py actually passes it through to
    games.reaction_time instead of always using the 3.0s default."""
    _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    captured = {}

    def fake_reaction_time(listen_fn, say_fn, threshold=3.0):
        captured["threshold"] = threshold
        return True

    monkeypatch.setattr(commands.games, "reaction_time", fake_reaction_time)
    commands.handle("reaction time", None, state)

    expected = 3.0 * state.personality.competitive_threshold_factor()
    assert captured["threshold"] == expected
    assert 1.5 <= captured["threshold"] <= 3.0


def test_target_shoot_window_scales_with_competitive_trait(monkeypatch, tmp_path):
    _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    captured = {}

    def fake_target_shoot_camera(watch_fn, say_fn, window=(0.4, 2.0)):
        captured["window"] = window
        return True

    # Quick Draw is camera-based now -- mocking target_shoot_camera (not the
    # old voice-based target_shoot) keeps this test off the real webcam.
    monkeypatch.setattr(commands.games, "target_shoot_camera", fake_target_shoot_camera)
    commands.handle("quick draw", None, state)

    expected_high = 2.0 * state.personality.competitive_threshold_factor()
    assert captured["window"] == (0.4, expected_high)
    assert 1.0 <= captured["window"][1] <= 2.0


def test_target_shoot_gated_below_close_friend(monkeypatch, tmp_path):
    _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    state.affection.unlocked_for = lambda tier: False
    called = []
    monkeypatch.setattr(commands.games, "target_shoot_camera", lambda *a, **k: called.append(True))
    commands.handle("target practice", None, state)
    assert called == []


def test_focus_mode_mutes_and_sets_expiry(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("focus mode for 30 minutes", None, state)
    assert state.muted is True
    assert state.focus_until is not None
    assert any("30 minutes" in line for line in said.lines)


def test_focus_mode_do_not_disturb_phrasing(monkeypatch, tmp_path):
    _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("do not disturb for 1 hour", None, state)
    assert state.muted is True
    assert state.focus_until is not None


def test_focus_mode_without_duration_asks_again(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("focus mode please", None, state)
    assert state.muted is False
    assert any("focus mode for 30 minutes" in line for line in said.lines)


def test_unmute_clears_pending_focus_expiry(monkeypatch, tmp_path):
    _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    state.muted = True
    state.focus_until = datetime.now() + timedelta(minutes=30)
    commands.handle("unmute", None, state)
    assert state.muted is False
    assert state.focus_until is None


def test_guard_mode_on_requires_presence_enabled(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    monkeypatch.setattr(presence, "enabled", lambda: False)
    state = _state(tmp_path)
    commands.handle("guard mode on", None, state)
    assert state.guard_mode is False
    assert any("NIKKI_PRESENCE_SCAN" in line for line in said.lines)


def test_guard_mode_on_when_presence_enabled(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    monkeypatch.setattr(presence, "enabled", lambda: True)
    state = _state(tmp_path)
    commands.handle("watch my desk", None, state)
    assert state.guard_mode is True
    assert any("Guard mode on" in line for line in said.lines)


def test_guard_mode_off(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    state.guard_mode = True
    commands.handle("stop guarding", None, state)
    assert state.guard_mode is False
    assert any("Guard mode off" in line for line in said.lines)


def test_guard_log_empty(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("guard log", None, state)
    assert any("No one's been spotted" in line for line in said.lines)


def test_guard_log_reports_alerts(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    guard.log_alert(datetime(2026, 8, 1, 9, 0, 0))
    guard.log_alert(datetime(2026, 8, 1, 10, 30, 0))
    state = _state(tmp_path)
    commands.handle("did anyone come by", None, state)
    assert any("2 alerts logged" in line for line in said.lines)


def test_log_water_command(monkeypatch, tmp_path):
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("I drank water", None, state)
    assert any("that's 1 time today" in line for line in said.lines)


def test_recurring_reminder_to_drink_water_is_not_stolen_by_water_log(monkeypatch, tmp_path):
    """Regression guard: "drink water" (present tense, inside a reminder
    phrase) must not be swallowed by the water-tally command, which only
    matches past-tense phrasing ("drank"/"had some") for exactly this
    reason."""
    said = _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    commands.handle("remind me every day to drink water", None, state)
    assert any("on repeat" in line for line in said.lines)
    assert state.reminders._load()[0]["what"] == "drink water"


def test_took_a_break_resets_session_and_boosts_needs(monkeypatch, tmp_path):
    _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    reset_calls = []
    state.session = SimpleNamespace(reset=lambda: reset_calls.append(True))
    state.needs._values["stress"] = 80.0
    commands.handle("I took a break", None, state)
    assert reset_calls == [True]
    assert state.needs.get("stress") < 80.0


def test_her_name_wakes_her_from_mute_as_the_mute_line_promises(monkeypatch, tmp_path):
    # Muting says "call my name to wake me" -- "hey nikki ..." must, not
    # only "unmute" / "wake up".
    _patch_common(monkeypatch, tmp_path)
    state = _state(tmp_path)
    state.muted = True
    commands.handle("hey nikki why are you not answering", None, state)
    assert state.muted is False
    # Speech recognition spells her name several ways.
    for name in ("nicki", "nicky", "niki"):
        state.muted = True
        commands.handle(f"{name} are you there", None, state)
        assert state.muted is False, name


def test_other_speech_while_muted_gets_one_reminder_then_quiet(monkeypatch, tmp_path):
    """Talked to while muted, she says once that she's on mute (silence read
    as ignoring you) -- then stays quiet, and nothing wakes or runs."""
    said = _patch_common(monkeypatch, tmp_path)
    monkeypatch.setattr(commands, "_last_muted_reminder", float("-inf"))
    state = _state(tmp_path)
    state.muted = True
    for text in ("what are you doing", "my code is unmuted now", "nickel prices"):
        commands.handle(text, None, state)
    assert state.muted is True
    assert said.lines == [commands._MUTED_REMINDER]

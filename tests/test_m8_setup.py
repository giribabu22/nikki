"""M8: first-run setup (.env editing, save_setup, the dialog), per-user
gesture tuning, and the chattiness report."""
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from nikki.ai import talk_report
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import JournalEntry
from nikki.automation import commands
from nikki.core.env_file import read_env, update_env
from nikki.perception import gesture_tuning, gestures
from nikki.perception.gesture_tuning import GestureTuning
from nikki.ui import ui_setup

ENV = """# Copy to .env and fill in.

# Your name.
NIKKI_OWNER_NAME=Boss

# Optional: projects folder.
NIKKI_PROJECTS_DIR=C:/work
NIKKI_LLM_API_KEY=sk-old
"""


# -- .env editing -------------------------------------------------------------------


def test_update_env_changes_only_the_named_keys(tmp_path):
    env = tmp_path / ".env"
    env.write_text(ENV, encoding="utf-8")
    update_env(env, {"NIKKI_OWNER_NAME": "Giri", "NIKKI_HOME_LOCATION": "Hyderabad"})
    text = env.read_text(encoding="utf-8")
    assert "# Your name.\nNIKKI_OWNER_NAME=Giri\n" in text  # in place, comment kept
    assert "NIKKI_PROJECTS_DIR=C:/work" in text and "NIKKI_LLM_API_KEY=sk-old" in text
    assert text.rstrip().endswith("NIKKI_HOME_LOCATION=Hyderabad")  # new key appended


def test_missing_env_starts_from_the_template(tmp_path):
    template = tmp_path / ".env.example"
    template.write_text(ENV, encoding="utf-8")
    update_env(tmp_path / ".env", {"NIKKI_OWNER_NAME": "Giri"}, template)
    assert read_env(tmp_path / ".env")["NIKKI_OWNER_NAME"] == "Giri"
    assert "# Copy to .env" in (tmp_path / ".env").read_text(encoding="utf-8")


# -- save_setup ---------------------------------------------------------------------


def _setup_state(tmp_path):
    return SimpleNamespace(semantic_memory=SemanticMemoryStore(path=tmp_path / "facts.json"))


def test_save_setup_writes_env_teaches_memory_and_marks_done(tmp_path):
    env, marker = tmp_path / ".env", tmp_path / "setup_done.json"
    env.write_text(ENV, encoding="utf-8")
    state = _setup_state(tmp_path)
    assert ui_setup.needs_setup(marker)
    line = ui_setup.save_setup(
        {"name": "Giri", "city": "Hyderabad", "api_key": "", "app_awareness": True, "presence_scan": False},
        state, env_path=env, marker=marker,
    )
    values = read_env(env)
    assert values["NIKKI_OWNER_NAME"] == "Giri" and values["NIKKI_HOME_LOCATION"] == "Hyderabad"
    assert values["NIKKI_LLM_API_KEY"] == "sk-old"  # blank keeps the existing key
    assert values["NIKKI_APP_AWARENESS"] == "true" and values["NIKKI_PRESENCE_SCAN"] == "false"
    assert values["NIKKI_PASSIVE_MEMORY"] == "false"  # learning from talk stays opt-in
    assert values["NIKKI_UI_AUTOMATION"] == "false"  # so does working inside apps
    assert values["NIKKI_ACTIVITY_INSIGHTS"] == "false"  # and the daily activity summary
    assert state.semantic_memory.facts_for("name") == ["Giri"]
    assert state.semantic_memory.facts_for("lives_in") == ["Hyderabad"]
    assert not ui_setup.needs_setup(marker)
    assert line.startswith("Thanks, Giri!")


def test_a_new_key_goes_to_the_encrypted_store_not_env(tmp_path, monkeypatch):
    stored = {}
    monkeypatch.setattr(ui_setup.keystore, "set_secret", lambda name, value, path=None: stored.update({name: value}) or True)
    env = tmp_path / ".env"
    env.write_text(ENV, encoding="utf-8")
    ui_setup.save_setup({"api_key": "sk-new"}, _setup_state(tmp_path), env_path=env, marker=tmp_path / "m.json")
    assert stored == {"NIKKI_LLM_API_KEY": "sk-new"}
    assert read_env(env)["NIKKI_LLM_API_KEY"] == ""  # the old plaintext key is gone too


def test_a_new_key_falls_back_to_env_when_encryption_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_setup.keystore, "set_secret", lambda *_a, **_k: False)
    env = tmp_path / ".env"
    env.write_text(ENV, encoding="utf-8")
    ui_setup.save_setup({"api_key": "sk-new"}, _setup_state(tmp_path), env_path=env, marker=tmp_path / "m.json")
    assert read_env(env)["NIKKI_LLM_API_KEY"] == "sk-new"


def test_prefill_reports_a_key_held_only_in_the_store():
    assert ui_setup.prefill({})["key_is_set"] is False
    assert ui_setup.prefill({}, key_in_store=True)["key_is_set"] is True


def test_form_prefill_never_shows_the_key(tmp_path):
    env = tmp_path / ".env"
    env.write_text(ENV + "NIKKI_HOME_LOCATION=Pune" + chr(10), encoding="utf-8")
    start = ui_setup.prefill(read_env(env))
    assert start == {"name": "", "city": "Pune", "key_is_set": True,  # the "Boss" default isn't a name
                     "app_awareness": False, "presence_scan": False, "learn_from_talk": False,
                     "activity_insights": False,
                     "work_inside_apps": False}


# -- gesture tuning -----------------------------------------------------------------


@pytest.mark.parametrize("text, change", [
    ("make the cursor faster", "faster"), ("the cursor is too fast", "slower"),
    ("the cursor is too jumpy", "steadier"), ("cursor is too sticky", "more_sensitive"),
    ("reset cursor settings", "reset"), ("what time is it", None),
])
def test_change_for(text, change):
    assert gesture_tuning.change_for(text) == change


def test_tuning_steps_clamp_and_persist(tmp_path):
    path = tmp_path / "tuning.json"
    t = GestureTuning(path)
    t.adjust("faster")
    assert t.speed_factor == pytest.approx(1.25)
    for _ in range(20):
        t.adjust("faster")
    assert t.speed_factor == gesture_tuning.SPEED_RANGE[1]
    assert "as far as it goes" in t.describe("faster")
    t.adjust("steadier")
    assert GestureTuning(path).speed_factor == gesture_tuning.SPEED_RANGE[1]  # saved
    t.adjust("reset")
    assert (GestureTuning(path).speed_factor, GestureTuning(path).deadzone_deg) == (1.0, gesture_tuning.GESTURE_DEADZONE_DEG)


def test_controller_tune_takes_effect_immediately(monkeypatch, tmp_path):
    monkeypatch.setattr(gestures, "_HEAD_MAX_SPEED", gestures._HEAD_MAX_SPEED)  # restored after the test
    monkeypatch.setattr(gestures, "_HEAD_DEADZONE_DEG", gestures._HEAD_DEADZONE_DEG)
    controller = gestures.GestureController(mouse=SimpleNamespace(move_by=lambda *a: None))
    controller._tuning = GestureTuning(tmp_path / "tuning.json")
    gestures.apply_tuning(controller._tuning.speed_factor, controller._tuning.deadzone_deg)
    before = gestures._HEAD_MAX_SPEED
    controller.tune("slower")
    assert gestures._HEAD_MAX_SPEED == pytest.approx(before / 1.25)
    controller.tune("steadier")
    assert gestures._HEAD_DEADZONE_DEG == pytest.approx(gesture_tuning.GESTURE_DEADZONE_DEG + 0.5)


def test_saying_cursor_faster_tunes_it(monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    asked = []
    state = SimpleNamespace(muted=False, bus=None, gestures=SimpleNamespace(
        running=True, tune=lambda change: asked.append(change) or "The cursor's now faster."))
    commands.handle("make the cursor faster", None, state)
    assert asked == ["faster"] and said == ["The cursor's now faster."]


# -- chattiness report --------------------------------------------------------------


def _e(kind, h, m=0, s=0):
    return JournalEntry(datetime(2026, 10, 30, h, m, s).timestamp(), kind, kind)


def test_day_stats_separates_replies_from_unprompted_lines():
    entries = [
        _e("user_said", 9), _e("nikki_said", 9, 0, 5),  # a reply
        _e("nikki_said", 9, 30),                       # unprompted
        _e("context", 11), _e("nikki_said", 11, 10),   # unprompted, another active hour
    ]
    assert talk_report.day_stats(entries) == {"unprompted": 2, "replies": 1, "active_hours": 2, "per_hour": 1.0}


def test_describe_report():
    today = date(2026, 10, 30)
    rows = [(date(2026, 10, 29), {"unprompted": 6, "replies": 3, "active_hours": 4, "per_hour": 1.5}),
            (today, {"unprompted": 2, "replies": 1, "active_hours": 2, "per_hour": 1.0})]
    text = talk_report.describe(rows, today=today)
    assert "Today I've spoken up on my own 2 times, about 1 an hour." in text
    assert "Over the last 2 days it's been about 1.3 an hour." in text
    assert "enough of a record" in talk_report.describe([])

"""P6.1: task fields on to-dos, spoken attributes, scoring."""
from datetime import date
from types import SimpleNamespace

from nikki.automation import commands
from nikki.companion.notes import NotesStore
from nikki.interaction import tts
from nikki.mind import tasks

FRI = date(2026, 11, 13)  # a Friday
THU = date(2026, 11, 12)


def test_parse_priority_estimate_and_due():
    text, attrs = tasks.parse_attributes("write the report, high priority, about an hour, by friday", THU)
    assert text == "write the report"
    assert attrs == {"priority": tasks.HIGH, "estimate_min": 60, "due": "2026-11-13"}


def test_parse_variants():
    assert tasks.parse_attributes("fix login for 45 minutes due tomorrow", THU) == (
        "fix login", {"estimate_min": 45, "due": "2026-11-13"})
    assert tasks.parse_attributes("clean desk low priority whenever", THU)[1] == {"priority": tasks.LOW}
    assert tasks.parse_attributes("deep work 2 hours", THU)[1] == {"estimate_min": 120}
    assert tasks.parse_attributes("call mom half an hour", THU) == ("call mom", {"estimate_min": 30})
    assert tasks.parse_attributes("ship it by 2026-12-01", THU)[1] == {"due": "2026-12-01"}


def test_plain_text_is_untouched():
    assert tasks.parse_attributes("buy milk", THU) == ("buy milk", {})
    assert tasks.parse_attributes("read the important chapter in an hours-long book", THU)[0].startswith("read the")


def test_due_weekday_means_the_next_one_not_today():
    assert tasks.parse_due("thursday", THU) == date(2026, 11, 19)
    assert tasks.parse_due("tomorrow", THU) == FRI


def test_store_keeps_fields_and_old_todos_still_load(tmp_path):
    store = NotesStore(tmp_path / "n.json")
    old = store.add_todo("plain old todo")
    new = store.add_todo("planned", priority=1, estimate_min=90, due="2026-11-13", junk="dropped")
    assert "priority" not in old and "junk" not in new
    t = tasks.Task.from_item(new)
    assert (t.priority, t.estimate_min, t.due) == (1, 90, FRI)
    plain = tasks.Task.from_item(old)
    assert (plain.priority, plain.estimate_min, plain.due) == (tasks.NORMAL, tasks.DEFAULT_ESTIMATE_MIN, None)
    store.update_todo(new["id"], carried_over=2, priority=None)
    again = tasks.Task.from_item(NotesStore(tmp_path / "n.json").list_items("todo")[1])
    assert again.carried_over == 2 and again.priority == tasks.NORMAL


def test_score_orders_overdue_high_slipped_and_goal_linked_first():
    def mk(**kw):
        return tasks.Task(id="x", text="t", **kw)

    assert tasks.score(mk(due=date(2026, 11, 10)), THU) > tasks.score(mk(due=THU), THU) > tasks.score(mk(due=FRI), THU)
    assert tasks.score(mk(priority=tasks.HIGH), THU) > tasks.score(mk(), THU) > tasks.score(mk(priority=tasks.LOW), THU)
    assert tasks.score(mk(carried_over=4), THU) == tasks.score(mk(carried_over=5), THU)  # capped
    assert tasks.score(mk(), THU, goal_linked=True) > tasks.score(mk(), THU)


def test_describe_reads_naturally():
    t = tasks.Task("x", "write the report", priority=1, estimate_min=60, due=FRI)
    assert tasks.describe(t, THU) == "write the report (high priority, 1 hour, due tomorrow)"


def test_voice_add_todo_stores_the_attributes(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    state = SimpleNamespace(muted=False, bus=None, notes=NotesStore(tmp_path / "n.json"))
    commands.handle("add write the report high priority about an hour to my to-do list", None, state)
    item = state.notes.pending_todos()[0]
    assert item["text"] == "write the report" and item["priority"] == 1 and item["estimate_min"] == 60
    assert "high priority" in said[-1]
    commands.handle("add buy milk to my to-do list", None, state)
    assert said[-1] == "Added to your to-do list: buy milk."

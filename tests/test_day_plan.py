"""P6.4: build_plan -- meetings fixed, breaks inserted, overflow named."""
from datetime import date, datetime, timedelta

from nikki.mind import day_plan, tasks
from nikki.mind.tasks import Task
from nikki.mind.work_prefs import WorkPrefs

DAY = date(2026, 11, 12)
PREFS = WorkPrefs(work_start=9.0, work_end=17.0, deep_block_min=90, break_every_min=90, break_min=10)


def at(h, m=0):
    return datetime(2026, 11, 12, h, m)


def T(id, text, minutes=30, priority=tasks.NORMAL, due=None, carried=0):
    return Task(id, text, priority=priority, estimate_min=minutes, due=due, carried_over=carried)


def titles(plan, kind="task"):
    return [b.title for b in plan.blocks if b.kind == kind]


def test_meetings_are_fixed_and_tasks_never_overlap_them():
    meetings = [{"name": "standup", "start": "10:00", "end": "10:30"}]
    plan = day_plan.build_plan(at(9), meetings, [T("a", "write report", 60), T("b", "review pr", 45)], PREFS)
    assert titles(plan, "meeting") == ["standup"]
    blocks = [b for b in plan.blocks]
    for first, second in zip(blocks, blocks[1:]):
        assert first.end <= second.start  # no overlaps anywhere
    standup = next(b for b in plan.blocks if b.kind == "meeting")
    assert (standup.start, standup.end) == (at(10), at(10, 30))
    assert plan.overflow == ()


def test_priority_and_due_decide_order():
    open_tasks = [
        T("low", "tidy desk", 30, priority=tasks.LOW),
        T("late", "send invoice", 30, due=date(2026, 11, 10)),
        T("hi", "fix prod bug", 30, priority=tasks.HIGH),
    ]
    plan = day_plan.build_plan(at(9), [], open_tasks, PREFS)
    assert titles(plan) == ["send invoice", "fix prod bug", "tidy desk"]


def test_break_inserted_after_long_work_and_estimates_respected():
    plan = day_plan.build_plan(at(9), [], [T("a", "deep work", 90, priority=tasks.HIGH), T("b", "emails", 30)], PREFS)
    kinds = [(b.kind, b.minutes) for b in plan.blocks]
    assert kinds == [("task", 90), ("break", 10), ("task", 30)]
    assert plan.free_minutes == 8 * 60 - 130


def test_long_task_is_split_into_deep_blocks():
    plan = day_plan.build_plan(at(9), [], [T("a", "big refactor", 200)], PREFS)
    assert titles(plan) == ["big refactor (part 1/3)", "big refactor (part 2/3)", "big refactor (part 3/3)"]
    assert sum(b.minutes for b in plan.blocks if b.kind == "task") == 200


def test_what_does_not_fit_is_overflow_not_squeezed():
    plan = day_plan.build_plan(at(15), [], [T("a", "big", 60, priority=tasks.HIGH), T("b", "medium", 60), T("c", "small", 30)], PREFS)
    placed = [b for b in plan.blocks if b.kind == "task"]
    assert sum(b.minutes for b in placed) <= 120  # only 15:00-17:00 is left
    assert {t.id for t in plan.overflow} | plan.task_ids() == {"a", "b", "c"}
    assert plan.overflow  # something had to wait
    assert all(b.end <= at(17) for b in plan.blocks)


def test_after_hours_everything_overflows_and_nothing_is_scheduled():
    plan = day_plan.build_plan(at(19), [], [T("a", "late task")], PREFS)
    assert plan.blocks == () and [t.id for t in plan.overflow] == ["a"]
    assert day_plan.describe_plan(plan, at(19)).endswith("move them to tomorrow: late task.")


def test_plan_starts_no_earlier_than_now_rounded_up_and_before_work_start_waits():
    mid = day_plan.build_plan(at(11, 2), [], [T("a", "x", 30)], PREFS)
    assert mid.blocks[0].start == at(11, 5)
    early = day_plan.build_plan(at(6), [], [T("a", "x", 30)], PREFS)
    assert early.blocks[0].start == at(9)


def test_small_task_fills_a_gap_a_big_one_could_not():
    meetings = [{"name": "sync", "start": "09:45", "end": "11:00"}]
    plan = day_plan.build_plan(at(9), meetings, [T("big", "long task", 60, priority=tasks.HIGH), T("tiny", "quick reply", 30)], PREFS)
    by_title = {b.title: b for b in plan.blocks}
    assert by_title["quick reply"].end <= at(9, 45)  # the 45-minute gap before the sync
    assert by_title["long task"].start >= at(11)


def test_goal_linked_task_goes_first():
    open_tasks = [T("a", "plain task", 30), T("b", "planner tests", 30)]
    plan = day_plan.build_plan(at(9), [], open_tasks, PREFS, goal_linked=lambda t: "planner" in t.text)
    assert titles(plan)[0] == "planner tests"


def test_all_day_and_ended_meetings_are_ignored():
    meetings = [{"name": "holiday", "all_day": True}, {"name": "done", "start": "08:00", "end": "08:30"}]
    plan = day_plan.build_plan(at(9), meetings, [T("a", "x", 30)], PREFS)
    assert titles(plan, "meeting") == []


def test_describe_plan_speaks_next_blocks_and_overflow():
    plan = day_plan.build_plan(at(9), [{"name": "standup", "start": "10:00", "end": "10:30"}], [T("a", "write report", 60)], PREFS)
    text = day_plan.describe_plan(plan, at(9))
    assert text.startswith("Here's what's left of today. 9:00am write report; 10:00am meeting, standup.")
    empty = day_plan.build_plan(at(9), [], [], PREFS)
    assert "nothing left to plan" in day_plan.describe_plan(empty, at(9))


def test_random_days_keep_the_invariants():
    import random

    rng = random.Random(7)
    for _ in range(300):
        now = at(rng.randint(6, 18), rng.choice([0, 7, 30, 52]))
        meetings = []
        for _m in range(rng.randint(0, 4)):
            h, length = rng.randint(8, 17), rng.choice([15, 30, 60, 90])
            start = datetime(2026, 11, 12, h, rng.choice([0, 30]))
            end = start + timedelta(minutes=length)
            if end.date() == start.date():
                meetings.append({"name": "m", "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M")})
        open_tasks = [T(f"t{i}", f"task {i}", rng.choice([10, 30, 45, 60, 120, 240]), rng.choice([1, 2, 3])) for i in range(rng.randint(0, 8))]
        prefs = WorkPrefs(9.0, 17.0, rng.choice([60, 90]), rng.choice([60, 90, 120]), 10)
        plan = day_plan.build_plan(now, meetings, open_tasks, prefs)

        ordered = list(plan.blocks)
        mine = [b for b in ordered if b.kind != "meeting"]  # calendars can double-book; we must not add to it
        for b in mine:
            for other in ordered:
                if other is not b:
                    assert b.end <= other.start or other.end <= b.start, (now, meetings, ordered)
        for b in ordered:
            if b.kind != "meeting":
                assert b.start >= max(now.replace(second=0), at(9)).replace(second=0) and b.end <= at(17)
        for t in open_tasks:
            planned = sum(b.minutes for b in ordered if b.task_id == t.id)
            assert planned <= t.estimate_min
            assert planned > 0 or t.id in {o.id for o in plan.overflow}, (t, plan)
        assert plan.free_minutes >= 0

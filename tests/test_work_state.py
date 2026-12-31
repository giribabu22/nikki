from __future__ import annotations

import threading
import time
import tracemalloc
from types import SimpleNamespace

import pytest

from nikki.agent import control
from nikki.agent.schemas import IllegalTransition, PlanStep, TaskStatus, check_transition
from nikki.agent.store import AgentStore
from nikki.ai.conversation import ConversationContext
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.companion.notes import NotesStore
from nikki.core.intents import REGISTRY
from nikki.interaction import tts
from nikki.mind import recall, work_state


class Clock:
    def __init__(self) -> None:
        self.t = time.time()

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def store(tmp_path):
    clock = Clock()
    s = AgentStore(tmp_path / "agent.db", key=b"k" * 32, clock=clock)
    s.clock = clock
    yield s
    s.close()


@pytest.fixture
def env(monkeypatch, tmp_path, store):
    said: list[str] = []
    routed: list[str] = []
    resumed: list[tuple[str, bool]] = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: said.append(text))
    monkeypatch.setattr(tts, "cut_off_record", lambda: ([], 0.0))
    monkeypatch.setattr(commands, "_ai_reply", lambda state, text, conv, tools=False, browser=None: routed.append(text) or True)
    monkeypatch.setattr(commands.request_router, "enabled", lambda: False)
    monkeypatch.setattr(commands.llm, "available", lambda: True)

    def runner_resume(task_id):
        resumed.append((task_id, True))
        store.update_task(task_id, status="planning")

    runner = SimpleNamespace(store=store, active=False, goal="", task_id=None, resume_task=runner_resume)
    monkeypatch.setattr(control, "active_runner", lambda: None)
    monkeypatch.setattr(control, "_runner", lambda create=True: runner)
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (True, "", ""))
    monkeypatch.setattr(control, "_brain_can_act", lambda: True)
    for name in ("sync_user_browser", "_wire", "_apply_preferences", "_publish"):
        monkeypatch.setattr(control, name, lambda *a, **k: None)
    threads = ThreadStore(session_id="session-now")
    state = SimpleNamespace(
        muted=False, bus=None, threads=threads, conversation=ConversationContext(), agent_store=store,
        notes=NotesStore(tmp_path / "notes.json"),
    )
    yield SimpleNamespace(state=state, said=said, routed=routed, store=store, resumed=resumed, runner=runner)


def _user(env, text):
    commands.handle(text, None, env.state)


def _agent_task(store, goal, status="running", plan_steps=(), project=""):
    task_id = store.create_task(goal, "web", status=status)
    if plan_steps:
        store.update_task(task_id, plan={"plan_steps": [s.__dict__ for s in plan_steps], "current_step": "browser_click"})
    if project:
        store.update_task(task_id, project=project)
    return task_id


LOGIN_STEPS = ["inspect the existing authentication architecture", "design the authentication APIs",
               "implement backend authentication", "implement frontend integration", "add tests", "validate security"]


def test_lifecycle_edges_follow_the_r7_table():
    allowed = [("running", "paused"), ("running", "waiting_user"), ("running", "waiting_approval"),
               ("running", "interrupted"), ("interrupted", "recoverable"), ("recoverable", "running"),
               ("running", "completed"), ("running", "failed"), ("paused", "cancelled"), ("created", "planning"),
               ("planning", "running"), ("waiting_user", "running")]
    for a, b in allowed:
        check_transition(TaskStatus(a), TaskStatus(b))
    for a, b in [("interrupted", "running"), ("completed", "running"), ("cancelled", "running"),
                 ("created", "completed"), ("recoverable", "completed"), ("failed", "running"), ("paused", "completed")]:
        with pytest.raises(IllegalTransition):
            check_transition(TaskStatus(a), TaskStatus(b))


def test_work_task_lifecycle_persists_with_history(store):
    ws, created = work_state.start_work(store, "build a login system", LOGIN_STEPS, project="nikki", session_id="s1")
    assert created and ws.status == "running" and len(ws.steps) == 6
    ws = work_state.pause(store, ws)
    assert store.get_task(ws.task_id)["status"] == "paused"
    ok, line = work_state.resume_work(store, ws.task_id)
    assert ok and line.startswith("Picking up 'build a login system'")
    ws = work_state.load(store, ws.task_id)
    ws = work_state.complete_task(store, ws, evidence="user")
    row = store.get_task(ws.task_id)
    assert row["status"] == "completed" and row["completed_at"] and row["verdict"] == "user_confirmed"
    trail = [(h["from"], h["to"]) for h in work_state.load(store, ws.task_id).history]
    assert trail == [("created", "planning"), ("planning", "running"), ("running", "paused"), ("paused", "running"),
                     ("running", "completed")]


def test_invalid_transition_is_rejected_and_nothing_is_written(store):
    ws, _ = work_state.start_work(store, "ALMS deployment", ["run migrations"])
    work_state.cancel(store, ws)
    before = store.get_task(ws.task_id)
    with pytest.raises(IllegalTransition):
        work_state.transition(store, ws.task_id, "running")
    assert store.get_task(ws.task_id) == before


def test_completion_needs_evidence(store):
    ws, _ = work_state.start_work(store, "camera optimisation", ["profile the pipeline"])
    with pytest.raises(ValueError):
        work_state.complete_task(store, ws, evidence="")
    assert store.get_task(ws.task_id)["status"] == "running"


def test_progress_tracks_done_pending_failed_and_checkpoints(store):
    ws, _ = work_state.start_work(store, "build a login system", LOGIN_STEPS)
    assert work_state.complete_step(store, ws, "architecture inspection").brief == LOGIN_STEPS[0]
    assert work_state.complete_step(store, ws, "API design").brief == LOGIN_STEPS[1]
    ws = work_state.load(store, ws.task_id)
    assert [s.brief for s in ws.completed] == LOGIN_STEPS[:2]
    assert [s.brief for s in ws.pending] == LOGIN_STEPS[2:]
    assert ws.next_step == LOGIN_STEPS[2]
    assert [c["step"] for c in ws.checkpoints] == LOGIN_STEPS[:2] and all(c["verified"] for c in ws.checkpoints)
    assert ws.checkpoints[-1]["next"] == LOGIN_STEPS[2]
    work_state.fail_step(store, ws, "backend", "the database was unreachable")
    ws = work_state.load(store, ws.task_id)
    assert [s.brief for s in ws.failed] == [LOGIN_STEPS[2]]
    assert ws.next_step == LOGIN_STEPS[2]
    assert ws.last_success == LOGIN_STEPS[1]
    text = work_state.describe(ws)
    assert "Done: inspect the existing authentication architecture and design the authentication APIs." in text
    assert "Implement backend authentication failed (the database was unreachable)." in text
    assert "Next step: implement backend authentication." in text


def test_duplicate_progress_adds_no_second_checkpoint(store):
    ws, _ = work_state.start_work(store, "x project work", ["write docs"])
    work_state.complete_step(store, ws, "write docs")
    work_state.complete_step(store, work_state.load(store, ws.task_id), "write docs")
    assert len(work_state.load(store, ws.task_id).checkpoints) == 1


def test_ordinal_and_numbered_steps(store):
    ws, _ = work_state.start_work(store, "release", ["tag", "build", "publish"])
    assert work_state.find_step(ws, "2").brief == "build"
    assert work_state.find_step(ws, "the last step").brief == "publish"
    assert work_state.find_step(ws, "second").brief == "build"
    assert work_state.find_step(ws, "9") is None


def test_agent_plan_steps_only_count_as_done_with_a_verified_checkpoint(store):
    steps = [PlanStep("p1", "open the booking page", "browser", status="done"),
             PlanStep("p2", "pick a time", "browser", status="done"),
             PlanStep("p3", "confirm the table", "browser")]
    task = _agent_task(store, "book a table at Olive", plan_steps=steps)
    assert work_state.checkpoint_plan(store, task, steps[:1], "verified") == 1
    assert work_state.checkpoint_plan(store, task, steps[:2], "uncertain") == 1
    assert work_state.checkpoint_plan(store, task, steps[:2], "verified") == 0
    ws = work_state.load(store, task)
    assert [s.brief for s in ws.completed] == ["open the booking page"]
    assert [s.brief for s in ws.unverified] == ["pick a time"]
    assert "Not confirmed: pick a time." in work_state.describe(ws)
    assert ws.last_success == "open the booking page"


def test_runner_save_plan_records_checkpoints(store):
    from nikki.agent.task_runner import TaskRunner

    task = _agent_task(store, "compare laptops")
    plan = [PlanStep("p1", "search reviews", "browser", status="done"), PlanStep("p2", "summarise", "browser")]
    fake = SimpleNamespace(
        task_id=task, store=store, plan_steps=plan, steps=[{"index": 1, "brief": "search", "verdict": "verified"}],
        _replan_count=0, step_count=1, _active_plan_step=lambda: plan[1],
    )
    TaskRunner._save_plan(fake, "example.com", "browser_click", [], "https://example.com/reviews")
    ws = work_state.load(store, task)
    assert ws.checkpoints[0]["step"] == "search reviews" and ws.checkpoints[0]["verified"]
    assert ws.checkpoints[0]["refs"] == ["https://example.com/reviews"]


def test_tracking_a_task_by_voice_and_recording_progress(env):
    _user(env, "let's build a login system for Nikki: inspect the existing authentication architecture, "
               "design the authentication APIs, implement backend authentication")
    assert env.said[-1].startswith("Okay, I'm keeping track of 'build a login system for nikki'. 3 steps; first up: inspect")
    _user(env, "we finished the architecture inspection")
    assert env.said[-1] == "Got it, inspect the existing authentication architecture is done. Next: design the authentication apis."
    _user(env, "the API design step is done")
    assert "Next: implement backend authentication." in env.said[-1]
    _user(env, "the API design step is done")
    assert env.said[-1] == "I already have design the authentication apis as done."
    _user(env, "what remains")
    assert "Still to do: implement backend authentication." in env.said[-1]
    assert env.routed == []


def test_i_finished_falls_back_from_todos_to_work_steps(env):
    _user(env, "i'm working on the accesshub camera optimisation: profile the frame loop, cache the face model")
    _user(env, "i finished the frame loop profiling")
    assert env.said[-1] == "Got it, profile the frame loop is done. Next: cache the face model."


def test_where_were_we_after_a_simulated_restart(tmp_path, env, monkeypatch):
    path = tmp_path / "restart.db"
    first = AgentStore(path, key=b"k" * 32)
    ws, _ = work_state.start_work(first, "implement authentication in Nikki", LOGIN_STEPS[:4], project="nikki")
    work_state.complete_step(first, ws, "inspect the existing authentication architecture")
    work_state.complete_step(first, work_state.load(first, ws.task_id), "design the authentication APIs")
    first.close()
    second = AgentStore(path, key=b"k" * 32)
    report = work_state.reconcile_startup(second)
    assert report.recovered == (ws.task_id,)
    env.state.agent_store = second
    env.runner.store = second
    _user(env, "where were we")
    line = env.said[-1]
    assert line.startswith("You were working on 'implement authentication in Nikki'. It's ready to pick up")
    assert "Done: inspect the existing authentication architecture and design the authentication APIs." in line
    assert "It stopped because nikki was closed while we were on it." in line
    assert "Next step: implement backend authentication." in line
    _user(env, "continue where we stopped")
    assert env.said[-1].startswith("Picking up 'implement authentication in Nikki'.")
    assert second.get_task(ws.task_id)["status"] == "running"
    assert env.resumed == []
    second.close()


def test_bare_continue_picks_up_work_only_when_there_is_some(env):
    _user(env, "continue")
    assert env.routed == ["continue"]
    ws, _ = work_state.start_work(env.store, "write the R7 report", ["draft"], session_id="session-now")
    work_state.pause(env.store, ws)
    _user(env, "continue")
    assert env.said[-1].startswith("Picking up 'write the R7 report'.")
    assert env.routed == ["continue"]


def test_bare_continue_still_resumes_cut_off_speech_first(env, monkeypatch):
    ws, _ = work_state.start_work(env.store, "write the R7 report", ["draft"])
    work_state.pause(env.store, ws)
    monkeypatch.setattr(tts, "cut_off_record", lambda: (["and the last point"], 1.0))
    monkeypatch.setattr(tts, "forget_cut_off", lambda at: None)
    _user(env, "continue")
    assert env.routed == ["continue"]
    assert env.store.get_task(ws.task_id)["status"] == "paused"


def test_continue_yesterdays_work(env):
    env.store.clock.t = time.time() - 86400
    old, _ = work_state.start_work(env.store, "ALMS deployment", ["run migrations"])
    work_state.pause(env.store, old)
    env.store.clock.t = time.time()
    fresh, _ = work_state.start_work(env.store, "Nikki docs", ["write intro"])
    work_state.pause(env.store, fresh)
    _user(env, "continue yesterday's work")
    assert env.said[-1].startswith("Picking up 'ALMS deployment'.")


def test_continue_from_the_last_completed_step_and_from_where_it_failed(env):
    ws, _ = work_state.start_work(env.store, "camera pipeline", ["profile", "optimise", "benchmark"])
    work_state.complete_step(env.store, ws, "profile")
    work_state.fail_step(env.store, work_state.load(env.store, ws.task_id), "optimise", "GPU out of memory")
    work_state.pause(env.store, work_state.load(env.store, ws.task_id))
    _user(env, "start from where you failed")
    assert "Optimise failed (GPU out of memory)." in env.said[-1] and "Next step: optimise." in env.said[-1]
    work_state.pause(env.store, work_state.load(env.store, ws.task_id))
    _user(env, "continue from the last completed step")
    assert env.said[-1].startswith("Picking up 'camera pipeline'.")


def test_show_pending_work_lists_independent_tasks(env):
    a, _ = work_state.start_work(env.store, "Nikki development", ["R7"], project="nikki")
    work_state.pause(env.store, a)
    work_state.start_work(env.store, "AccessHub camera optimisation", ["profile"], project="accesshub")
    _agent_task(env.store, "ALMS deployment", status="waiting_user", project="alms")
    _user(env, "show my pending work")
    line = env.said[-1]
    assert line.startswith("You have 3 unfinished tasks:")
    assert "Nikki development, paused, next: R7" in line and "ALMS deployment, waiting for you" in line


def test_ambiguous_continuation_asks_once_and_the_answer_resumes_the_choice(env):
    for title in ("Nikki development", "AccessHub camera optimisation", "ALMS deployment"):
        ws, _ = work_state.start_work(env.store, title, ["next thing"])
        work_state.pause(env.store, ws)
        env.store.clock.t += 1
    _user(env, "continue where we stopped")
    assert env.said[-1] == ("Which task should I continue: ALMS deployment, AccessHub camera optimisation, "
                            "or Nikki development?")
    _user(env, "the accesshub one")
    assert env.said[-1].startswith("Picking up 'AccessHub camera optimisation'.")
    statuses = {r["user_request"]: r["status"] for r in env.store.list_tasks()}
    assert statuses == {"Nikki development": "paused", "AccessHub camera optimisation": "running",
                        "ALMS deployment": "paused"}


def test_explicit_project_task_selection(env):
    a, _ = work_state.start_work(env.store, "camera optimisation", ["profile"], project="accesshub")
    b, _ = work_state.start_work(env.store, "backend deployment", ["migrate"], project="alms")
    work_state.pause(env.store, a)
    work_state.pause(env.store, b)
    _user(env, "pick up the accesshub task")
    assert env.said[-1].startswith("Picking up 'camera optimisation' for accesshub.")
    assert env.store.get_task(b.task_id)["status"] == "paused"


def test_the_current_conversation_breaks_a_tie(env):
    other, _ = work_state.start_work(env.store, "old conversation work", ["a"], session_id="session-old")
    work_state.pause(env.store, other)
    mine, _ = work_state.start_work(env.store, "this conversation work", ["b"], session_id="session-now")
    work_state.pause(env.store, mine)
    env.store.clock.t -= 10
    work_state.tag(env.store, other.task_id, session_id="session-old")
    _user(env, "continue where we stopped")
    assert env.said[-1].startswith("Picking up 'this conversation work'.")


def test_progress_in_one_task_never_touches_another(env):
    work_state.start_work(env.store, "Nikki tests", ["write unit tests", "run ruff"], project="nikki")
    work_state.start_work(env.store, "AccessHub face recognition", ["tune thresholds"], project="accesshub")
    _user(env, "we finished the unit tests")
    rows = {w.title: w for w in work_state.candidates(env.store)}
    assert [s.brief for s in rows["Nikki tests"].completed] == ["write unit tests"]
    assert rows["AccessHub face recognition"].completed == []
    _user(env, "we've completed the security review")
    assert env.said[-1] == "Which task was that for: AccessHub face recognition or Nikki tests?"


def test_same_step_name_in_two_tasks_asks(env):
    work_state.start_work(env.store, "Nikki release", ["run tests"], project="nikki")
    work_state.start_work(env.store, "ALMS release", ["run tests"], project="alms")
    _user(env, "we finished the run tests step")
    assert env.said[-1].startswith("That step is in more than one task:")


def test_project_scoped_status_does_not_leak(env):
    work_state.start_work(env.store, "face recognition", ["tune"], project="accesshub")
    work_state.start_work(env.store, "Nikki architecture", ["review"], project="nikki")
    _user(env, "what's left on the accesshub project")
    assert "face recognition" in env.said[-1] and "Nikki" not in env.said[-1]
    _user(env, "what's left on the alms project")
    assert env.said[-1] == "You don't have any unfinished work with me for alms."


def test_pause_and_cancel_by_voice(env):
    _user(env, "i'm working on the ALMS deployment: run migrations, deploy the frontend")
    _user(env, "we stopped at deploy the frontend")
    assert env.said[-1] == "Paused 'alms deployment'. Next time we start with deploy the frontend."
    _user(env, "drop the ALMS deployment task")
    assert env.said[-1] == "Dropped 'alms deployment'. I've kept its history."
    _user(env, "continue where we stopped")
    assert "alms" not in env.said[-1].lower()


def test_finishing_the_whole_task_leaves_unconfirmed_steps_unchecked(env):
    _user(env, "let's implement search in Nikki: index the notes, add the search box")
    _user(env, "we finished the notes indexing")
    _user(env, "the search in Nikki task is done")
    assert env.said[-1] == ("Marked 'implement search in nikki' as finished. These steps were never confirmed, "
                            "so I left them unchecked: add the search box.")
    ws = work_state.candidates(env.store)
    assert ws == []


def test_what_happened_to_the_previous_implementation(env):
    ws, _ = work_state.start_work(env.store, "implement authentication", ["design"], project="nikki")
    work_state.complete_task(env.store, ws, evidence="user")
    _user(env, "what happened to the previous implementation")
    assert env.said[-1].startswith("You were working on 'implement authentication' for nikki. It's done")


def test_restart_marks_running_tasks_and_never_executes_them(store):
    work, _ = work_state.start_work(store, "write docs", ["outline"])
    clean = _agent_task(store, "research laptops")
    paused = _agent_task(store, "book a table", status="paused")
    done = _agent_task(store, "old", status="completed")
    report = work_state.reconcile_startup(store)
    assert set(report.recovered) == {work.task_id, clean}
    assert store.get_task(paused)["status"] == "paused"
    assert store.get_task(done)["status"] == "completed"
    assert store.get_task(clean)["status"] == "recoverable"
    assert store.get_task(clean)["interrupted_reason"] == "Nikki closed before it finished"
    assert work_state.reconcile_startup(store) == work_state.Recovery()


def test_interrupted_command_with_unknown_outcome_stays_interrupted(store):
    task = _agent_task(store, "send the weekly report", plan_steps=[PlanStep("p1", "open mail", "browser", status="done"),
                                                                     PlanStep("p2", "press send", "browser")])
    event = store.add_event(task, "browser", "browser_click", {"ref": "send"}, "consequential")
    store.reserve_event(event, guarded=True)
    report = work_state.reconcile_startup(store)
    assert report.unconfirmed == (task,) and report.recovered == ()
    ws = work_state.load(store, task)
    assert ws.status == "interrupted" and ws.unconfirmed == ["browser_click"]
    assert ws.needs_confirmation
    assert "My last action, browser click, never confirmed, so I don't know if it happened." in work_state.describe(ws)
    retry = store.add_event(task, "browser", "browser_click", {"ref": "send"}, "consequential")
    assert store.reserve_event(retry, guarded=True) == [event]


def test_timed_out_browser_action_counts_as_unconfirmed(store):
    task = _agent_task(store, "fill the visa form")
    event = store.add_event(task, "browser", "browser_type", {"ref": "name"}, "input")
    store.reserve_event(event, guarded=False)
    store.finish_event(event, "timed_out", verdict="uncertain")
    work_state.reconcile_startup(store)
    assert work_state.load(store, task).unconfirmed == ["browser_type"]


def test_waiting_for_approval_at_shutdown_voids_the_approval(store):
    task = _agent_task(store, "pay the electricity bill", status="waiting_approval")
    approval = store.create_approval(task, "a1", "h1", "Pay 1200", ttl_s=600)
    store.decide_approval(approval, True, via="voice")
    report = work_state.reconcile_startup(store)
    assert report.approvals_voided == 1
    assert store.consume_approval(approval, "h1") is False
    assert "while it was waiting for your OK" in store.get_task(task)["interrupted_reason"]


def test_recovered_agent_task_needs_a_yes_and_a_fresh_permission_check(env, monkeypatch):
    task = _agent_task(env.store, "compare three event platforms")
    work_state.reconcile_startup(env.store)
    _user(env, "continue the previous task")
    assert env.said[-1].endswith("Should I continue it?")
    assert env.resumed == []
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (False, "browser", "Browser access is off."))
    monkeypatch.setattr(control, "_open_hub", lambda *a, **k: None)
    _user(env, "yes")
    assert env.said[-1] == "Browser access is off."
    assert env.resumed == [] and env.store.get_task(task)["status"] == "recoverable"
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (True, "", ""))
    assert control.resume_task(task, env.state, confirmed=True) == (True, "Resuming 'compare three event platforms'.")
    assert env.resumed == [(task, True)]


def test_unconfirmed_operation_is_explained_and_only_resumed_after_yes(env):
    task = _agent_task(env.store, "submit the expense claim")
    event = env.store.add_event(task, "browser", "browser_click", {"ref": "submit"}, "consequential")
    env.store.reserve_event(event, guarded=True)
    work_state.reconcile_startup(env.store)
    assert control.resume_task(task, env.state)[0] is False
    _user(env, "continue where we stopped")
    assert env.said[-1].endswith("Check whether it went through. Should I continue from the step after it?")
    assert env.resumed == []
    _user(env, "yes")
    assert env.resumed == [(task, True)]
    assert work_state.load(env.store, task).history[-1]["to"] == "recoverable"


def test_network_failure_and_llm_timeout_are_recorded_as_failures(store):
    ws, _ = work_state.start_work(store, "sync the AccessHub attendance", ["fetch records", "upload summary"])
    work_state.complete_step(store, ws, "fetch records")
    work_state.fail_step(store, work_state.load(store, ws.task_id), "upload summary", "network unreachable")
    ws = work_state.load(store, ws.task_id)
    assert ws.failed[0].result == "network unreachable" and ws.next_step == "upload summary"
    assert [c["verified"] for c in ws.checkpoints] == [True, False]
    agent = _agent_task(store, "research GPUs", plan_steps=[PlanStep("p1", "ask the model", "browser", status="failed",
                                                                     error="LLM timeout")])
    store.update_task(agent, status="failed", result_summary="The model timed out.")
    assert work_state.load(store, agent).failed[0].result == "LLM timeout"


def test_active_task_is_left_alone_on_recovery(store):
    live = _agent_task(store, "still running")
    report = work_state.reconcile_startup(store, active_task_id=live)
    assert report == work_state.Recovery() and store.get_task(live)["status"] == "running"


def test_continue_from_yesterday_leads_with_open_work(env):
    ws, _ = work_state.start_work(env.store, "Nikki R7", ["tests"])
    work_state.pause(env.store, ws)
    _user(env, "where was i")
    assert env.said[-1].startswith("You were working on 'Nikki R7'. It's paused")
    found = recall.continue_from(env.state, time.time())
    assert found.work == ()


def test_stale_cancelled_and_completed_tasks_are_not_continued(env):
    env.store.clock.t = time.time() - 30 * 86400
    old, _ = work_state.start_work(env.store, "ancient work", ["x"])
    work_state.pause(env.store, old)
    env.store.clock.t = time.time()
    done, _ = work_state.start_work(env.store, "done work", ["x"])
    work_state.complete_task(env.store, done, evidence="user")
    gone, _ = work_state.start_work(env.store, "dropped work", ["x"])
    work_state.cancel(env.store, gone)
    _user(env, "continue where we stopped")
    assert "too old to pick up safely" in env.said[-1] and "ancient work" in env.said[-1]


def test_resuming_preferences_are_applied(env, monkeypatch):
    from nikki.ai import preferences

    choice = SimpleNamespace(label="language", values=("TypeScript",))
    monkeypatch.setattr(preferences, "for_state", lambda state, request, action=False: SimpleNamespace(choices=(choice,)))
    ws, _ = work_state.start_work(env.store, "AccessHub dashboard", ["charts"], project="accesshub")
    work_state.pause(env.store, ws)
    _user(env, "continue where we stopped")
    assert env.said[-1].endswith("I'll keep your preferences in mind: language TypeScript.")


def test_r6_reference_choice_for_tasks_still_works(env):
    a = _agent_task(env.store, "book a table at Olive", status="paused")
    env.store.clock.t += 5
    b = _agent_task(env.store, "compare laptops", status="paused")
    _user(env, "continue the unfinished task")
    assert env.said[-1] == "Which task should I continue: compare laptops or book a table at Olive?"
    _user(env, "the laptops one")
    assert env.resumed == [(b, True)] and a


def test_missing_metadata_and_malformed_checkpoint_are_tolerated(store):
    task = store.create_task("bare row", "web", status="paused")
    store._db.execute("UPDATE agent_tasks SET checkpoint_json = '{broken', plan_json = '[1,2]' WHERE id = ?", (task,))
    ws = work_state.load(store, task)
    assert ws.steps == [] and ws.checkpoints == [] and ws.project == ""
    assert work_state.describe(ws).startswith("You were working on 'bare row'. It's paused")
    store._db.execute("UPDATE agent_tasks SET checkpoint_json = ? WHERE id = ?",
                      ('{"steps": [{"brief": 5}, "x", {"brief": "real", "status": "bogus", "at": "nope"}]}', task))
    store.update_task(task, task_type="work")
    ws = work_state.load(store, task)
    assert [(s.brief, s.status) for s in ws.steps] == [("5", "pending"), ("real", "pending")]


def test_one_broken_task_does_not_stop_recovery(store, monkeypatch):
    good = _agent_task(store, "good task")
    bad = _agent_task(store, "bad task")
    real = store.void_open_approvals

    def void(task_id):
        if task_id == bad:
            raise RuntimeError("disk error")
        return real(task_id)

    monkeypatch.setattr(store, "void_open_approvals", void)
    report = work_state.reconcile_startup(store)
    assert good in report.recovered and report.errors == 1
    assert store.get_task(bad)["status"] == "interrupted"


def test_storage_failure_is_reported_not_raised(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(env.store, "list_open_tasks", boom)
    assert work_state.reconcile_startup(env.store) == work_state.Recovery(errors=1)
    assert work_state.candidates(env.store) == []
    _user(env, "continue where we stopped")
    assert env.said[-1] == "I couldn't read your task history right now."


def test_concurrent_transitions_have_one_winner(store):
    ws, _ = work_state.start_work(store, "race", ["a"])
    barrier = threading.Barrier(2)
    results: list[str] = []

    def go(target):
        barrier.wait()
        try:
            work_state.transition(store, ws.task_id, target)
            results.append(target)
        except IllegalTransition:
            results.append("lost")

    threads = [threading.Thread(target=go, args=(t,)) for t in ("paused", "cancelled")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results).count("lost") == 1
    assert store.get_task(ws.task_id)["status"] in ("paused", "cancelled")


def test_concurrent_duplicate_step_updates_record_once(store):
    ws, _ = work_state.start_work(store, "dupes", ["a", "b"])
    barrier = threading.Barrier(4)

    def go():
        barrier.wait()
        work_state.complete_step(store, work_state.load(store, ws.task_id), "a")

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    final = work_state.load(store, ws.task_id)
    assert [s.status for s in final.steps] == ["done", "in_progress"]
    assert len(final.checkpoints) == 1


def test_concurrent_updates_to_different_steps_are_all_kept(store):
    ws, _ = work_state.start_work(store, "parallel", [f"part {i}" for i in range(6)])
    barrier = threading.Barrier(7)

    def finish(i):
        barrier.wait()
        work_state.complete_step(store, work_state.load(store, ws.task_id), f"part {i}")

    def park():
        barrier.wait()
        work_state.pause(store, work_state.load(store, ws.task_id))

    threads = [threading.Thread(target=finish, args=(i,)) for i in range(6)] + [threading.Thread(target=park)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    final = work_state.load(store, ws.task_id)
    assert [s.status for s in final.steps] == ["done"] * 6
    assert len(final.checkpoints) == 6 and final.status == "paused"


def test_long_histories_stay_bounded(store):
    ws, _ = work_state.start_work(store, "long", [f"step {i}" for i in range(40)])
    assert len(ws.steps) == work_state.MAX_STEPS
    for i in range(work_state.MAX_STEPS):
        work_state.complete_step(store, work_state.load(store, ws.task_id), f"step {i}")
    for _ in range(40):
        ws = work_state.load(store, ws.task_id)
        work_state.pause(store, ws)
        work_state.resume_work(store, ws.task_id)
    ws = work_state.load(store, ws.task_id)
    assert len(ws.checkpoints) == work_state.KEEP_CHECKPOINTS
    assert len(ws.history) == work_state.KEEP_HISTORY


def test_work_store_rows_survive_the_legacy_import(tmp_path):
    import sqlite3

    from nikki.agent.store import _SCHEMA_V1, import_legacy

    old = tmp_path / "agent.db"
    con = sqlite3.connect(old)
    con.executescript(_SCHEMA_V1)
    con.execute("INSERT INTO agent_tasks VALUES ('t1','old goal','web',NULL,'paused',NULL,NULL,1,2,NULL)")
    con.commit()
    con.close()
    fresh = AgentStore(tmp_path / "new.db", key=b"k" * 32)
    assert import_legacy(fresh, old) == 1
    assert fresh.get_task("t1")["status"] == "paused" and fresh.get_task("t1")["project"] is None
    fresh.close()


def test_r7_phrases_reach_their_intents():
    expected = {
        "let's implement authentication in Nikki": "WORK_START",
        "we finished the api design": "WORK_PROGRESS",
        "the backend step failed": "WORK_PROGRESS",
        "let's stop here for today": "WORK_PAUSE",
        "where were we": "WORK_STATUS",
        "what was i working on": "WORK_STATUS",
        "what remains": "WORK_STATUS",
        "show my pending work": "WORK_STATUS",
        "what happened to the previous implementation": "WORK_STATUS",
        "continue where we stopped": "WORK_CONTINUE",
        "let's finish this": "WORK_CONTINUE",
        "continue from the last completed step": "WORK_CONTINUE",
        "start from where you failed": "WORK_CONTINUE",
        "resume my previous task": "REFERENCE_CONTINUE_TASK",
        "continue yesterday's work": "REFERENCE_CONTINUE_TASK",
        "pick up the accesshub task": "REFERENCE_CONTINUE_TASK",
        "resume the web task": "AGENT_RESUME",
        "mark buy milk as done": "TODO_DONE",
        "where was i": "CONTINUE_FROM_YESTERDAY",
    }
    for phrase, name in expected.items():
        assert REGISTRY.match(phrase)[0].name == name, phrase
    for chat in ("continue", "let's build a plan for today", "let's tackle this", "cancel the task"):
        found = REGISTRY.match(chat)
        assert found is None or not found[0].name.startswith("WORK_"), chat


def test_measured_latency_and_memory(store, capsys):
    for i in range(150):
        tid = store.create_task(f"finished task {i}", "web", status="completed")
        store.update_task(tid, plan={"plan_steps": []})
    for i in range(12):
        ws, _ = work_state.start_work(store, f"open work {i}", [f"s{j}" for j in range(8)], project=f"p{i % 3}")
    tracemalloc.start()
    t0 = time.perf_counter()
    for _ in range(20):
        found = work_state.candidates(store, project="p1")
    lookup_ms = (time.perf_counter() - t0) * 1000 / 20
    t0 = time.perf_counter()
    for i in range(20):
        work_state.complete_step(store, work_state.load(store, ws.task_id), f"s{i % 8}")
    update_ms = (time.perf_counter() - t0) * 1000 / 20
    t0 = time.perf_counter()
    report = work_state.reconcile_startup(store)
    recovery_ms = (time.perf_counter() - t0) * 1000
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(found) == 4 and len(report.recovered) == 12
    assert lookup_ms < 50 and update_ms < 50 and recovery_ms < 500 and peak < 5_000_000
    with capsys.disabled():
        print(f"\nR7 perf: lookup {lookup_ms:.2f} ms, step update {update_ms:.2f} ms, "
              f"recovery of 12 tasks {recovery_ms:.1f} ms, peak {peak / 1024:.0f} KiB")


def test_accept_unconfirmed_marks_desktop_events_reviewed(store):
    task_id = store.create_task("click Save in Notepad", "apps", status="interrupted")
    ev_exec = store.add_event(task_id, "windows", "app_click", {"window": "Notepad", "control": "Save"}, "input", status="executing")
    ev_ver = store.add_event(task_id, "windows", "app_type", {"window": "Notepad", "control": "Edit", "text": "hi"}, "input", status="requires_verification")
    ws = work_state.accept_unconfirmed(store, task_id)
    assert ws is not None and ws.status == "recoverable"
    statuses = {e["id"]: e["status"] for e in store.events(task_id)}
    assert statuses[ev_exec] == "reviewed"
    assert statuses[ev_ver] == "reviewed"

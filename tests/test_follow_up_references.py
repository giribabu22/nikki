from __future__ import annotations

import threading
import time
import tracemalloc
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai import llm, references
from nikki.ai.conversation import ConversationContext, Turn
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core.db import Database
from nikki.core.intents import REGISTRY, ActionResult, Intent, Risk
from nikki.interaction import tts


@pytest.fixture
def env(monkeypatch, tmp_path):
    said: list[str] = []
    routed: list[str] = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: said.append(text))
    monkeypatch.setattr(commands, "_ai_reply", lambda state, text, conv, tools=False, browser=None: routed.append(text) or True)
    monkeypatch.setattr(commands.request_router, "enabled", lambda: False)
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    db = Database(tmp_path / "nikki.db")
    state = SimpleNamespace(
        muted=False, bus=None, threads=ThreadStore(), conversation=ConversationContext(),
        semantic_memory=SemanticMemoryStore(path=tmp_path / "semantic.json", db=db),
    )
    yield SimpleNamespace(state=state, said=said, routed=routed, tmp=tmp_path)
    db.close()


def _nikki(env, text, at=None):
    env.state.conversation.add_assistant(text)
    if at is not None:
        env.state.conversation._turns[-1].at = at


def _user(env, text):
    commands.handle(text, None, env.state)


def _old_turns(conv, turns, at):
    with conv._lock:
        conv._turns.extend(Turn(role=r, text=t, at=at + i) for i, (r, t) in enumerate(turns))


@pytest.fixture
def fake_intent(reviewed_intents):
    added: list[str] = []

    def make(name, words, risk=Risk.LOW):
        calls: list[str] = []

        def handler(state, text, **_kw):
            calls.append(text)
            return ActionResult(intent=name, ok=True, detail=text, is_action=True)

        reviewed_intents(name)
        REGISTRY.register(Intent(name=name, risk=risk, priority=120, matcher=list(words), handler=handler))
        added.append(name)
        return calls

    yield make
    for name in added:
        REGISTRY._intents.pop(name, None)
    REGISTRY._sorted_intents = None
    REGISTRY._compiled_matchers = {}


def test_options_are_read_from_numbered_and_inline_lists():
    assert references.options_in("PostgreSQL, MySQL, MongoDB.") == ["PostgreSQL", "MySQL", "MongoDB"]
    assert references.options_in("Pick one:\n1. **Redis** - fast cache\n2. Memcached: simple\n3. Hazelcast (Java)") == [
        "Redis", "Memcached", "Hazelcast"]
    assert references.options_in("Sure, here you go and enjoy it.") == []


def test_it_and_second_one_resolve_across_intervening_turns(env):
    _user(env, "Show me three database options.")
    _nikki(env, "PostgreSQL, MySQL, MongoDB.")
    _user(env, "Explain the advantages of PostgreSQL.")
    _nikki(env, "PostgreSQL is robust and has JSONB; MySQL is simpler and MongoDB is schemaless.")
    reading = references.read(env.state, "Compare it with the second one.")
    assert [(r.expression, r.value, r.method) for r in reading.resolutions] == [
        ("it", "PostgreSQL", "focus"), ("the second one", "MySQL", "ordinal")]
    assert reading.rewritten == "Compare PostgreSQL with MySQL."
    assert all(r.confidence >= references.RESOLVE_AT for r in reading.resolutions)


def test_the_other_one_excludes_what_the_user_already_discussed(env):
    _user(env, "Give me two options for a cache")
    _nikki(env, "Redis or Memcached.")
    _user(env, "Tell me about Redis")
    reading = references.read(env.state, "What about the other one?")
    assert reading.resolutions[0].value == "Memcached"
    assert reading.resolutions[0].method == "relation"


def test_the_other_one_with_three_open_options_asks(env):
    _nikki(env, "PostgreSQL, MySQL, MongoDB.")
    _user(env, "Tell me about PostgreSQL")
    _user(env, "And the other option?")
    assert env.said[-1] == "Which one do you mean: MySQL or MongoDB?"


def test_ordinal_routes_the_explicit_option_to_chat(env):
    _nikki(env, "1. PostgreSQL - relational\n2. MySQL - popular\n3. MongoDB - documents")
    _user(env, "Explain the third option")
    assert env.routed[-1] == "Explain MongoDB"


def test_ordinal_beyond_the_list_says_so(env):
    _nikki(env, "PostgreSQL or MySQL.")
    _user(env, "Explain the third option")
    assert env.said[-1] == "I only gave 2 options, so I'm not sure which one you mean."


def test_two_files_are_never_chosen_by_recency(env):
    _nikki(env, "Check config.py and settings.py for the database URL.")
    _user(env, "Open that file")
    assert env.said[-1] == "Which file do you mean: config.py or settings.py?"
    assert env.state.threads.active() is not None


def test_answering_the_file_question_runs_the_original_request(env, fake_intent):
    calls = fake_intent("FAKE_OPEN", ["open config.py", "open settings.py"])
    _nikki(env, "Check config.py and settings.py for the database URL.")
    _user(env, "Open that file")
    _user(env, "settings.py")
    assert calls == ["Open settings.py"]


def test_one_file_in_focus_resolves(env, fake_intent):
    calls = fake_intent("FAKE_OPEN", ["open notes.md"])
    _user(env, "what's in notes.md?")
    _user(env, "open that file")
    assert calls == ["open notes.md"]


def test_folder_and_website_references(env):
    _user(env, "Clean up the Downloads folder")
    folder = references.read(env.state, "open that folder")
    assert folder.resolutions[0].value == "Downloads"
    _user(env, "check example.com for prices")
    site = references.read(env.state, "open that website")
    assert site.resolutions[0].value == "example.com"


def test_missing_context_is_reported(env):
    _user(env, "Open that file")
    assert env.said[-1] == "I'm not sure which file you mean. Can you name it?"
    _user(env, "explain the second option")
    assert env.said[-1] == "I don't have a list of options in this conversation. Which one do you mean?"


def test_bare_pronoun_without_context_passes_through(env):
    _user(env, "explain it")
    assert env.routed[-1] == "explain it"


def test_this_page_is_left_to_the_screen_context(env):
    assert references.read(env.state, "summarize this website").resolutions == []


def test_change_it_to_uses_the_same_category(env):
    _user(env, "Use MySQL for the billing service.")
    reading = references.read(env.state, "Change it to PostgreSQL")
    assert reading.rewritten == "Change MySQL to PostgreSQL"


def test_them_resolves_to_the_group(env):
    _user(env, "compare React and Vue")
    reading = references.read(env.state, "explain them")
    assert reading.resolutions[0].value == "React and Vue"


def test_projects_are_isolated(env):
    _user(env, "In AccessHub, keep PostgreSQL")
    _user(env, "For ALMS we chose MongoDB")
    reading = references.read(env.state, "for AccessHub, explain that database", projects={"accesshub", "alms"})
    assert reading.resolutions[0].value == "PostgreSQL"


def test_references_from_an_earlier_session_expire(env):
    conv = env.state.conversation
    _old_turns(conv, [("user", "open config.py please"), ("assistant", "Opened config.py.")], time.time() - 6 * 3600)
    reading = references.read(env.state, "open that file")
    assert reading.resolutions[0].status == references.EXPIRED
    assert references.clarify(reading.resolutions[0]) == (
        "We haven't talked about a file recently. Earlier it was config.py. Do you mean that one?")


def test_yesterday_reaches_the_earlier_session(env):
    conv = env.state.conversation
    _old_turns(conv, [("user", "open config.py please")], time.time() - 20 * 3600)
    reading = references.read(env.state, "open that file from yesterday")
    assert reading.resolutions[0].value == "config.py"


def test_deleted_file_is_unavailable(env, tmp_path):
    gone = tmp_path / "old_report.txt"
    _user(env, f"read {gone}")
    reading = references.read(env.state, "open that file")
    assert reading.resolutions[0].status == references.UNAVAILABLE
    gone.write_text("x")
    assert references.read(env.state, "open that file").resolutions[0].status == references.RESOLVED


def test_decision_reference_uses_active_r4_facts(env):
    memory = env.state.semantic_memory
    memory.remember("decision", "use PostgreSQL for AccessHub")
    reading = references.read(env.state, "why did we make that decision?")
    assert reading.resolutions[0].value == "use PostgreSQL for AccessHub"
    assert reading.resolutions[0].object_id


def test_superseded_decision_is_not_reactivated(env):
    memory = env.state.semantic_memory
    memory.remember("decision", "use MySQL")
    memory.correct("decision", "use PostgreSQL")
    _user(env, "remember when we picked use MySQL?")
    rows = [f["value"] for f in memory.facts()]
    assert rows == ["use PostgreSQL"]
    reading = references.read(env.state, "that decision")
    assert reading.resolutions[0].value == "use PostgreSQL"


def test_do_the_same_for_another_project(env, fake_intent):
    calls = fake_intent("FAKE_BACKUP", ["back up the nikki database", "back up the accesshub database"])
    env.state.projects = SimpleNamespace(tracked=lambda: [SimpleNamespace(name="Nikki"), SimpleNamespace(name="AccessHub")])
    commands.handle("back up the Nikki database", None, env.state)
    _user(env, "Do the same for AccessHub")
    assert calls == ["back up the Nikki database", "back up the AccessHub database"]


def test_do_the_same_without_history_asks_for_the_request(env):
    _user(env, "do the same for AccessHub")
    assert env.said[-1] == "I'm not sure what you'd like me to do again. Tell me the whole request."


def test_run_that_again_repeats_a_low_risk_action(env, fake_intent):
    calls = fake_intent("FAKE_LOOKUP", ["check the build status"])
    _user(env, "check the build status")
    _user(env, "run that again")
    assert calls == ["check the build status", "check the build status"]


def test_repeating_a_medium_risk_action_asks_first(env, fake_intent):
    calls = fake_intent("FAKE_LAUNCH", ["launch the editor"], risk=Risk.MEDIUM)
    _user(env, "launch the editor")
    _user(env, "do that again")
    assert calls == ["launch the editor"]
    assert env.state.threads.active().kind == "confirm"


def test_destructive_actions_are_never_repeated(env, fake_intent):
    calls = fake_intent("FAKE_DELETE_FILES", ["delete the temp files"], risk=Risk.HIGH)
    commands.handle("delete the temp files", None, env.state, source="voice")
    assert not calls
    _user(env, "yes")
    _user(env, "run that again")
    assert calls == ["delete the temp files"]
    assert "won't repeat that automatically" in env.said[-1]


def test_repeat_with_nothing_done_says_so(env):
    _user(env, "run that again")
    assert env.said[-1] == "I haven't done anything in this conversation that I can repeat."


def test_repeat_after_other_talk_asks_which(env, fake_intent):
    fake_intent("FAKE_A", ["check the build status"])
    fake_intent("FAKE_B", ["check the disk space"])
    _user(env, "check the build status")
    _user(env, "check the disk space")
    env.state.conversation.add_user("thanks, how are you?")
    found = references.last_action(env.state)
    assert found.status == references.AMBIGUOUS
    assert found.candidates[:2] == ("check the disk space", "check the build status")


def test_undo_previous_change_reaches_the_verified_undo(monkeypatch):
    from nikki.agent import intents as agent_intents

    assert agent_intents._UNDO_STEP_RE.match("undo the previous change")
    assert agent_intents._UNDO_STEP_RE.match("revert the last edit")


@pytest.fixture
def tasks(tmp_path, monkeypatch):
    from nikki.agent import control
    from nikki.agent.store import AgentStore

    clock = {"now": time.time()}
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32, clock=lambda: clock["now"])
    resumed: list[str] = []
    monkeypatch.setattr(control, "active_runner", lambda: None)
    monkeypatch.setattr(control, "_runner", lambda create=True: SimpleNamespace(store=store, active=False))
    monkeypatch.setattr(control, "resume_task", lambda task_id="", state=None: (resumed.append(task_id) or True, "Resuming."))
    yield SimpleNamespace(store=store, clock=clock, resumed=resumed)
    store.close()


def test_continue_the_previous_task_resumes_through_control(env, tasks):
    task = tasks.store.create_task("book a table at Olive", "web", status="paused")
    tasks.store.update_task(task, plan={"completed_steps": ["1. opened the booking page -> verified"]})
    tasks.store.create_task("old finished task", "web", status="completed")
    _user(env, "continue the previous task")
    assert tasks.resumed == [task]
    assert env.said[-1] == "Resuming. The last step I finished was: 1. opened the booking page -> verified."


def test_two_unfinished_tasks_ask_which(env, tasks):
    tasks.store.create_task("book a table at Olive", "web", status="paused")
    tasks.clock["now"] += 5
    second = tasks.store.create_task("compare laptops", "web", status="interrupted")
    _user(env, "continue the unfinished task")
    assert tasks.resumed == []
    assert env.said[-1] == "Which task should I continue: compare laptops or book a table at Olive?"
    _user(env, "the laptops one")
    assert tasks.resumed == [second]


def test_task_from_yesterday_and_project_filter(env, tasks):
    tasks.clock["now"] = time.time() - 86400
    old = tasks.store.create_task("deploy AccessHub staging", "web", status="paused")
    tasks.clock["now"] = time.time()
    tasks.store.create_task("research ALMS pricing", "web", status="paused")
    _user(env, "continue the task we started yesterday")
    assert tasks.resumed == [old]


def test_stale_task_is_not_resumed(env, tasks):
    tasks.clock["now"] = time.time() - 30 * 86400
    tasks.store.create_task("ancient task", "web", status="paused")
    _user(env, "continue the previous task")
    assert tasks.resumed == []
    assert "too old to pick up safely" in env.said[-1]


def test_no_unfinished_task(env, tasks):
    _user(env, "continue the previous task")
    assert env.said[-1] == "There's no unfinished task to continue."


def test_plain_resume_still_belongs_to_the_agent_intent():
    assert references.continue_request("resume the web task") is None
    assert REGISTRY.match("resume the web task")[0].name != "REFERENCE_CONTINUE_TASK"


def test_resume_goes_through_the_permission_check(monkeypatch):
    from nikki.agent import control

    runner = SimpleNamespace(active=False, store=SimpleNamespace(get_resumable_task=lambda _id: {
        "id": "t1", "user_request": "delete my files", "task_type": "files"}))
    monkeypatch.setattr(control, "_runner", lambda create=True: runner)
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind: (False, "files", "No file access."))
    monkeypatch.setattr(control, "_open_hub", lambda *a, **k: None)
    assert control.resume_task("t1") == (False, "No file access.")


def test_entity_follow_up_answers_from_a_pending_reminder(env):
    due = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1)
    env.state.reminders = SimpleNamespace(list_active=lambda: [
        {"what": "call Rahul about AccessHub", "due_at": due.timestamp(), "status": "pending"}])
    _user(env, "What about Rahul?")
    assert env.said[-1] == "You have a reminder tomorrow 9:00 AM to call Rahul about AccessHub."


def test_entity_follow_up_after_the_reminder_fired(env):
    fired = time.time() - 3600
    env.state.reminders = SimpleNamespace(list_active=lambda: [
        {"what": "call Rahul about AccessHub", "due_at": fired, "status": "delivered"}])
    _user(env, "what about Rahul?")
    assert env.said[-1].startswith("I reminded you today")


def test_entity_follow_up_with_nothing_known_goes_to_chat(env):
    _user(env, "what about Rahul?")
    assert env.routed[-1] == "what about Rahul?"


def test_entity_follow_up_finds_facts(env):
    env.state.semantic_memory.remember("works_with", "Rahul")
    _user(env, "any news on Rahul?")
    assert "Rahul" in env.said[-1]


def test_resolved_references_reach_the_llm_context(env):
    _nikki(env, "PostgreSQL, MySQL, MongoDB.")
    _user(env, "Explain the second option")
    context = llm.build_context(env.state, "Explain MySQL")
    assert context["references"] == ['"the second option" means MySQL (item 2 of the list I gave)']
    assert "what their words refer to" in llm._format_context(context)
    assert llm.build_context(env.state, "something else")["references"] == []


def test_rewritten_request_is_what_the_planner_sees(env, monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(commands, "_is_contextual_action", lambda *_a: False)
    monkeypatch.setattr(commands, "_dispatch_intent", lambda state, text, browser, source: seen.append(text) or True)
    _nikki(env, "You could try example.com or test.org.")
    _user(env, "check example.org")
    _user(env, "open the first option")
    assert seen[-1] == "open example.com"


def test_protected_intents_keep_their_pronouns(env, fake_intent):
    _nikki(env, "PostgreSQL, MySQL, MongoDB.")
    assert commands._follow_up_references(env.state, "forget that", "forget that") == "forget that"
    assert commands._follow_up_references(env.state, "open the second link", "open the second link") == "open the second link"


def test_historical_preference_reference_does_not_reactivate(env):
    memory = env.state.semantic_memory
    memory.learn("prefers", "Firefox", said="I prefer Firefox")
    memory.learn("prefers", "Chrome", said="I prefer Chrome now")
    _user(env, "I used to like Firefox")
    references.read(env.state, "use that browser")
    assert memory.facts_for("prefers") == ["Chrome"]


def test_recall_includes_reminders(env):
    from nikki.mind import recall

    env.state.reminders = SimpleNamespace(list_active=lambda: [
        {"what": "call Rahul about AccessHub", "due_at": time.time() + 3600, "status": "pending", "created_at": time.time()}])
    found = recall.recall(env.state, "Rahul", stores=("reminder",))
    assert found and "call Rahul about AccessHub" in found[0].text


def test_malformed_turns_and_storage_failures_are_tolerated(env):
    class Broken:
        def recent_turns(self, n):
            raise OSError("disk")

    env.state.conversation = Broken()
    assert references.read(env.state, "open that file").resolutions[0].status == references.NOT_FOUND

    class BadMemory:
        def facts(self, *a, **k):
            raise RuntimeError("locked")

    env.state.semantic_memory = BadMemory()
    assert references.read(env.state, "explain that decision").resolutions[0].status == references.UNAVAILABLE


def test_duplicate_mentions_count_once(env):
    _user(env, "open config.py")
    _user(env, "is config.py big?")
    reading = references.read(env.state, "open that file")
    assert reading.resolutions[0].value == "config.py"
    assert reading.resolutions[0].method == "single"


def test_concurrent_action_notes_stay_consistent(env):
    result = ActionResult(intent="X", is_action=True)

    def worker(n):
        for i in range(50):
            references.note_action(env.state, "FAKE", f"cmd {n}-{i}", result)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(references.actions(env.state)) == references.ACTION_LOG_SIZE


def test_long_conversation_is_bounded_and_fast(env):
    conv = env.state.conversation
    for i in range(200):
        conv.add_user(f"tell me about service{i}.py please")
        conv.add_assistant(f"service{i}.py handles part {i}.")
    tracemalloc.start()
    started = time.perf_counter()
    for _ in range(50):
        reading = references.read(env.state, "open that file")
    elapsed_ms = (time.perf_counter() - started) / 50 * 1000
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert reading.resolutions[0].status == references.RESOLVED
    assert reading.resolutions[0].value == "service199.py"
    assert elapsed_ms < 25
    assert peak < 2_000_000


def test_confidence_levels_are_documented_and_ordered():
    c = references.CONFIDENCE
    assert c["named"] > c["ordinal"] > c["single"] >= c["recency"] > c["relation"] > c["focus"] >= references.RESOLVE_AT
    assert c["tie"] < references.RESOLVE_AT

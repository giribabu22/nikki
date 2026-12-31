from __future__ import annotations

import sqlite3
import threading
import time
from collections import deque
from types import SimpleNamespace

import pytest

from nikki.agent.policy_file import AgentPolicy
from nikki.ai import llm, memory_reconcile, preferences
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core.db import Database
from nikki.interaction import tts

NOW = 1_800_000_000.0


@pytest.fixture(params=["sqlite", "json"])
def store(request, tmp_path):
    if request.param == "sqlite":
        d = Database(tmp_path / "nikki.db")
        yield SemanticMemoryStore(path=tmp_path / "semantic.json", db=d)
        d.close()
    else:
        yield SemanticMemoryStore(path=tmp_path / "semantic.json")


def _said(monkeypatch):
    lines: list[str] = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: lines.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: lines.append(text))
    return lines


def _state(memory):
    return SimpleNamespace(muted=False, bus=None, semantic_memory=memory, threads=ThreadStore())


def _tell(store, *sentences):
    for sentence in sentences:
        statement = preferences.parse_statement(sentence)
        assert statement is not None, sentence
        store.learn(statement.predicate, statement.value, said=sentence)


def _resolve(store, request, **kw):
    return preferences.resolve(store.facts(), request, **kw)


@pytest.mark.parametrize(
    "sentence, kind, category, project",
    [
        ("I prefer short explanations.", "stable", "answer_length", ""),
        ("Always show me exact Windows commands.", "stable", "commands", ""),
        ("From now on, explain things simply", "stable", "explanation_level", ""),
        ("I'd prefer PostgreSQL to MySQL", "stable", "database", ""),
        ("Never use Docker", "stable", "", ""),
        ("For Nikki, use lightweight local models.", "project", "ai_model", "Nikki"),
        ("In AccessHub, keep PostgreSQL.", "project", "database", "AccessHub"),
        ("For this task, don't use Docker.", "task", "", ""),
        ("For this task, use Firefox instead of Chrome.", "task", "browser", ""),
        ("For this project, use MongoDB instead.", "this_project", "database", ""),
        ("Stop using short explanations.", "retract", "", ""),
        ("That was only for the previous task.", "demote", "", ""),
        ("Don't ask me before clicking", "relax_approval", "", ""),
    ],
)
def test_statements_are_classified(sentence, kind, category, project):
    statement = preferences.parse_statement(sentence)
    assert statement is not None
    assert statement.kind == kind
    if project:
        assert statement.project == project
    if category:
        assert memory_reconcile.detect_category(statement.core) == category


@pytest.mark.parametrize(
    "sentence",
    [
        "The weather is nice today.",
        "I used Docker yesterday.",
        "Use PostgreSQL",
        "Don't use Docker",
        "On Monday, use Firefox",
        "what browser do I use?",
        "I like this song",
    ],
)
def test_ordinary_and_one_time_sentences_are_not_learned(sentence):
    statement = preferences.parse_statement(sentence)
    assert statement is None or statement.kind not in ("stable", "project")


def test_stable_project_and_task_learning(store):
    _tell(store, "I prefer short explanations.", "In AccessHub, keep PostgreSQL.", "For this task, don't use Docker.")
    rows = {r["value"]: r for r in store.facts()}
    assert rows["short explanations"]["expires_at"] is None
    assert rows["PostgreSQL for AccessHub"]["scope"] == "accesshub"
    assert rows["Docker"]["predicate"] == "dislikes"
    assert rows["Docker"]["expires_at"] is not None
    assert all(r["status"] == "confirmed" for r in rows.values())
    assert all(r["evidence"] for r in rows.values())


def test_duplicate_statement_does_not_add_a_row(store):
    _tell(store, "I prefer short explanations.", "I prefer short explanations")
    assert [r["value"] for r in store.facts()] == ["short explanations"]


def test_temporary_exception_does_not_replace_the_global_preference(store):
    _tell(store, "I prefer Chrome.", "For this task, use Firefox instead of Chrome.")
    assert sorted(store.facts_for("prefers")) == ["Chrome", "Firefox"]
    found = _resolve(store, "open github in the browser")
    assert found.value("browser") == "Firefox"
    assert found.choice("browser").tier == "task"
    later = preferences.resolve(store.facts(), "open github in the browser", now=time.time() + 3 * 86400)
    assert later.value("browser") == "Chrome"


def test_a_stable_statement_does_not_dispute_an_active_task_exception(store):
    _tell(store, "For this task, use Firefox instead of Chrome.", "I prefer Chrome.")
    statuses = {r["value"]: r["status"] for r in store.facts()}
    assert statuses == {"Firefox": "confirmed", "Chrome": "confirmed"}


def test_global_preference_is_retrieved_for_a_relevant_request(store):
    _tell(store, "Always show me exact Windows commands.")
    found = _resolve(store, "how do I list open ports?")
    assert found.value("commands") == "exact Windows commands"
    assert any("exact Windows commands" in line for line in found.lines())


def test_project_preference_applies_only_to_its_project(store):
    _tell(store, "I prefer MySQL.", "In AccessHub, keep PostgreSQL.")
    inside = _resolve(store, "set up the database for AccessHub")
    assert inside.value("database") == "PostgreSQL"
    assert inside.choice("database").tier == "project"
    outside = _resolve(store, "set up the database for the new billing service")
    assert outside.value("database") == "MySQL"
    assert not any("PostgreSQL" in line for line in outside.lines())


def test_irrelevant_preferences_stay_out_of_the_request(store):
    _tell(store, "I prefer PostgreSQL.", "Always show me exact Windows commands.")
    found = _resolve(store, "tell me a joke about cats")
    assert found.value("database") is None
    assert found.lines() == []


def test_expired_and_superseded_preferences_have_no_influence(store):
    _tell(store, "I prefer short explanations.")
    store.learn("prefers", "detailed explanations", said="I prefer detailed explanations now")
    _tell(store, "For this task, use Firefox instead of Chrome.")
    later = preferences.resolve(store.facts(), "explain how DNS works in the browser", now=time.time() + 3 * 86400)
    assert later.answer_length() == "detailed"
    assert later.value("browser") is None


def test_disputed_preference_is_not_treated_as_settled(store):
    _tell(store, "I prefer PostgreSQL.", "I prefer MySQL.")
    assert sorted(r["status"] for r in store.facts()) == ["confirmed", "disputed"]
    found = _resolve(store, "design the database schema")
    choice = found.choice("database")
    assert choice.unsettled is not None
    assert any("not settled" in line for line in found.lines())


def test_proposed_preference_is_not_applied(store):
    store.learn("prefers", "PostgreSQL", source="passive", confidence=0.4)
    assert store.facts()[0]["status"] == "proposed"
    found = _resolve(store, "design the database schema")
    assert found.value("database") is None


def test_priority_current_turn_over_task_project_and_global(store):
    _tell(store, "I prefer Chrome.", "For Nikki, use Edge.", "For this task, use Firefox instead of Chrome.")
    assert _resolve(store, "open the docs in the browser").value("browser") == "Firefox"
    assert _resolve(store, "open the Nikki docs in the browser").value("browser") == "Firefox"
    named = _resolve(store, "open the docs in brave")
    assert named.choice("browser").tier == "current_turn"
    assert named.value("browser").lower() == "brave"


def test_project_beats_global_without_a_task_exception(store):
    _tell(store, "I prefer Chrome.", "For Nikki, use Edge.")
    assert _resolve(store, "open the Nikki dashboard in the browser").value("browser") == "Edge"
    assert _resolve(store, "open the docs in the browser").value("browser") == "Chrome"


def test_current_turn_detail_wins_over_short_preference(store):
    _tell(store, "I prefer short explanations.")
    assert _resolve(store, "how does TCP work?").answer_length() == "short"
    assert _resolve(store, "explain TCP in detail").answer_length() == "detailed"


def test_build_context_carries_relevant_preferences_only(store):
    _tell(store, "In AccessHub, keep PostgreSQL.", "I prefer MySQL.", "Always show me exact Windows commands.")
    state = _state(store)
    ctx = llm.build_context(state, "Write a script to back up the AccessHub database")
    assert any("PostgreSQL" in line and "AccessHub" in line for line in ctx["preferences"])
    assert "their preferences to follow" in llm._format_context(ctx)
    chat = llm.build_context(state, "hello there")
    assert chat["preferences"] == []
    assert not any("PostgreSQL" in f for f in chat["semantic_facts"])
    everything = llm.build_context(state, "what do you know about me")
    assert any("PostgreSQL" in f for f in everything["semantic_facts"])


def test_short_answer_preference_shapes_the_chat_prompt(store):
    _tell(store, "I prefer short explanations.")
    state = _state(store)
    ctx = llm.build_context(state, "how does TCP work?")
    assert ctx["answer_length"] == "short"
    system = llm.conversation_messages("how does TCP work?", ctx, [])[0]["content"]
    assert "Keep speech very short" in system
    detailed = llm.build_context(state, "explain TCP in detail")
    system = llm.conversation_messages("explain TCP in detail", detailed, [])[0]["content"]
    assert "Keep speech very short" not in system


def test_chat_learns_and_answers_without_a_model(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I prefer PostgreSQL", None, state)
    commands.handle("Which database do I prefer?", None, state)
    assert said[-1] == "You prefer PostgreSQL."
    commands.handle("In AccessHub, keep MongoDB.", None, state)
    commands.handle("What database do I use for AccessHub?", None, state)
    assert said[-1] == "For AccessHub you use MongoDB. In general you prefer PostgreSQL."


def test_recall_of_a_disputed_preference_asks(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("I prefer PostgreSQL.", None, state)
    commands.handle("I prefer MySQL.", None, state)
    commands.handle("which database do i prefer", None, state)
    assert said[-1].startswith("I'm not sure about your database")
    assert state.threads.active() is not None
    commands.handle("just MySQL", None, state)
    assert store.facts_for("prefers") == ["MySQL"]


def test_why_did_you_choose_explains_the_source(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("In AccessHub, keep PostgreSQL.", None, state)
    llm.build_context(state, "Write a migration for the AccessHub database")
    commands.handle("why did you choose PostgreSQL?", None, state)
    assert "In AccessHub, keep PostgreSQL" in said[-1]
    assert "AccessHub" in said[-1]
    commands.handle("why did you choose Oracle?", None, state)
    assert "didn't come from a preference" in said[-1]


def test_corrections_reuse_r4_history(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("I prefer short explanations.", None, state)
    commands.handle("Stop using short explanations.", None, state)
    assert "stop using short explanations" in said[-1]
    assert _resolve(store, "how does TCP work?").answer_length() is None
    assert any(h["value"] == "short explanations" for h in store.history())


def test_this_project_uses_the_project_in_the_conversation(store, monkeypatch, tmp_path):
    from nikki.ai.conversation import ConversationContext

    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("In AccessHub, keep PostgreSQL.", None, state)
    state.conversation = ConversationContext(tmp_path / "conversation.json")
    state.conversation.add_user("let's work on AccessHub today")
    commands.handle("For this project, use MongoDB instead.", None, state)
    assert _resolve(store, "AccessHub database setup").value("database") == "MongoDB"
    assert any(h["value"] == "PostgreSQL for AccessHub" for h in store.history())
    assert "MongoDB" in said[-1]


def test_this_project_without_a_project_asks(store, monkeypatch):
    said = _said(monkeypatch)
    commands.handle("For this project, use MongoDB instead.", None, _state(store))
    assert said[-1].startswith("Which project")
    assert store.facts() == []


def test_that_was_only_for_the_previous_task_restores_the_older_one(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("I prefer Chrome.", None, state)
    commands.handle("I prefer Firefox now.", None, state)
    assert store.facts_for("prefers") == ["Firefox"]
    commands.handle("That was only for the previous task.", None, state)
    assert "Back to Chrome" in said[-1]
    assert store.facts_for("prefers") == ["Chrome"]


def test_permission_is_respected(store, monkeypatch):
    from nikki.core import permissions

    said = _said(monkeypatch)
    monkeypatch.setattr(permissions, "is_granted", lambda key: key != "personal_info")
    commands.handle("I prefer short explanations.", None, _state(store))
    assert "permission" in said[-1]
    assert store.facts() == []


def test_approval_preference_tightens_but_never_loosens(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("Always ask me before clicking on websites.", None, state)
    found = preferences.for_state(state, "book a table on the restaurant site", action=True)
    policy = preferences.tighten_policy(AgentPolicy(), found.approval_targets())
    assert policy.click_needs_approval is True
    assert policy.desktop_needs_approval is False
    assert preferences.tighten_policy(AgentPolicy(), {"desktop"}).desktop_needs_approval is True
    commands.handle("Don't ask me before clicking", None, state)
    assert "safety setting" in said[-1]
    strict = AgentPolicy(fill_needs_approval=True, click_needs_approval=True, desktop_needs_approval=True)
    assert preferences.tighten_policy(strict, frozenset()) is strict
    assert preferences.tighten_policy(strict, {"click"}) == strict


def test_task_runner_gets_preferences_before_planning(store, tmp_path):
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner

    _tell(store, "I prefer Firefox.", "Always ask me before downloading files.")
    found = preferences.resolve(store.facts(), "download the report from the browser", action=True)
    agent_store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    runner = TaskRunner(step_model=lambda *a, **k: None, adapters={}, store=agent_store,
                        broker=ApprovalBroker(agent_store), policy_loader=lambda: AgentPolicy(download="auto"))
    runner.use_preferences(found)
    runner.goal = "download the report from the browser"
    content = "\n".join(str(m.get("content", "")) for m in runner._messages(deque(), "", ""))
    assert "remembered preferences" in content
    assert "Firefox" in content
    assert runner._preference_policy(AgentPolicy(download="auto")).download == "approval"
    agent_store.close()


def test_desktop_browser_tab_uses_the_remembered_browser(store, monkeypatch):
    from nikki.automation import window_controller

    _said(monkeypatch)
    state = _state(store)
    commands.handle("I prefer Edge.", None, state)
    seen = {}

    def fake_new_tab(url="", browser_app="chrome", **_k):
        seen["browser"] = browser_app
        return True, "opened"

    monkeypatch.setattr(window_controller, "new_browser_tab", fake_new_tab, raising=False)
    from nikki.core.intents import REGISTRY

    REGISTRY.dispatch(state, "open a new tab for youtube.com", browser=None, source="voice")
    assert seen.get("browser") in ("edge", "Edge")


def test_planner_no_longer_hardcodes_chrome():
    from nikki.ai import planner

    source = open(planner.__file__, encoding="utf-8").read()
    assert "tab in chrome" not in source
    assert "refresh chrome" not in source


def test_store_failure_degrades_to_no_preferences():
    class Broken:
        def facts(self, *a, **k):
            raise sqlite3.OperationalError("database is locked")

    found = preferences.for_memory(Broken(), "open the browser")
    assert not found
    assert found.lines() == []


def test_bad_rows_are_ignored():
    rows = [
        {"id": "a", "predicate": "prefers", "value": None},
        {"id": "b", "predicate": "prefers", "value": "", "status": "confirmed"},
        {"predicate": "prefers", "value": "Chrome", "status": "confirmed", "slot": "prefers:browser@"},
        "garbage",
    ]
    found = preferences.resolve(rows, "open the browser")
    assert found.value("browser") in (None, "Chrome")


def test_predicate_filter_queries_only_preference_rows(store):
    store.remember("lives_in", "Hyderabad")
    _tell(store, "I prefer PostgreSQL.")
    rows = store.facts(predicates=preferences.PREFERENCE_PREDICATES)
    assert [r["predicate"] for r in rows] == ["prefers"]
    assert store.facts(predicates=frozenset()) == []


def test_old_rows_without_a_slot_are_backfilled(tmp_path):
    d = Database(tmp_path / "nikki.db")
    try:
        store = SemanticMemoryStore(path=tmp_path / "semantic.json", db=d)
        store.remember("prefers", "short explanations")
        d.conn.execute("UPDATE memories SET slot = NULL, scope = ''")
        d.conn.commit()
        again = SemanticMemoryStore(path=tmp_path / "semantic.json", db=d)
        row = again.facts()[0]
        assert row["slot"] == "prefers:answer_length@"
        assert preferences.resolve(again.facts(), "how does DNS work?").answer_length() == "short"
    finally:
        d.close()


def test_concurrent_preference_statements_stay_consistent(tmp_path):
    d = Database(tmp_path / "nikki.db")
    try:
        store = SemanticMemoryStore(path=tmp_path / "semantic.json", db=d)
        sentences = ["I prefer short explanations.", "Always show me exact Windows commands.",
                     "In AccessHub, keep PostgreSQL.", "For Nikki, use lightweight local models."]

        def worker(sentence):
            for _ in range(3):
                _tell(store, sentence)

        threads = [threading.Thread(target=worker, args=(s,)) for s in sentences]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        values = sorted(r["value"] for r in store.facts())
        assert len(values) == len(set(values)) == 4
    finally:
        d.close()


def test_r4_dispute_flow_is_unchanged(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I prefer PostgreSQL", None, state)
    commands.handle("remember that I prefer MySQL", None, state)
    assert said[-1] == "Earlier you told me you prefer PostgreSQL. Is it MySQL now, or both?"

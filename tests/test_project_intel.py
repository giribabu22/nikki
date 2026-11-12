"""P5.3-P5.7: project memory, git in the situation, suggested tasks, and the
project commands."""
import json
import time
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from nikki.ai import context, reflection
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import JournalEntry
from nikki.automation import commands
from nikki.companion.notes import NotesStore
from nikki.core.intents import REGISTRY
from nikki.interaction import tts
from nikki.mind import activity, projects, recall, situation
from nikki.mind.projects import GitSignals, ProjectRegistry
from nikki.mind.tasks import ProposedTasks

T0 = 1_000_000.0


def _git(changed=3, age_h=2.0, branch="main", subject="fix planner", since_docs=None):
    return GitSignals(branch, changed, time.time() - age_h * 3600, subject, since_docs, (subject,))


def test_next_steps_put_a_failing_build_first_then_tasks_then_housekeeping():
    open_tasks = [{"id": "a", "text": "write nexus tests", "priority": 1}, {"id": "b", "text": "tidy nexus"}]
    steps = projects.next_steps("Nexus", open_tasks, _git(changed=14, age_h=30, since_docs=12), build_failing=True)
    assert [s for s, _ in steps] == [
        "fix the failing build", "write nexus tests", "tidy nexus",
        "commit or stash your 14 changed files", "update the docs or changelog",
    ]
    quiet = projects.next_steps("Nexus", [], _git(changed=2, age_h=1), build_failing=False)
    assert quiet == []


def test_project_tasks_match_by_tag_or_name_and_knowledge_by_name(tmp_path):
    notes = NotesStore(tmp_path / "n.json")
    notes.add_todo("fix the login bug", project="Nexus")
    notes.add_todo("write nexus docs")
    notes.add_todo("buy milk")
    assert [t["text"] for t in projects.project_tasks(notes, "Nexus")] == ["fix the login bug", "write nexus docs"]
    memory = SemanticMemoryStore(tmp_path / "f.json")
    memory.remember("decision", "use sqlite for Nexus because it works offline")
    memory.remember("lesson", "unrelated lesson")
    memory.remember("likes", "Nexus pizza")
    assert projects.project_knowledge(memory, "nexus") == {"decision": ["use sqlite for Nexus because it works offline"], "lesson": []}


def _ctx(minute, app="vs code", project="Nexus"):
    return JournalEntry(T0 + minute * 60, "context", "focused", {"app": app, "project": project})


def test_a_long_uncommitted_stretch_is_a_stuck_signal_and_observed_fact():
    now = T0 + 30 * 60
    lookup = lambda name: GitSignals("main", 20, now - 7 * 3600, "wip", None, ())
    s = situation.assess([_ctx(0)], now, git_lookup=lookup)
    assert any("20 files changed with no commit for about 7 hours" in x for x in s.stuck_signals)
    assert any("20 changed files in Nexus" in x for x in s.observed)
    calm = situation.assess([_ctx(0)], now, git_lookup=lambda n: GitSignals("main", 3, now - 600, "ok", None, ()))
    assert not calm.stuck and any("3 changed files in Nexus" in x for x in calm.observed)
    calls = []
    situation.assess([_ctx(0, project=None)], now, git_lookup=lambda n: calls.append(n))
    assert calls == []  # no project, no lookup
    assert situation.assess([_ctx(0)], now).stuck_signals == ()  # without git it is unchanged


def test_last_build_failed():
    ev = lambda m, ok: JournalEntry(T0 + m * 60, "event", "build passed" if ok else "build failed", {})
    assert activity.last_build_failed([ev(1, True), ev(2, False)]) is True
    assert activity.last_build_failed([ev(1, False), ev(2, True)]) is False
    assert activity.last_build_failed([]) is False


def test_recall_knows_tracked_projects(tmp_path, monkeypatch):
    base = tmp_path / "Projects"
    (base / "Nexus").mkdir(parents=True)
    monkeypatch.setattr(projects.config, "PROJECTS_DIR", base)
    reg = ProjectRegistry(tmp_path / "p.json")
    reg.track("Nexus")
    reg.set_phase("Nexus", "beta")
    notes = NotesStore(tmp_path / "n.json")
    notes.add_todo("write nexus docs")
    found = recall.recall(SimpleNamespace(projects=reg, notes=notes), "nexus", stores=("project",))
    assert [r.text for r in found] == ["project Nexus, beta phase, 1 open task"]


# -- suggested tasks ---------------------------------------------------------------


def test_conversation_tasks_wait_for_review_and_never_become_todos(tmp_path, monkeypatch):
    reply = json.dumps({"facts": [{"kind": "task", "value": "send the invoice by friday"},
                                  {"kind": "likes", "value": "chess"},
                                  {"kind": "task", "value": "already there"}], "topic": ""})
    monkeypatch.setattr(reflection.llm, "chat", lambda *a, **k: reply)
    notes = NotesStore(tmp_path / "n.json")
    notes.add_todo("Already there")
    state = SimpleNamespace(
        conversation=SimpleNamespace(build_history=lambda n: [{"role": "user", "content": "i must send the invoice"}]),
        semantic_memory=SemanticMemoryStore(tmp_path / "f.json"), notes=notes,
        proposed_tasks=ProposedTasks(tmp_path / "pt.json"), episodic_memory=None,
    )
    reflection.ConversationReflector(state).reflect()
    assert state.proposed_tasks.list() == ["send the invoice by friday"]  # not the duplicate
    assert [t["text"] for t in notes.pending_todos()] == ["Already there"]  # nothing added without a yes
    assert state.semantic_memory.facts_for("likes") == ["chess"]
    assert state.semantic_memory.facts_for("task") == []


def test_accept_parses_attributes_and_clears(tmp_path):
    store, notes = ProposedTasks(tmp_path / "pt.json"), NotesStore(tmp_path / "n.json")
    store.add("send the invoice, high priority, by friday")
    assert store.add("Send the invoice, high priority, by friday") is False  # no duplicates
    assert store.accept_all(notes) == 1 and store.list() == []
    item = notes.pending_todos()[0]
    assert item["text"] == "send the invoice" and item["priority"] == 1 and "due" in item


# -- voice commands ----------------------------------------------------------------


@pytest.fixture
def run(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    base = tmp_path / "Projects"
    (base / "Nexus").mkdir(parents=True)
    monkeypatch.setattr(projects.config, "PROJECTS_DIR", base)
    monkeypatch.setattr(context.config, "PROJECTS_DIR", base)
    monkeypatch.setattr(context.config, "PROJECTS_FILE", tmp_path / "p.json")
    monkeypatch.setattr(context, "_roots_cache", (0.0, ()))
    projects.clear_cache()
    state = SimpleNamespace(
        muted=False, bus=None, projects=ProjectRegistry(tmp_path / "p.json"), notes=NotesStore(tmp_path / "n.json"),
        semantic_memory=SemanticMemoryStore(tmp_path / "f.json"), proposed_tasks=ProposedTasks(tmp_path / "pt.json"), journal=None,
    )

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state = state
    return go


def test_track_set_phase_and_untrack(run):
    assert "couldn't find a folder called ghost" in run("track project ghost")
    assert run("track project nexus").startswith("Okay, I'll follow Nexus. I only look at its branch")
    assert [p.name for p in run.state.projects.tracked()] == ["Nexus"]
    assert run("nexus is in the beta phase") == "Got it, nexus is in the beta phase."
    assert run.state.projects.get("Nexus").phase == "beta"
    assert run("stop tracking nexus") == "Okay, I've stopped following nexus."
    assert run("stop tracking nexus") == "I wasn't following nexus."


def test_status_speaks_state_tasks_decisions_and_a_next_step(run, monkeypatch):
    run("track project nexus")
    run("nexus is in the beta phase")
    run.state.notes.add_todo("write nexus tests", priority=1)
    run.state.semantic_memory.remember("decision", "use sqlite for Nexus because it works offline")
    monkeypatch.setattr(projects, "signals_for", lambda reg, name: _git(changed=3, age_h=2))
    said = run("where is nexus at")
    assert said.startswith("Nexus is in the beta phase. You're on branch main, 3 changed files, last commit 2 hours ago: fix planner.")
    assert "1 open task." in said and "You decided: use sqlite for Nexus because it works offline." in said
    assert said.endswith("A good next step is to write nexus tests, because it's on your list.")
    assert run("what should i do next on nexus").startswith("Nexus is in the beta phase.")


def test_status_for_an_untracked_folder_has_no_git_and_says_how_to_add_it(run):
    said = run("how is nexus going")
    assert said.startswith("Nexus.") and "say track project Nexus" in said


def test_status_does_not_hijack_ordinary_questions(run):
    assert REGISTRY.match("how is the weather") is None or REGISTRY.match("how is the weather")[0].name != "PROJECT_STATUS"
    assert REGISTRY.match("where is paris") is None or REGISTRY.match("where is paris")[0].name != "PROJECT_STATUS"


def test_suggested_task_commands(run):
    assert "haven't picked up" in run("what tasks did you pick up")
    run.state.proposed_tasks.add("send the invoice")
    assert "I picked up send the invoice." in run("show suggested tasks")
    assert run("add the suggested tasks") == "Added 1 task to your to-do list."
    assert run.state.notes.pending_todos()[0]["text"] == "send the invoice"
    run.state.proposed_tasks.add("x task")
    assert run("clear suggested tasks") == "Cleared 1 suggested task."


def test_forget_everything_unfollows_projects_and_clears_suggestions(run):
    run("track project nexus")
    run.state.proposed_tasks.add("send the invoice")
    run.state.semantic_memory.remember("likes", "chess")
    run.state.episodic_memory = SimpleNamespace(forget_all=lambda: 0)
    run.state.relationship_memory = SimpleNamespace(forget_all=lambda: 0)
    run.state.memory = SimpleNamespace(forget_all=lambda: None)
    run("clear all nikki memory")
    assert run.state.projects.tracked() == [] and run.state.proposed_tasks.list() == []

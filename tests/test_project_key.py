"""P2.2: the project key -- a consented project's name, never the title."""
import json
from types import SimpleNamespace

from nikki.ai import context
from nikki.ai.session_journal import SessionJournal
from nikki.core.bus import EventBus
from nikki.mind import activity

ROOTS = ("nikki", "nexus-alpha", "ab")


def test_matches_title_segment_and_whole_word():
    assert context.project_key_for("planner.py - nikki - Visual Studio Code", ROOTS) == "nikki"
    assert context.project_key_for("nexus-alpha: issues - Google Chrome", ROOTS) == "nexus-alpha"
    assert context.project_key_for("nikkis recipes - Chrome", ROOTS) is None
    assert context.project_key_for("ab - notes", ROOTS) is None


def test_no_roots_or_title_means_no_key():
    assert context.project_key_for("x - nikki", ()) is None
    assert context.project_key_for(None, ROOTS) is None


def test_only_the_name_comes_back_never_the_title():
    title = "secret-salary-sheet.xlsx - nikki - Excel"
    key = context.project_key_for(title, ROOTS)
    assert key == "nikki" and "secret" not in key


def test_roots_come_from_projects_dir_and_saved_file(tmp_path, monkeypatch):
    (tmp_path / "alpha").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "file.txt").write_text("x")
    saved = tmp_path / "projects.json"
    saved.write_text(json.dumps(["beta"]))
    monkeypatch.setattr(context.config, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(context.config, "PROJECTS_FILE", saved)
    monkeypatch.setattr(context, "_roots_cache", (0.0, ()))
    assert context.project_roots() == ("alpha", "beta")


def test_when_the_folder_holds_git_repos_only_the_repos_are_projects(tmp_path, monkeypatch):
    for name in ("nikki", "planzy", "todo", "job"):
        (tmp_path / name).mkdir()
    (tmp_path / "nikki" / ".git").mkdir()
    (tmp_path / "planzy" / ".git").mkdir()
    saved = tmp_path / "projects.json"
    saved.write_text(json.dumps([{"name": "todo", "root": str(tmp_path / "todo"), "phase": None}]))
    monkeypatch.setattr(context.config, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(context.config, "PROJECTS_FILE", saved)
    monkeypatch.setattr(context, "_roots_cache", (0.0, ()))
    assert context.project_roots() == ("nikki", "planzy", "todo")


def test_sensor_project_is_none_unless_insights_on(monkeypatch):
    sensor = context.AppFocusSensor()
    sensor._set_current("vs code", None, "x.py - nikki - Visual Studio Code")
    monkeypatch.setattr(context, "project_roots", lambda: ROOTS)
    monkeypatch.delenv("NIKKI_ACTIVITY_INSIGHTS", raising=False)
    assert sensor.current_project is None
    monkeypatch.setenv("NIKKI_ACTIVITY_INSIGHTS", "true")
    monkeypatch.setenv("NIKKI_APP_AWARENESS", "true")
    assert sensor.current_project == "nikki"


def test_context_publishes_project_and_journal_cuts_segments(tmp_path):
    bus = EventBus()
    journal = SessionJournal(directory=tmp_path)
    journal.subscribe_to(bus)
    app = SimpleNamespace(current_app="vs code", current_project="nikki", current_rect=None, current_fullscreen=False)
    ctx = context.DesktopContext(bus, app=app)
    app.current_app = "chrome"
    app.current_project = None
    ctx._poll_app()
    app.current_app = "vs code"
    app.current_project = "nexus-alpha"
    ctx._poll_app()
    app.current_project = "nikki"
    ctx._poll_app()

    entries = journal.recent(10, kinds=("context",))
    assert [(e.data.get("app"), e.data.get("project")) for e in entries] == [
        ("chrome", None), ("vs code", "nexus-alpha"), ("vs code", "nikki"),
    ]
    segs = activity.segments_from_journal(entries, until=entries[-1].ts + 60)
    assert [s.project for s in segs][-1] == "nikki"

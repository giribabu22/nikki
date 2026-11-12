"""P5.1/P5.2: the project registry and read-only git signals, against a real
temporary git repository."""
import json
import shutil
import subprocess
import time

import pytest

from nikki.ai import context
from nikki.mind import projects
from nikki.mind.projects import ProjectRegistry

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _run(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    base = tmp_path / "Projects"
    root = base / "Nexus"
    root.mkdir(parents=True)
    _run(root, "init", "-q")
    (root / "README.md").write_text("docs\n")
    (root / "a.py").write_text("print(1)\n")
    _run(root, "add", "-A")
    _run(root, "commit", "-q", "-m", "first commit")
    monkeypatch.setattr(projects.config, "PROJECTS_DIR", base)
    projects.clear_cache()
    return root


def test_track_requires_an_existing_folder_and_is_case_insensitive(repo, tmp_path):
    reg = ProjectRegistry(tmp_path / "projects.json")
    assert reg.track("nope") is None
    p = reg.track("nexus")
    assert p.name == "Nexus" and p.root == str(repo)
    assert [x.name for x in reg.tracked()] == ["Nexus"]
    assert reg.get("NEXUS") is not None


def test_registry_keeps_bare_names_and_context_reads_both_formats(repo, tmp_path, monkeypatch):
    path = tmp_path / "projects.json"
    path.write_text(json.dumps(["legacy", {"name": "Nexus", "root": str(repo)}]))
    monkeypatch.setattr(context.config, "PROJECTS_FILE", path)
    monkeypatch.setattr(context.config, "PROJECTS_DIR", tmp_path / "none")
    monkeypatch.setattr(context, "_roots_cache", (0.0, ()))
    assert set(context.project_roots()) == {"legacy", "Nexus"}
    assert [p.name for p in ProjectRegistry(path).tracked()] == ["Nexus"]  # a bare name is not tracked


def test_untrack_keeps_the_project_key_but_stops_git(repo, tmp_path):
    reg = ProjectRegistry(tmp_path / "p.json")
    reg.track("Nexus")
    assert reg.untrack("nexus") is True and reg.tracked() == []
    assert "Nexus" in json.loads((tmp_path / "p.json").read_text())
    assert reg.untrack("nexus") is False


def test_git_signals_count_files_and_read_the_last_commit(repo):
    s = projects.git_signals(str(repo))
    assert s.changed_files == 0 and s.last_subject == "first commit" and s.branch
    assert s.last_commit_age_s < 120 and s.recent_subjects == ("first commit",)
    (repo / "a.py").write_text("print(2)\n")
    (repo / "b.py").write_text("x\n")
    assert projects.git_signals(str(repo)).changed_files == 2


def test_docs_staleness_counts_commits_since_docs_changed(repo):
    time.sleep(1.1)  # git timestamps have one-second resolution
    for i in range(3):
        (repo / "a.py").write_text(f"print({i})\n")
        _run(repo, "commit", "-q", "-am", f"change {i}")
    assert projects.git_signals(str(repo)).commits_since_docs == 3


def test_not_a_repo_or_missing_folder_is_none(tmp_path):
    (tmp_path / "plain").mkdir()
    assert projects.git_signals(str(tmp_path / "plain")) is None
    assert projects.git_signals(str(tmp_path / "missing")) is None


def test_signals_only_for_tracked_projects_and_are_cached(repo, tmp_path, monkeypatch):
    reg = ProjectRegistry(tmp_path / "p.json")
    assert projects.signals_for(reg, "Nexus") is None  # not tracked: no git call at all
    calls = []
    real = projects.git_signals
    monkeypatch.setattr(projects, "git_signals", lambda root: calls.append(root) or real(root))
    reg.track("Nexus")
    assert projects.signals_for(reg, "nexus").last_subject == "first commit"
    projects.signals_for(reg, "nexus")
    assert len(calls) == 1
    assert projects.signals_for(reg, None) is None


def test_git_failure_degrades_to_none(repo, monkeypatch):
    monkeypatch.setattr(projects.shutil, "which", lambda _n: None)
    assert projects.git_signals(str(repo)) is None


def test_module_never_asks_git_for_content():
    import inspect

    source = inspect.getsource(projects)
    for forbidden in ('"diff"', '"show"', '"blame"', '"cat-file"', '"ls-files"'):
        assert forbidden not in source

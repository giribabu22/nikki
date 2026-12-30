from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "build_report.py"
_SPEC = importlib.util.spec_from_file_location("build_report", _PATH)
report = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(report)


def _job(name, conclusion, steps=(("Build", "success"),)):
    return {
        "id": 7,
        "name": name,
        "conclusion": conclusion,
        "html_url": "https://example.invalid/job",
        "steps": [{"name": n, "conclusion": c} for n, c in steps],
    }


def _run(monkeypatch, tmp_path, jobs, annotations=(), log=""):
    def fetch(path):
        if "/jobs?" in path:
            return json.dumps({"jobs": jobs})
        return json.dumps(list(annotations)) if path.startswith("check-runs/") else log

    monkeypatch.setattr(report, "fetch", fetch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_RUN_ID", "1")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    assert report.main() == 0
    return tuple((tmp_path / n).read_text(encoding="utf-8") for n in ("out", "summary", "release-notes.md"))


def test_everything_built_is_published(monkeypatch, tmp_path):
    jobs = [_job("build-windows", "success"), _job("build-ubuntu", "success"), _job("build-macos / build", "success")]
    out, summary, notes = _run(monkeypatch, tmp_path, jobs)
    assert all(files in out for _, _, files in report.PLATFORMS)
    assert "❌" not in summary and notes == ""


def test_failed_platform_is_left_out_and_explained(monkeypatch, tmp_path):
    jobs = [
        _job("build-windows", "success"),
        _job("build-ubuntu", "failure", (("Set up job", "success"), ("Install the .deb", "failure"))),
        _job("build-macos / build", "success"),
    ]
    notes_in = [
        {"annotation_level": "failure", "message": "Process completed with exit code 1."},
        {"annotation_level": "failure", "message": "Nikki closed early"},
    ]
    log = "2026-12-28T18:22:01.1234567Z tkinter is missing\n2026-12-28T18:22:02.1234567Z ##[error]Nikki closed early\n"
    out, summary, notes = _run(monkeypatch, tmp_path, jobs, notes_in, log)
    assert "nikki-ubuntu" not in out and "nikki-windows" in out and "nikki-macos" in out
    assert 'failed at "Install the .deb". Nikki closed early' in summary
    assert "tkinter is missing" in summary and "exit code 1" not in summary
    assert "Ubuntu" in notes and "Windows" not in notes


def test_mac_retry_counts_as_built(monkeypatch, tmp_path):
    jobs = [_job("build-macos / build", "cancelled", ()), _job("build-macos-retry / build", "success")]
    out, _, notes = _run(monkeypatch, tmp_path, jobs)
    assert "nikki-macos" in out and "macOS" not in notes


def test_no_free_mac_is_named_as_the_reason(monkeypatch, tmp_path):
    jobs = [_job("build-macos / build", "cancelled", ()), _job("build-macos-retry", "skipped", ())]
    out, summary, _ = _run(monkeypatch, tmp_path, jobs)
    assert "nikki-macos" not in out and "no machine free" in summary


@pytest.mark.parametrize("log", ["", "nothing went wrong\n"])
def test_log_without_an_error_has_no_excerpt(log):
    assert report.log_excerpt(log) == []

from __future__ import annotations

import pytest

from nikki.agent import files
from nikki.agent.browser_session import AgentError
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction


@pytest.fixture
def fs(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for name in ("Downloads", "Documents", "Desktop", "Pictures"):
        (home / name).mkdir(parents=True)
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")
    return home


def test_find_copy_move_rename_and_undo(fs):
    pdf = fs / "Downloads" / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    found = files.find_files("Downloads", "*.pdf")
    assert found["count"] == 1 and found["items"][0]["name"] == "report.pdf"

    copied = files.copy_file("Downloads/report.pdf", "Documents")
    assert copied["verified"] and (fs / "Documents" / "report.pdf").exists()

    renamed = files.rename_file("Documents/report.pdf", "2026-report.pdf")
    assert renamed["verified"] and (fs / "Documents" / "2026-report.pdf").exists()

    ok, msg = files.undo_last()
    assert ok and "Moved '2026-report.pdf' back" in msg
    assert (fs / "Documents" / "report.pdf").exists() and not (fs / "Documents" / "2026-report.pdf").exists()

    moved = files.move_any("Downloads/report.pdf", "Desktop")
    assert moved["verified"] and (fs / "Desktop" / "report.pdf").exists() and not pdf.exists()

    ok, _ = files.undo_last()
    assert ok and pdf.exists() and not (fs / "Desktop" / "report.pdf").exists()


def test_recycle_requires_approval_and_uses_recycle_bin(fs, monkeypatch):
    note = fs / "Documents" / "old.txt"
    note.write_text("hi", encoding="utf-8")

    decision = classify(AgentAction("windows", "recycle_file", {"path": "Documents/old.txt"}), policy=AgentPolicy())
    assert decision.allowed and decision.needs_approval and decision.action_class == ActionClass.DESTRUCTIVE

    recycled = []
    monkeypatch.setattr(files, "_send_to_recycle_bin", lambda p: (recycled.append(p), p.unlink()))
    out = files.recycle_file("Documents/old.txt")
    assert out["recycled"] and out["verified"] and recycled == [note] and not note.exists()

    ok, msg = files.undo_last()
    assert ok and "Recycle Bin" in msg


def test_outside_allowed_folders_is_refused(fs):
    (fs / "Pictures" / "pic.png").write_bytes(b"png")
    with pytest.raises(AgentError) as err:
        files.find_files("Pictures")
    assert err.value.code == "outside_allowed_folders"

    pol = AgentPolicy(allowed_folders=("Downloads", "Pictures"))
    dec = classify(AgentAction("windows", "find_files", {"folder": "Pictures"}), policy=pol)
    assert dec.allowed and not dec.needs_approval

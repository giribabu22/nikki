from __future__ import annotations

import pytest

from nikki.agent import files, goals
from nikki.agent.skills import files_tidy
from nikki.automation import file_goal


@pytest.fixture
def fs(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for name in ("Downloads", "Documents", "Desktop"):
        (home / name).mkdir(parents=True)
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")
    return home


def test_file_goal_parses_screenshots_pdfs_and_undo():
    g1 = file_goal.parse("move my screenshots into a folder")
    assert g1 is not None and g1.kind == "move" and "Screenshots" in g1.target_folder

    g2 = file_goal.parse("rename the PDFs in Downloads by date")
    assert g2 is not None and g2.kind == "rename_by_date" and g2.pattern == "*.pdf" and g2.source_folder == "Downloads"

    g3 = file_goal.parse("undo that")
    assert g3 is not None and g3.kind == "undo"

    unified = goals.parse("move my screenshots into a folder")
    assert unified.domain == "files" and unified.source == "file_goal"


def test_files_tidy_renames_pdfs_by_date_and_moves_screenshots(fs):
    (fs / "Downloads" / "invoice.pdf").write_bytes(b"%PDF")
    (fs / "Desktop" / "screenshot_1.png").write_bytes(b"png")

    fg_pdf = file_goal.parse("rename the PDFs in Downloads by date")
    ok, msg, data = files_tidy.run(fg_pdf)
    assert ok and data["count"] == 1 and "Renamed 1" in msg
    pdfs = list((fs / "Downloads").glob("*_invoice.pdf"))
    assert len(pdfs) == 1

    fg_shot = file_goal.parse("move my screenshots into a folder")
    ok2, msg2, data2 = files_tidy.run(fg_shot)
    assert ok2 and data2["count"] == 1
    assert (fs / "Desktop" / "Screenshots" / "screenshot_1.png").exists()

    ok_u, _ = files.undo_last()
    assert ok_u and (fs / "Desktop" / "screenshot_1.png").exists()

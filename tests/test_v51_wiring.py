"""v5.1 tests: zero-migration WorkflowProcedure persistence and WindowsAdapter Office/Explorer handlers."""
from __future__ import annotations

import pytest

from nikki.agent import files
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.workflow_procedures import compile_demonstration
from nikki.agent.workflow_store import WorkflowStore
from nikki.core.db import Database


def test_v51_workflow_store_persists_and_reloads_reviewed_procedures(tmp_path):
    db = Database(tmp_path / "wf.db")
    store = WorkflowStore(db)
    try:
        proc = compile_demonstration(
            "Open Format Menu",
            "notepad",
            [
                {
                    "id": "s1",
                    "tool": "app_click",
                    "args": {"window": "Notepad", "control": "Format"},
                    "expected_role": "btn",
                    "expected_label": "Format",
                    "expected_bbox": [10, 10, 90, 40],
                },
                {
                    "id": "s2",
                    "tool": "app_hotkey",
                    "args": {"window": "Notepad", "keys": "ctrl+s"},
                    "risk_class": "consequential",
                },
            ],
            user_reviewed=True,
            expected_result="Format and save",
        )
        saved = store.save_procedure(proc)
        assert "procedure_v2" in saved["tags"]
        # Backward compatible with legacy PlanStep replay
        assert len(store.replay_steps(proc.id)) == 2

        loaded = store.get_procedure(proc.id)
        assert loaded is not None
        assert loaded.name == proc.name
        assert loaded.app == "notepad"
        assert len(loaded.steps) == 2
        assert loaded.steps[0].expected_label == "Format"
        assert loaded.steps[1].requires_approval is True
        assert [p.id for p in store.list_procedures()] == [proc.id]
    finally:
        db.close()


def test_v51_windows_adapter_office_skill_handlers_verify_and_protect_roots(tmp_path, monkeypatch):
    docs = tmp_path / "Documents"
    docs.mkdir()
    monkeypatch.setattr(files, "home", lambda: tmp_path)
    adapter = WindowsAdapter.__new__(WindowsAdapter)

    tsv_res = adapter.run_office_skill("excel_build_tsv", {"rows": [["A", "B"], [1, 2]]})
    assert tsv_res.ok and "A\tB" in tsv_res.data["tsv"]

    xlsx_path = str(docs / "report.xlsx")
    x_res = adapter.run_office_skill(
        "excel_build_xlsx",
        {"path": xlsx_path, "rows": [["K", "V"], ["Total", "=SUM(B2:B2)"]], "allow_formulas": True},
    )
    assert x_res.ok and x_res.data["verified"] is True
    assert x_res.data["formulas"] == ["=SUM(B2:B2)"]

    # Refuse overwrite unless explicitly allowed
    dup_res = adapter.run_office_skill("excel_build_xlsx", {"path": xlsx_path, "rows": [["X"]]})
    assert not dup_res.ok and dup_res.error == "exists"

    d_res = adapter.run_office_skill(
        "word_build_docx",
        {"path": str(docs / "memo.docx"), "title": "Memo", "paragraphs": ["Hello"]},
    )
    assert d_res.ok and d_res.data["verified"] is True

    p_res = adapter.run_office_skill(
        "powerpoint_build_pptx",
        {"path": str(docs / "deck.pptx"), "slides": [{"title": "Intro", "bullets": ["One"]}]},
    )
    assert p_res.ok and p_res.data["verified"] is True

    # Outside allowed folders rejected
    bad_res = adapter.run_office_skill(
        "word_build_docx",
        {"path": str(tmp_path / "nope" / "bad.docx"), "title": "No"},
    )
    assert not bad_res.ok and bad_res.error == "outside_allowed_folders"

    drop_res = adapter.run_office_skill(
        "explorer_plan_drop",
        {
            "source_path": r"C:\Users\me\Documents\memo.docx",
            "target_folder": r"C:\Users\me\Downloads",
            "source_bbox": [0, 0, 100, 40],
            "target_bbox": [200, 200, 400, 400],
        },
    )
    assert drop_res.ok and drop_res.data["requires_approval"] is True

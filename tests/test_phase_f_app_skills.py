"""Phase F unit tests: pure-stdlib Excel/Word/PowerPoint builders+verifiers, Paint curves, Explorer drop, CDP policy."""
from __future__ import annotations

import pytest

from nikki.agent.skills.office_skills import (
    CDPAttachPolicy,
    build_docx_bytes,
    build_excel_tsv,
    build_pptx_bytes,
    build_xlsx_bytes,
    plan_explorer_drop,
    sanitize_cell,
    verify_docx_bytes,
    verify_excel_roundtrip,
    verify_pptx_bytes,
    verify_xlsx_bytes,
)
from nikki.agent.skills.paint import normalize_strokes, sample_circle_stroke, sample_quadratic_bezier


def test_f1_excel_tsv_formula_guard_and_roundtrip():
    assert sanitize_cell("=HYPERLINK(\"http://evil\")") == "'=HYPERLINK(\"http://evil\")"
    assert sanitize_cell("=SUM(A1:A3)", allow_formulas=True) == "=SUM(A1:A3)"
    with pytest.raises(ValueError, match="Unsafe|Disallowed"):
        sanitize_cell("=WEBSERVICE(\"http://evil\")", allow_formulas=True)

    rows = [["Item", "Qty", "Price"], ["Apples", 3, 2.5], ["Pears", 2, 4.0]]
    tsv = build_excel_tsv(rows)
    assert verify_excel_roundtrip(rows, tsv)["verified"] is True
    bad = verify_excel_roundtrip(rows, "Item\tQty\tPrice\nApples\t9\t2.5\nPears\t2\t4.0\n")
    assert bad["verified"] is False and bad["mismatches"][0]["cell"] == "B2"


def test_f2_pure_stdlib_xlsx_docx_pptx_roundtrip():
    xlsx = build_xlsx_bytes([["Name", "Score"], ["A", 10], ["Total", "=SUM(B2:B2)"]], allow_formulas=True)
    x_info = verify_xlsx_bytes(xlsx)
    assert x_info["verified"] is True
    assert x_info["sheets"] == ["Sheet1"]
    assert x_info["formulas"] == ["=SUM(B2:B2)"]

    docx = build_docx_bytes(title="Status <Report>", paragraphs=["All checks & tests passed."], table_rows=[["K", "V"], ["OK", "Yes"]])
    d_info = verify_docx_bytes(docx)
    assert d_info["verified"] is True and d_info["table_count"] == 1
    assert "Status <Report>" in d_info["texts"]

    pptx = build_pptx_bytes([{"title": "Intro", "bullets": ["Point A", "Point B"]}, {"title": "Summary", "bullets": ["Done"]}])
    p_info = verify_pptx_bytes(pptx)
    assert p_info["verified"] is True and p_info["slide_count"] == 2
    assert p_info["slides"][0] == ["Intro", "Point A", "Point B"]


def test_f3_paint_curve_and_circle_strokes_normalize_cleanly():
    curve = sample_quadratic_bezier((0.1, 0.8), (0.5, 0.1), (0.9, 0.8), steps=12)
    circle = sample_circle_stroke(0.5, 0.5, 0.25, steps=20)
    assert len(curve) == 13 and len(circle) == 21
    assert circle[0] == circle[-1]
    assert len(normalize_strokes([curve, circle])) == 2


def test_f4_explorer_drop_requires_approval_and_blocks_unsafe_paths():
    plan = plan_explorer_drop(
        r"C:\Users\me\Documents\report.pdf",
        r"C:\Users\me\Documents\Archive",
        source_bbox=(10, 10, 110, 50),
        target_bbox=(300, 100, 500, 300),
    )
    assert plan.requires_approval is True
    assert plan.drag_from == (60, 30) and plan.drag_to == (400, 200)

    with pytest.raises(ValueError, match="executable"):
        plan_explorer_drop(r"C:\Users\me\Downloads\setup.exe", r"C:\Users\me\Desktop", source_bbox=(0, 0, 10, 10), target_bbox=(20, 20, 40, 40))
    with pytest.raises(ValueError, match="protected"):
        plan_explorer_drop(r"C:\Windows\System32\a.txt", r"C:\Users\me\Desktop", source_bbox=(0, 0, 10, 10), target_bbox=(20, 20, 40, 40))


def test_f5_cdp_policy_is_opt_in_loopback_and_blocks_auth():
    assert CDPAttachPolicy().validate()[0] is False
    assert CDPAttachPolicy(enabled=True, endpoint_host="example.com").validate()[0] is False
    assert CDPAttachPolicy(enabled=True, allow_auth_entry=True).validate()[0] is False
    assert CDPAttachPolicy(enabled=True, endpoint_host="127.0.0.1", endpoint_port=9222).validate()[0] is True

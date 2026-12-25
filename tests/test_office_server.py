"""Tests for B3 Office MCP Server (read_docx, fill_docx, read_xlsx, write_xlsx, read_pdf)."""
from __future__ import annotations

import json
import os
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.agent import files as agent_files
from nikki.core import permissions
from nikki.core.mcp.security.risk_engine import RiskEngine, RiskLevel, RiskMode
from nikki.core.mcp.servers import office_server


@pytest.fixture
def office_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for name in ("Downloads", "Documents", "Desktop"):
        (home / name).mkdir(parents=True)
    monkeypatch.setattr(agent_files, "home", lambda: home)

    perm_file = tmp_path / "permissions.json"
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", perm_file)
    monkeypatch.setattr(permissions, "_cache", None)
    return home, tmp_path


def _make_minimal_docx(path: Path, paragraphs: list[str], table_rows: list[list[str]] | None = None) -> None:
    from xml.sax.saxutils import escape

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    body_parts = [f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in paragraphs]
    if table_rows:
        rows_xml = "".join(
            "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{escape(c)}</w:t></w:r></w:p></w:tc>" for c in row) + "</w:tr>"
            for row in table_rows
        )
        body_parts.append(f"<w:tbl>{rows_xml}</w:tbl>")
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_parts)}</w:body></w:document>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)


def _make_minimal_pdf(path: Path, text_lines: list[str], compress: bool = False) -> None:
    content_ops = "\n".join(f"BT /F1 12 Tf 72 {720 - i * 20} Td ({line}) Tj ET" for i, line in enumerate(text_lines))
    stream_bytes = content_ops.encode("latin-1")
    if compress:
        stream_bytes = zlib.compress(stream_bytes)
        stream_dict = f"<< /Length {len(stream_bytes)} /Filter /FlateDecode >>"
    else:
        stream_dict = f"<< /Length {len(stream_bytes)} >>"
    raw = (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /Contents 4 0 R >> endobj\n"
        b"4 0 obj " + stream_dict.encode("ascii") + b"\nstream\n" + stream_bytes + b"\nendstream\nendobj\n%%EOF\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)


def test_office_risk_classification():
    assert RiskEngine.evaluate("read_docx", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("read_xlsx", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("read_pdf", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("fill_docx", {}) == RiskMode.REVERSIBLE
    assert RiskEngine.evaluate("write_xlsx", {}) == RiskMode.REVERSIBLE

    assert RiskEngine.evaluate_level("read_docx", {}) == RiskLevel.READ_ONLY
    assert RiskEngine.evaluate_level("fill_docx", {}) == RiskLevel.MEDIUM
    assert RiskEngine.evaluate_level("write_xlsx", {}) == RiskLevel.MEDIUM


def test_office_permission_gating(office_env):
    home, _ = office_env
    doc_path = home / "Documents" / "note.docx"
    _make_minimal_docx(doc_path, ["Hello {{NAME}}"])

    permissions.set_permission("files_read", False)
    res_docx = json.loads(office_server.read_docx(str(doc_path)))
    assert res_docx["ok"] is False and "files_read" in res_docx["error"]

    res_xlsx = json.loads(office_server.read_xlsx(str(home / "Documents" / "sheet.xlsx")))
    assert res_xlsx["ok"] is False and "files_read" in res_xlsx["error"]

    res_pdf = json.loads(office_server.read_pdf(str(home / "Documents" / "file.pdf")))
    assert res_pdf["ok"] is False and "files_read" in res_pdf["error"]

    permissions.set_permission("files_read", True)
    permissions.set_permission("files_write", False)

    res_fill = json.loads(office_server.fill_docx(str(doc_path), {"{{NAME}}": "Ada"}))
    assert res_fill["ok"] is False and "files_write" in res_fill["error"]

    res_write = json.loads(office_server.write_xlsx(str(home / "Documents" / "out.xlsx"), [["A", 1]]))
    assert res_write["ok"] is False and "files_write" in res_write["error"]


def test_office_allowed_folders_and_symlink_blocking(office_env):
    home, tmp_path = office_env
    outside = tmp_path / "outside.docx"
    _make_minimal_docx(outside, ["Secret outside"])

    res_out = json.loads(office_server.read_docx(str(outside)))
    assert res_out["ok"] is False
    assert "outside allowed folders" in res_out["error"].lower()

    res_write_out = json.loads(office_server.write_xlsx(str(tmp_path / "outside.xlsx"), [["X"]]))
    assert res_write_out["ok"] is False
    assert "outside allowed folders" in res_write_out["error"].lower()

    # Test symlink escape (skip if OS privilege doesn't permit symlinks)
    link = home / "Documents" / "escape.docx"
    try:
        os.symlink(outside, link)
    except OSError:
        pytest.skip("Symlink creation requires developer mode or elevated privileges on this Windows host")
    res_link = json.loads(office_server.read_docx(str(link)))
    assert res_link["ok"] is False
    assert "symlink" in res_link["error"].lower() or "outside" in res_link["error"].lower()


def test_docx_read_and_fill_with_readback_verification(office_env):
    home, _ = office_env
    template = home / "Documents" / "contract.docx"
    out_doc = home / "Documents" / "filled_contract.docx"
    _make_minimal_docx(
        template,
        ["Agreement for {{CLIENT}}", "Signed on {{DATE}}"],
        table_rows=[["Item", "Owner"], ["Review", "{{CLIENT}}"]],
    )

    read_res = json.loads(office_server.read_docx("Documents/contract.docx"))
    assert read_res["ok"] is True
    assert "{{CLIENT}}" in read_res["text"]
    assert read_res["tables"] == [[["Item", "Owner"], ["Review", "{{CLIENT}}"]]]

    fill_res = json.loads(
        office_server.fill_docx(
            str(template),
            replacements={"{{CLIENT}}": "Grace Hopper", "{{DATE}}": "2026-12-15"},
            output_path=str(out_doc),
            append_paragraphs=["Approved by Nikki"],
        )
    )
    assert fill_res["ok"] is True
    assert fill_res["verified"] is True
    assert fill_res["replacements_applied"] == 3
    assert fill_res["appended_count"] == 1
    assert "Grace Hopper" in fill_res["read_back"]["text_preview"]

    verify_read = json.loads(office_server.read_docx(str(out_doc)))
    assert verify_read["ok"] is True
    assert "Grace Hopper" in verify_read["text"]
    assert "2026-12-15" in verify_read["text"]
    assert "Approved by Nikki" in verify_read["text"]
    assert "{{CLIENT}}" not in verify_read["text"]


def test_xlsx_write_and_read_with_readback_verification(office_env):
    home, _ = office_env
    xlsx_path = home / "Downloads" / "budget.xlsx"

    write_res = json.loads(
        office_server.write_xlsx(
            str(xlsx_path),
            {
                "Summary": [["Category", "Amount", "Approved"], ["Travel", 1250.5, True], ["Meals", 300, False]],
                "Notes": [["Owner", "Nikki"]],
            },
        )
    )
    assert write_res["ok"] is True
    assert write_res["verified"] is True
    assert write_res["sheet_names"] == ["Summary", "Notes"]
    assert write_res["rows_written"] == 4
    assert write_res["read_back"]["row_count"] == 4

    read_res = json.loads(office_server.read_xlsx(str(xlsx_path), sheet_name="Summary"))
    assert read_res["ok"] is True
    assert read_res["sheets"]["Summary"] == [
        ["Category", "Amount", "Approved"],
        ["Travel", 1250.5, True],
        ["Meals", 300, False],
    ]


def test_pdf_read_fallback_and_mocked_pypdf(office_env, monkeypatch):
    home, _ = office_env
    pdf_path = home / "Desktop" / "report.pdf"
    _make_minimal_pdf(pdf_path, ["Quarterly Report 2026", "Revenue up 20%"], compress=True)

    res = json.loads(office_server.read_pdf(str(pdf_path)))
    assert res["ok"] is True
    assert "Quarterly Report 2026" in res["text"]
    assert "Revenue up 20%" in res["text"]

    # Mocked pypdf seam
    class _FakeReader:
        def __init__(self, _path):
            self.pages = [
                SimpleNamespace(extract_text=lambda: "Mock Page One"),
                SimpleNamespace(extract_text=lambda: "Mock Page Two"),
            ]

    monkeypatch.setattr(office_server, "_import_pypdf", lambda: SimpleNamespace(__name__="pypdf", PdfReader=_FakeReader))
    mock_res = json.loads(office_server.read_pdf(str(pdf_path)))
    assert mock_res["ok"] is True
    assert mock_res["backend"] == "pypdf"
    assert mock_res["page_count"] == 2
    assert "Mock Page One" in mock_res["text"]
    assert "Mock Page Two" in mock_res["text"]


def test_office_missing_dependencies_give_clear_errors(office_env, monkeypatch):
    home, _ = office_env
    docx_path = home / "Documents" / "a.docx"
    xlsx_path = home / "Documents" / "a.xlsx"
    pdf_path = home / "Documents" / "a.pdf"
    _make_minimal_docx(docx_path, ["hello"])
    office_server.write_xlsx(str(xlsx_path), [["a"]])
    _make_minimal_pdf(pdf_path, ["hi"])

    def _missing():
        raise ImportError("missing")

    monkeypatch.setattr(office_server, "_import_docx", _missing)
    monkeypatch.setattr(office_server, "_import_openpyxl", _missing)
    monkeypatch.setattr(office_server, "_import_pypdf", _missing)
    monkeypatch.setattr(office_server, "ALLOW_DOCX_FALLBACK", False)
    monkeypatch.setattr(office_server, "ALLOW_XLSX_FALLBACK", False)
    monkeypatch.setattr(office_server, "ALLOW_PDF_FALLBACK", False)

    r1 = json.loads(office_server.read_docx(str(docx_path)))
    assert r1["ok"] is False and "python-docx" in r1["error"]

    r2 = json.loads(office_server.read_xlsx(str(xlsx_path)))
    assert r2["ok"] is False and "openpyxl" in r2["error"]

    r3 = json.loads(office_server.read_pdf(str(pdf_path)))
    assert r3["ok"] is False and "pypdf" in r3["error"]

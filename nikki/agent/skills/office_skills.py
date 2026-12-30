"""Pure-stdlib application skills for Office (Excel/Word/PowerPoint), Explorer drops, and optional CDP policy (Phase F).

Zero external dependencies (no openpyxl/python-docx/python-pptx, zero AGPL code).
Uses XML escaping (`xml.sax.saxutils.escape`), formula-injection guards, strict
round-trip verifiers, and loopback-only opt-in CDP policy contracts.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

_FORMULA_FUNCS = frozenset({"SUM", "AVERAGE", "AVG", "COUNT", "COUNTA", "MIN", "MAX", "IF", "ROUND"})
_SAFE_FORMULA_RE = re.compile(r"^=([A-Z]+)\([A-Za-z0-9:$., +\-\*/\"]+\)$", re.IGNORECASE)
_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_BLOCKED_DROP_EXTS = frozenset({".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".dll", ".scr", ".sys"})
_PROTECTED_DROP_PARTS = ("windows\\", "system32\\", "program files\\", ".ssh\\", ".git\\", "appdata\\")


# ---------------------------------------------------------------------------
# Excel: formula-safe TSV, round-trip verifier, and minimal OOXML .xlsx
# ---------------------------------------------------------------------------


def _col_letter(idx: int) -> str:
    n = idx + 1
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _is_safe_formula(text: str) -> bool:
    m = _SAFE_FORMULA_RE.fullmatch(text.strip())
    return bool(m and m.group(1).upper() in _FORMULA_FUNCS)


def sanitize_cell(value: Any, *, allow_formulas: bool = False) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    if allow_formulas and text.startswith("="):
        if _is_safe_formula(text):
            return text.strip()
        raise ValueError(f"Disallowed or unsafe Excel formula: {text[:40]!r}")
    if text and text[0] in _DANGEROUS_PREFIXES:
        return "'" + text
    return text


def build_excel_tsv(rows: Sequence[Sequence[Any]], *, allow_formulas: bool = False) -> str:
    """Build tab-separated text ready for `paste_text` into Excel with formula-injection protection."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    for row in rows:
        writer.writerow([sanitize_cell(c, allow_formulas=allow_formulas) for c in row])
    return buf.getvalue()


def verify_excel_roundtrip(expected_rows: Sequence[Sequence[Any]], actual_tsv: str) -> dict[str, Any]:
    """Compare read-back TSV against expected rows and report exact cell mismatches."""
    parsed = list(csv.reader(io.StringIO(actual_tsv or ""), delimiter="\t"))
    mismatches: list[dict[str, Any]] = []
    max_rows = max(len(expected_rows), len(parsed))
    for r in range(max_rows):
        exp_row = expected_rows[r] if r < len(expected_rows) else ()
        act_row = parsed[r] if r < len(parsed) else ()
        max_cols = max(len(exp_row), len(act_row))
        for c in range(max_cols):
            exp_val = str(exp_row[c]) if c < len(exp_row) and exp_row[c] is not None else ""
            act_val = str(act_row[c]) if c < len(act_row) else ""
            if exp_val != act_val:
                mismatches.append({"cell": f"{_col_letter(c)}{r + 1}", "expected": exp_val, "actual": act_val})
    return {"verified": not mismatches, "rows": len(parsed), "mismatches": mismatches}


def build_xlsx_bytes(rows: Sequence[Sequence[Any]], *, sheet_name: str = "Sheet1", allow_formulas: bool = False) -> bytes:
    """Generate a minimal valid ECMA-376 `.xlsx` workbook in memory using stdlib zipfile."""
    safe_sheet = escape(" ".join(str(sheet_name or "Sheet1").split())[:31] or "Sheet1")
    sheet_rows: list[str] = []
    for r_idx, row in enumerate(rows, 1):
        cells: list[str] = []
        for c_idx, raw in enumerate(row):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if raw is None or raw == "":
                continue
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                cells.append(f'<c r="{ref}"><v>{raw}</v></c>')
            elif allow_formulas and isinstance(raw, str) and raw.startswith("="):
                if not _is_safe_formula(raw):
                    raise ValueError(f"Disallowed or unsafe Excel formula: {raw[:40]!r}")
                cells.append(f'<c r="{ref}"><f>{escape(raw[1:].strip())}</f></c>')
            else:
                text = escape(sanitize_cell(raw, allow_formulas=False))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>')
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{safe_sheet}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    worksheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        "</worksheet>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", worksheet)
    return buf.getvalue()


def verify_xlsx_bytes(data: bytes) -> dict[str, Any]:
    """Read back a minimal `.xlsx` archive and return sheet names, row/cell counts, and cell values."""
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets = [el.attrib.get("name", "") for el in wb_root.findall(".//s:sheet", ns)]
        ws_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        rows_out: list[dict[str, str]] = []
        formulas: list[str] = []
        for row_el in ws_root.findall(".//s:sheetData/s:row", ns):
            row_map: dict[str, str] = {}
            for c_el in row_el.findall("s:c", ns):
                ref = c_el.attrib.get("r", "")
                t_el = c_el.find("s:is/s:t", ns)
                v_el = c_el.find("s:v", ns)
                f_el = c_el.find("s:f", ns)
                if f_el is not None and f_el.text:
                    formulas.append(f"={f_el.text}")
                    row_map[ref] = f"={f_el.text}"
                elif t_el is not None and t_el.text is not None:
                    row_map[ref] = t_el.text
                elif v_el is not None and v_el.text is not None:
                    row_map[ref] = v_el.text
            rows_out.append(row_map)
    return {"verified": bool(sheets), "sheets": sheets, "rows": rows_out, "formulas": formulas}


# ---------------------------------------------------------------------------
# Word: minimal OOXML .docx builder & verifier
# ---------------------------------------------------------------------------


def build_docx_bytes(
    *,
    title: str = "",
    paragraphs: Sequence[str] = (),
    table_rows: Sequence[Sequence[Any]] = (),
) -> bytes:
    """Generate a minimal valid OOXML `.docx` document with heading, paragraphs, and optional table."""
    body_parts: list[str] = []
    if title:
        body_parts.append(
            f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t xml:space="preserve">{escape(str(title))}</w:t></w:r></w:p>'
        )
    for para in paragraphs:
        body_parts.append(f'<w:p><w:r><w:t xml:space="preserve">{escape(str(para))}</w:t></w:r></w:p>')
    if table_rows:
        t_rows: list[str] = []
        for row in table_rows:
            t_cells = "".join(
                f'<w:tc><w:p><w:r><w:t xml:space="preserve">{escape(str(cell))}</w:t></w:r></w:p></w:tc>'
                for cell in row
            )
            t_rows.append(f"<w:tr>{t_cells}</w:tr>")
        body_parts.append(f'<w:tbl>{"".join(t_rows)}</w:tbl>')

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body_parts)}<w:sectPr/></w:body>'
        "</w:document>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def verify_docx_bytes(data: bytes) -> dict[str, Any]:
    """Read back a `.docx` archive and return extracted text blocks and table count."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
        texts = [el.text or "" for el in root.findall(".//w:t", ns)]
        tables = len(root.findall(".//w:tbl", ns))
    return {"verified": bool(texts), "texts": texts, "table_count": tables}


# ---------------------------------------------------------------------------
# PowerPoint: minimal OOXML .pptx builder & verifier
# ---------------------------------------------------------------------------


def build_pptx_bytes(slides: Sequence[Mapping[str, Any]]) -> bytes:
    """Generate a minimal valid OOXML `.pptx` deck with titles and bullet text."""
    slide_items = list(slides) or [{"title": "Slide 1", "bullets": ()}]
    sld_ids = "".join(
        f'<p:sldId id="{256 + i}" r:id="rId{i}"/>'
        for i in range(1, len(slide_items) + 1)
    )
    pres_rels_items = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>'
        for i in range(1, len(slide_items) + 1)
    )
    ct_overrides = "".join(
        f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        for i in range(1, len(slide_items) + 1)
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        f"{ct_overrides}</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )
    presentation = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<p:sldIdLst>{sld_ids}</p:sldIdLst>"
        "</p:presentation>"
    )
    pres_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{pres_rels_items}</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("ppt/presentation.xml", presentation)
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        for idx, slide in enumerate(slide_items, 1):
            lines = [str(slide.get("title") or "")] + [str(b) for b in (slide.get("bullets") or ())]
            paras = "".join(
                f'<a:p><a:r><a:t>{escape(line)}</a:t></a:r></a:p>'
                for line in lines
                if line
            )
            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                f'<p:cSld><p:spTree><p:sp><p:txBody><a:bodyPr/>{paras}</p:txBody></p:sp></p:spTree></p:cSld>'
                "</p:sld>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml)
    return buf.getvalue()


def verify_pptx_bytes(data: bytes) -> dict[str, Any]:
    """Read back a `.pptx` archive and return slide count and extracted text per slide."""
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    slides_out: list[list[str]] = []
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        names = sorted(n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
        for name in names:
            root = ET.fromstring(zf.read(name))
            slides_out.append([el.text or "" for el in root.findall(".//a:t", ns)])
    return {"verified": bool(slides_out), "slide_count": len(slides_out), "slides": slides_out}


# ---------------------------------------------------------------------------
# File Explorer cross-window drop planner (always approval-gated)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FileDropPlan:
    source_path: str
    target_folder: str
    drag_from: tuple[int, int]
    drag_to: tuple[int, int]
    requires_approval: bool = True


def plan_explorer_drop(
    source_path: str,
    target_folder: str,
    *,
    source_bbox: tuple[int, int, int, int],
    target_bbox: tuple[int, int, int, int],
) -> FileDropPlan:
    """Validate and plan a safe cross-window Explorer file drop (always requires approval)."""
    src = str(source_path or "").strip()
    dst = str(target_folder or "").strip()
    if not src or not dst:
        raise ValueError("Source file and target folder are required.")
    low_src = src.lower().replace("/", "\\")
    low_dst = dst.lower().replace("/", "\\")
    if any(part in low_src or part in low_dst for part in _PROTECTED_DROP_PARTS):
        raise ValueError("Refused file drop involving protected system/config paths.")
    if any(low_src.endswith(ext) for ext in _BLOCKED_DROP_EXTS):
        raise ValueError("Refused drag-and-drop for executable/script file type.")
    sl, st, sr, sb = source_bbox
    tl, tt, tr, tb = target_bbox
    if sr <= sl or sb <= st or tr <= tl or tb <= tt:
        raise ValueError("Invalid source or target bounding box.")
    return FileDropPlan(
        source_path=src,
        target_folder=dst,
        drag_from=((sl + sr) // 2, (st + sb) // 2),
        drag_to=((tl + tr) // 2, (tt + tb) // 2),
        requires_approval=True,
    )


# ---------------------------------------------------------------------------
# Optional CDP attach boundary (MIT Browser-Use pattern; disabled by default)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CDPAttachPolicy:
    """Opt-in loopback-only CDP attach contract (never auto-enabled; no password/2FA automation)."""

    enabled: bool = False
    endpoint_host: str = "127.0.0.1"
    endpoint_port: int = 9222
    allow_auth_entry: bool = False

    def validate(self) -> tuple[bool, str]:
        if not self.enabled:
            return False, "Optional CDP tier is disabled (UIA browser control remains default)."
        if self.endpoint_host not in ("127.0.0.1", "localhost", "::1"):
            return False, "CDP endpoint must stay loopback-only (127.0.0.1/localhost/::1)."
        if not (1024 <= int(self.endpoint_port) <= 65535):
            return False, "CDP port must be in 1024..65535."
        if self.allow_auth_entry:
            return False, "Automated password/2FA entry over CDP is prohibited."
        return True, "Loopback-only optional CDP policy valid."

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


def parse_cell_ref(ref: str) -> tuple[int, int]:
    """Parse an A1-style cell reference (e.g. 'B3' or '$C$12') into 0-based (row, col)."""
    m = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?([1-9][0-9]*)", str(ref or "").strip())
    if not m:
        raise ValueError(f"Invalid spreadsheet cell reference: {ref!r}")
    col_str, row_str = m.group(1).upper(), m.group(2)
    col = 0
    for ch in col_str:
        col = col * 26 + (ord(ch) - 64)
    return int(row_str) - 1, col - 1


def normalize_range_ref(start_cell: str, rows: Sequence[Sequence[Any]]) -> tuple[str, str]:
    """Compute inclusive (top_left, bottom_right) A1 range for a 2D row table."""
    if not rows:
        raise ValueError("Cannot compute cell range for empty rows.")
    r0, c0 = parse_cell_ref(start_cell or "A1")
    max_cols = max((len(r) for r in rows), default=1) or 1
    end_row = r0 + len(rows)
    end_col = c0 + max_cols - 1
    return f"{_col_letter(c0)}{r0 + 1}", f"{_col_letter(end_col)}{end_row}"


def parse_excel_tsv(actual_tsv: str) -> list[list[str]]:
    """Parse TSV copied from Excel/Calc/Sheets, normalizing CRLF and trailing single newline."""
    text = str(actual_tsv or "").replace("\r\n", "\n").replace("\r", "\n")
    if text.endswith("\n"):
        text = text[:-1]
    if not text:
        return []
    return list(csv.reader(io.StringIO(text), delimiter="\t"))


def _numeric_equal(expected: str, actual: str) -> bool:
    try:
        return abs(float(expected.replace(",", "")) - float(actual.replace(",", ""))) <= 1e-9
    except (ValueError, TypeError):
        return False


def verify_excel_roundtrip(
    expected_rows: Sequence[Sequence[Any]],
    actual_tsv: str,
    *,
    allow_formulas: bool = False,
    numeric_tolerance: bool = False,
) -> dict[str, Any]:
    """Compare read-back TSV against expected rows and report exact cell mismatches.

    When ``allow_formulas=True``, cells beginning with ``=`` are tracked in
    ``formula_values`` rather than failing when Excel/Calc returns evaluated values.
    """
    parsed = parse_excel_tsv(actual_tsv)
    mismatches: list[dict[str, Any]] = []
    formula_values: dict[str, str] = {}
    max_rows = max(len(expected_rows), len(parsed))
    for r in range(max_rows):
        exp_row = expected_rows[r] if r < len(expected_rows) else ()
        act_row = parsed[r] if r < len(parsed) else ()
        max_cols = max(len(exp_row), len(act_row))
        for c in range(max_cols):
            ref = f"{_col_letter(c)}{r + 1}"
            raw_exp = exp_row[c] if c < len(exp_row) else None
            exp_val = str(raw_exp) if raw_exp is not None else ""
            act_val = str(act_row[c]) if c < len(act_row) else ""
            if allow_formulas and isinstance(raw_exp, str) and raw_exp.strip().startswith("="):
                formula_values[ref] = act_val
                continue
            if exp_val == act_val:
                continue
            if not allow_formulas and exp_val and exp_val[0] in _DANGEROUS_PREFIXES and act_val == "'" + exp_val:
                continue
            if numeric_tolerance and _numeric_equal(exp_val, act_val):
                continue
            mismatches.append({"cell": ref, "expected": exp_val, "actual": act_val})
    out: dict[str, Any] = {"verified": not mismatches, "rows": len(parsed), "mismatches": mismatches}
    if formula_values:
        out["formula_values"] = formula_values
    return out


def paste_table_live(
    driver: Any,
    window: str,
    rows: Sequence[Sequence[Any]],
    *,
    target_cell: str = "",
    allow_formulas: bool = False,
    verify_readback: bool = True,
    settle_s: float = 0.15,
    expected_hwnd: Optional[int] = None,
    expected_pid: Optional[int] = None,
) -> dict[str, Any]:
    """Paste formula-safe TSV into an open spreadsheet window and verify via clipboard readback.

    Works universally across Excel, LibreOffice Calc, WPS Spreadsheets, and browser/desktop
    grid editors that support clipboard TSV + Ctrl+V / Ctrl+C (and Ctrl+G Go To when
    ``target_cell`` is provided).
    """
    import time

    row_list = [list(r) for r in (rows or ())]
    if not row_list or all(not r for r in row_list):
        raise ValueError("rows must be a non-empty 2D table.")
    tsv = build_excel_tsv(row_list, allow_formulas=allow_formulas)
    from nikki.agent.workflow_store import contains_secret

    if contains_secret(tsv):
        raise ValueError("Refused pasting table data that appears to contain secrets or credentials.")

    max_cols = max(len(r) for r in row_list)
    start_ref = str(target_cell or "").strip().upper()
    range_label = ""
    if start_ref:
        top_left, bottom_right = normalize_range_ref(start_ref, row_list)
        range_label = top_left if top_left == bottom_right else f"{top_left}:{bottom_right}"

    hk_kw: dict[str, Any] = {}
    if expected_hwnd is not None:
        hk_kw["expected_hwnd"] = expected_hwnd
    if expected_pid is not None:
        hk_kw["expected_pid"] = expected_pid

    if start_ref and callable(getattr(driver, "type_text", None)):
        driver.hotkey(window, "ctrl+g", **hk_kw)
        if settle_s > 0:
            time.sleep(settle_s)
        driver.type_text(window, top_left, **hk_kw)
        driver.hotkey(window, "enter", **hk_kw)
        if settle_s > 0:
            time.sleep(settle_s)

    driver.clipboard_write(tsv)
    driver.hotkey(window, "ctrl+v", **hk_kw)
    if settle_s > 0:
        time.sleep(settle_s)

    if not verify_readback:
        return {
            "verified": True,
            "mode": "live_tsv",
            "readback_checked": False,
            "rows_sent": len(row_list),
            "cols_sent": max_cols,
            "range": range_label,
            "mismatches": [],
        }

    driver.hotkey(window, "ctrl+c", **hk_kw)
    if settle_s > 0:
        time.sleep(settle_s)
    clip = driver.clipboard_read() or {}
    actual_tsv = str(clip.get("text") if isinstance(clip, Mapping) else clip or "")
    check = verify_excel_roundtrip(
        row_list,
        actual_tsv,
        allow_formulas=allow_formulas,
        numeric_tolerance=True,
    )

    # Some spreadsheets (e.g. LibreOffice Calc / WPS) collapse selection after Ctrl+V.
    # When target_cell is known and readback looks truncated, re-select the exact A1 range once.
    if (
        not check["verified"]
        and range_label
        and (len(row_list) > 1 or max_cols > 1)
        and callable(getattr(driver, "type_text", None))
    ):
        driver.hotkey(window, "ctrl+g", **hk_kw)
        if settle_s > 0:
            time.sleep(settle_s)
        driver.type_text(window, range_label, **hk_kw)
        driver.hotkey(window, "enter", **hk_kw)
        if settle_s > 0:
            time.sleep(settle_s)
        driver.hotkey(window, "ctrl+c", **hk_kw)
        if settle_s > 0:
            time.sleep(settle_s)
        clip2 = driver.clipboard_read() or {}
        actual_tsv2 = str(clip2.get("text") if isinstance(clip2, Mapping) else clip2 or "")
        check2 = verify_excel_roundtrip(
            row_list,
            actual_tsv2,
            allow_formulas=allow_formulas,
            numeric_tolerance=True,
        )
        if check2["verified"] or len(check2["mismatches"]) < len(check["mismatches"]):
            actual_tsv, check = actual_tsv2, check2

    return {
        "verified": bool(check["verified"]),
        "mode": "live_tsv",
        "readback_checked": True,
        "rows_sent": len(row_list),
        "cols_sent": max_cols,
        "range": range_label,
        "readback_tsv": actual_tsv,
        **check,
    }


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
